"""nauro setup — Configure tool integrations.

Subcommands:
  nauro setup claude-code  — register MCP server in <repo>/.mcp.json (project scope)
                             for each of the project's repos
  nauro setup cursor       — register MCP server in ~/.cursor/mcp.json
  nauro setup codex        — register MCP server in ~/.codex/config.toml
"""

from __future__ import annotations

from pathlib import Path

import typer

from nauro.cli._setup_options import (
    FORCE_OVERWRITE_OPTION,
    WITH_SKILLS_OPTION,
    WITH_SUBAGENTS_OPTION,
    echo_install_notices,
)
from nauro.cli.integrations.codex_home import codex_home_override
from nauro.cli.integrations.echo import echo_outcomes
from nauro.cli.integrations.orchestrator import (
    claude_code_surfaces,
    codex_surfaces,
    cursor_surfaces,
    setup_all_surfaces,
)
from nauro.cli.utils import _resolve_project_entry, resolve_target_project
from nauro.setup.outcomes import ArtifactOutcome, is_failure, is_nothing_to_remove

setup_app = typer.Typer(help="Configure tool integrations.", no_args_is_help=True)

# Discoverability hint appended to every setup-add success path.
# `nauro check-decision` (the L1 surface) works from the current shell
# against the local store, so users don't have to wait for an agent
# restart to see Nauro do something useful.
CHECK_HINT_LINE = 'Try it now from this shell: nauro check-decision "<approach>"'


def _echo_outcomes(outcomes: list[ArtifactOutcome], *, remove: bool = False) -> None:
    """Echo every outcome, then exit 1 when any write did not land."""
    if echo_outcomes(outcomes, remove=remove):
        raise typer.Exit(code=1)


def _echo_report(
    outcomes: list[ArtifactOutcome],
    target: str,
    *,
    remove: bool,
    report_noop_removal: bool = False,
) -> None:
    """Echo a header that reflects the finished work, then the outcomes; exit 1 on failure.
    ``target`` is the phrase after "Nauro", such as "for project 'x'"."""
    if remove:
        if report_noop_removal and all(is_nothing_to_remove(o) for o in outcomes):
            header = f"Nothing to remove {target}:"
        else:
            header = f"Removed Nauro {target}:"
    elif any(is_failure(outcome, remove=remove) for outcome in outcomes):
        header = f"Nauro setup {target} did not complete:"
    else:
        header = f"Configured Nauro {target}:"
    typer.echo(f"{header}\n")
    _echo_outcomes(outcomes, remove=remove)


@setup_app.command(name="claude-code")
def claude_code(
    project: str | None = typer.Option(
        None, "--project", help="Project name (default: resolve from cwd)."
    ),
    remove: bool = typer.Option(
        False, "--remove", help="Remove Nauro integration instead of adding it."
    ),
    with_hooks: bool = typer.Option(
        False,
        "--with-hooks",
        help=(
            "Wire Nauro's advisory UserPromptSubmit hook into each repo's "
            "machine-local .claude/settings.local.json. The hook surfaces "
            "related decisions as context each turn and never blocks."
        ),
    ),
) -> None:
    """Configure Claude Code to use Nauro during sessions."""
    project_name, _store_path = resolve_target_project(project)
    entry = _resolve_project_entry(project_name, _store_path.name)
    project_repos = [Path(rp) for rp in entry["repo_paths"]]

    outcomes = claude_code_surfaces(
        project_repos,
        remove=remove,
        with_hooks=with_hooks,
        store_name=_store_path.name,
        store_path=_store_path,
        warn=lambda msg: typer.echo(msg, err=True),
    )
    _echo_report(
        outcomes,
        f"for project '{project_name}'",
        remove=remove,
        report_noop_removal=True,
    )

    if not remove:
        typer.echo(
            "\nNext: start a Claude Code session in one of the repos." +
            (""
            if _mcp_refused(outcomes)
            else " The MCP server will start automatically."
        )
        )
        if with_hooks:
            typer.echo(f"\n{HOOKS_NOTICE}")
        typer.echo(f"\n{CHECK_HINT_LINE}")


# ─── Cursor ─────────────────────────────────────────────────────────────────


# Cursor MCP wiring is shared through the user-global configuration.
# Docs: https://cursor.com/docs


@setup_app.command(name="cursor")
def cursor(
    project: str | None = typer.Option(
        None, "--project", help="Project name (default: resolve from cwd)."
    ),
    remove: bool = typer.Option(
        False, "--remove", help="Remove Nauro integration instead of adding it."
    ),
) -> None:
    """Configure Cursor to use Nauro for this project's repos."""
    project_name, _store_path = resolve_target_project(project)
    entry = _resolve_project_entry(project_name, _store_path.name)
    project_repos = [Path(rp) for rp in entry["repo_paths"]]

    outcomes = cursor_surfaces(project_repos, remove=remove, current_project_key=_store_path.name)
    _echo_report(
        outcomes,
        f"(Cursor) for project '{project_name}'",
        remove=remove,
        report_noop_removal=True,
    )

    if not remove:
        typer.echo("\nNext: open this repo in Cursor and verify that Nauro MCP connects.")
        typer.echo(
            "This command writes ~/.cursor/mcp.json and removes owned legacy wiring. "
            "Install Cursor rules and "
            "project agents with 'nauro setup all --with-skills --with-subagents'."
        )
        typer.echo(f"\n{CHECK_HINT_LINE}")


