"""nauro init — Register a new project and scaffold its store.

Two modes:

* ``nauro init <name>`` — local-only project. The CLI mints a ULID, writes
  ``.nauro/config.json`` in the cwd, and registers it under that id. No network.
* ``nauro init --cloud <name>`` — the CLI calls the remote MCP server's
  ``POST /projects`` for a server-side ULID, then registers locally with
  ``mode=cloud`` and a cloud-mode repo config.

``--add-repo <path>`` (repeatable) associates an existing local project with
more repo paths. It is rejected for a cloud-scoped project: use
``nauro attach <project_id>`` from the new repo instead.
"""

from __future__ import annotations

import shlex
from contextlib import ExitStack
from pathlib import Path

import typer

from nauro.auth import DEFAULT_API_URL
from nauro.cli.generation_writes import legacy_write_guard
from nauro.cli.utils import (
    refuse_global_config_collision,
    refuse_repo_config_symlink,
    regen_agents_md_fail_soft,
    write_repo_config,
)
from nauro.constants import (
    REPO_CONFIG_MODE_CLOUD,
    REPO_CONFIG_MODE_LOCAL,
)
from nauro.store.home import registry_file
from nauro.store.registry import (
    add_repo_v2,
    find_projects_by_name_v2,
    get_repo_paths,
    register_project_v2,
    resolve_v2_from_path,
)
from nauro.store.repo_config import (
    RepoConfigSchemaError,
    load_repo_config,
    repo_config_path,
)
from nauro.store.resolution import DisconnectedProject, resolve_registered_project
from nauro.sync.cloud_projects import CloudProjectError, create_project
from nauro.templates.scaffolds import scaffold_project_store

_CURSOR_NEW_REPO_NOTICE = (
    "Cursor: 'nauro setup cursor' writes only ~/.cursor/mcp.json. "
    "Run 'nauro setup all --with-skills --with-subagents' to install "
    "Cursor rules and project agents in each registered repo."
)


def _show_refresh_hint(repo_paths: list[Path], updated: list[Path]) -> None:
    if {repo.resolve() for repo in repo_paths} <= set(updated):
        typer.echo(
            "  Then: run 'nauro sync' after project changes to refresh AGENTS.md "
            "and capture a snapshot"
        )
    else:
        typer.echo("  Then: check 'nauro status' and use 'nauro --help' to find the agent guide.")


def _check_config_overwrite(
    rp: Path,
    expected_id: str | None,
    expected_name: str,
    force: bool,
) -> None:
    """Abort via ``typer.Exit`` when ``.nauro/config.json`` names a different project.
    A no-op when no config exists, when the existing config carries ``expected_id``, or under
    ``force``. An ``expected_id`` of ``None`` refuses any existing config: names may repeat.
    """
    config_file = repo_config_path(rp)
    if not config_file.is_file():
        return
    try:
        existing = load_repo_config(rp)
    except RepoConfigSchemaError:
        # Existing file is structurally invalid — let save_repo_config
        # replace it; there is no trustworthy state to preserve.
        return
    except (OSError, ValueError):
        return
    existing_id = existing.get("id")
    existing_name = existing.get("name")
    # Idempotent: --add-repo against the same project id is a re-statement,
    # not a conflict. We only short-circuit on id match — name match is
    # insufficient because v2 allows duplicate names with distinct ids.
    if expected_id is not None and existing_id == expected_id:
        return
    if force:
        return
    options = [
        "  - Re-run with --force to replace the existing config.",
        "  - cd into a different directory and re-run nauro init.",
    ]
    if expected_id is None or existing_name != expected_name:
        options.extend(
            [
                f"  - If you meant to associate this repo with {existing_name!r},",
                f"    run: nauro init {existing_name!r} --add-repo {rp.resolve()}",
            ]
        )
    typer.echo(
        f"Refusing to overwrite existing .nauro/config.json in {rp.resolve()}\n"
        f"  Existing: {existing_name!r} (id: {existing_id})\n"
        f"  New:      {expected_name!r}\n"
        "\n"
        "Options:\n" + "\n".join(options),
        err=True,
    )
    raise typer.Exit(code=1)


