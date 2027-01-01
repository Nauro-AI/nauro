"""Typed outcomes the setup codecs return for the render layer to emit.

Each codec reports what it did as a structured value rather than a
pre-formatted status string: a small frozen dataclass carrying the facts a
status line needs, tagged by a per-codec ``Kind`` enum. ``render`` (in
``render.py``) is the single place that turns these back into the exact
lines the setup commands echo, so the wording lives in one layer and the
codecs stay free of presentation and of Typer.

``RawLine`` remains for the orchestrator's own policy text (section headers,
advisory paragraphs, the standalone codex count-phrase) that no codec owns.
A write that did not land is a ``WRITE_FAILED`` kind carrying a ``WriteFailure``;
``is_failure`` is the one test the commands use to decide their exit code.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from nauro.setup.git_hygiene import GitIgnoreKind, GitIgnoreResult
from nauro.store._atomic import is_tmp_sibling
from nauro.store.write_safety import SymlinkRefusal, UserSymlinkRefusal


@dataclass(frozen=True)
class WriteFailure:
    """An OS error on a codec's write path: the file it names, its errno and its reason."""

    path: Path | None
    errno: int | None
    reason: str

    @classmethod
    def of(cls, path: Path | None, exc: OSError) -> WriteFailure:
        """Name the file ``exc`` reports unless that is a tmp sibling, else the codec's ``path``."""
        named = Path(exc.filename) if isinstance(exc.filename, str) else None
        if named is None or is_tmp_sibling(named.name):
            named = path
        return cls(named, exc.errno, exc.strerror or str(exc))


@dataclass(frozen=True)
class RawLine:
    """A pre-rendered advisory or status string carried verbatim."""

    text: str


@dataclass(frozen=True)
class CursorSkippedOutcome:
    """Setup found no Cursor configuration for the project and wrote no Cursor files."""


class JsonMcpKind(Enum):
    INSTALL_FAILED = auto()
    PRESERVED = auto()
    UNCHANGED = auto()
    REFUSED_SYMLINK = auto()
    REFUSED_TRACKED = auto()
    PARSE_ERROR = auto()
    NOT_JSON_OBJECT = auto()
    MCPSERVERS_NOT_OBJECT = auto()
    WROTE = auto()
    REMOVED = auto()
    NOTHING_TO_REMOVE = auto()
    WRITE_FAILED = auto()


@dataclass(frozen=True)
class JsonMcpOutcome:
    """Result of wiring the Nauro MCP entry in a repo JSON config."""

    kind: JsonMcpKind
    repo_path: Path
    label: str
    refusal: SymlinkRefusal | UserSymlinkRefusal | None = None
    detail: str | None = None
    git_warnings: tuple[str, ...] = ()
    gitignore: GitIgnoreResult | None = None
    write_failure: WriteFailure | None = None


class ClaudeHookKind(Enum):
    REFUSED_SYMLINK = auto()
    REFUSED_TRACKED = auto()
    PARSE_ERROR = auto()
    NOT_JSON_OBJECT = auto()
    HOOKS_NOT_OBJECT = auto()
    EVENT_NOT_ARRAY = auto()
    ALREADY_PRESENT = auto()
    WROTE = auto()
    REMOVED = auto()
    NOTHING_TO_REMOVE = auto()
    SHARED_STRIP_FAILED = auto()
    WRITE_FAILED = auto()


@dataclass(frozen=True)
class SharedStripFailed:
    """The shared settings layer could not be cleared of a nauro hook: it was unreadable,
    unparseable, or unwritable, so the hook may still be wired there."""

    detail: str


@dataclass(frozen=True)
class ClaudeHookOutcome:
    """Result of wiring the advisory Claude Code UserPromptSubmit hook."""

    kind: ClaudeHookKind
    repo: Path
    refusal: SymlinkRefusal | None = None
    detail: str | None = None
    git_warnings: tuple[str, ...] = ()
    gitignore: GitIgnoreResult | None = None
    # True when this run also stripped a stale Nauro entry from the shared
    # .claude/settings.json (the hook now lives in .claude/settings.local.json).
    legacy_cleaned: bool = False
    local_cleaned: bool = False
    shared_strip: SharedStripFailed | None = None
    write_failure: WriteFailure | None = None


