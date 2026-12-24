"""Cross-surface setup orchestration policy shared by the setup commands and adopt."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from nauro.cli.integrations._qa_check import (
    QaClient,
    QaFinding,
    QaFindingKind,
    QaSurvey,
    install_qa_check,
    remove_qa_check,
)
from nauro.cli.integrations.agents import materialize_agents, materialize_agents_cursor_for_repo
from nauro.cli.integrations.claude_hooks import materialize_hooks_claude_code
from nauro.cli.integrations.claude_user_config import _prune_redundant_user_scope_mcp
from nauro.cli.integrations.codex_config import (
    _configure_codex,
    codex_config_path,
    read_codex_nauro_entry,
)
from nauro.cli.integrations.codex_hooks import _nearest_codex_hooks_repo, materialize_hooks_codex
from nauro.cli.integrations.cursor import configure_cursor, cursor_configuration_found
from nauro.cli.integrations.json_mcp import _configure_mcp
from nauro.cli.integrations.legacy import _remove_claude_md
from nauro.cli.integrations.skills import (
    materialize_skills_claude_code,
    materialize_skills_codex,
    materialize_skills_cursor_for_repo,
    survey_qa_check_places,
)
from nauro.cli.integrations.user_scope import (
    _registered_project_keys,
    _user_scope_safe_to_clear,
)
from nauro.cli.utils import _resolve_project_entry, resolve_target_project
from nauro.constants import AGENTS_MD, REPO_CONFIG_DIR, REPO_CONFIG_FILENAME
from nauro.setup.claude_bridge import remove_claude_bridge
from nauro.setup.outcomes import (
    AgentsMdKind,
    AgentsMdOutcome,
    ArtifactOutcome,
    BridgeOutcome,
    CodexConfigKind,
    CodexConfigOutcome,
    CursorSkippedOutcome,
    JsonMcpKind,
    JsonMcpOutcome,
    RawLine,
    WriteFailure,
)
from nauro.store.home import config_file, registry_file
from nauro.store.local_files import UnreadableFileError
from nauro.store.registry import StoreBindingError, get_project_entry_v2, get_repo_paths
from nauro.store.resolution import resolve_from_cwd
from nauro.sync.generation_guidance import check_guidance_available
from nauro.templates.agents_md import remove_generated_agents_md
from nauro.templates.agents_md_regen import warn_then_regen


def _every_repo_mcp_wired(outcomes: list[ArtifactOutcome]) -> bool:
    """True iff every per-repo ``.mcp.json`` write landed.
    The user-scope HTTP prune assumes project-scope stdio is canonical, so a refused or failed
    repo write must keep the user-scope entry rather than delete the only working connection.
    """
    mcp_outcomes = [o for o in outcomes if isinstance(o, JsonMcpOutcome)]
    return bool(mcp_outcomes) and all(o.kind is JsonMcpKind.WROTE for o in mcp_outcomes)


def claude_code_surfaces(
    project_repos: list[Path],
    *,
    remove: bool,
    with_hooks: bool,
    store_name: str,
    store_path: Path,
    warn: Callable[[str], None],
) -> list[ArtifactOutcome]:
    """Wire Claude Code MCP and hooks per repo and regenerate AGENTS.md.
    Returns the flat status lines in echo order: per-repo MCP with the add-path prune note, then
    the ``Hooks:``, ``Legacy cleanup:`` and ``AGENTS.md:`` sections. Warnings go only to ``warn``.
    """
    if not remove:
        check_guidance_available(store_path)
    legacy_results: list[ArtifactOutcome] = []
    mcp_results: list[ArtifactOutcome] = []
    hook_results: list[ArtifactOutcome] = []
    for repo_path in project_repos:
        if not repo_path.is_dir():
            mcp_results.append(RawLine(f"  {repo_path}: repo path missing, skipped"))
            continue
        legacy = _remove_claude_md(repo_path)
        if legacy:
            legacy_results.append(legacy)
        mcp_results.append(_configure_mcp(repo_path, remove=remove))
        if with_hooks or remove:
            hook_results.append(materialize_hooks_claude_code(repo_path, remove=remove))

    if not remove and _every_repo_mcp_wired(mcp_results):
        pruned = _prune_redundant_user_scope_mcp()
        if pruned:
            mcp_results.append(pruned)

    outcomes: list[ArtifactOutcome] = list(mcp_results)

    if hook_results:
        outcomes.append(RawLine("\nHooks:"))
        outcomes.extend(hook_results)

    if legacy_results:
        outcomes.append(RawLine("\nLegacy cleanup:"))
        outcomes.extend(legacy_results)

    if not remove:
        regenerated = _regenerated_agents_md_lines(store_name, store_path, warn=warn)
        if regenerated:
            outcomes.append(RawLine("\nAGENTS.md:"))
            outcomes.extend(regenerated)

    return outcomes


def _regenerated_agents_md_lines(
    project_key: str, store_path: Path, *, warn: Callable[[str], None]
) -> list[ArtifactOutcome]:
    """Regenerate AGENTS.md across the project's repos and return one line per repo written.
    Each write is followed by its Claude Code bridge outcome, which the regen seam ensures in
    the same order. A write the seam could not land becomes the single failure outcome.
    """
    bridge_outcomes: list[BridgeOutcome] = []
    try:
        updated = warn_then_regen(project_key, store_path, warn=warn, bridge_sink=bridge_outcomes)
    except OSError as exc:
        return [
            AgentsMdOutcome(AgentsMdKind.WRITE_FAILED, write_failure=WriteFailure.of(None, exc))
        ]
    lines: list[ArtifactOutcome] = []
    for repo_path, bridge_outcome in zip(updated, bridge_outcomes):
        lines.append(RawLine(f"  {repo_path}: regenerated AGENTS.md"))
        lines.append(bridge_outcome)
    return lines


def cursor_surfaces(
    project_repos: list[Path],
    *,
    remove: bool,
    current_project_key: str | None = None,
    clear_user_scope_override: bool | None = None,
) -> list[ArtifactOutcome]:
    """Configure shared Cursor wiring before removing owned legacy entries."""
    if remove and (
        clear_user_scope_override is False or not _user_scope_safe_to_clear(current_project_key)
    ):
        global_result = JsonMcpOutcome(
            JsonMcpKind.PRESERVED,
            Path.home(),
            ".cursor/mcp.json",
            detail="other projects or unreadable registry evidence",
        )
    else:
        global_result = configure_cursor(remove=remove)
    outcomes: list[ArtifactOutcome] = [global_result]
    if not remove and global_result.kind not in {JsonMcpKind.WROTE, JsonMcpKind.UNCHANGED}:
        return outcomes
    for repo_path in project_repos:
        if not repo_path.is_dir():
            outcomes.append(RawLine(f"  {repo_path}: repo path missing, skipped"))
            continue
        outcomes.append(configure_cursor(remove=True, repo=repo_path, migration=not remove))
    return outcomes


def _preserved_codex_line(config_path: Path, registered: set[str] | None) -> RawLine:
    """The line reporting a shared Codex entry kept for other projects."""
    registered_count = len(registered) if registered is not None else 0
    count_phrase = (
        "1 nauro project" if registered_count == 1 else f"{registered_count} nauro projects"
    )
    evidence = (
        f"{count_phrase} registered"
        if registered is not None
        else "registry evidence is unreadable"
    )
    return RawLine(
        f"Codex: preserved nauro entry in {config_path} ({evidence}; "
        "run 'nauro setup all --remove' on the last project to clear this "
        "user-global entry)"
    )


def _codex_remove_outcome(registered: set[str] | None) -> ArtifactOutcome:
    """Outcome for removing Codex wiring while other projects remain registered."""
    config_path = codex_config_path()
    try:
        entry_absent = read_codex_nauro_entry(config_path) is None
    except UnreadableFileError:
        # Symlinked, unreadable or unparsable: unknown, so keep the
        # preserved line rather than claim there is nothing to remove.
        entry_absent = False
    if entry_absent:
        return CodexConfigOutcome(CodexConfigKind.NOTHING_TO_REMOVE, config_path)
    return _preserved_codex_line(config_path, registered)


def codex_surfaces(*, remove: bool, with_hooks: bool) -> list[ArtifactOutcome]:
    """Wire the user-global Codex MCP entry and per-repo Codex hooks.
    Resolves the project internally, since the Codex config is shared by every registered
    project. Returns the config line, then a ``Hooks:`` section when hooks changed.
    """
    hook_repos: list[Path] = []
    if with_hooks and not remove:
        project_name, store_path = resolve_target_project(None)
        check_guidance_available(store_path)
        entry = _resolve_project_entry(project_name, store_path.name)
        hook_repos = [Path(repo_path) for repo_path in entry["repo_paths"]]

    outcomes: list[ArtifactOutcome] = []

    # Standalone codex wiring is user-global and shared by every registered
    # project, so this teardown preserves the entry while any project remains
    # in the registry (it clears only on an empty registry). Clearing on the
    # last project goes through 'nauro setup all --remove'.
    registered = _registered_project_keys() if remove else set()
    if registered is None or registered:
        outcomes.append(_codex_remove_outcome(registered))
    else:
        outcomes.append(_configure_codex(remove=remove))

    hook_cleanup_unresolved = False
    if remove:
        try:
            resolution = resolve_from_cwd(Path.cwd())
            hook_repos = (
                [Path(repo_path) for repo_path in get_repo_paths(resolution.project_id)]
                if resolution is not None
                else []
            )
            nearest_hooks_repo = _nearest_codex_hooks_repo(Path.cwd())
            if nearest_hooks_repo is not None and nearest_hooks_repo not in hook_repos:
                hook_repos.append(nearest_hooks_repo)
            hook_cleanup_unresolved = not hook_repos
        except Exception:
            hook_cleanup_unresolved = True

    if with_hooks or remove:
        outcomes.append(RawLine("\nHooks:"))
        if hook_cleanup_unresolved:
            outcomes.append(
                RawLine(
                    "  Project-scoped Codex hooks were not removed because no Nauro "
                    "project resolves from this directory. Run this command from each "
                    "wired repo to remove them."
                )
            )
        for repo_path in hook_repos:
            if not repo_path.is_dir():
                outcomes.append(RawLine(f"  {repo_path}: repo path missing, skipped"))
                continue
            outcomes.append(materialize_hooks_codex(repo_path, remove=remove))

    return outcomes


_QA_CHECK_BY_HAND = (
    " To use the skill anyway, copy it by hand as docs/qa-check.md in the Nauro repository "
    "describes."
)
_QA_CHECK_BLOCKERS = {
    QaFindingKind.LINK: "a known skills path is a link or junction",
    QaFindingKind.UNREADABLE: "a known location could not be inspected",
    QaFindingKind.SHARED: "known skills folders overlap",
    QaFindingKind.REGISTRY: "the registry does not reliably name other projects' repositories",
}


def _qa_check_advice(finding: QaFinding, client: QaClient, folder: Path, *, remove: bool) -> str:
    """Word one ``qa-check`` finding: what was left alone, why, and what the user can do."""
    paths = ", ".join(str(path) for path in finding.paths)
    rerun = "move it out of every skills folder and re-run to get Nauro's copy"
    stays = "stays until you move it out of the skills folder"
    if finding.kind is QaFindingKind.IN_USE:
        return f"  preserved {paths} (other projects or uncertain registry evidence)"
    if finding.kind is QaFindingKind.NOT_NAUROS:
        kept = (
            f"  qa-check: left {paths} as it is. It does not match a Nauro install record, "
            "so Nauro does not update or remove it"
        )
        if remove:
            return f"{kept}. It {stays}."
        return f"{kept}, even with --force-overwrite. Keep it, or {rerun}."
    if finding.kind is QaFindingKind.EXISTING_COPY:
        return (
            f"  qa-check: nothing changed for {client.value}. A copy already exists in {paths}, "
            f"and Nauro does not add or update one beside it. Keep it, or {rerun}."
        )
    blocked = f"{client.value}: {_QA_CHECK_BLOCKERS[finding.kind]} ({paths})"
    if remove:
        return (
            f"  qa-check: nothing removed for {blocked}. Nauro left {folder} alone; a copy "
            f"there {stays}."
        )
    return (
        f"  qa-check: nothing changed for {blocked}. Nauro changes qa-check only when every "
        f"known location is a separate plain folder.{_QA_CHECK_BY_HAND}"
    )


def _other_projects_repos(current_project_key: str | None) -> list[Path] | None:
    """Repositories the registry lists for other projects, or None when it cannot name them."""
    keys = _registered_project_keys()
    try:
        others = sorted((keys or set()) - {current_project_key})
        entries = [get_project_entry_v2(key) for key in others]
    except StoreBindingError:
        return None
    paths = [path for entry in entries if entry is not None for path in entry.repo_paths]
    if keys is None or not all(_usable_repo_path(path) for path in paths):
        return None
    return [Path(path) for path in paths]


def _usable_repo_path(path: str) -> bool:
    """Whether a registered path can be inspected and printed: absolute, encodable, no null."""
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return "\0" not in path and Path(path).is_absolute()


_CHECKOUT_MARKERS = (".git", f"{REPO_CONFIG_DIR}/{REPO_CONFIG_FILENAME}")


def _marks_checkout(marker: Path) -> bool:
    """Whether ``marker`` is there, itself not followed; Nauro's own config marks no checkout."""
    try:
        os.lstat(marker)
    except (FileNotFoundError, NotADirectoryError):
        return False
    own = config_file()
    return not (own.exists() and marker.samefile(own))