def _refuse_if_repo_already_claimed(
    rp: Path,
    *,
    allowed_project_id: str | None = None,
) -> None:
    """Abort when ``rp`` already walks up to a registered project.
    A repo path resolves to at most one project, so minting a second id here would shadow that
    association. The ``typer.Exit`` message names the safe recovery paths.
    """
    resolved = resolve_v2_from_path(rp)
    if resolved is None:
        return
    existing_id, entry = resolved
    if existing_id == allowed_project_id:
        return
    existing_name = entry.get("name", "<unnamed>")
    typer.echo(
        f"Repo {rp.resolve()} is already part of project "
        f"{existing_name!r} (id: {existing_id}).\n"
        "Refusing to register a second project for the same repo.\n"
        "\n"
        "Options:\n"
        f"  - Add this repo to the existing project: "
        f"nauro init {existing_name!r} --add-repo {rp.resolve()}\n"
        f"  - Remove the existing registry entry: nauro projects rm {existing_id}\n"
        "  - Promote a local project to cloud: nauro link",
        err=True,
    )
    raise typer.Exit(code=1)


def _warn_if_name_taken(name: str, new_pid: str, pre_existing: list) -> None:
    """Warn when a fresh init created a second project sharing an existing name.
    Advisory only, the project still exists: duplicate names are legal but the two stores share
    no decisions, so the warning points at the association path instead.
    """
    others = [pid for pid, _entry in pre_existing if pid != new_pid]
    if not others:
        return
    typer.echo(
        f"  Note: another local project is also named '{name}' (id {others[0]}). "
        "This is a SEPARATE store; the two repos will not share decisions.",
        err=True,
    )
    typer.echo(
        "  To put this repo under the existing project instead, run:\n"
        f"    nauro projects rm {new_pid}\n"
        f"    nauro init {shlex.quote(name)} --add-repo . --force",
        err=True,
    )


def _init_demo(name: str, repo_paths: list[Path], force: bool) -> None:
    """Initialize or reuse the bundled demo project.
    A single shared demo entry is reused rather than duplicated, and the cwd-config overwrite
    message is demo-specific.
    """
    from nauro.demo import DEMO_DECISIONS, create_demo_project

    # Demo-specific overwrite guard: when the cwd already carries a config and
    # --force is absent, surface a reset-oriented message instead of the
    # generic --add-repo recovery line. Only the cwd (first/only path) gets the
    # demo-config; --demo does not take --add-repo, so repo_paths is [cwd].
    for rp in repo_paths:
        refuse_repo_config_symlink(rp)
        config_file = repo_config_path(rp)
        if config_file.is_file() and not force:
            typer.echo(
                f"Demo already initialized here ({rp.resolve()}).\n"
                "Re-run with --force to reset it.",
                err=True,
            )
            raise typer.Exit(code=1)

    with ExitStack() as guards:
        existing = find_projects_by_name_v2(name)
        if existing:
            pid, _entry = existing[0]
            connection = resolve_registered_project(pid)
            if isinstance(connection, DisconnectedProject):
                typer.echo(connection.guidance, err=True)
                raise typer.Exit(code=1)
            if connection is None:
                typer.echo(f"Project id {pid!r} is no longer registered.", err=True)
                raise typer.Exit(code=1)
            store_path = connection.store_path
            guards.enter_context(legacy_write_guard(store_path, "init --demo"))
            for rp in repo_paths:
                _refuse_if_repo_already_claimed(rp, allowed_project_id=pid)
            for rp in repo_paths:
                add_repo_v2(pid, rp)
            typer.echo(f"Demo project already exists ({pid}); reusing it.")
        else:
            # No pre-existing demo entry: refuse if any target repo is already
            # claimed by a *different* project before minting a new id.
            for rp in repo_paths:
                _refuse_if_repo_already_claimed(rp)
            pid, store_path = register_project_v2(
                name,
                repo_paths,
                mode=REPO_CONFIG_MODE_LOCAL,
            )

        for rp in repo_paths:
            write_repo_config(rp, mode=REPO_CONFIG_MODE_LOCAL, project_id=pid, name=name)

        create_demo_project(store_path)
        regen_agents_md_fail_soft(pid, store_path)
        cwd_is_git = (Path.cwd() / ".git").is_dir()

        typer.echo(f"Initialized demo project '{name}'")
        typer.echo(f"  Project id: {pid}")
        typer.echo(f"  Store: {store_path}")
        for rp in repo_paths:
            typer.echo(f"  Repo:  {rp.resolve()}")
        typer.echo(
            f"  Includes: {len(DEMO_DECISIONS)} decisions, project state, "
            "open questions, and a snapshot"
        )
        typer.echo(f"  Wrote .nauro/config.json into {Path.cwd()}")
        if cwd_is_git:
            typer.echo(
                "  Warning: this directory is a git repo; the demo config will steer "
                "its resolution to the demo project.",
                err=True,
            )
        typer.echo("\nAsk your agent this Pennykeep question or try it in the CLI.")
        typer.echo(
            "nauro check-decision \"Can we simplify reporting by having everyone's "
            'budget reset on the first of each month?" --format text'
        )
        typer.echo("Read the top match and the earlier decision it replaced.")


