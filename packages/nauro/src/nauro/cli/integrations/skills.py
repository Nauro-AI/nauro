"""Skill artifact codec for the setup surface."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from nauro.cli.integrations._bundled_files import bundled_file_refusal, retained_backup_name
from nauro.cli.integrations._qa_check import QaClient, QaPlace, QaSurvey, survey_qa_check
from nauro.cli.integrations.claude_config_dir import claude_config_dir, claude_config_dir_override
from nauro.cli.integrations.codex_home import codex_home
from nauro.setup.outcomes import SkillKind, SkillOutcome, WriteFailure
from nauro.store.write_safety import UserSymlinkRefusal

# Cursor has no user-global skills path (its User Rules live in the IDE Settings UI);
# Cursor skills ship per-project.
# SKILL_NAMES always installs; OPT_IN_SKILL_NAMES only when the caller passes with_skills=True.

SKILL_NAMES: tuple[str, ...] = ("nauro-adopt",)
OPT_IN_SKILL_NAMES: tuple[str, ...] = (
    "nauro-ship-task",
    "nauro-context",
    "nauro-loop",
    "nauro-interview",
)


def claude_skill_dir() -> Path:
    return claude_config_dir() / "skills"


def codex_skill_dir() -> Path:
    return Path.home() / ".agents" / "skills"


def legacy_codex_skill_dir() -> Path:
    return codex_home() / "skills"


def survey_qa_check_places(
    project_repos: Sequence[Path], other_projects_repos: Sequence[Path] = ()
) -> QaSurvey:
    """Inspect every folder Claude Code or Codex may read ``qa-check`` from, changing none.
    Nauro installs into the active Claude profile and ``~/.agents/skills``. The former Codex
    folder, each project's folders and the default profiles, used or not, are only read.
    """
    home = Path.home()
    places = [
        QaPlace(QaClient.CLAUDE, claude_skill_dir(), install=True),
        QaPlace(QaClient.CLAUDE, home / ".claude" / "skills", active=False),
        QaPlace(QaClient.CODEX, codex_skill_dir(), install=True),
        QaPlace(QaClient.CODEX, legacy_codex_skill_dir()),
        QaPlace(QaClient.CODEX, home / ".codex" / "skills", active=False),
    ]
    theirs = [(repo, True) for repo in other_projects_repos]
    for repo, other in [*((repo, False) for repo in project_repos), *theirs]:
        for client, root in ((QaClient.CLAUDE, ".claude"), (QaClient.CODEX, ".agents")):
            places.append(QaPlace(client, repo / root / "skills", repo=repo, other_project=other))
    return survey_qa_check(places)


# The legacy ~/.codex/skills copy is moved aside only once its replacement exists.
_REPLACEMENT_IN_PLACE = frozenset(
    {SkillKind.WROTE, SkillKind.UNCHANGED, SkillKind.OVERWROTE, SkillKind.UPDATED}
)


def _install_bundled_skill(
    target: Path,
    bundled: str,
    *,
    force_overwrite: bool,
    repo: Path | None = None,
) -> SkillOutcome:
    try:
        return _install_bundled_skill_io(
            target, bundled, force_overwrite=force_overwrite, repo=repo
        )
    except UnicodeDecodeError:
        return SkillOutcome(SkillKind.PRESERVED_UNDECODABLE, target=target, repo=repo)
    except OSError as exc:
        return _skill_write_failed(target, repo, exc)


def _skill_write_failed(target: Path, repo: Path | None, exc: OSError) -> SkillOutcome:
    return SkillOutcome(
        SkillKind.WRITE_FAILED, target=target, repo=repo, write_failure=WriteFailure.of(target, exc)
    )


def _install_bundled_skill_io(
    target: Path,
    bundled: str,
    *,
    force_overwrite: bool,
    repo: Path | None = None,
) -> SkillOutcome:
    refusal = bundled_file_refusal(target, repo)
    if refusal is not None:
        return SkillOutcome(SkillKind.REFUSED_SYMLINK, target=target, refusal=refusal, repo=repo)

    if target.is_file():
        current = target.read_text(encoding="utf-8")
        if current == bundled:
            return SkillOutcome(SkillKind.UNCHANGED, target=target, repo=repo)
        if force_overwrite:
            target.write_text(bundled, encoding="utf-8")
            return SkillOutcome(SkillKind.OVERWROTE, target=target, repo=repo)
        backup = target.with_name(target.name + ".bak")
        backup_refusal = bundled_file_refusal(backup, repo)
        if backup_refusal is not None:
            return SkillOutcome(
                SkillKind.REFUSED_SYMLINK,
                target=target,
                refusal=backup_refusal,
                repo=repo,
            )
        backup.write_text(current, encoding="utf-8")
        target.write_text(bundled, encoding="utf-8")
        return SkillOutcome(
            SkillKind.UPDATED,
            target=target,
            repo=repo,
            backup_name=backup.name,
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(bundled, encoding="utf-8")
    return SkillOutcome(SkillKind.WROTE, target=target, repo=repo)


def _remove_bundled_skill(
    target: Path,
    bundled: str,
    *,
    stop_above: Path,
    repo: Path | None = None,
) -> SkillOutcome:
    """Unlink ``target`` and prune empty parents, but never above ``stop_above``.
    Without the bound the parent walk could rmdir the surface base (``~/.claude/skills/``,
    ``<repo>/.cursor/rules/``).
    """
    try:
        return _remove_bundled_skill_io(target, bundled, stop_above=stop_above, repo=repo)
    except UnicodeDecodeError:
        return SkillOutcome(SkillKind.PRESERVED_UNDECODABLE, target=target, repo=repo)
    except OSError as exc:
        return _skill_write_failed(target, repo, exc)


def _remove_bundled_skill_io(
    target: Path,
    bundled: str,
    *,
    stop_above: Path,
    repo: Path | None = None,
) -> SkillOutcome:
    refusal = bundled_file_refusal(target, repo)
    if refusal is not None:
        return SkillOutcome(SkillKind.REFUSED_SYMLINK, target=target, refusal=refusal, repo=repo)
    backup_name = retained_backup_name(target)
    if not target.is_file():
        return SkillOutcome(SkillKind.ABSENT, target=target, repo=repo, backup_name=backup_name)
    if target.read_text(encoding="utf-8") != bundled:
        return SkillOutcome(
            SkillKind.PRESERVED_MODIFIED,
            target=target,
            repo=repo,
            backup_name=backup_name,
        )
    target.unlink()
    stop_resolved = stop_above.resolve()
    parent = target.parent
    while parent.is_dir() and not any(parent.iterdir()):
        if parent.resolve() == stop_resolved:
            break
        parent.rmdir()
        parent = parent.parent
    return SkillOutcome(SkillKind.REMOVED, target=target, repo=repo, backup_name=backup_name)


def _migrate_legacy_codex_skill(name: str) -> SkillOutcome | None:
    source = legacy_codex_skill_dir() / name
    try:
        return _migrate_legacy_codex_skill_io(source, name)
    except OSError as exc:
        return SkillOutcome(
            SkillKind.WRITE_FAILED, source=source, write_failure=WriteFailure.of(source, exc)
        )


def _migrate_legacy_codex_skill_io(source: Path, name: str) -> SkillOutcome | None:
    if source.is_symlink():
        return SkillOutcome(
            SkillKind.REFUSED_SYMLINK,
            source=source,
            refusal=UserSymlinkRefusal(source),
        )
    skill_file = source / "SKILL.md"
    if skill_file.is_symlink():
        return SkillOutcome(
            SkillKind.REFUSED_SYMLINK,
            source=source,
            refusal=UserSymlinkRefusal(skill_file),
        )
    if not skill_file.is_file():
        return None

    backup_root = source.parent.parent / "nauro-skill-backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    backup = backup_root / name
    suffix = 1
    while backup.exists() or backup.is_symlink():
        backup = backup_root / f"{name}.{suffix}"
        suffix += 1
    source.rename(backup)
    return SkillOutcome(
        SkillKind.MIGRATED_LEGACY,
        source=source,
        backup_path=backup,
    )


def _resolved_skill_names(with_skills: bool) -> tuple[str, ...]:
    """Return the union of always-installed skills and, with ``with_skills``, the opt-in ones.
    The default installs ``SKILL_NAMES`` only; ``with_skills=True`` adds ``OPT_IN_SKILL_NAMES``.
    """
    return SKILL_NAMES + OPT_IN_SKILL_NAMES if with_skills else SKILL_NAMES


def materialize_skills_claude_code(
    *,
    remove: bool,
    clear_user_scope: bool = True,
    with_skills: bool = False,
    force_overwrite: bool = False,
) -> list[SkillOutcome]:
    """Install or remove the Nauro skills in the active Claude Code profile.
    ``clear_user_scope=False`` preserves the files on the remove path, because other registered
    projects still depend on them. ``with_skills`` extends the set with ``OPT_IN_SKILL_NAMES``.
    """
    from nauro.skills import render_skill

    base = claude_skill_dir()
    if remove and not clear_user_scope:
        label = str(base) if claude_config_dir_override() is not None else "~/.claude/skills"
        return [SkillOutcome(SkillKind.PRESERVED, base_label=label)]

    results: list[SkillOutcome] = []
    for name in _resolved_skill_names(with_skills):
        target = base / name / "SKILL.md"
        bundled = render_skill("claude_code", name)
        if remove:
            results.append(_remove_bundled_skill(target, bundled, stop_above=base))
        else:
            results.append(
                _install_bundled_skill(
                    target,
                    bundled,
                    force_overwrite=force_overwrite,
                )
            )
    return results


def materialize_skills_codex(
    *,
    remove: bool,
    clear_user_scope: bool = True,
    with_skills: bool = False,
    force_overwrite: bool = False,
) -> list[SkillOutcome]:
    """Install or remove the Nauro skills under ``~/.agents/skills/``.
    ``clear_user_scope=False`` preserves the files on the remove path, because other registered
    projects still depend on them. ``with_skills`` extends the set with ``OPT_IN_SKILL_NAMES``.
    """
    from nauro.skills import render_skill

    base = codex_skill_dir()
    if remove and not clear_user_scope:
        return [SkillOutcome(SkillKind.PRESERVED, base_label="~/.agents/skills")]

    results: list[SkillOutcome] = []
    for name in _resolved_skill_names(with_skills):
        target = base / name / "SKILL.md"
        bundled = render_skill("codex", name)
        if remove:
            results.append(_remove_bundled_skill(target, bundled, stop_above=base))
        else:
            installed = _install_bundled_skill(
                target,
                bundled,
                force_overwrite=force_overwrite,
            )
            results.append(installed)
            if installed.kind in _REPLACEMENT_IN_PLACE:
                migrated = _migrate_legacy_codex_skill(name)
                if migrated is not None:
                    results.append(migrated)
    return results


def materialize_skills_cursor_for_repo(
    repo: Path,
    *,
    remove: bool,
    with_skills: bool = False,
    force_overwrite: bool = False,
) -> list[SkillOutcome]:
    """Install or remove Cursor rules under ``<repo>/.cursor/rules/``.

    ``with_skills`` extends the install/remove set with ``OPT_IN_SKILL_NAMES``.
    """
    from nauro.skills import render_skill

    base = repo / ".cursor" / "rules"
    results: list[SkillOutcome] = []
    for name in _resolved_skill_names(with_skills):
        target = base / f"{name}.mdc"
        bundled = render_skill("cursor", name)
        if remove:
            results.append(
                _remove_bundled_skill(
                    target,
                    bundled,
                    stop_above=base,
                    repo=repo,
                )
            )
        else:
            results.append(
                _install_bundled_skill(
                    target,
                    bundled,
                    force_overwrite=force_overwrite,
                    repo=repo,
                )
            )
    return results