class ClaudeUserConfigKind(Enum):
    REFUSED_SYMLINK = auto()
    INVALID_UTF8 = auto()
    NOT_JSON_OBJECT = auto()
    PRUNED = auto()


@dataclass(frozen=True)
class ClaudeUserConfigOutcome:
    """Result of pruning a user-scope Claude Code MCP entry."""

    kind: ClaudeUserConfigKind
    refusal: UserSymlinkRefusal | None = None
    target: Path | None = None


class LegacyKind(Enum):
    REFUSED_SYMLINK = auto()
    REMOVED_BLOCK = auto()
    REMOVED_DELETED_FILE = auto()


@dataclass(frozen=True)
class LegacyOutcome:
    """Result of removing a legacy Nauro block from CLAUDE.md."""

    kind: LegacyKind
    repo_path: Path
    refusal: SymlinkRefusal | None = None


class BridgeKind(Enum):
    # Add path.
    WROTE = auto()
    KEPT = auto()
    FOREIGN_PRESENT = auto()
    ADVISORY = auto()
    REFUSED_SYMLINK = auto()
    # Remove path.
    REMOVED = auto()
    STRIPPED = auto()
    NOTHING_TO_REMOVE = auto()
    # Either path: a per-repo filesystem error caught so the loop continues.
    FAILED = auto()


@dataclass(frozen=True)
class BridgeOutcome:
    """Result of writing or removing the Claude Code CLAUDE.md bridge."""

    kind: BridgeKind
    repo_path: Path
    refusal: SymlinkRefusal | None = None
    detail: str | None = None


class CodexConfigKind(Enum):
    PRESERVED_OTHER_PROJECTS = auto()
    REFUSED_SYMLINK = auto()
    PARSE_ERROR_UTF8 = auto()
    PARSE_ERROR_TOML = auto()
    NOTHING_TO_REMOVE = auto()
    MCPSERVERS_NOT_TABLE = auto()
    REMOVED = auto()
    ALREADY_CONFIGURED = auto()
    WROTE = auto()
    WRITE_FAILED = auto()


@dataclass(frozen=True)
class CodexConfigOutcome:
    """Result of wiring the user-global Codex MCP entry."""

    kind: CodexConfigKind
    config_path: Path
    refusal: UserSymlinkRefusal | None = None
    detail: str | None = None
    write_failure: WriteFailure | None = None


class CodexHookKind(Enum):
    REFUSED_SYMLINK = auto()
    REFUSED_TRACKED = auto()
    PARSE_ERROR = auto()
    CONFIG_ERROR = auto()
    NO_COMMAND = auto()
    ALREADY_PRESENT = auto()
    WROTE = auto()
    REMOVED = auto()
    NOTHING_TO_REMOVE = auto()
    WRITE_FAILED = auto()


@dataclass(frozen=True)
class CodexHookOutcome:
    """Result of wiring project-scoped Codex lifecycle hooks."""

    kind: CodexHookKind
    repo: Path
    refusal: SymlinkRefusal | None = None
    detail: str | None = None
    git_warnings: tuple[str, ...] = ()
    gitignore: GitIgnoreResult | None = None
    write_failure: WriteFailure | None = None


class SkillKind(Enum):
    REFUSED_SYMLINK = auto()
    PRESERVED = auto()
    PRESERVED_MODIFIED = auto()
    PRESERVED_UNDECODABLE = auto()
    WROTE = auto()
    UNCHANGED = auto()
    OVERWROTE = auto()
    UPDATED = auto()
    MIGRATED_LEGACY = auto()
    REMOVED = auto()
    ABSENT = auto()
    WRITE_FAILED = auto()


@dataclass(frozen=True)
class SkillOutcome:
    """Result of materializing or removing one skill artifact."""

    kind: SkillKind
    target: Path | None = None
    refusal: SymlinkRefusal | UserSymlinkRefusal | None = None
    repo: Path | None = None
    base_label: str | None = None
    source: Path | None = None
    backup_path: Path | None = None
    backup_name: str | None = None
    write_failure: WriteFailure | None = None


class AgentKind(Enum):
    REFUSED_SYMLINK = auto()
    PRESERVED = auto()
    PRESERVED_MODIFIED = auto()
    PRESERVED_UNDECODABLE = auto()
    SURFACE_INVALID = auto()
    UNCHANGED = auto()
    OVERWROTE = auto()
    UPDATED = auto()
    INSTALLED = auto()
    ABSENT = auto()
    REMOVED = auto()
    WRITE_FAILED = auto()


