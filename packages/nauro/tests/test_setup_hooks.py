"""Tests for project-scoped Claude Code and Codex hook wiring.

Adds are idempotent, removes strip only Nauro entries, and wiring failures never
abort the rest of setup.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from nauro.cli._codex_hooks import _CODEX_HOOK_EVENTS, _CODEX_HOOK_SUBCOMMAND
from nauro.cli.integrations.claude_hooks import (
    HOOK_EVENT_NAME,
    HOOK_SUBCOMMAND,
    HOOK_TIMEOUT_SECONDS,
    _nauro_hook_entry,
    _repair_nauro_hook,
    materialize_hooks_claude_code,
)
from nauro.cli.integrations.codex_hooks import materialize_hooks_codex
from nauro.cli.integrations.orchestrator import setup_all_surfaces
from nauro.cli.main import app
from nauro.cli.nauro_command import _find_nauro_command
from nauro.setup.outcomes import (
    ClaudeHookKind,
    ClaudeHookOutcome,
    CodexHookKind,
)
from tests.conftest import register_v2_repo

runner = CliRunner()


def _settings(repo: Path) -> Path:
    # The machine-local layer is the Nauro hook's sink; the shared
    # .claude/settings.json is only ever touched to strip stale entries.
    return repo / ".claude" / "settings.local.json"


def _shared_settings(repo: Path) -> Path:
    return repo / ".claude" / "settings.json"


def _codex_hooks(repo: Path) -> Path:
    return repo / ".codex" / "hooks.json"


def _nauro_entries(settings: dict) -> list[dict]:
    out = []
    for matcher in settings.get("hooks", {}).get(HOOK_EVENT_NAME, []):
        for entry in matcher.get("hooks", []):
            if isinstance(entry, dict) and HOOK_SUBCOMMAND in entry.get("command", ""):
                out.append(entry)
    return out


def _codex_nauro_entries(config: dict, event: str) -> list[dict]:
    out = []
    for matcher in config.get("hooks", {}).get(event, []):
        for entry in matcher.get("hooks", []):
            fields = (entry.get("command", ""), entry.get("commandWindows", ""))
            if any(_CODEX_HOOK_SUBCOMMAND in value for value in fields):
                out.append(entry)
    return out


def _make_project(tmp_path: Path) -> tuple[Path, Path]:
    result = register_v2_repo(tmp_path, "hookproj", save_config=False, chdir=False)
    return result.repo, result.store_path


# ── direct helper: add path ────────────────────────────────────────────────────


def test_materialize_writes_correct_structure(tmp_path: Path):
    """The add path writes the canonical UserPromptSubmit hook entry."""
    repo = tmp_path / "repo"
    repo.mkdir()
    line = materialize_hooks_claude_code(repo, remove=False)
    assert line.kind is ClaudeHookKind.WROTE

    settings = json.loads(_settings(repo).read_text())
    entries = _nauro_entries(settings)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["type"] == "command"
    # Command is the resolved nauro path + the hook subcommand, so it fires even
    # when nauro is off the agent's launch PATH. The path may be shell-quoted, so the
    # command ends with the marker the remove path matches on but need not contain
    # the literal text "nauro hook".
    assert entry["command"].endswith(HOOK_SUBCOMMAND)
    assert _find_nauro_command() in entry["command"]
    assert entry["timeout"] == HOOK_TIMEOUT_SECONDS
    # The MVP install is BM25-only: it must not set the embeddings flag.
    assert "NAURO_EMBEDDINGS" not in entry["command"]


def test_materialize_is_idempotent(tmp_path: Path):
    """A re-run does not duplicate the nauro hook entry."""
    repo = tmp_path / "repo"
    repo.mkdir()
    materialize_hooks_claude_code(repo, remove=False)
    line = materialize_hooks_claude_code(repo, remove=False)
    assert line.kind is ClaudeHookKind.ALREADY_PRESENT

    settings = json.loads(_settings(repo).read_text())
    assert len(_nauro_entries(settings)) == 1


def test_materialize_surfaces_invalid_utf8_settings(tmp_path: Path):
    """A non-UTF-8 settings file surfaces the parse-error status instead of
    raising, and the existing bytes are left untouched."""
    repo = tmp_path / "repo"
    repo.mkdir()
    raw = b'\xff\xfe{"hooks": {}}'
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    settings_path.write_bytes(raw)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.PARSE_ERROR
    assert settings_path.read_bytes() == raw


def test_materialize_null_hooks_add_is_skipped(tmp_path: Path):
    """An explicit JSON null hooks container is a graceful shape-skip, not a crash."""
    repo = tmp_path / "repo"
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    original = '{"hooks": null}'
    settings_path.write_text(original, encoding="utf-8")

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.HOOKS_NOT_OBJECT
    # The present-but-null container must not be mutated or clobbered.
    assert settings_path.read_text(encoding="utf-8") == original


def test_materialize_null_hooks_remove_is_noop(tmp_path: Path):
    repo = tmp_path / "repo"
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text('{"hooks": null}', encoding="utf-8")

    line = materialize_hooks_claude_code(repo, remove=True)

    assert line.kind is ClaudeHookKind.NOTHING_TO_REMOVE


def test_materialize_scalar_hooks_container_is_skipped(tmp_path: Path):
    """A scalar hooks container is HOOKS_NOT_OBJECT, not a crash or a clobber."""
    repo = tmp_path / "repo"
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    original = '{"hooks": 5}'
    settings_path.write_text(original, encoding="utf-8")

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.HOOKS_NOT_OBJECT
    assert settings_path.read_text(encoding="utf-8") == original


def test_materialize_add_ignores_malformed_unrelated_event(tmp_path: Path):
    """A malformed hook event Nauro does not own (e.g. PostToolUse) must not
    block the add: nauro is written under UserPromptSubmit and the unrelated
    event is left byte-identical."""
    repo = tmp_path / "repo"
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text(json.dumps({"hooks": {"PostToolUse": "oops"}}), encoding="utf-8")

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    settings = json.loads(settings_path.read_text())
    assert settings["hooks"]["PostToolUse"] == "oops"
    assert len(_nauro_entries(settings)) == 1


def test_materialize_add_skips_non_dict_matcher_in_event_array(tmp_path: Path):
    """A non-dict matcher already in UserPromptSubmit is skipped during the
    idempotency scan, and the nauro matcher is appended, exactly as main did."""
    repo = tmp_path / "repo"
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text(
        json.dumps({"hooks": {HOOK_EVENT_NAME: ["garbage-string"]}}), encoding="utf-8"
    )

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    settings = json.loads(settings_path.read_text())
    matchers = settings["hooks"][HOOK_EVENT_NAME]
    # The non-dict matcher is preserved and the nauro matcher is appended once.
    assert "garbage-string" in matchers
    nauro_matchers = [
        m
        for m in matchers
        if isinstance(m, dict)
        and any(HOOK_SUBCOMMAND in e.get("command", "") for e in m.get("hooks", []))
    ]
    assert len(nauro_matchers) == 1


def test_materialize_non_array_user_prompt_submit_is_skipped(tmp_path: Path):
    """A non-array UserPromptSubmit value is EVENT_NOT_ARRAY; after re-scoping,
    that skip fires only for the event Nauro installs into."""
    repo = tmp_path / "repo"
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    original = json.dumps({"hooks": {HOOK_EVENT_NAME: "oops"}})
    settings_path.write_text(original, encoding="utf-8")

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.EVENT_NOT_ARRAY
    assert settings_path.read_text(encoding="utf-8") == original


def test_materialize_null_user_prompt_submit_add_is_skipped(tmp_path: Path):
    """An explicit JSON null UserPromptSubmit is a present-but-non-array value:
    it must route to EVENT_NOT_ARRAY, never append to None and crash."""
    repo = tmp_path / "repo"
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    original = json.dumps({"hooks": {HOOK_EVENT_NAME: None}})
    settings_path.write_text(original, encoding="utf-8")

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.EVENT_NOT_ARRAY
    # The present-but-null event must not be mutated or clobbered.
    assert settings_path.read_text(encoding="utf-8") == original


def test_materialize_null_user_prompt_submit_remove_is_noop(tmp_path: Path):
    repo = tmp_path / "repo"
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text(json.dumps({"hooks": {HOOK_EVENT_NAME: None}}), encoding="utf-8")

    line = materialize_hooks_claude_code(repo, remove=True)

    assert line.kind is ClaudeHookKind.NOTHING_TO_REMOVE


# ── direct helper: remove path ─────────────────────────────────────────────────


def test_remove_strips_only_nauro_entry(tmp_path: Path):
    """Remove deletes the nauro hook but preserves user-authored hooks."""
    repo = tmp_path / "repo"
    repo.mkdir()
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    # A user hook on the same event, plus other settings, must survive.
    user_settings = {
        "hooks": {
            HOOK_EVENT_NAME: [
                {"hooks": [{"type": "command", "command": "my-own-linter --check"}]},
            ]
        },
        "model": "claude-opus",
    }
    settings_path.write_text(json.dumps(user_settings))

    materialize_hooks_claude_code(repo, remove=False)
    # Both the user hook and the nauro hook are now present.
    after_add = json.loads(settings_path.read_text())
    assert len(_nauro_entries(after_add)) == 1

    line = materialize_hooks_claude_code(repo, remove=True)
    assert line.kind is ClaudeHookKind.REMOVED

    after_remove = json.loads(settings_path.read_text())
    assert _nauro_entries(after_remove) == []
    # User hook and unrelated settings preserved.
    commands = [e["command"] for m in after_remove["hooks"][HOOK_EVENT_NAME] for e in m["hooks"]]
    assert "my-own-linter --check" in commands
    assert after_remove["model"] == "claude-opus"


def test_remove_when_absent_is_noop(tmp_path: Path):
    """Removing with no nauro hook present reports nothing to remove."""
    repo = tmp_path / "repo"
    repo.mkdir()
    line = materialize_hooks_claude_code(repo, remove=True)
    assert line.kind is ClaudeHookKind.NOTHING_TO_REMOVE


def test_remove_deletes_empty_settings_file(tmp_path: Path):
    """When the nauro hook was the only content, the file is unlinked on remove."""
    repo = tmp_path / "repo"
    repo.mkdir()
    materialize_hooks_claude_code(repo, remove=False)
    assert _settings(repo).is_file()
    materialize_hooks_claude_code(repo, remove=True)
    assert not _settings(repo).is_file()


def test_claude_hook_round_trip_preserves_empty_user_matcher(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    settings_path = _settings(repo)
    settings_path.parent.mkdir(parents=True)
    user_matcher = {"matcher": "startup", "hooks": []}
    settings_path.write_text(
        json.dumps({"hooks": {HOOK_EVENT_NAME: [user_matcher]}}),
        encoding="utf-8",
    )

    materialize_hooks_claude_code(repo, remove=False)
    materialize_hooks_claude_code(repo, remove=True)

    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    assert settings == {"hooks": {HOOK_EVENT_NAME: [user_matcher]}}


@pytest.mark.skipif(os.name == "nt", reason="symlink creation requires extra Windows privileges")
def test_claude_hook_add_and_remove_refuse_symlinked_settings(tmp_path: Path):
    """Both hook paths refuse a symlinked shared .claude/settings.json untouched.

    The shared file is only a legacy-strip target now, but a planted link there
    must still refuse the whole operation before anything is written.
    """
    repo = tmp_path / "repo"
    (repo / ".claude").mkdir(parents=True)
    outside = tmp_path / "outside-settings.json"
    outside.write_text("{}")
    (repo / ".claude" / "settings.json").symlink_to(outside)

    add_line = materialize_hooks_claude_code(repo, remove=False)
    remove_line = materialize_hooks_claude_code(repo, remove=True)

    assert add_line.kind is ClaudeHookKind.REFUSED_SYMLINK
    assert remove_line.kind is ClaudeHookKind.REFUSED_SYMLINK
    assert outside.read_text() == "{}"
    assert (repo / ".claude" / "settings.json").is_symlink()
    assert not _settings(repo).exists()


@pytest.mark.skipif(os.name == "nt", reason="symlink creation requires extra Windows privileges")
def test_claude_hook_add_and_remove_refuse_symlinked_local_settings(tmp_path: Path):
    """A symlinked .claude/settings.local.json refuses both hook paths untouched."""
    repo = tmp_path / "repo"
    (repo / ".claude").mkdir(parents=True)
    outside = tmp_path / "outside-settings.json"
    outside.write_text("{}")
    _settings(repo).symlink_to(outside)

    add_line = materialize_hooks_claude_code(repo, remove=False)
    remove_line = materialize_hooks_claude_code(repo, remove=True)

    assert add_line.kind is ClaudeHookKind.REFUSED_SYMLINK
    assert remove_line.kind is ClaudeHookKind.REFUSED_SYMLINK
    assert outside.read_text() == "{}"
    assert _settings(repo).is_symlink()


@pytest.mark.skipif(os.name == "nt", reason="symlink creation requires extra Windows privileges")
def test_codex_hooks_refuse_symlinked_hooks_json(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / ".codex").mkdir(parents=True)
    outside = tmp_path / "outside-hooks.json"
    outside.write_text("{}")
    (repo / ".codex" / "hooks.json").symlink_to(outside)

    add_line = materialize_hooks_codex(repo, remove=False)
    remove_line = materialize_hooks_codex(repo, remove=True)

    assert add_line.kind is CodexHookKind.REFUSED_SYMLINK
    assert remove_line.kind is CodexHookKind.REFUSED_SYMLINK
    assert outside.read_text() == "{}"
    assert (repo / ".codex" / "hooks.json").is_symlink()


def test_claude_hook_remove_preserves_matcher_metadata(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    materialize_hooks_claude_code(repo, remove=False)
    settings_path = _settings(repo)
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    nauro_entry = _nauro_entries(settings)[0]
    settings["hooks"][HOOK_EVENT_NAME] = [
        {"matcher": "startup", "custom": "keep", "hooks": [nauro_entry]}
    ]
    settings_path.write_text(json.dumps(settings), encoding="utf-8")

    materialize_hooks_claude_code(repo, remove=True)

    after = json.loads(settings_path.read_text(encoding="utf-8"))
    assert after["hooks"][HOOK_EVENT_NAME] == [
        {"matcher": "startup", "custom": "keep", "hooks": []}
    ]


def test_materialize_codex_writes_both_lifecycle_events(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    command = "/opt/Nauro Tool/bin/nauro"

    from nauro.cli import nauro_command

    monkeypatch.setattr(
        nauro_command,
        "_resolve_nauro_resolution",
        lambda: nauro_command.NauroCommandResolution(command, True),
    )
    nauro_command._find_nauro_resolution.cache_clear()
    nauro_command._find_nauro_codex_hook_command.cache_clear()
    line = materialize_hooks_codex(repo, remove=False)

    assert line.kind is CodexHookKind.WROTE
    config = json.loads(_codex_hooks(repo).read_text())
    for event in _CODEX_HOOK_EVENTS:
        entries = _codex_nauro_entries(config, event)
        assert len(entries) == 1
        assert entries[0]["command"] == (
            "test -x '/opt/Nauro Tool/bin/nauro' || exit 0; "
            "exec '/opt/Nauro Tool/bin/nauro' hook codex-bootstrap"
        )
        assert entries[0]["commandWindows"] == (
            "powershell.exe -NoLogo -NoProfile -NonInteractive -Command "
            "\"if (Test-Path -LiteralPath '/opt/Nauro Tool/bin/nauro' -PathType Leaf) "
            "{ & '/opt/Nauro Tool/bin/nauro' hook codex-bootstrap }; exit 0\""
        )
        assert entries[0]["timeout"] == 10
        assert entries[0]["statusMessage"] == "Loading Nauro project context"


def test_materialize_codex_gitignores_hooks_file(tmp_path: Path):
    """In a git repo the hooks file is added to the managed .gitignore block,
    so the untracked-and-unignored advisory never fires for it."""
    from nauro.setup.git_hygiene import GitIgnoreKind

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)

    line = materialize_hooks_codex(repo, remove=False)

    assert line.kind is CodexHookKind.WROTE
    assert line.gitignore is not None
    assert line.gitignore.kind is GitIgnoreKind.ADDED
    assert "/.codex/hooks.json" in (repo / ".gitignore").read_text(encoding="utf-8")
    assert line.git_warnings == ()


def test_materialize_codex_refuses_tracked_hooks_file(tmp_path: Path):
    """A git-tracked hooks file refuses the add path untouched; remove still works."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    hooks_path = _codex_hooks(repo)
    hooks_path.parent.mkdir(parents=True)
    original = '{"hooks": {}}'
    hooks_path.write_text(original, encoding="utf-8")
    subprocess.run(["git", "add", ".codex/hooks.json"], cwd=repo, check=True)

    line = materialize_hooks_codex(repo, remove=False)

    assert line.kind is CodexHookKind.REFUSED_TRACKED
    assert hooks_path.read_text(encoding="utf-8") == original


