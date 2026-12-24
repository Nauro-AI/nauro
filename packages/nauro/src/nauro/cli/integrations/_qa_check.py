"""Install, inspect and remove the standalone ``qa-check`` skill for Claude Code and Codex.

A copy Nauro did not install is never changed. Every place a client may read the skill from is
inspected before anything is written, and one doubtful place stops every change: a link, a path
that cannot be read, or an install folder that is also a project's or the other client's. Nauro
writes only into an empty folder and leaves a record there: the folder's file number and each
file's digest. The folder is Nauro's while that record still describes it, so a copy of the
folder is not. The policy file is written before SKILL.md and removed after it, so no client
finds the skill without its explicit-invocation policy.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from nauro.setup.outcomes import SkillKind, SkillOutcome, WriteFailure
from nauro.skills import QA_CHECK_POLICY_FILE, QA_CHECK_SKILL_FILE, load_qa_check_files
from nauro.store._atomic import atomic_write_bytes

QA_SKILL_NAME = "qa-check"
RECORD_FILE = ".nauro-install.json"
_POLICY_DIR, _POLICY_NAME = QA_CHECK_POLICY_FILE.split("/")
_KNOWN_ENTRIES = frozenset({QA_CHECK_SKILL_FILE, _POLICY_DIR, RECORD_FILE})


class QaClient(Enum):
    CLAUDE = "Claude Code"
    CODEX = "Codex"


@dataclass(frozen=True)
class QaPlace:
    """A skills folder one client may read ``qa-check`` from; Nauro writes where ``install``."""

    client: QaClient
    base: Path
    install: bool = False
    project: bool = False

    @property
    def shown(self) -> Path:
        return self.base / QA_SKILL_NAME


class QaFindingKind(Enum):
    LINK = auto()
    UNREADABLE = auto()
    SHARED = auto()
    EXISTING_COPY = auto()
    NOT_NAUROS = auto()


@dataclass(frozen=True)
class QaFinding:
    """Why ``qa-check`` was left as it is, with the paths that say so."""

    kind: QaFindingKind
    paths: tuple[Path, ...]


class QaStanding(Enum):
    """What status counts for one client; ``LEFT_ALONE`` is a layout Nauro does not change."""

    ABSENT = auto()
    CURRENT = auto()
    OUTDATED = auto()
    LEFT_ALONE = auto()


class _State(Enum):
    EMPTY = auto()
    MANAGED = auto()
    OTHER = auto()


@dataclass(frozen=True)
class _Copy:
    """What one folder holds: whose it is, and whether it is the complete packaged skill."""

    state: _State
    current: bool = False


@dataclass(frozen=True)
class _Seen:
    place: QaPlace
    folder: Path
    lineage: list[tuple[object, ...]]
    copy: _Copy


@dataclass(frozen=True)
class _Site:
    """One client's install folder and the client's copies in its other known places."""

    shown: Path
    folder: Path
    copy: _Copy
    elsewhere: tuple[tuple[Path, _Copy], ...]


@dataclass(frozen=True)
class QaSurvey:
    """The read-only findings every later ``qa-check`` step acts on."""

    folders: dict[QaClient, Path]
    blockers: tuple[QaFinding, ...]
    sites: dict[QaClient, _Site]


class _InstallRecord(BaseModel):
    """What Nauro wrote into a folder: the folder's file number and each file's SHA-256."""

    model_config = ConfigDict(extra="forbid", strict=True)

    folder: int
    files: dict[str, str]


class _NotPlainError(Exception):
    """A known path holds something other than the plain file or folder expected there."""


def _lstat(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None


def _is_link(found: os.stat_result) -> bool:
    reparse = getattr(found, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    return stat.S_ISLNK(found.st_mode) or bool(reparse)


def _read(path: Path) -> bytes | None:
    found = _lstat(path)
    if found is None:
        return None
    if not stat.S_ISREG(found.st_mode):
        raise _NotPlainError
    return path.read_bytes()


def _entries(path: Path) -> set[str]:
    found = _lstat(path)
    if found is None:
        return set()
    if not stat.S_ISDIR(found.st_mode):
        raise _NotPlainError
    return set(os.listdir(path))


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _record(raw: bytes | None) -> _InstallRecord | None:
    try:
        return None if raw is None else _InstallRecord.model_validate_json(raw)
    except ValidationError:
        return None


def _inspect(folder: Path, bundle: dict[str, bytes]) -> _Copy:
    """Classify ``folder``: empty, an install Nauro's record still describes, or anything else."""
    try:
        names = _entries(folder)
        if not names:
            return _Copy(_State.EMPTY)
        files = {rel: _read(folder / rel) for rel in bundle}
        record = _record(_read(folder / RECORD_FILE))
        extra = (names - _KNOWN_ENTRIES) | (_entries(folder / _POLICY_DIR) - {_POLICY_NAME})
    except _NotPlainError:
        return _Copy(_State.OTHER)
    number = os.stat(folder).st_ino
    described = (
        record is not None
        and not extra
        and number != 0
        and record.folder == number
        and all(
            data is None or record.files.get(rel) == _digest(data) for rel, data in files.items()
        )
        # Nauro never leaves SKILL.md without its policy, so that pair is someone's edit.
        and not (files[QA_CHECK_SKILL_FILE] is not None and files[QA_CHECK_POLICY_FILE] is None)
    )
    return _Copy(_State.MANAGED if described else _State.OTHER, current=files == bundle)