def _checkout_roots(start: Path) -> list[Path]:
    """The nearest Git work tree and the nearest adopted checkout at or above ``start``.
    Neither is sought in or above the home folder, whose skills folders are the user's own. A
    working directory that is gone has neither; any other failure to look is raised."""
    try:
        here = start.resolve()
    except FileNotFoundError:
        return []
    home = Path.home()
    roots: dict[str, Path] = {}
    for folder in (here, *here.parents):
        if folder.exists() and home.exists() and folder.samefile(home):
            break
        for marker in _CHECKOUT_MARKERS:
            if marker not in roots and _marks_checkout(folder / marker):
                roots[marker] = folder
    return list(roots.values())


def _qa_check_survey(
    project_repos: list[Path], current_project_key: str | None, checkout: Path | None
) -> QaSurvey:
    """Inspect this project's places and, without reading them, the two known folders of every
    other registered repository and of the checkouts around every registered repository and
    ``checkout``. A registry or a checkout that cannot be made out stops the change."""
    others = _other_projects_repos(current_project_key)
    unsure = [] if others is not None else [QaFinding(QaFindingKind.REGISTRY, (registry_file(),))]
    roots: list[Path] = []
    for start in (*project_repos, *(others or []), *([] if checkout is None else [checkout])):
        try:
            roots += _checkout_roots(start)
        except (OSError, RuntimeError) as exc:
            where = Path(getattr(exc, "filename", None) or start)
            unsure.append(QaFinding(QaFindingKind.UNREADABLE, (where,)))
    survey = survey_qa_check_places(project_repos, [*(others or []), *roots])
    return replace(survey, blockers=(*survey.blockers, *dict.fromkeys(unsure)))