def test_materialize_codex_uses_current_install_when_durable_command_is_too_old(
    tmp_path: Path, monkeypatch, capsys
):
    repo = tmp_path / "repo"
    repo.mkdir()

    from nauro.cli import nauro_command

    monkeypatch.setattr(
        nauro_command,
        "_resolve_nauro_resolution",
        lambda: nauro_command.NauroCommandResolution("/opt/old/nauro", True),
    )
    monkeypatch.setattr(
        nauro_command, "_interpreter_sibling_candidate", lambda: "/repo/.venv/bin/nauro"
    )
    monkeypatch.setattr(
        nauro_command,
        "probe_nauro_command",
        lambda command, **kwargs: command == "/repo/.venv/bin/nauro",
    )
    nauro_command._find_nauro_resolution.cache_clear()
    nauro_command._find_nauro_codex_hook_command.cache_clear()

    line = materialize_hooks_codex(repo, remove=False)

    assert line.kind is CodexHookKind.WROTE
    config = json.loads(_codex_hooks(repo).read_text())
    entry = _codex_nauro_entries(config, "SessionStart")[0]
    assert "/repo/.venv/bin/nauro" in entry["command"]
    assert "/opt/old/nauro" not in entry["command"]
    assert "does not support Codex bootstrap hooks" in capsys.readouterr().err


