"""Claude Code UserPromptSubmit hook codec (.claude/settings.local.json) for the setup surface."""

from __future__ import annotations

import json
import os
import shlex
from enum import Enum, auto
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from nauro.cli._codex_hooks import strip_owned_hook_entries
from nauro.cli.integrations._json_config import write_json_config
from nauro.cli.nauro_command import _find_nauro_command
from nauro.setup.git_hygiene import (
    ensure_wiring_ignored,
    public_surface_git_warnings,
    remove_wiring_ignore_entry,
    wiring_path_is_tracked,
)
from nauro.setup.outcomes import (
    ClaudeHookKind,
    ClaudeHookOutcome,
    SharedStripFailed,
    WriteFailure,
)
from nauro.store.write_safety import find_symlink

# Claude Code merges hooks across the project settings layers. The Nauro hook
# entry carries a machine-local absolute binary path, so it belongs in the
# personal machine-local layer ``.claude/settings.local.json`` — never in the
# team-shared, conventionally committed ``.claude/settings.json``. The shared
# file is only ever touched to strip a stale Nauro entry that an older install
# left there (and on teardown, for the same cleanup).
#
# The advisory UserPromptSubmit hook runs ``nauro hook user-prompt-submit`` on
# each turn; it surfaces related decisions as context and never blocks a turn.
# The MVP hook is BM25-floor only — it does not set ``NAURO_EMBEDDINGS`` — so the
# install incurs no embedding model load. The hook still resolves the embeddings
# flag internally, so the follow-up that re-admits cosine-gated embedding hits
# can flip the backend on without changing the installed command.
#
SETTINGS_LOCAL_REL = ".claude/settings.local.json"
SETTINGS_SHARED_REL = ".claude/settings.json"

HOOK_EVENT_NAME = "UserPromptSubmit"
# The subcommand the hook entry runs; the full command is built at install time
# by prefixing the resolved absolute nauro path (see _nauro_hook_entry), so the
# hook fires even when nauro is not on the agent's launch PATH.
HOOK_SUBCOMMAND = "hook user-prompt-submit"
HOOK_TIMEOUT_SECONDS = 10

# Substring that identifies a nauro-authored hook entry on the remove path, so a
# user's own UserPromptSubmit hooks are preserved. Matches the subcommand rather
# than "nauro " so it holds regardless of how the entrypoint resolves — a bare
# "nauro", an absolute POSIX path, or a Windows "nauro.exe".
_HOOK_COMMAND_MARKER = HOOK_SUBCOMMAND


class HooksMap(BaseModel):
    """The event-keyed hook map inside a Claude settings file.

    Only ``UserPromptSubmit`` is validated, as a JSON array of opaque entries bound to that
    exact alias; sibling events Nauro neither validates nor rewrites. Defaults rather than
    allowing ``None``, so an explicit JSON ``null`` raises into the EVENT_NOT_ARRAY skip.
    """

    model_config = ConfigDict(extra="allow")

    user_prompt_submit: list[object] = Field(default_factory=list, alias=HOOK_EVENT_NAME)


class ClaudeHookSettings(BaseModel):
    """Boundary view of a Claude settings file.

    Only what Nauro touches is validated: ``hooks`` is a JSON object, and its
    ``UserPromptSubmit`` value is a JSON array when present. A non-object ``hooks``
    is routed to the HOOKS_NOT_OBJECT skip before this model runs.
    """

    model_config = ConfigDict(extra="allow")

    hooks: HooksMap = Field(default_factory=HooksMap)


class HookShape(Enum):
    TOP_LEVEL_NOT_OBJECT = auto()
    HOOKS_NOT_OBJECT = auto()
    EVENT_NOT_ARRAY = auto()


class HookShapeError(ValueError):
    """The settings top level, ``hooks``, or an event value is off-shape."""

    def __init__(self, shape: HookShape) -> None:
        super().__init__(shape.name)
        self.shape = shape


def _parse_hook_settings(raw: object) -> ClaudeHookSettings:
    """Validate ``raw`` into :class:`ClaudeHookSettings`, or raise a typed error.
    A non-object ``hooks`` is reported distinctly from an event value that is not an array.
    """
    if not isinstance(raw, dict):
        raise HookShapeError(HookShape.TOP_LEVEL_NOT_OBJECT)
    # A present ``hooks`` that is null or a scalar is HOOKS_NOT_OBJECT, distinct
    # from a valid map whose event value is off-shape (EVENT_NOT_ARRAY below).
    if "hooks" in raw and not isinstance(raw["hooks"], dict):
        raise HookShapeError(HookShape.HOOKS_NOT_OBJECT)
    try:
        return ClaudeHookSettings.model_validate(raw)
    except ValidationError as exc:
        raise HookShapeError(HookShape.EVENT_NOT_ARRAY) from exc


def _settings_local_path(repo: Path) -> Path:
    return repo / ".claude" / "settings.local.json"


def _settings_shared_path(repo: Path) -> Path:
    return repo / ".claude" / "settings.json"