def _qa_check_lines(
    survey: QaSurvey | None, client: QaClient, *, remove: bool, clear_user_scope: bool
) -> list[ArtifactOutcome]:
    """Install or remove ``qa-check`` for one client, turning each finding into advice."""
    if survey is None:
        return []
    if remove:
        results = remove_qa_check(survey, client, shared=not clear_user_scope)
    else:
        results = install_qa_check(survey, client)
    folder = survey.folders[client]
    return [
        RawLine(_qa_check_advice(result, client, folder, remove=remove))
        if isinstance(result, QaFinding)
        else result
        for result in results
    ]


def _all_claude_code_lines(
    project_repos: list[Path],
    *,
    remove: bool,
    clear_user_scope: bool,
    with_subagents: bool,
    force_overwrite: bool,
    with_skills: bool,
    with_hooks: bool,
    qa_check: QaSurvey | None,
) -> list[ArtifactOutcome]:
    """Claude Code surface lines for ``setup_all_surfaces``.
    MCP per-repo, user-scope prune on add, global skills, optional subagents, then the per-repo
    advisory hook.
    """
    outcomes: list[ArtifactOutcome] = []
    for repo in project_repos:
        if not repo.is_dir():
            outcomes.append(RawLine(f"  {repo}: repo path missing, skipped"))
            continue
        outcomes.append(_configure_mcp(repo, remove=remove))
    if not remove and _every_repo_mcp_wired(outcomes):
        pruned = _prune_redundant_user_scope_mcp()
        if pruned:
            outcomes.append(pruned)
    outcomes.extend(
        materialize_skills_claude_code(
            remove=remove,
            clear_user_scope=clear_user_scope,
            with_skills=with_skills,
            force_overwrite=force_overwrite,
        )
    )
    outcomes.extend(
        _qa_check_lines(qa_check, QaClient.CLAUDE, remove=remove, clear_user_scope=clear_user_scope)
    )

    if with_subagents:
        outcomes.extend(
            materialize_agents(
                "claude_code",
                remove=remove,
                force_overwrite=force_overwrite,
                clear_user_scope=clear_user_scope,
            )
        )

    if with_hooks or remove:
        for repo in project_repos:
            if not repo.is_dir():
                continue
            outcomes.append(materialize_hooks_claude_code(repo, remove=remove))
    return outcomes