def test_materialize_codex_skips_when_no_compatible_command(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()

    from nauro.cli import nauro_command

    monkeypatch.setattr(
        nauro_command,
        "_resolve_nauro_resolution",
        lambda: nauro_command.NauroCommandResolution("/opt/old/nauro", True),
    )
    monkeypatch.setattr(nauro_command, "_interpreter_sibling_candidate", lambda: None)
    monkeypatch.setattr(nauro_command, "probe_nauro_command", lambda command, **kwargs: False)
    nauro_command._find_nauro_resolution.cache_clear()
    nauro_command._find_nauro_codex_hook_command.cache_clear()

    line = materialize_hooks_codex(repo, remove=False)

    assert line.kind is CodexHookKind.NO_COMMAND
    assert not _codex_hooks(repo).exists()


def test_materialize_codex_validates_config_before_resolving_command(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    hooks_path = _codex_hooks(repo)
    hooks_path.parent.mkdir(parents=True)
    hooks_path.write_text('{"hooks": []}', encoding="utf-8")

    from nauro.cli import nauro_command

    monkeypatch.setattr(nauro_command, "_interpreter_sibling_candidate", lambda: "/opt/nauro")
    monkeypatch.setattr(
        nauro_command,
        "probe_nauro_command",
        lambda *args, **kwargs: pytest.fail("command resolution should not run"),
    )

    line = materialize_hooks_codex(repo, remove=False)

    assert line.kind is CodexHookKind.CONFIG_ERROR
    assert line.detail == "hooks key in .codex/hooks.json is not a JSON object, skipped"


@pytest.mark.skipif(os.name == "nt", reason="POSIX command guard")
def test_codex_hook_missing_binary_guard_exits_zero(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    missing = tmp_path / "missing nauro"

    from nauro.cli import nauro_command

    monkeypatch.setattr(
        nauro_command,
        "_resolve_nauro_resolution",
        lambda: nauro_command.NauroCommandResolution(str(missing), True),
    )
    nauro_command._find_nauro_resolution.cache_clear()
    nauro_command._find_nauro_codex_hook_command.cache_clear()
    materialize_hooks_codex(repo, remove=False)
    config = json.loads(_codex_hooks(repo).read_text())
    entry = _codex_nauro_entries(config, "SessionStart")[0]

    result = subprocess.run(["sh", "-c", entry["command"]], capture_output=True, text=True)

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


@pytest.mark.skipif(os.name == "nt", reason="POSIX command guard")
def test_codex_hook_bare_command_guard_checks_path(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()

    from nauro.cli import nauro_command

    monkeypatch.setattr(
        nauro_command,
        "_resolve_nauro_resolution",
        lambda: nauro_command.NauroCommandResolution("nauro", True),
    )
    nauro_command._find_nauro_resolution.cache_clear()
    nauro_command._find_nauro_codex_hook_command.cache_clear()
    materialize_hooks_codex(repo, remove=False)
    config = json.loads(_codex_hooks(repo).read_text())
    entry = _codex_nauro_entries(config, "SessionStart")[0]

    result = subprocess.run(
        ["/bin/sh", "-c", entry["command"]],
        capture_output=True,
        text=True,
        env={"PATH": ""},
    )

    assert "command -v nauro" in entry["command"]
    assert entry["commandWindows"] == (
        "powershell.exe -NoLogo -NoProfile -NonInteractive -Command "
        "\"if (Get-Command 'nauro' -ErrorAction SilentlyContinue) "
        "{ & 'nauro' hook codex-bootstrap }; exit 0\""
    )
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_materialize_codex_is_idempotent_and_preserves_user_hooks(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    hooks_path = _codex_hooks(repo)
    hooks_path.parent.mkdir(parents=True)
    hooks_path.write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {
                            "matcher": "startup",
                            "hooks": [{"type": "command", "command": "load-notes"}],
                        }
                    ],
                    "Stop": [{"hooks": [{"type": "command", "command": "cleanup"}]}],
                },
                "theme": "dark",
            }
        )
    )

    materialize_hooks_codex(repo, remove=False)
    writes = 0
    write_text = Path.write_text

    def count_hook_writes(path: Path, *args, **kwargs):
        nonlocal writes
        if path == hooks_path:
            writes += 1
        return write_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", count_hook_writes)
    line = materialize_hooks_codex(repo, remove=False)

    assert line.kind is CodexHookKind.ALREADY_PRESENT
    assert writes == 0
    config = json.loads(hooks_path.read_text())
    for event in _CODEX_HOOK_EVENTS:
        assert len(_codex_nauro_entries(config, event)) == 1
    assert config["hooks"]["SessionStart"][0]["hooks"][0]["command"] == "load-notes"
    assert config["hooks"]["Stop"][0]["hooks"][0]["command"] == "cleanup"
    assert config["theme"] == "dark"


