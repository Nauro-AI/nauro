"""Shared CLI utilities — project resolution + path helpers.

Resolution priority for any command that needs a project context:

  1. Explicit ``--project <name>`` flag (when the command takes one),
     looked up against the registry by name.
  2. The cwd waterfall: ``.nauro/config.json`` walk-up, then the registry
     matched by repo path.
  3. Error with helpful guidance.
"""

from __future__ import annotations

import shlex
from collections.abc import Iterable
from pathlib import Path

import typer
from nauro_core.operations.decision_lookup import ParseFailure

from nauro import __version__
from nauro.constants import REPO_CONFIG_MODE_CLOUD
from nauro.setup.git_hygiene import public_surface_git_warnings
from nauro.store.journal import OriginDescriptor
from nauro.store.post_commit import PostCommitOutcome, run_post_commit
from nauro.store.registry import (
    _load_registry_v2_or_empty,
    find_projects_by_name_v2,
    get_project_v2,
    suggest_project_for_path,
)
from nauro.store.repo_config import collides_with_global_config, save_repo_config
from nauro.store.resolution import (
    DisconnectedProject,
    resolve_from_cwd,
    resolve_registered_project,
)
from nauro.store.write_safety import find_symlink
from nauro.templates.agents_md_regen import warn_then_regen

# Pinned vocabulary for ProjectResolutionExit.reason. Machine-readable
# consumers (e.g. ``nauro status --json``) surface these values verbatim.
RESOLUTION_AMBIGUOUS_PROJECT = "ambiguous_project"
RESOLUTION_UNKNOWN_PROJECT = "unknown_project"
RESOLUTION_DISCONNECTED_PROJECT = "disconnected_project"
RESOLUTION_NO_PROJECT = "no_project"


class ProjectResolutionExit(typer.Exit):
    """Project resolution failed; the guidance was already printed to stderr.

    ``reason`` is one of the pinned vocabulary values above; ``guidance`` is
    the exact message the raise site printed, so structured consumers can
    re-surface it without re-deriving the prose.
    """

    def __init__(self, reason: str, guidance: str) -> None:
        super().__init__(code=1)
        self.reason = reason
        self.guidance = guidance


class DisconnectedProjectExit(ProjectResolutionExit):
    """CLI resolution already rendered typed reconnect guidance."""

    def __init__(self, guidance: str) -> None:
        super().__init__(RESOLUTION_DISCONNECTED_PROJECT, guidance)


def cli_origin() -> OriginDescriptor:
    """Return the origin descriptor stamped on every write-path event from the CLI surface."""
    return OriginDescriptor(transport="cli", client_name="nauro-cli", client_version=__version__)


def refuse_global_config_collision(repo_root: Path) -> None:
    """Abort with ``typer.Exit`` 1 when ``repo_root``'s ``.nauro/config.json`` is the global one.
    Callers taking a repo root call this before any registry or store mutation. The refusal is
    independent of ``--force``: a project pointer must never replace the user's credentials.
    """
    if not collides_with_global_config(repo_root):
        return
    typer.echo(
        f"Cannot use {repo_root.resolve()} as a project directory: its "
        ".nauro/config.json is Nauro's own global config file, which holds "
        "credentials and user-level settings.\n"
        "Run this command from a project directory instead, e.g.:\n"
        "  mkdir my-project && cd my-project",
        err=True,
    )
    raise typer.Exit(code=1)


def refuse_repo_config_symlink(repo_root: Path) -> None:
    """Abort with ``typer.Exit`` 1 when ``.nauro/config.json`` traverses a symlink.
    Called before any registry, cloud or store mutation so a refusal leaves no partial state.
    ``save_repo_config`` enforces the same rule as the last line of defense.
    """
    refusal = find_symlink(repo_root, ".nauro/config.json")
    if refusal is None:
        return
    typer.echo(f"Error: {refusal.message}", err=True)
    raise typer.Exit(code=1)


def _echo_err(message: str) -> None:
    typer.echo(message, err=True)


def warn_unreadable_decisions(failures: Iterable[ParseFailure]) -> None:
    """Echo one stderr warning per decision file a lenient scan could not parse."""
    for failure in failures:
        _echo_err(
            f"Skipping unreadable decision file {failure.stem}.md; run 'nauro doctor' to see why."
        )


def write_repo_config(
    repo: Path, *, mode: str, project_id: str, name: str, server_url: str | None = None
) -> None:
    """Save ``repo``'s ``.nauro/config.json`` and echo its git-hygiene warnings to stderr."""
    data = {"mode": mode, "id": project_id, "name": name}
    if server_url is not None:
        data["server_url"] = server_url
    save_repo_config(repo, data)
    for warning in public_surface_git_warnings(repo, ".nauro/config.json"):
        _echo_err(warning)


def echo_post_commit(
    store_path: Path, *, snapshot_trigger: str | None = None, regenerate_agents_md: bool = True
) -> PostCommitOutcome:
    """Run the post-commit steps, echoing their warnings to stderr and each refreshed AGENTS.md."""
    outcome = run_post_commit(
        store_path,
        snapshot_trigger=snapshot_trigger,
        regenerate_agents_md=regenerate_agents_md,
        warn=_echo_err,
    )
    for line in outcome.warnings:
        _echo_err(line)
    for repo_path in outcome.updated_repos:
        typer.echo(f"  Updated AGENTS.md: {repo_path}")
    return outcome