def _known_paths(folder: Path) -> tuple[Path, ...]:
    """The config root, the skills folder, the skill folder and Nauro's entries inside it."""
    inside = (QA_CHECK_SKILL_FILE, _POLICY_DIR, QA_CHECK_POLICY_FILE, RECORD_FILE)
    return (folder.parents[1], folder.parent, folder, *(folder / rel for rel in inside))


def _anchored(place: QaPlace) -> Path:
    """Spell the place's folder under the physical parent of its config root."""
    root = place.base.parent
    if root.name in ("", ".."):
        root = root.resolve()
    return root.parent.resolve() / root.name / place.base.name / QA_SKILL_NAME


def _first_link(folder: Path, shown: Path) -> Path | None:
    """The highest known path that is a link or junction, as the caller spells it."""
    for path, spelled in zip(_known_paths(folder), _known_paths(shown), strict=True):
        found = _lstat(path)
        if found is not None and _is_link(found):
            return spelled
    return None


def _lineage(folder: Path) -> list[tuple[object, ...]]:
    """Identify each ancestor and then ``folder`` by file number where one exists.
    Below the last one that exists, the names still missing identify it, compared without case.
    """
    ids: list[tuple[object, ...]] = []
    identity: tuple[object, ...] = ()
    for path in reversed((folder, *folder.parents)):
        try:
            found = os.stat(path)
            identity = (found.st_dev, found.st_ino)
        except (FileNotFoundError, NotADirectoryError):
            identity = (*identity, (path.name or path.anchor).casefold())
        ids.append(identity)
    return ids


def _overlaps(seen: list[_Seen]) -> tuple[Path, ...]:
    """Folders that are, hold or lie inside an install folder they may not share."""
    paths: list[Path] = []
    for target in seen:
        for other in seen:
            if not target.place.install or other is target:
                continue
            same = other.lineage[-1] == target.lineage[-1]
            nested = (
                same or target.lineage[-1] in other.lineage or other.lineage[-1] in target.lineage
            )
            # One client's user folders may be one folder: an override equal to the default.
            alias = same and other.place.client is target.place.client and not other.place.project
            if nested and not alias:
                paths += [target.place.shown, other.place.shown]
    return tuple(dict.fromkeys(paths))


def _site(target: _Seen, seen: list[_Seen]) -> _Site:
    elsewhere = {
        other.lineage[-1]: (other.place.shown, other.copy)
        for other in seen
        if other.place.client is target.place.client
        and other.lineage[-1] != target.lineage[-1]
        and other.copy.state is not _State.EMPTY
    }
    return _Site(target.place.shown, target.folder, target.copy, tuple(elsewhere.values()))


def survey_qa_check(places: Sequence[QaPlace]) -> QaSurvey:
    """Inspect every known place and change nothing; a doubtful place blocks both clients."""
    bundle = load_qa_check_files()
    seen: list[_Seen] = []
    links: list[Path] = []
    unreadable: list[Path] = []
    for place in places:
        try:
            folder = _anchored(place)
            link = _first_link(folder, place.shown)
            if link is None:
                seen.append(_Seen(place, folder, _lineage(folder), _inspect(folder, bundle)))
            else:
                links.append(link)
        except (OSError, RuntimeError):
            unreadable.append(place.shown)
    found = {
        QaFindingKind.LINK: tuple(dict.fromkeys(links)),
        QaFindingKind.UNREADABLE: tuple(dict.fromkeys(unreadable)),
        QaFindingKind.SHARED: _overlaps(seen),
    }
    return QaSurvey(
        folders={place.client: place.shown for place in places if place.install},
        blockers=tuple(QaFinding(kind, paths) for kind, paths in found.items() if paths),
        sites={target.place.client: _site(target, seen) for target in seen if target.place.install},
    )