def test_materialize_codex_preserves_empty_non_ascii_user_matcher(tmp_path: Path):
    repo = tmp_path / "repo"
    hooks_path = _codex_hooks(repo)
    hooks_path.parent.mkdir(parents=True)
    user_matcher = {"matcher": "démarrage", "hooks": []}
    hooks_path.write_text(
        json.dumps({"hooks": {"SessionStart": [user_matcher]}}, ensure_ascii=False),
        encoding="utf-8",
    )

    materialize_hooks_codex(repo, remove=False)
    after_add = json.loads(hooks_path.read_text(encoding="utf-8"))
    assert after_add["hooks"]["SessionStart"][0] == user_matcher

    materialize_hooks_codex(repo, remove=True)
    after_remove = json.loads(hooks_path.read_text(encoding="utf-8"))
    assert after_remove == {"hooks": {"SessionStart": [user_matcher]}}


def test_materialize_codex_refreshes_recorded_command(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()

    from nauro.cli import nauro_command

    monkeypatch.setattr(
        nauro_command,
        "_resolve_nauro_resolution",
        lambda: nauro_command.NauroCommandResolution("/old/nauro", True),
    )
    nauro_command._find_nauro_resolution.cache_clear()
    nauro_command._find_nauro_codex_hook_command.cache_clear()
    materialize_hooks_codex(repo, remove=False)
    monkeypatch.setattr(
        nauro_command,
        "_resolve_nauro_resolution",
        lambda: nauro_command.NauroCommandResolution("/new/nauro", True),
    )
    nauro_command._find_nauro_resolution.cache_clear()
    nauro_command._find_nauro_codex_hook_command.cache_clear()

    line = materialize_hooks_codex(repo, remove=False)

    assert line.kind is CodexHookKind.WROTE
    config = json.loads(_codex_hooks(repo).read_text())
    for event in _CODEX_HOOK_EVENTS:
        entries = _codex_nauro_entries(config, event)
        assert len(entries) == 1
        assert "/new/nauro" in entries[0]["command"]
        assert "/old/nauro" not in entries[0]["command"]


def test_remove_codex_strips_only_nauro_entries(tmp_path: Path):
    repo = tmp_path / "repo"
    hooks_path = _codex_hooks(repo)
    hooks_path.parent.mkdir(parents=True)
    hooks_path.write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [{"hooks": [{"type": "command", "command": "load-notes"}]}]
                },
                "theme": "dark",
            }
        )
    )
    materialize_hooks_codex(repo, remove=False)

    line = materialize_hooks_codex(repo, remove=True)

    assert line.kind is CodexHookKind.REMOVED
    config = json.loads(hooks_path.read_text())
    assert config["hooks"] == {
        "SessionStart": [{"hooks": [{"type": "command", "command": "load-notes"}]}]
    }
    assert config["theme"] == "dark"