def materialize_hooks_claude_code(repo: Path, *, remove: bool) -> ClaudeHookOutcome:
    """Add or remove the Nauro advisory hook in ``<repo>/.claude/settings.local.json``.
    Add appends idempotently to ``hooks.UserPromptSubmit[].hooks[]``, git-ignores that file, and
    strips a stale entry from shared settings. Remove reverses both layers, keeping user hooks."""
    try:
        return _edit_claude_hooks(repo, remove=remove)
    except OSError as exc:
        return ClaudeHookOutcome(
            ClaudeHookKind.WRITE_FAILED,
            repo,
            write_failure=WriteFailure.of(repo / SETTINGS_LOCAL_REL, exc),
        )


def _edit_claude_hooks(repo: Path, *, remove: bool) -> ClaudeHookOutcome:
    for rel in (SETTINGS_LOCAL_REL, SETTINGS_SHARED_REL):
        refusal = find_symlink(repo, rel)
        if refusal is not None:
            return ClaudeHookOutcome(ClaudeHookKind.REFUSED_SYMLINK, repo, refusal=refusal)
    settings_path = _settings_local_path(repo)

    if remove:
        return _remove_hook_entries(repo, settings_path)

    # Never write a machine-local absolute path into a git-tracked file; see
    # the JSON MCP codec for the rationale. Teardown stays allowed.
    if wiring_path_is_tracked(repo, SETTINGS_LOCAL_REL):
        return ClaudeHookOutcome(ClaudeHookKind.REFUSED_TRACKED, repo)

    if settings_path.exists():
        try:
            raw = json.loads(settings_path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return ClaudeHookOutcome(ClaudeHookKind.PARSE_ERROR, repo, detail=str(exc))
        if not isinstance(raw, dict):
            return ClaudeHookOutcome(ClaudeHookKind.NOT_JSON_OBJECT, repo)
    else:
        raw = {}
    return _add_hook_entry(settings_path, raw, repo)


def _nauro_hook_entry() -> dict:
    command = _find_nauro_command()
    executable = command if os.name == "nt" else shlex.quote(command)
    return {
        "type": "command",
        "command": f"{executable} {HOOK_SUBCOMMAND}",
        "timeout": HOOK_TIMEOUT_SECONDS,
    }


def _is_nauro_hook(entry: object) -> bool:
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("command"), str)
        and _HOOK_COMMAND_MARKER in entry["command"]
    )


def _has_nauro_hook(settings: ClaudeHookSettings) -> bool:
    """True iff a nauro-authored entry already sits in UserPromptSubmit.
    Non-dict matchers and non-nauro entries are skipped. The same :func:`_is_nauro_hook` predicate
    identifies the entry on the remove path, so add and remove agree.
    """
    for matcher in settings.hooks.user_prompt_submit:
        if not isinstance(matcher, dict):
            continue
        for entry in matcher.get("hooks") or []:
            if _is_nauro_hook(entry):
                return True
    return False


def _repair_nauro_hook(raw: dict) -> bool:
    """Repair a nauro hook whose command does not split into path, hook, subcommand.

    A healthy entry stays untouched whatever path it names, and its timeout
    is left alone. Windows keeps its existing behavior.
    """
    if os.name == "nt":
        return False
    changed = False
    replacement: str | None = None
    for matcher in raw.get("hooks", {}).get(HOOK_EVENT_NAME, []):
        if not isinstance(matcher, dict):
            continue
        for hook in matcher.get("hooks") or []:
            if not _is_nauro_hook(hook):
                continue
            try:
                parts = shlex.split(hook["command"])
            except ValueError:
                parts = []
            if len(parts) == 3 and parts[1:] == ["hook", "user-prompt-submit"]:
                continue
            if replacement is None:
                replacement = _nauro_hook_entry()["command"]
            hook["command"] = replacement
            changed = True
    return changed


def _add_hook_entry(settings_path: Path, raw: dict, repo: Path) -> ClaudeHookOutcome:
    try:
        settings = _parse_hook_settings(raw)
    except HookShapeError as exc:
        if exc.shape is HookShape.HOOKS_NOT_OBJECT:
            return ClaudeHookOutcome(ClaudeHookKind.HOOKS_NOT_OBJECT, repo)
        return ClaudeHookOutcome(ClaudeHookKind.EVENT_NOT_ARRAY, repo)

    # Idempotent: if any matcher already carries a nauro hook, do nothing
    # beyond the legacy strip and the ignore entry, both of which must not
    # depend on a content change (a repo wired by an older run can be
    # byte-identical yet still unignored).
    if _has_nauro_hook(settings):
        # An older entry can hold an unquoted path with a space, which no
        # longer splits into the three parts the hook needs, so repair that
        # shape. A healthy entry is left exactly as it is.
        if not _repair_nauro_hook(raw):
            shared = _strip_hook_from_file(_settings_shared_path(repo))
            return ClaudeHookOutcome(
                ClaudeHookKind.ALREADY_PRESENT,
                repo,
                gitignore=ensure_wiring_ignored(repo, SETTINGS_LOCAL_REL),
                legacy_cleaned=shared is _SharedStrip.REMOVED,
                shared_strip=_shared_strip_failure(shared),
            )
    else:
        # The parse guarantees hooks is absent or an object and UserPromptSubmit is
        # absent or an array, so both setdefaults land on the right container type.
        raw.setdefault("hooks", {}).setdefault(HOOK_EVENT_NAME, []).append(
            {"hooks": [_nauro_hook_entry()]}
        )
    write_json_config(settings_path, raw)
    # Strip the stale shared-layer entry only after the replacement is durably
    # on disk, so an interrupted run can never leave the repo with no hook.
    shared = _strip_hook_from_file(_settings_shared_path(repo))
    ignore_result = ensure_wiring_ignored(repo, SETTINGS_LOCAL_REL)
    git_warnings = tuple(public_surface_git_warnings(repo, SETTINGS_LOCAL_REL))
    return ClaudeHookOutcome(
        ClaudeHookKind.WROTE,
        repo,
        git_warnings=git_warnings,
        gitignore=ignore_result,
        legacy_cleaned=shared is _SharedStrip.REMOVED,
        shared_strip=_shared_strip_failure(shared),
    )