# ─── Codex CLI ──────────────────────────────────────────────────────────────


# Codex reads MCP servers from `~/.codex/config.toml` under `[mcp_servers.<name>]`.
# This is the user-global Codex CLI config and is shared with the IDE extension.
# Docs: https://developers.openai.com/codex/mcp


@setup_app.command(name="codex")
def codex(
    remove: bool = typer.Option(
        False, "--remove", help="Remove Nauro integration instead of adding it."
    ),
    with_hooks: bool = typer.Option(
        False,
        "--with-hooks",
        help=(
            "Wire Nauro's SessionStart and SubagentStart hooks into each repo's "
            "project-scope .codex/hooks.json. Codex requires review through /hooks. "
            "Removal cleans up existing hooks without this flag."
        ),
    ),
) -> None:
    """Configure Codex CLI to use Nauro (~/.codex/config.toml or $CODEX_HOME/config.toml)."""
    _echo_outcomes(
        codex_surfaces(remove=remove, with_hooks=with_hooks), remove=remove
    )

    if not remove:
        override = codex_home_override()
        config = str(override / "config.toml") if override is not None else "~/.codex/config.toml"
        typer.echo(f"\nNext: run a Codex session - it reads {config} on start.")
        if with_hooks:
            typer.echo(f"\n{CODEX_HOOKS_NOTICE}")
        typer.echo(f"\n{CHECK_HINT_LINE}")


# ─── nauro setup all ────────────────────────────────────────────────────────


HOOKS_NOTICE = (
    "The advisory hook surfaces related decisions as context on each turn "
    "(BM25 retrieval) and never blocks. Start a new Claude Code session in a "
    "wired repo for it to take effect."
)

CODEX_HOOKS_NOTICE = (
    "Codex skips new or changed hooks until you review and trust them. Start "
    "Codex in a wired repo, then open `/hooks` to review the project hooks."
)

# Multi-surface restart handoff. MCP config is read at session start, so an
# already-open session won't see the new wiring until it restarts. The
# single-tool `setup claude-code` prints its own equivalent line.
ALL_RESTART_NOTICE = (
    "Next: start a fresh agent session (Claude Code, Cursor, or Codex) - "
    "MCP config and installed workflow files are read at session start."
)


@setup_app.command(name="all")
def all_(
    project: str | None = typer.Option(
        None, "--project", help="Project name (default: resolve from cwd)."
    ),
    remove: bool = typer.Option(
        False,
        "--remove",
        help=(
            "Remove Nauro integration instead of adding it. Also removes opt-in "
            "skills and workflow agents. Locally modified copies and sibling .bak "
            "backups are kept. User-scope skills and agents stay while another "
            "Nauro project is registered."
        ),
    ),
    with_subagents: bool = WITH_SUBAGENTS_OPTION,
    force_overwrite: bool = FORCE_OVERWRITE_OPTION,
    with_skills: bool = WITH_SKILLS_OPTION,
    with_hooks: bool = typer.Option(
        False,
        "--with-hooks",
        help=(
            "Wire Nauro's advisory Claude Code UserPromptSubmit hook and Codex "
            "SessionStart/SubagentStart hooks into each repo's project-scope "
            "configuration. Hooks surface decision context and never block."
        ),
    ),
) -> None:
    """Configure Claude Code, Cursor, and Codex CLI in one call."""
    project_name, _store_path = resolve_target_project(project)
    entry = _resolve_project_entry(project_name, _store_path.name)

    project_repos = [Path(rp) for rp in entry["repo_paths"]]
    # Teardown removes opt-in skills and workflow agents even when the flags
    # are omitted. The user-scope guard inside setup_all_surfaces still keeps
    # shared Claude and Codex copies while another project is registered.
    if remove:
        with_subagents = True
        with_skills = True
    outcomes = setup_all_surfaces(
        project_repos,
        remove=remove,
        current_project_key=_store_path.name,
        store_path=_store_path,
        with_subagents=with_subagents,
        force_overwrite=force_overwrite,
        with_skills=with_skills,
        with_hooks=with_hooks,
    )
    target = f"for project '{project_name}' across all surfaces"
    _echo_report(outcomes, target, remove=remove)

    if not remove:
        echo_install_notices(with_skills, with_subagents)

    if not remove and with_hooks:
        typer.echo(f"\n{HOOKS_NOTICE}")
        typer.echo(f"\n{CODEX_HOOKS_NOTICE}")

    if not remove:
        typer.echo(f"\n{ALL_RESTART_NOTICE}")
        typer.echo(f"\n{CHECK_HINT_LINE}")


def _mcp_refused(outcomes: list[ArtifactOutcome]) -> bool:
    return any(
        getattr(outcome, "label", "") == ".mcp.json"
        and getattr(getattr(outcome, "kind", None), "name", "") in {"REFUSED_SYMLINK", "REFUSED_TRACKED"}
        for outcome in outcomes
    )