def test_remove_codex_preserves_matcher_metadata_when_nauro_is_only_hook(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    materialize_hooks_codex(repo, remove=False)
    hooks_path = _codex_hooks(repo)
    config = json.loads(hooks_path.read_text(encoding="utf-8"))
    nauro_entry = _codex_nauro_entries(config, "SessionStart")[0]
    config["hooks"]["SessionStart"] = [
        {"matcher": "startup", "custom": "keep", "hooks": [nauro_entry]}
    ]
    hooks_path.write_text(json.dumps(config), encoding="utf-8")

    materialize_hooks_codex(repo, remove=True)

    after = json.loads(hooks_path.read_text(encoding="utf-8"))
    assert after["hooks"]["SessionStart"] == [{"matcher": "startup", "custom": "keep", "hooks": []}]


# ── legacy shared-settings migration ───────────────────────────────────────────


def _legacy_shared_with_nauro_hook(repo: Path, extra: dict | None = None) -> Path:
    """Seed the shared settings file the way an older install left it."""
    shared = _shared_settings(repo)
    shared.parent.mkdir(parents=True, exist_ok=True)
    content: dict = dict(extra or {})
    content.setdefault("hooks", {})[HOOK_EVENT_NAME] = [
        {
            "hooks": [
                {
                    "type": "command",
                    "command": f"/old/install/nauro {HOOK_SUBCOMMAND}",
                    "timeout": HOOK_TIMEOUT_SECONDS,
                }
            ]
        }
    ]
    shared.write_text(json.dumps(content), encoding="utf-8")
    return shared


def test_add_migrates_stale_hook_out_of_shared_settings(tmp_path: Path):
    """The add path strips an older install's entry from the shared layer,
    preserving the user's other shared settings, and writes to the local layer."""
    repo = tmp_path / "repo"
    repo.mkdir()
    shared = _legacy_shared_with_nauro_hook(repo, extra={"model": "claude-opus"})

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    assert line.legacy_cleaned is True
    assert len(_nauro_entries(json.loads(_settings(repo).read_text()))) == 1
    after_shared = json.loads(shared.read_text())
    assert _nauro_entries(after_shared) == []
    assert after_shared["model"] == "claude-opus"


def test_add_migration_unlinks_shared_settings_emptied_of_nauro_hook(tmp_path: Path):
    """When the stale entry was the shared file's only content, migration removes the file."""
    repo = tmp_path / "repo"
    repo.mkdir()
    shared = _legacy_shared_with_nauro_hook(repo)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    assert line.legacy_cleaned is True
    assert not shared.exists()


def test_already_present_still_migrates_stale_shared_hook(tmp_path: Path):
    """A re-run with the local hook already wired still cleans the shared layer."""
    repo = tmp_path / "repo"
    repo.mkdir()
    materialize_hooks_claude_code(repo, remove=False)
    shared = _legacy_shared_with_nauro_hook(repo)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.ALREADY_PRESENT
    assert line.legacy_cleaned is True
    assert not shared.exists()


def test_remove_strips_legacy_shared_hook_from_old_install(tmp_path: Path):
    """Teardown on a repo wired by an older install cleans the shared layer."""
    repo = tmp_path / "repo"
    repo.mkdir()
    shared = _legacy_shared_with_nauro_hook(repo, extra={"model": "claude-opus"})

    line = materialize_hooks_claude_code(repo, remove=True)

    assert line.kind is ClaudeHookKind.REMOVED
    assert line.legacy_cleaned is True
    after_shared = json.loads(shared.read_text())
    assert _nauro_entries(after_shared) == []
    assert after_shared["model"] == "claude-opus"


def test_add_leaves_unparseable_shared_settings_untouched(tmp_path: Path):
    """Legacy cleanup is best-effort: a corrupt shared file is never rewritten."""
    repo = tmp_path / "repo"
    repo.mkdir()
    shared = _shared_settings(repo)
    shared.parent.mkdir(parents=True)
    shared.write_text("{not json", encoding="utf-8")

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    assert line.legacy_cleaned is False
    assert shared.read_text(encoding="utf-8") == "{not json"


def test_add_writes_local_before_stripping_shared(tmp_path: Path, monkeypatch):
    """An interrupted local write must leave the legacy shared hook in place,
    so the repo is never left with no hook at all."""
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    repo = tmp_path / "repo"
    repo.mkdir()
    shared = _legacy_shared_with_nauro_hook(repo)
    before = shared.read_text(encoding="utf-8")

    def failing_write(path: Path, raw: dict) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(claude_hooks_mod, "write_json_config", failing_write)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WRITE_FAILED
    assert line.write_failure is not None
    assert line.write_failure.reason == "disk full"
    assert shared.read_text(encoding="utf-8") == before
    assert not _settings(repo).exists()


def test_add_survives_unwritable_shared_settings(tmp_path: Path, monkeypatch):
    """An unwritable shared file must not abort the add: the local hook lands,
    the ignore entry is still ensured, and the legacy entry is simply kept."""
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod
    from nauro.setup.git_hygiene import GitIgnoreKind

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    # Extra shared content forces the strip's rewrite branch (not unlink),
    # which is the write this test makes fail.
    shared = _legacy_shared_with_nauro_hook(repo, extra={"model": "claude-opus"})
    before = shared.read_text(encoding="utf-8")
    real_write = claude_hooks_mod.write_json_config

    def failing_shared_write(path: Path, raw: dict) -> None:
        if path.name == "settings.json":
            raise OSError("read-only file system")
        real_write(path, raw)

    monkeypatch.setattr(claude_hooks_mod, "write_json_config", failing_shared_write)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    assert line.legacy_cleaned is False
    assert line.shared_strip is not None
    assert line.shared_strip.detail == "the nauro hook is still wired there: read-only file system"
    assert line.gitignore is not None
    assert line.gitignore.kind is GitIgnoreKind.ADDED
    assert len(_nauro_entries(json.loads(_settings(repo).read_text()))) == 1
    assert shared.read_text(encoding="utf-8") == before


def test_remove_reports_unwritable_shared_settings(tmp_path: Path, monkeypatch):
    """A shared file that still holds the nauro hook but cannot be rewritten is
    reported as a failed removal, never as nothing to remove."""
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    repo = tmp_path / "repo"
    repo.mkdir()
    shared = _legacy_shared_with_nauro_hook(repo, extra={"model": "claude-opus"})
    before = shared.read_text(encoding="utf-8")
    real_write = claude_hooks_mod.write_json_config

    def failing_shared_write(path: Path, raw: dict) -> None:
        if path.name == "settings.json":
            raise OSError("read-only file system")
        real_write(path, raw)

    monkeypatch.setattr(claude_hooks_mod, "write_json_config", failing_shared_write)

    line = materialize_hooks_claude_code(repo, remove=True)

    assert line.kind is ClaudeHookKind.SHARED_STRIP_FAILED
    assert line.shared_strip is not None
    assert line.shared_strip.detail == "the nauro hook is still wired there: read-only file system"
    assert line.legacy_cleaned is False
    assert line.local_cleaned is False
    assert shared.read_text(encoding="utf-8") == before
    assert len(_nauro_entries(json.loads(before))) == 1


def test_remove_reports_unreadable_shared_settings(tmp_path: Path):
    """A shared settings path that exists but cannot be read is reported as a
    failed removal, never as nothing to remove: the hook may still be wired."""
    repo = tmp_path / "repo"
    (repo / ".claude" / "settings.json").mkdir(parents=True)

    line = materialize_hooks_claude_code(repo, remove=True)

    assert line.kind is ClaudeHookKind.SHARED_STRIP_FAILED
    assert line.shared_strip is not None
    assert line.shared_strip.detail.startswith("could not check it for a nauro hook: ")


def test_remove_reports_undecodable_shared_settings(tmp_path: Path):
    """A shared settings file that is not UTF-8 text may still hold the hook, so it is reported
    like any other file Nauro cannot parse, and its bytes are left untouched."""
    repo = tmp_path / "repo"
    shared = repo / ".claude" / "settings.json"
    shared.parent.mkdir(parents=True)
    shared.write_bytes(b'\xff\xfe{"hooks": {}}')

    line = materialize_hooks_claude_code(repo, remove=True)

    assert line.kind is ClaudeHookKind.SHARED_STRIP_FAILED
    assert line.shared_strip is not None
    assert line.shared_strip.detail.startswith("could not parse it for a nauro hook: ")
    assert shared.read_bytes() == b'\xff\xfe{"hooks": {}}'


def test_remove_keeps_the_local_removal_when_the_shared_strip_fails(tmp_path: Path, monkeypatch):
    """The local hook removal is reported alongside the shared-layer failure."""
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    repo = tmp_path / "repo"
    repo.mkdir()
    materialize_hooks_claude_code(repo, remove=False)
    assert len(_nauro_entries(json.loads(_settings(repo).read_text()))) == 1
    # A stale shared-layer copy that the add never saw, and that cannot be rewritten.
    _legacy_shared_with_nauro_hook(repo, extra={"model": "claude-opus"})

    def failing_shared_write(path: Path, raw: dict) -> None:
        if path.name == "settings.json":
            raise OSError("read-only file system")
        raise AssertionError(f"unexpected write to {path}")

    monkeypatch.setattr(claude_hooks_mod, "write_json_config", failing_shared_write)

    line = materialize_hooks_claude_code(repo, remove=True)

    assert line.kind is ClaudeHookKind.SHARED_STRIP_FAILED
    assert line.local_cleaned is True
    assert not _settings(repo).exists()


def test_strip_leaves_null_hooks_matcher_untouched(tmp_path: Path):
    """A matcher whose hooks value is null is user content the strip passes
    through — never a crash, on either settings layer."""
    repo = tmp_path / "repo"
    repo.mkdir()
    shared = _shared_settings(repo)
    shared.parent.mkdir(parents=True)
    content = json.dumps({"hooks": {HOOK_EVENT_NAME: [{"hooks": None}]}})
    shared.write_text(content, encoding="utf-8")

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    assert line.legacy_cleaned is False
    assert shared.read_text(encoding="utf-8") == content


def test_already_present_codex_hooks_still_gain_ignore_entry(tmp_path: Path):
    """A byte-identical hooks file from a previous release still gets the
    managed ignore entry on re-run."""
    from nauro.setup.git_hygiene import GitIgnoreKind

    repo = tmp_path / "repo"
    repo.mkdir()
    materialize_hooks_codex(repo, remove=False)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)

    line = materialize_hooks_codex(repo, remove=False)

    assert line.kind is CodexHookKind.ALREADY_PRESENT
    assert line.gitignore is not None
    assert line.gitignore.kind is GitIgnoreKind.ADDED
    assert "/.codex/hooks.json" in (repo / ".gitignore").read_text(encoding="utf-8")