def regen_agents_md_fail_soft(project_id: str, store_path: Path) -> None:
    """Regenerate AGENTS.md for ``project_id``, warning on stderr instead of failing."""
    warn_then_regen(project_id, store_path, warn=_echo_err, fail_soft=True)


def _available_project_names() -> list[str]:
    """Return the sorted project names, the empty string subtracted so a nameless entry
    cannot leak a blank token into listings.
    """
    names = {e.get("name", "") for e in _load_registry_v2_or_empty()["projects"].values()}
    return sorted(names - {""})


def _resolve_registered_store(pid: str) -> Path | None:
    """Resolve ``pid`` to its store path, or raise ``DisconnectedProjectExit`` if disconnected."""
    connection = resolve_registered_project(pid)
    if isinstance(connection, DisconnectedProject):
        typer.echo(connection.guidance, err=True)
        raise DisconnectedProjectExit(connection.guidance)
    if connection is not None:
        return connection.store_path
    return None


def resolve_target_project(project_flag: str | None) -> tuple[str, Path]:
    """Resolve the target project from ``--project`` or the cwd, as ``(display_name, store_path)``.
    Raises ``ProjectResolutionExit`` carrying the pinned reason and the printed guidance when
    nothing resolves.
    """
    if project_flag is not None:
        # 1 — registry lookup by name, falling back to exact project id
        matches = find_projects_by_name_v2(project_flag)
        if len(matches) > 1:
            # Show the full ULID, not a prefix: ULIDs minted seconds apart share
            # a long time-based prefix, so a short slice can render identically
            # for every match and is not accepted as a --project value anyway.
            ids = ", ".join(
                f"{name} ({pid})"
                for pid, _entry in matches[:5]
                for name in [_entry.get("name", "?")]
            )
            message = f"Multiple projects named '{project_flag}'. Disambiguate by id: {ids}"
            typer.echo(message, err=True)
            raise ProjectResolutionExit(RESOLUTION_AMBIGUOUS_PROJECT, message)
        if len(matches) == 1:
            pid, _entry = matches[0]
            store_path = _resolve_registered_store(pid)
            if store_path is not None:
                return project_flag, store_path
        else:
            entry = get_project_v2(project_flag)
            if entry is not None:
                store_path = _resolve_registered_store(project_flag)
                if store_path is not None:
                    return entry.get("name") or project_flag, store_path

        available = _available_project_names()
        lines = [f"Unknown project '{project_flag}'."]
        if available:
            lines.append(f"Available projects: {', '.join(available)}")
        else:
            lines.append("No projects registered. Run 'nauro init' first.")
        message = "\n".join(lines)
        typer.echo(message, err=True)
        raise ProjectResolutionExit(RESOLUTION_UNKNOWN_PROJECT, message)

    # 2 — cwd waterfall: repo config walk-up → registry by repo path
    cwd = Path.cwd()
    resolution = resolve_from_cwd(cwd)
    if isinstance(resolution, DisconnectedProject):
        typer.echo(resolution.guidance, err=True)
        raise DisconnectedProjectExit(resolution.guidance)
    if resolution is not None:
        return resolution.display_name, resolution.store_path

    # 3 — error
    available = _available_project_names()
    lines = ["No project found for current directory."]

    suggestion = suggest_project_for_path(cwd)
    if suggestion:
        pid, entry = suggestion
        name = entry.get("name", "")
        lines.append(f"Hint: project {name!r} exists but this path is not registered.")
        # init --add-repo intentionally rejects cloud-scoped projects; the
        # documented association path for those is nauro attach. The name is
        # shell-quoted because the line is meant to be copy-pasted.
        if entry.get("mode") == REPO_CONFIG_MODE_CLOUD:
            lines.append(f"  Run: nauro attach {pid}")
        else:
            lines.append(f"  Run: nauro init {shlex.quote(name)} --add-repo .")
    elif available:
        lines.append(f"Available projects: {', '.join(available)}")
        lines.append("Use --project <name> to target a specific project.")
    else:
        lines.append("Run 'nauro init' first.")
    message = "\n".join(lines)
    typer.echo(message, err=True)
    raise ProjectResolutionExit(RESOLUTION_NO_PROJECT, message)


def _resolve_project_entry(project_name: str, project_key: str) -> dict:
    """Return the registry entry for ``project_key``, guaranteed to carry non-empty ``repo_paths``.
    Raises ``typer.Exit`` code 1, with the display ``project_name`` in the message, when no entry
    resolves or the entry has no repos.
    """
    entry = get_project_v2(project_key)
    if entry is None or not entry.get("repo_paths"):
        typer.echo(f"Project '{project_name}' has no associated repos.", err=True)
        raise typer.Exit(code=1)
    return entry


__all__ = [
    "cli_origin",
    "DisconnectedProjectExit",
    "ProjectResolutionExit",
    "refuse_global_config_collision",
    "refuse_repo_config_symlink",
    "resolve_target_project",
]