def _all_cursor_lines(
    project_repos: list[Path],
    *,
    remove: bool,
    with_subagents: bool,
    with_skills: bool,
    force_overwrite: bool,
    current_project_key: str | None,
    clear_user_scope_override: bool | None,
) -> list[ArtifactOutcome]:
    """Cursor surface lines for ``setup_all_surfaces``: MCP, skills, and agents per repo."""
    outcomes = cursor_surfaces(
        project_repos,
        remove=remove,
        current_project_key=current_project_key,
        clear_user_scope_override=clear_user_scope_override,
    )
    for repo in project_repos:
        if not repo.is_dir():
            continue
        outcomes.extend(
            materialize_skills_cursor_for_repo(
                repo,
                remove=remove,
                with_skills=with_skills,
                force_overwrite=force_overwrite,
            )
        )
        if with_subagents:
            outcomes.extend(
                materialize_agents_cursor_for_repo(
                    repo,
                    remove=remove,
                    force_overwrite=force_overwrite,
                )
            )
    return outcomes


def _all_codex_lines(
    project_repos: list[Path],
    *,
    remove: bool,
    clear_user_scope: bool,
    with_subagents: bool,
    force_overwrite: bool,
    with_skills: bool,
    with_hooks: bool,
    qa_check: QaSurvey | None,
) -> list[ArtifactOutcome]:
    """Codex surface lines: MCP, skills, optional subagents, then hooks."""
    outcomes: list[ArtifactOutcome] = []
    outcomes.append(_configure_codex(remove=remove, clear_user_scope=clear_user_scope))
    outcomes.extend(
        materialize_skills_codex(
            remove=remove,
            clear_user_scope=clear_user_scope,
            with_skills=with_skills,
            force_overwrite=force_overwrite,
        )
    )
    outcomes.extend(
        _qa_check_lines(qa_check, QaClient.CODEX, remove=remove, clear_user_scope=clear_user_scope)
    )

    if with_subagents:
        outcomes.extend(
            materialize_agents(
                "codex",
                remove=remove,
                force_overwrite=force_overwrite,
                clear_user_scope=clear_user_scope,
            )
        )

    if with_hooks or remove:
        for repo in project_repos:
            if not repo.is_dir():
                continue
            outcomes.append(materialize_hooks_codex(repo, remove=remove))
    return outcomes