def test_already_present_claude_hook_still_gains_ignore_entry(tmp_path: Path):
    from nauro.setup.git_hygiene import GitIgnoreKind

    repo = tmp_path / "repo"
    repo.mkdir()
    materialize_hooks_claude_code(repo, remove=False)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.ALREADY_PRESENT
    assert line.gitignore is not None
    assert line.gitignore.kind is GitIgnoreKind.ADDED
    assert "/.claude/settings.local.json" in (repo / ".gitignore").read_text(encoding="utf-8")


def test_add_refuses_tracked_local_settings(tmp_path: Path):
    """A git-tracked settings.local.json refuses the add path untouched."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    local = _settings(repo)
    local.parent.mkdir(parents=True)
    original = "{}"
    local.write_text(original, encoding="utf-8")
    subprocess.run(["git", "add", ".claude/settings.local.json"], cwd=repo, check=True)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.REFUSED_TRACKED
    assert local.read_text(encoding="utf-8") == original


# ── CLI integration via `setup claude-code --with-hooks` ───────────────────────


def test_setup_claude_code_with_hooks(tmp_path: Path, monkeypatch):
    """`setup claude-code --with-hooks` wires the hook for the project's repo."""
    repo, _store = _make_project(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])
    assert result.exit_code == 0, result.output

    settings = json.loads(_settings(repo).read_text())
    assert len(_nauro_entries(settings)) == 1


def test_setup_claude_code_skips_malformed_matcher(tmp_path: Path, monkeypatch):
    repo, _store = _make_project(tmp_path)
    monkeypatch.chdir(repo)
    local = _settings(repo)
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text(json.dumps({"hooks": {HOOK_EVENT_NAME: [{"hooks": 1}]}}), encoding="utf-8")

    result = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])
    assert result.exit_code == 0, result.output
    assert "wrote nauro hook" in result.output
    matchers = json.loads(local.read_text(encoding="utf-8"))["hooks"][HOOK_EVENT_NAME]
    assert matchers[0] == {"hooks": 1}
    assert HOOK_SUBCOMMAND in matchers[1]["hooks"][0]["command"]


def test_setup_claude_code_finds_hook_after_malformed_matcher(tmp_path: Path, monkeypatch):
    repo, _store = _make_project(tmp_path)
    monkeypatch.chdir(repo)
    local = _settings(repo)
    local.parent.mkdir(parents=True, exist_ok=True)
    original = json.dumps(
        {
            "hooks": {
                HOOK_EVENT_NAME: [
                    {"hooks": 1},
                    {"hooks": [{"command": f"nauro {HOOK_SUBCOMMAND}"}]},
                ]
            }
        }
    )
    local.write_text(original, encoding="utf-8")

    result = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])
    assert result.exit_code == 0, result.output
    assert "nauro hook already present" in result.output
    assert local.read_text(encoding="utf-8") == original


def test_setup_claude_code_without_hooks_writes_no_settings(tmp_path: Path, monkeypatch):
    """Without --with-hooks, neither Claude settings layer is written."""
    repo, _store = _make_project(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["setup", "claude-code"])
    assert result.exit_code == 0, result.output
    assert not _settings(repo).is_file()
    assert not _shared_settings(repo).is_file()


def test_setup_claude_code_remove_cleans_hooks_without_with_hooks(tmp_path: Path, monkeypatch):
    """`setup claude-code --remove` strips the nauro hook even without
    --with-hooks, matching `setup codex --remove` and `setup all --remove`,
    while a plugin-authored hook on the same event survives untouched."""
    repo, _store = _make_project(tmp_path)
    monkeypatch.chdir(repo)

    added = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])
    assert added.exit_code == 0, added.output

    settings_path = _settings(repo)
    settings = json.loads(settings_path.read_text())
    plugin_entry = {
        "type": "command",
        "command": "${CLAUDE_PLUGIN_ROOT}/scripts/prompt-hook-nauro.sh",
    }
    settings["hooks"][HOOK_EVENT_NAME].append({"hooks": [plugin_entry]})
    settings_path.write_text(json.dumps(settings))

    result = runner.invoke(app, ["setup", "claude-code", "--remove"])

    assert result.exit_code == 0, result.output
    assert "removed nauro hook" in result.output
    after = json.loads(settings_path.read_text())
    assert _nauro_entries(after) == []
    remaining = [e for m in after["hooks"][HOOK_EVENT_NAME] for e in m["hooks"]]
    assert remaining == [plugin_entry]