@dataclass(frozen=True)
class AgentOutcome:
    """Result of installing or removing one bundled subagent file."""

    kind: AgentKind
    target: Path | None = None
    refusal: SymlinkRefusal | UserSymlinkRefusal | None = None
    surface: str | None = None
    detail: str | None = None
    backup_name: str | None = None
    write_failure: WriteFailure | None = None


class AgentsMdKind(Enum):
    WRITE_FAILED = auto()


@dataclass(frozen=True)
class AgentsMdOutcome:
    """Result of an AGENTS.md regeneration or removal the orchestrator drives itself."""

    kind: AgentsMdKind
    repo: Path | None = None
    write_failure: WriteFailure | None = None


ArtifactOutcome = (
    RawLine
    | CursorSkippedOutcome
    | AgentsMdOutcome
    | JsonMcpOutcome
    | ClaudeHookOutcome
    | ClaudeUserConfigOutcome
    | LegacyOutcome
    | BridgeOutcome
    | CodexConfigOutcome
    | CodexHookOutcome
    | SkillOutcome
    | AgentOutcome
)


_FAILED_KINDS: frozenset[Enum] = frozenset(
    {
        JsonMcpKind.WRITE_FAILED,
        JsonMcpKind.INSTALL_FAILED,
        ClaudeHookKind.WRITE_FAILED,
        CodexConfigKind.WRITE_FAILED,
        CodexHookKind.WRITE_FAILED,
        SkillKind.WRITE_FAILED,
        AgentKind.WRITE_FAILED,
        AgentsMdKind.WRITE_FAILED,
        BridgeKind.FAILED,
    }
)

_NOTHING_TO_REMOVE_KINDS: frozenset[Enum] = frozenset(
    {
        JsonMcpKind.NOTHING_TO_REMOVE,
        ClaudeHookKind.NOTHING_TO_REMOVE,
        BridgeKind.NOTHING_TO_REMOVE,
        CodexConfigKind.NOTHING_TO_REMOVE,
        CodexHookKind.NOTHING_TO_REMOVE,
    }
)


def is_failure(outcome: ArtifactOutcome, *, remove: bool = False) -> bool:
    """Whether ``outcome`` reports a write that did not land."""
    if isinstance(outcome, RawLine | CursorSkippedOutcome):
        return False
    return outcome.kind in _FAILED_KINDS or (not remove and outcome.kind in _UNREADABLE_KINDS)


_GITIGNORE_REMOVED_KINDS: frozenset[GitIgnoreKind] = frozenset(
    {GitIgnoreKind.REMOVED_ENTRY, GitIgnoreKind.REMOVED_BLOCK}
)


def is_nothing_to_remove(outcome: ArtifactOutcome) -> bool:
    """Whether ``outcome`` is informational text or reports no removal.

    A removed ``.gitignore`` entry counts as a removal; a ``.gitignore`` warning does not."""
    if isinstance(outcome, RawLine):
        return True
    if isinstance(outcome, CursorSkippedOutcome):
        return False
    gitignore = getattr(outcome, "gitignore", None)
    if gitignore is not None and gitignore.kind in _GITIGNORE_REMOVED_KINDS:
        return False
    return outcome.kind in _NOTHING_TO_REMOVE_KINDS


_UNREADABLE_KINDS: frozenset[Enum] = frozenset(
    {
        JsonMcpKind.PARSE_ERROR,
        JsonMcpKind.NOT_JSON_OBJECT,
        JsonMcpKind.MCPSERVERS_NOT_OBJECT,
        ClaudeHookKind.PARSE_ERROR,
        ClaudeHookKind.NOT_JSON_OBJECT,
        ClaudeHookKind.HOOKS_NOT_OBJECT,
        ClaudeHookKind.EVENT_NOT_ARRAY,
        CodexConfigKind.PARSE_ERROR_UTF8,
        CodexConfigKind.PARSE_ERROR_TOML,
        CodexConfigKind.MCPSERVERS_NOT_TABLE,
        CodexHookKind.PARSE_ERROR,
        CodexHookKind.CONFIG_ERROR,
    }
)