def _remove_hook_entries(repo: Path, settings_path: Path) -> ClaudeHookOutcome:
    """Strip the nauro hook from both settings layers and the managed gitignore."""
    if settings_path.exists():
        try:
            raw = json.loads(settings_path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return ClaudeHookOutcome(ClaudeHookKind.PARSE_ERROR, repo, detail=str(exc))
        if not isinstance(raw, dict):
            return ClaudeHookOutcome(ClaudeHookKind.NOT_JSON_OBJECT, repo)
        local_removed = _strip_hook_entries(raw)
        if local_removed:
            if raw:
                write_json_config(settings_path, raw)
            else:
                settings_path.unlink()
    else:
        local_removed = False

    shared = _strip_hook_from_file(_settings_shared_path(repo))
    ignore_result = remove_wiring_ignore_entry(repo, SETTINGS_LOCAL_REL)

    if isinstance(shared, SharedStripFailed):
        return ClaudeHookOutcome(
            ClaudeHookKind.SHARED_STRIP_FAILED,
            repo,
            gitignore=ignore_result,
            local_cleaned=local_removed,
            shared_strip=shared,
        )
    legacy_removed = shared is _SharedStrip.REMOVED
    if not local_removed and not legacy_removed:
        return ClaudeHookOutcome(ClaudeHookKind.NOTHING_TO_REMOVE, repo, gitignore=ignore_result)
    return ClaudeHookOutcome(
        ClaudeHookKind.REMOVED,
        repo,
        gitignore=ignore_result,
        legacy_cleaned=legacy_removed,
        local_cleaned=local_removed,
    )


class _SharedStrip(Enum):
    """What stripping the nauro hook from the shared settings layer found."""

    REMOVED = auto()
    NOT_PRESENT = auto()
    UNMANAGED = auto()


def _strip_hook_from_file(settings_path: Path) -> _SharedStrip | SharedStripFailed:
    """Strip the nauro hook entry from one shared settings file.
    An absent file or one that is not a JSON object is UNMANAGED and left untouched: Nauro does
    not own that layer. One that cannot be read, parsed or rewritten is reported, never hidden.
    """
    if not settings_path.exists():
        return _SharedStrip.UNMANAGED
    try:
        raw = json.loads(settings_path.read_text(encoding="utf-8"))
    except OSError as exc:
        return SharedStripFailed(detail=f"could not check it for a nauro hook: {exc}")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return SharedStripFailed(detail=f"could not parse it for a nauro hook: {exc}")
    if not isinstance(raw, dict):
        return _SharedStrip.UNMANAGED
    if not _strip_hook_entries(raw):
        return _SharedStrip.NOT_PRESENT
    try:
        if raw:
            write_json_config(settings_path, raw)
        else:
            settings_path.unlink()
    except OSError as exc:
        return SharedStripFailed(detail=f"the nauro hook is still wired there: {exc}")
    return _SharedStrip.REMOVED


def _shared_strip_failure(shared: _SharedStrip | SharedStripFailed) -> SharedStripFailed | None:
    return shared if isinstance(shared, SharedStripFailed) else None


def _strip_hook_entries(raw: dict) -> bool:
    """Remove nauro-authored UserPromptSubmit entries from ``raw`` in place.
    Preserves user hooks, matcher metadata and sibling events, dropping the installer-owned
    matcher shell only when it empties. Returns True when at least one entry was removed.
    """
    hooks = raw.get("hooks")
    if not isinstance(hooks, dict):
        return False
    event_matchers = hooks.get(HOOK_EVENT_NAME)
    if not isinstance(event_matchers, list):
        return False

    surviving_matchers, removed = strip_owned_hook_entries(event_matchers, _is_nauro_hook)
    if not removed:
        return False

    if surviving_matchers:
        hooks[HOOK_EVENT_NAME] = surviving_matchers
    else:
        hooks.pop(HOOK_EVENT_NAME, None)
    if not hooks:
        raw.pop("hooks", None)
    return True
