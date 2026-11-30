"""Agent (subagent) artifact codec for the setup surface."""

from __future__ import annotations

from pathlib import Path

from nauro.cli.integrations._bundled_files import bundled_file_refusal, retained_backup_name
from nauro.cli.integrations.claude_config_dir import claude_config_dir, claude_config_dir_override
from nauro.cli.integrations.codex_home import codex_home, codex_home_override
from nauro.setup.outcomes import AgentKind, AgentOutcome, WriteFailure


def _claude_agent_dir() -> Path:
    return claude_config_dir() / "agents"


def _codex_agent_dir() -> Path:
    return codex_home() / "agents"


def _agent_dir(surface: str) -> Path:
    if surface == "claude_code":
        return _claude_agent_dir()
    if surface == "codex":
        return _codex_agent_dir()
    raise ValueError(f"unknown surface: {surface!r}")


def _agent_extension(surface: str) -> str:
    if surface in ("claude_code", "cursor"):
        return ".md"
    if surface == "codex":
        return ".toml"
    raise ValueError(f"unknown surface: {surface!r}")


def agent_path(surface: str, name: str) -> Path:
    """Return the user-global install path of agent ``name`` on Claude Code or Codex."""
    return _agent_dir(surface) / f"{name}{_agent_extension(surface)}"


def materialize_agents(
    surface: str,
    *,
    remove: bool,
    force_overwrite: bool = False,
    clear_user_scope: bool = True,
) -> list[AgentOutcome]:
    """Install or remove user-global Claude Code or Codex ``nauro-*`` subagent files.
    Add writes an absent file and stashes a differing one to ``.bak``, unless ``force_overwrite``.
    Remove unlinks byte-equal files only; without ``clear_user_scope`` it preserves them all.
    """
    if surface not in ("claude_code", "codex"):
        return [
            AgentOutcome(
                AgentKind.SURFACE_INVALID,
                surface=surface,
                detail=f"unknown surface: {surface!r}",
            )
        ]

    if remove and not clear_user_scope:
        override = codex_home_override() if surface == "codex" else claude_config_dir_override()
        target = override / "agents" if override is not None else None
        return [AgentOutcome(AgentKind.PRESERVED, surface=surface, target=target)]

    return _materialize_agent_files(
        surface,
        base=_agent_dir(surface),
        remove=remove,
        force_overwrite=force_overwrite,
    )


def materialize_agents_cursor_for_repo(
    repo: Path,
    *,
    remove: bool,
    force_overwrite: bool = False,
) -> list[AgentOutcome]:
    """Install or remove Cursor workflow agents under ``<repo>/.cursor/agents/``."""
    return _materialize_agent_files(
        "cursor",
        base=repo / ".cursor" / "agents",
        remove=remove,
        force_overwrite=force_overwrite,
        repo=repo,
    )


def _materialize_agent_files(
    surface: str,
    *,
    base: Path,
    remove: bool,
    force_overwrite: bool,
    repo: Path | None = None,
) -> list[AgentOutcome]:
    """Materialize one surface's agent set with scope-appropriate symlink checks."""
    from nauro.agents import AGENT_NAMES, render_agent

    extension = _agent_extension(surface)
    results: list[AgentOutcome] = []
    for name in AGENT_NAMES:
        target = base / f"{name}{extension}"
        refusal = bundled_file_refusal(target, repo=repo)
        if refusal is not None:
            results.append(AgentOutcome(AgentKind.REFUSED_SYMLINK, refusal=refusal))
            continue
        bundled = render_agent(surface, name)
        if remove:
            results.append(_remove_bundled_agent(target, bundled))
        else:
            results.append(
                _install_bundled_agent(
                    target,
                    bundled,
                    force_overwrite=force_overwrite,
                    repo=repo,
                )
            )
    return results


def _install_bundled_agent(
    target: Path,
    bundled: str,
    *,
    force_overwrite: bool,
    repo: Path | None = None,
) -> AgentOutcome:
    """Install or refresh one bundled agent file, returning its outcome.
    Absent writes the body, byte-equal is a no-op, ``force_overwrite`` overwrites in place, and a
    differing file is refreshed with its prior content stashed to a sibling ``.bak``.
    """
    try:
        return _install_bundled_agent_io(
            target, bundled, force_overwrite=force_overwrite, repo=repo
        )
    except UnicodeDecodeError:
        return AgentOutcome(AgentKind.PRESERVED_UNDECODABLE, target=target)
    except OSError as exc:
        return _agent_write_failed(target, exc)


def _agent_write_failed(target: Path, exc: OSError) -> AgentOutcome:
    return AgentOutcome(
        AgentKind.WRITE_FAILED, target=target, write_failure=WriteFailure.of(target, exc)
    )


def _install_bundled_agent_io(
    target: Path,
    bundled: str,
    *,
    force_overwrite: bool,
    repo: Path | None = None,
) -> AgentOutcome:
    if target.is_file():
        current = target.read_text(encoding="utf-8")
        if current == bundled:
            return AgentOutcome(AgentKind.UNCHANGED, target=target)
        if force_overwrite:
            target.write_text(bundled, encoding="utf-8")
            return AgentOutcome(AgentKind.OVERWROTE, target=target)
        backup = target.parent / (target.name + ".bak")
        backup_refusal = bundled_file_refusal(backup, repo=repo)
        if backup_refusal is not None:
            return AgentOutcome(AgentKind.REFUSED_SYMLINK, refusal=backup_refusal)
        backup.write_text(current, encoding="utf-8")
        target.write_text(bundled, encoding="utf-8")
        return AgentOutcome(AgentKind.UPDATED, target=target, backup_name=backup.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(bundled, encoding="utf-8")
    return AgentOutcome(AgentKind.INSTALLED, target=target)


def _remove_bundled_agent(target: Path, bundled: str) -> AgentOutcome:
    """Remove one bundled agent file, returning its outcome.
    Absent skips, byte-equal to the bundle unlinks, and a differing file is preserved.
    A sibling ``.bak`` is left in place and named on the outcome so the caller can report it.
    """
    try:
        return _remove_bundled_agent_io(target, bundled)
    except UnicodeDecodeError:
        return AgentOutcome(AgentKind.PRESERVED_UNDECODABLE, target=target)
    except OSError as exc:
        return _agent_write_failed(target, exc)


def _remove_bundled_agent_io(target: Path, bundled: str) -> AgentOutcome:
    backup_name = retained_backup_name(target)
    if not target.is_file():
        return AgentOutcome(AgentKind.ABSENT, target=target, backup_name=backup_name)
    current = target.read_text(encoding="utf-8")
    if current == bundled:
        target.unlink()
        return AgentOutcome(AgentKind.REMOVED, target=target, backup_name=backup_name)
    return AgentOutcome(AgentKind.PRESERVED_MODIFIED, target=target, backup_name=backup_name)