_Opt_add_repo_paths = typer.Option(
    None,
    "--add-repo",
    help="Repo directory to associate (can be repeated). Defaults to cwd.",
)


def init(
    name: str | None = typer.Argument(
        default=None,
        help="Project name. Defaults to the directory name (or 'demo-project' with --demo).",
    ),
    add_repo_paths: list[Path] | None = _Opt_add_repo_paths,
    demo: bool = typer.Option(
        False,
        "--demo",
        help="Create a sample project with pre-written decisions.",
    ),
    cloud: bool = typer.Option(
        False,
        "--cloud",
        help=(
            "Create a cloud-scoped project on the remote MCP server. "
            "Requires prior 'nauro auth login'."
        ),
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help=(
            "Overwrite the .nauro/config.json in the current directory only. "
            "Without this flag init refuses to replace a config pointing at a "
            "different project. This does not replace the project itself."
        ),
    ),
) -> None:
    """Initialize a new Nauro project store and register it.
    With --add-repo, repos are appended to an existing local-mode project of the same name.
    Cloud-mode entries cannot be extended this way — use 'nauro attach'.
    """
    # --demo seeds pre-written decisions directly to disk; the --cloud path
    # goes through propose_decision, which has no batch-seed bypass. Reject
    # the combination at command entry rather than silently dropping --demo
    # inside the --cloud branch.
    if demo and cloud:
        raise typer.BadParameter(
            "Cannot combine --demo with --cloud - the demo fixture seeds "
            "locally only. Use `nauro init <name> --demo` for a local demo, "
            "or `nauro init <name> --cloud` for an empty cloud project.",
            param_hint="--demo / --cloud",
        )

    # Resolve an omitted name. --demo keeps its fixed sample name; otherwise
    # derive from the current directory (like `git init`/`npm init`) instead of
    # silently creating a real, empty project literally named 'demo-project'.
    if name is None:
        name = "demo-project" if demo else Path.cwd().name
        if not name:
            typer.echo(
                "Error: could not derive a project name from the current directory. "
                "Pass one explicitly: nauro init <name>",
                err=True,
            )
            raise typer.Exit(code=1)
    # The registry stores the stripped name; stripping here keeps config.json in agreement.
    name = name.strip()

    repo_paths = add_repo_paths if add_repo_paths else [Path.cwd()]

    # Validate every explicit --add-repo path before any project, registry,
    # store, or target-repo mutation. Checking the full list first keeps
    # repeated arguments atomic when a later path is invalid.
    if add_repo_paths:
        for rp in add_repo_paths:
            if not rp.exists():
                raise typer.BadParameter(
                    f"Path does not exist: {rp}",
                    param_hint="--add-repo",
                )
            if not rp.is_dir():
                raise typer.BadParameter(
                    f"Path is not a directory: {rp}",
                    param_hint="--add-repo",
                )

    # The home directory is never a valid repo root: its .nauro/config.json
    # is the global config (credentials and user-level settings). Refused for every
    # target path before any registry or store mutation, and deliberately
    # before the --force-aware overwrite checks below, which must not be able
    # to bypass it.
    for rp in repo_paths:
        refuse_global_config_collision(rp)

    # ── --add-repo against an existing project ──────────────────────────────
    if add_repo_paths:
        existing = find_projects_by_name_v2(name)
        if existing:
            if len(existing) > 1:
                typer.echo(
                    f"Multiple projects named '{name}' exist. "
                    f"Disambiguate manually in {registry_file()}.",
                    err=True,
                )
                raise typer.Exit(code=1)
            pid, entry = existing[0]
            if entry.get("mode") == REPO_CONFIG_MODE_CLOUD:
                typer.echo(
                    f"Cannot --add-repo to cloud-mode project '{name}'.\n"
                    f"  Run from the new repo: nauro attach {pid}",
                    err=True,
                )
                raise typer.Exit(code=1)
            connection = resolve_registered_project(pid)
            if isinstance(connection, DisconnectedProject):
                typer.echo(connection.guidance, err=True)
                raise typer.Exit(code=1)
            if connection is None:
                typer.echo(f"Project id {pid!r} is no longer registered.", err=True)
                raise typer.Exit(code=1)
            store_path = connection.store_path
            with legacy_write_guard(store_path, "init --add-repo"):
                for rp in repo_paths:
                    refuse_repo_config_symlink(rp)
                    _check_config_overwrite(rp, pid, name, force)
                    _refuse_if_repo_already_claimed(rp, allowed_project_id=pid)
                existing_paths = set(get_repo_paths(pid))
                resolved_repos = []
                for rp in repo_paths:
                    add_repo_v2(pid, rp)
                    # Per-repo config is the source of truth for "is this repo
                    # adopted?". The cloud-mode branch is rejected above, so all
                    # surviving entries here are local-mode.
                    write_repo_config(rp, mode=REPO_CONFIG_MODE_LOCAL, project_id=pid, name=name)
                    resolved_repos.append(rp.resolve())
                regen_agents_md_fail_soft(pid, store_path)
                typer.echo(f"Updated project '{name}'")
                typer.echo(f"  Store: {store_path}")
                for rp in resolved_repos:
                    if str(rp) in existing_paths:
                        typer.echo(f"  Repo already associated: {rp}")
                    else:
                        typer.echo(f"  Added repo: {rp}")
                typer.echo(f"  {_CURSOR_NEW_REPO_NOTICE}")
                return

    # ── --demo ───────────────────────────────────────────────────────────────
    # Handled before the generic new-project flow because demo has its own
    # idempotency rules: a single shared 'demo-project' entry is reused rather
    # than duplicated, and the cwd-config overwrite message is demo-specific.
    if demo:
        _init_demo(name, repo_paths, force)
        return

    # ── New project: cloud or local ────────────────────────────────────────
    # Pre-check every target repo before allocating a new id. For a fresh
    # init we have no pid to compare against; any existing config is treated
    # as a potential conflict and refused without --force. v2 allows
    # duplicate names with distinct ids, so name-match alone cannot be a
    # safe idempotency signal — silently coalescing 'nauro init projA' from
    # a cwd already linked to a different projA would lose the user's
    # existing project association.
    for rp in repo_paths:
        refuse_repo_config_symlink(rp)
        _check_config_overwrite(rp, None, name, force)

    # Refuse to mint a second entry for a repo a project already claims. A
    # repo's identity is single-valued; minting a new id would shadow the
    # existing association and leave a duplicate the user never intended.
    for rp in repo_paths:
        _refuse_if_repo_already_claimed(rp)

    if cloud:
        try:
            view = create_project(name)
        except CloudProjectError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1) from exc
        try:
            pid, store_path = register_project_v2(
                name,
                repo_paths,
                mode=REPO_CONFIG_MODE_CLOUD,
                project_id=view["project_id"],
                server_url=DEFAULT_API_URL,
            )
        except ValueError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1) from exc
        for rp in repo_paths:
            write_repo_config(
                rp,
                mode=REPO_CONFIG_MODE_CLOUD,
                project_id=pid,
                name=name,
                server_url=DEFAULT_API_URL,
            )
        scaffold_project_store(name, store_path)
        updated = regen_agents_md_fail_soft(pid, store_path)
        typer.echo(f"Initialized cloud project '{name}'")
        typer.echo(f"  Project id: {pid}")
        typer.echo(f"  Store: {store_path}")
        for rp in repo_paths:
            typer.echo(f"  Repo:  {rp.resolve()}")
        typer.echo("  Next: run 'nauro setup claude-code' to connect your agent")
        _show_refresh_hint(repo_paths, updated)
        return

    # ── Local-only ─────────────────────────────────────────────────────────
    # Captured before minting so a same-name match is necessarily a different
    # repo (a same-repo claim was already refused above).
    pre_existing_same_name = find_projects_by_name_v2(name)
    try:
        pid, store_path = register_project_v2(
            name,
            repo_paths,
            mode=REPO_CONFIG_MODE_LOCAL,
        )
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    for rp in repo_paths:
        write_repo_config(rp, mode=REPO_CONFIG_MODE_LOCAL, project_id=pid, name=name)

    scaffold_project_store(name, store_path)
    updated = regen_agents_md_fail_soft(pid, store_path)
    typer.echo(f"Initialized project '{name}'")
    typer.echo(f"  Project id: {pid}")
    typer.echo(f"  Store: {store_path}")
    for rp in repo_paths:
        typer.echo(f"  Repo:  {rp.resolve()}")
    _warn_if_name_taken(name, pid, pre_existing_same_name)
    typer.echo("  Next: run 'nauro setup claude-code' to connect your agent")
    typer.echo(f"  {_CURSOR_NEW_REPO_NOTICE}")
    _show_refresh_hint(repo_paths, updated)