def test_setup_codex_with_hooks_wires_project_repos_and_prints_trust_guidance(
    tmp_path: Path, monkeypatch
):
    repo, _store = _make_project(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["setup", "codex", "--with-hooks"])

    assert result.exit_code == 0, result.output
    config = json.loads(_codex_hooks(repo).read_text())
    for event in _CODEX_HOOK_EVENTS:
        assert len(_codex_nauro_entries(config, event)) == 1
    assert "/hooks" in result.output
    assert "review and trust" in result.output


def test_setup_codex_remove_with_hooks_preserves_user_entries(tmp_path: Path, monkeypatch):
    repo, _store = _make_project(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(repo)
    runner.invoke(app, ["setup", "codex", "--with-hooks"])
    hooks_path = _codex_hooks(repo)
    config = json.loads(hooks_path.read_text())
    config["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "cleanup"}]}]
    hooks_path.write_text(json.dumps(config))

    result = runner.invoke(app, ["setup", "codex", "--remove", "--with-hooks"])

    assert result.exit_code == 0, result.output
    config = json.loads(hooks_path.read_text())
    assert config["hooks"] == {"Stop": [{"hooks": [{"type": "command", "command": "cleanup"}]}]}


def test_setup_codex_remove_cleans_hooks_without_with_hooks(tmp_path: Path, monkeypatch):
    repo, _store = _make_project(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(repo)
    added = runner.invoke(app, ["setup", "codex", "--with-hooks"])
    assert added.exit_code == 0, added.output

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert not _codex_hooks(repo).exists()
    assert "removed nauro hooks" in result.output


def test_setup_codex_remove_outside_project_still_removes_global_config(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.chdir(outside)
    config_path = tmp_path / ".codex" / "config.toml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        '[mcp_servers.nauro]\ncommand = "nauro"\nargs = ["serve", "--stdio"]\n',
        encoding="utf-8",
    )

    result = runner.invoke(app, ["setup", "codex", "--remove", "--with-hooks"])

    assert result.exit_code == 0, result.output
    assert "Codex: removed nauro" in result.output
    assert "Project-scoped Codex hooks were not removed" in result.output
    assert "nauro" not in config_path.read_text(encoding="utf-8")


def test_setup_codex_remove_cleans_orphaned_repo_hooks(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    repo = tmp_path / "orphaned-repo"
    nested = repo / "nested"
    nested.mkdir(parents=True)
    materialize_hooks_codex(repo, remove=False)
    monkeypatch.chdir(nested)

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert "removed nauro hooks" in result.output
    assert not _codex_hooks(repo).exists()


# ── setup all integration ──────────────────────────────────────────────────────


def test_setup_all_with_hooks_wires_claude_code_and_codex(tmp_path: Path):
    repo, _store = _make_project(tmp_path)
    lines = setup_all_surfaces([repo], with_hooks=True)
    assert any(
        isinstance(line, ClaudeHookOutcome) and line.kind is ClaudeHookKind.WROTE for line in lines
    )

    settings = json.loads(_settings(repo).read_text())
    assert len(_nauro_entries(settings)) == 1
    codex_config = json.loads(_codex_hooks(repo).read_text())
    for event in _CODEX_HOOK_EVENTS:
        assert len(_codex_nauro_entries(codex_config, event)) == 1
    assert not (repo / ".cursor" / "settings.json").exists()


def test_setup_all_with_hooks_prints_codex_trust_guidance(tmp_path: Path, monkeypatch):
    repo, _store = _make_project(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["setup", "all", "--with-hooks"])

    assert result.exit_code == 0, result.output
    assert "/hooks" in result.output
    assert "review and trust" in result.output


def test_setup_all_hook_write_failure_is_typed_and_does_not_abort(tmp_path: Path, monkeypatch):
    """A hook file that cannot be written is a typed WRITE_FAILED outcome with its path;
    the rest of setup still runs."""
    repo, _store = _make_project(tmp_path)
    (repo / ".claude" / "settings.local.json").mkdir(parents=True)

    lines = setup_all_surfaces([repo], with_hooks=True)

    failed = [line for line in lines if getattr(line, "kind", None) is ClaudeHookKind.WRITE_FAILED]
    assert len(failed) == 1
    assert failed[0].write_failure is not None
    assert failed[0].write_failure.path == repo / ".claude" / "settings.local.json"
    assert failed[0].write_failure.errno is not None
    # MCP wiring still happened despite the hook failure.
    assert (repo / ".mcp.json").is_file()


def test_setup_all_without_hooks_writes_nothing(tmp_path: Path):
    """Default setup_all_surfaces touches neither Claude settings layer nor Codex hooks."""
    repo, _store = _make_project(tmp_path)
    setup_all_surfaces([repo])
    assert not _settings(repo).is_file()
    assert not _shared_settings(repo).is_file()
    assert not _codex_hooks(repo).is_file()


def test_setup_all_remove_cleans_existing_hooks_without_with_hooks(tmp_path: Path):
    repo, _store = _make_project(tmp_path)
    setup_all_surfaces([repo], with_hooks=True)

    setup_all_surfaces([repo], remove=True)

    assert not _settings(repo).exists()
    assert not _codex_hooks(repo).exists()


def test_setup_repairs_an_unquoted_hook_path(tmp_path: Path, monkeypatch):
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: "/opt/my bin/nauro")
    repo, _store = _make_project(tmp_path)
    monkeypatch.chdir(repo)
    settings_path = repo / ".claude" / "settings.local.json"
    settings_path.parent.mkdir()
    other_hook = {"type": "command", "command": "/bin/echo hi", "timeout": 5}
    other_event = [{"hooks": [{"type": "command", "command": "/bin/echo stop"}]}]
    settings_path.write_text(
        json.dumps(
            {
                "model": "keep-me",
                "hooks": {
                    "UserPromptSubmit": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "/opt/my bin/nauro hook user-prompt-submit",
                                    "timeout": 7,
                                },
                                other_hook,
                            ]
                        }
                    ],
                    "Stop": other_event,
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])

    assert result.exit_code == 0, result.output
    assert "wrote nauro hook" in result.output
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    entries = _nauro_entries(settings)
    assert len(entries) == 1
    parts = shlex.split(entries[0]["command"])
    assert len(parts) == 3
    assert parts[1:] == ["hook", "user-prompt-submit"]
    assert entries[0]["command"] == _nauro_hook_entry()["command"]
    assert entries[0]["timeout"] == 7
    hooks = settings["hooks"]
    assert other_hook in hooks["UserPromptSubmit"][0]["hooks"]
    assert hooks["Stop"] == other_event
    assert settings["model"] == "keep-me"


@pytest.mark.parametrize(
    "command,found_path",
    [
        ("'/opt/my bin/nauro' hook user-prompt-submit", "/opt/my bin/nauro"),
        ("/usr/local/bin/nauro hook user-prompt-submit", "/usr/local/bin/nauro"),
    ],
)
def test_setup_healthy_hook_entry_stays_byte_identical(
    tmp_path: Path, monkeypatch, command, found_path
):
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: found_path)
    repo, _store = _make_project(tmp_path)
    monkeypatch.chdir(repo)
    settings_path = repo / ".claude" / "settings.local.json"
    settings_path.parent.mkdir()
    settings_path.write_text(
        json.dumps(
            {
                "hooks": {
                    "UserPromptSubmit": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": command,
                                    "timeout": 3,
                                }
                            ]
                        }
                    ]
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    before = settings_path.read_bytes()

    result = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])

    assert result.exit_code == 0, result.output
    assert "nauro hook already present" in result.output
    assert settings_path.read_bytes() == before