def _clear(folder: Path) -> list[str]:
    """Remove Nauro's two files, SKILL.md first, and return the ones that were there."""
    removed: list[str] = []
    for rel in (QA_CHECK_SKILL_FILE, QA_CHECK_POLICY_FILE):
        try:
            (folder / rel).unlink()
            removed.append(rel)
        except FileNotFoundError:
            continue
    if _lstat(folder / _POLICY_DIR) is not None:
        (folder / _POLICY_DIR).rmdir()
    return removed


def _fill(folder: Path, bundle: dict[str, bytes]) -> None:
    """Write the record, then the policy, then SKILL.md, so the skill appears last."""
    folder.mkdir(parents=True, exist_ok=True)
    digests = {rel: _digest(data) for rel, data in bundle.items()}
    record = _InstallRecord(folder=os.stat(folder).st_ino, files=digests)
    atomic_write_bytes(folder / RECORD_FILE, record.model_dump_json().encode("utf-8"))
    for rel, data in bundle.items():
        atomic_write_bytes(folder / rel, data)


def _failed(site: _Site, exc: OSError) -> SkillOutcome:
    failure = WriteFailure.of(site.shown, exc)
    return SkillOutcome(SkillKind.WRITE_FAILED, target=site.shown, write_failure=failure)


def install_qa_check(survey: QaSurvey, client: QaClient) -> list[SkillOutcome | QaFinding]:
    """Install or refresh Nauro's copy for ``client``, or report why nothing was changed."""
    if survey.blockers:
        return list(survey.blockers)
    site = survey.sites[client]
    if site.elsewhere:
        return [QaFinding(QaFindingKind.EXISTING_COPY, tuple(path for path, _ in site.elsewhere))]
    if site.copy.state is _State.OTHER:
        return [QaFinding(QaFindingKind.NOT_NAUROS, (site.shown,))]
    bundle = load_qa_check_files()
    if site.copy.current:
        return [SkillOutcome(SkillKind.UNCHANGED, target=site.shown / rel) for rel in bundle]
    try:
        _clear(site.folder)
        _fill(site.folder, bundle)
    except OSError as exc:
        return [_failed(site, exc)]
    return [SkillOutcome(SkillKind.WROTE, target=site.shown / rel) for rel in bundle]


def remove_qa_check(survey: QaSurvey, client: QaClient) -> list[SkillOutcome | QaFinding]:
    """Remove Nauro's unmodified copy for ``client``, or report why it was left."""
    if survey.blockers:
        return list(survey.blockers)
    site = survey.sites[client]
    if site.copy.state is _State.OTHER:
        return [QaFinding(QaFindingKind.NOT_NAUROS, (site.shown,))]
    removed: list[str] = []
    try:
        if site.copy.state is _State.MANAGED:
            removed = _clear(site.folder)
            (site.folder / RECORD_FILE).unlink()
            site.folder.rmdir()
    except OSError as exc:
        return [_failed(site, exc)]
    if not removed:
        return [SkillOutcome(SkillKind.ABSENT, target=site.shown / QA_CHECK_SKILL_FILE)]
    return [SkillOutcome(SkillKind.REMOVED, target=site.shown / rel) for rel in removed]


def qa_check_standing(survey: QaSurvey, client: QaClient, *, opted_in: bool) -> QaStanding:
    """Judge ``client`` for status; a copy Nauro did not install counts only once ``opted_in``."""
    if survey.blockers:
        return QaStanding.LEFT_ALONE if opted_in else QaStanding.ABSENT
    site = survey.sites[client]
    copies = [site.copy, *(copy for _, copy in site.elsewhere)]
    copies = [copy for copy in copies if copy.state is not _State.EMPTY]
    mine = site.copy.state is _State.MANAGED
    if not copies or not (opted_in or mine):
        return QaStanding.ABSENT
    if len(copies) > 1:
        return QaStanding.LEFT_ALONE
    if copies[0].current:
        return QaStanding.CURRENT
    return QaStanding.OUTDATED if mine else QaStanding.LEFT_ALONE