def _all_agents_md_lines(
    project_repos: list[Path],
    *,
    remove: bool,
    current_project_key: str | None,
    store_path: Path | None,
) -> list[ArtifactOutcome]:
    """AGENTS.md regen (add) and teardown (remove) lines for ``setup_all_surfaces``.
    On the add path the ``warn_then_regen`` callback appends into the returned list, so
    missing-repo, symlink-refusal and git-hygiene warnings land on stdout in position.
    """
    outcomes: list[ArtifactOutcome] = []
    if not remove and current_project_key is not None and store_path is not None:
        outcomes.extend(
            _regenerated_agents_md_lines(
                current_project_key,
                store_path,
                warn=lambda message: outcomes.append(RawLine(message)),
            )
        )

    # Mirror of the regen above: strip the generated AGENTS.md on teardown so a
    # removed integration leaves no orphaned context file. User content in a
    # ``# Manual`` section is preserved (the file is kept) by the helper.
    if remove:
        for repo in project_repos:
            if not repo.is_dir():
                continue
            try:
                removed_line = remove_generated_agents_md(repo)
                if removed_line:
                    outcomes.append(RawLine(removed_line))
                # Mirror of the add-path bridge write: strip the owned bridge
                # alongside the generated AGENTS.md it imported.
                outcomes.append(remove_claude_bridge(repo))
            except OSError as exc:
                outcomes.append(
                    AgentsMdOutcome(
                        AgentsMdKind.WRITE_FAILED,
                        repo,
                        write_failure=WriteFailure.of(repo / AGENTS_MD, exc),
                    )
                )
    return outcomes