def test_setup_after_repair_second_run_reports_already_present(tmp_path: Path, monkeypatch):
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: "/opt/my bin/nauro")
    repo, _store = _make_project(tmp_path)
    monkeypatch.chdir(repo)
    settings_path = repo / ".claude" / "settings.local.json"
    settings_path.parent.mkdir()
    settings_path.write_text(
        json.dumps(
            {
                "hooks": {
                    "UserPromptSubmit": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "/opt/my bin/nauro hook user-prompt-submit",
                                    "timeout": 10,
                                }
                            ]
                        }
                    ]
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )

    first = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])
    assert first.exit_code == 0, first.output
    assert "wrote nauro hook" in first.output

    second = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])

    assert second.exit_code == 0, second.output
    assert "nauro hook already present" in second.output
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    assert len(_nauro_entries(settings)) == 1


def test_repair_hook_leaves_broken_shape_unchanged_on_windows(monkeypatch):
    raw = {
        "hooks": {
            "UserPromptSubmit": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": "/opt/my bin/nauro hook user-prompt-submit",
                            "timeout": 7,
                        }
                    ]
                }
            ]
        }
    }
    before = json.loads(json.dumps(raw))
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: "/opt/my bin/nauro")

    assert _repair_nauro_hook(raw) is False
    assert raw == before


@pytest.mark.parametrize(
    "command",
    [
        'echo "hook user-prompt-submit"',
        "echo nauro hook user-prompt-submit",
        "echo /usr/local/bin/nauro hook user-prompt-submit",
    ],
)
def test_repair_hook_leaves_user_command_with_marker_alone(monkeypatch, command):
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: "/usr/local/bin/nauro")
    raw = {"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": command}]}]}}
    before = json.loads(json.dumps(raw))

    assert _repair_nauro_hook(raw) is False
    assert raw == before


def test_repair_hook_skips_non_list_hooks_value(monkeypatch):
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: "/opt/my bin/nauro")
    raw = {
        "hooks": {
            "UserPromptSubmit": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": "'/opt/my bin/nauro' hook user-prompt-submit",
                        }
                    ]
                },
                {"hooks": 1},
            ]
        }
    }

    assert _repair_nauro_hook(raw) is False


def test_is_nauro_hook_matches_regardless_of_entrypoint_name():
    """The remove/idempotency marker must recognise the nauro hook however the
    entrypoint resolved — bare name, absolute POSIX path, or Windows .exe —
    otherwise --remove orphans the entry and re-running setup duplicates it."""
    from nauro.cli.integrations.claude_hooks import _is_nauro_hook

    for cmd in (
        "nauro hook user-prompt-submit",
        "/opt/venv/bin/nauro hook user-prompt-submit",
        "'/opt/Nauro Tool/bin/nauro' hook user-prompt-submit",
        r"C:\Users\me\Scripts\nauro.exe hook user-prompt-submit",
    ):
        assert _is_nauro_hook({"type": "command", "command": cmd}), cmd
    # A user's own UserPromptSubmit hook is left alone.
    assert not _is_nauro_hook({"type": "command", "command": "my-linter --check"})


def test_materialize_claude_quotes_spaced_executable_path(tmp_path: Path, monkeypatch):
    """A POSIX executable path containing spaces is shell-quoted in the hook command."""
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    repo = tmp_path / "repo"
    repo.mkdir()
    spaced_path = "/opt/Nauro Tool/bin/nauro"
    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: spaced_path)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    settings = json.loads(_settings(repo).read_text(encoding="utf-8"))
    entries = _nauro_entries(settings)
    assert len(entries) == 1
    command = entries[0]["command"]
    assert command.startswith(shlex.quote(spaced_path))
    assert shlex.split(command) == [spaced_path, "hook", "user-prompt-submit"]


def test_materialize_claude_leaves_plain_executable_path_unquoted(tmp_path: Path, monkeypatch):
    """A path without special characters produces the exact unquoted entry shape."""
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    repo = tmp_path / "repo"
    repo.mkdir()
    plain_path = "/opt/nauro/bin/nauro"
    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: plain_path)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    settings = json.loads(_settings(repo).read_text(encoding="utf-8"))
    assert _nauro_entries(settings) == [
        {
            "type": "command",
            "command": f"{plain_path} {HOOK_SUBCOMMAND}",
            "timeout": HOOK_TIMEOUT_SECONDS,
        }
    ]


def test_setup_claude_code_spaced_path_is_idempotent_and_removable(tmp_path: Path, monkeypatch):
    """Setup with a spaced executable path is idempotent on repeat runs and removed by --remove."""
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    repo, _store = _make_project(tmp_path)
    monkeypatch.chdir(repo)
    spaced_path = "/opt/Nauro Tool/bin/nauro"
    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: spaced_path)

    first = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])
    assert first.exit_code == 0, first.output
    second = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])
    assert second.exit_code == 0, second.output

    settings = json.loads(_settings(repo).read_text(encoding="utf-8"))
    entries = _nauro_entries(settings)
    assert len(entries) == 1
    assert shlex.split(entries[0]["command"]) == [spaced_path, "hook", "user-prompt-submit"]

    removed = runner.invoke(app, ["setup", "claude-code", "--remove"])
    assert removed.exit_code == 0, removed.output
    assert not _settings(repo).exists()


def test_materialize_claude_leaves_windows_command_unchanged(tmp_path: Path, monkeypatch):
    """On Windows the executable path is not POSIX-quoted."""
    import nauro.cli.integrations.claude_hooks as claude_hooks_mod

    repo = tmp_path / "repo"
    repo.mkdir()
    win_path = r"C:\Program Files\Nauro\Scripts\nauro.exe"
    monkeypatch.setattr(claude_hooks_mod, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(claude_hooks_mod, "_find_nauro_command", lambda: win_path)

    line = materialize_hooks_claude_code(repo, remove=False)

    assert line.kind is ClaudeHookKind.WROTE
    settings = json.loads(_settings(repo).read_text(encoding="utf-8"))
    assert _nauro_entries(settings) == [
        {
            "type": "command",
            "command": f"{win_path} {HOOK_SUBCOMMAND}",
            "timeout": HOOK_TIMEOUT_SECONDS,
        }
    ]