def setup_all_surfaces(
    project_repos: list[Path],
    *,
    remove: bool = False,
    current_project_key: str | None = None,
    store_path: Path | None = None,
    with_subagents: bool = False,
    force_overwrite: bool = False,
    with_skills: bool = False,
    with_hooks: bool = False,
    clear_user_scope_override: bool | None = None,
    qa_checkout: Path | None = None,
) -> list[ArtifactOutcome]:
    """Wire/unwire MCP/skills per ``remove`` for Claude Code, Cursor (on add only when its
    configuration is found), Codex. AGENTS.md regen on add: ``current_project_key``+``store_path``.
    Multi-repo un-adopt passes ``clear_user_scope_override=False``; ``qa_checkout``: qa-check."""
    if not remove and store_path is not None:
        check_guidance_available(store_path)
    wire_cursor = remove or cursor_configuration_found(project_repos)
    clear_user_scope = (
        clear_user_scope_override is not False and _user_scope_safe_to_clear(current_project_key)
        if remove
        else clear_user_scope_override is not False
    )
    # Both clients act on one inspection made before either of them writes.
    qa_check = None
    if with_skills:
        qa_check = _qa_check_survey(project_repos, current_project_key, qa_checkout)

    outcomes: list[ArtifactOutcome] = []
    outcomes.extend(
        _all_claude_code_lines(
            project_repos,
            remove=remove,
            clear_user_scope=clear_user_scope,
            with_subagents=with_subagents,
            force_overwrite=force_overwrite,
            with_skills=with_skills,
            with_hooks=with_hooks,
            qa_check=qa_check,
        )
    )
    if wire_cursor:
        outcomes.extend(
            _all_cursor_lines(
                project_repos,
                remove=remove,
                current_project_key=current_project_key,
                clear_user_scope_override=clear_user_scope_override,
                with_subagents=with_subagents,
                with_skills=with_skills,
                force_overwrite=force_overwrite,
            )
        )
    else:
        outcomes.append(CursorSkippedOutcome())
    outcomes.extend(
        _all_codex_lines(
            project_repos,
            remove=remove,
            clear_user_scope=clear_user_scope,
            with_subagents=with_subagents,
            force_overwrite=force_overwrite,
            with_skills=with_skills,
            with_hooks=with_hooks,
            qa_check=qa_check,
        )
    )
    outcomes.extend(
        _all_agents_md_lines(
            project_repos,
            remove=remove,
            current_project_key=current_project_key,
            store_path=store_path,
        )
    )
    return outcomes


SHIP_TASK_NEEDS_SUBAGENTS_NOTICE = (
    "nauro-ship-task requires the bundled nauro-* workflow agents (and nauro-loop "
    "dispatches that chain); pass `--with-subagents` to install them too."
)

# The bundled Claude Code subagents allow the cloud tools by the fixed name
# `mcp__claude_ai_Nauro__*`. That prefix only resolves when the remote
# connector is named exactly `Nauro`, so surface the requirement whenever
# subagents are installed.
SUBAGENTS_CONNECTOR_NAME_NOTICE = (
    "Claude Code cloud users: name the remote MCP connector exactly `Nauro` so the bundled "
    "@nauro-* subagents' `mcp__claude_ai_Nauro__*` tools resolve."
)
