"""Install, inspect and remove the standalone ``qa-check`` skill for Claude Code and Codex.

A copy Nauro did not install is never changed. Every place a client may read the skill from is
inspected before anything is written, and one doubtful place stops every change: a link, a path
that cannot be read, or an install folder that is also a project's or the other client's. Nauro
writes only into an empty folder, the policy file before SKILL.md, and last a record of the
folder's file number and each file's digest. The folder is Nauro's only while it holds exactly
those two files as recorded. A missing file may be the user's deletion, so an incomplete folder
is left alone like any other copy, and a failed write removes only what that run created.
In another registered project, and in the Git work tree and adopted checkout around each
registered repository and the folder a command runs in, only the two known folders are checked,
for a link, an overlap or anything inside under any letter case of the name, and nothing in
them is read, also when a user folder is the same folder.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass, replace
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
    """A skills folder one client may read ``qa-check`` from; Nauro writes where ``install``.
    ``repo`` marks a project's folder, and ``active`` is false for a profile not in use.
    Under ``other_project`` the folder is not a registered one of this project and is not read.
    """

    client: QaClient
    base: Path
    install: bool = False
    repo: Path | None = None
    active: bool = True
    name: str = QA_SKILL_NAME
    other_project: bool = False

    @property
    def shown(self) -> Path:
        return self.base / self.name


class QaFindingKind(Enum):
    LINK = auto()
    UNREADABLE = auto()
    SHARED = auto()
    REGISTRY = auto()
    EXISTING_COPY = auto()
    NOT_NAUROS = auto()
    IN_USE = auto()


@dataclass(frozen=True)
class QaFinding:
    """Why ``qa-check`` was left as it is, the paths that say so and whose places they are."""

    kind: QaFindingKind
    paths: tuple[Path, ...]
    clients: frozenset[QaClient] = frozenset()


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

    @property
    def repo(self) -> tuple[object, ...] | None:
        """The identity of the repository a project's folder lies in, however it is spelled."""
        return None if self.place.repo is None else self.lineage[-4]


@dataclass(frozen=True)
class _Site:
    """One client's install folder and the client's copies in its other known places."""

    shown: Path
    folder: Path
    copy: _Copy
    elsewhere: tuple[_Seen, ...]


@dataclass(frozen=True)
class QaSurvey:
    """The read-only findings every later ``qa-check`` step acts on."""

    folders: dict[QaClient, Path]
    blockers: tuple[QaFinding, ...]
    sites: dict[QaClient, _Site]
    repos: tuple[tuple[object, ...], ...]


class _InstallRecord(BaseModel):
    """What Nauro wrote into a folder: the folder's file number and each file's SHA-256."""

    model_config = ConfigDict(extra="forbid", strict=True)

    folder: int
    files: dict[str, str]


class _NotPlainError(Exception):
    """A known path holds something other than the plain file or folder expected there."""


class _DanglingError(Exception):
    """A link above a known folder leads nowhere, so writing below it would create its target."""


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


def _inspect(folder: Path, bundle: dict[str, bytes] | None) -> _Copy:
    """Classify ``folder``: empty, an install Nauro's record still describes, or anything else.
    Without ``bundle`` nothing inside is read, and whatever is there is anything else.
    """
    try:
        names = _entries(folder)
        if not names:
            return _Copy(_State.EMPTY)
        if bundle is None:
            return _Copy(_State.OTHER)
        files = {rel: _read(folder / rel) for rel in bundle}
        record = _record(_read(folder / RECORD_FILE))
        extra = (names - _KNOWN_ENTRIES) | (_entries(folder / _POLICY_DIR) - {_POLICY_NAME})
    except _NotPlainError:
        return _Copy(_State.OTHER)
    number = os.stat(folder).st_ino
    digests = {rel: _digest(data) for rel, data in files.items() if data is not None}
    described = (
        record is not None
        and not extra
        and number != 0
        and record.folder == number
        and len(digests) == len(bundle)
        and record.files == digests
    )
    return _Copy(_State.MANAGED if described else _State.OTHER, current=files == bundle)


def _known_paths(folder: Path) -> tuple[Path, ...]:
    """The config root, the skills folder, the skill folder and Nauro's entries inside it."""
    inside = (QA_CHECK_SKILL_FILE, _POLICY_DIR, QA_CHECK_POLICY_FILE, RECORD_FILE)
    return (folder.parents[1], folder.parent, folder, *(folder / rel for rel in inside))


def _anchored(place: QaPlace) -> Path:
    """Spell the place's folder under the physical form of what exists above its config root.
    Folders still missing there keep their names; a link that leads nowhere is refused, and so
    is a path with nothing that exists above it.
    """
    above = place.base.parent
    tail = [place.base.name, place.name]
    if above.name not in ("", ".."):
        tail.insert(0, above.name)
        above = above.parent
    while not above.exists():
        if above.is_symlink():
            raise _DanglingError(above)
        if above.name == ".." or above.parent == above:
            raise FileNotFoundError(above)
        tail.insert(0, above.name)
        above = above.parent
    return above.resolve().joinpath(*tail)


def _other_spellings(place: QaPlace, folder: Path) -> list[QaPlace]:
    """Entries beside ``folder`` that spell the skill's name in another case."""
    if place.name != QA_SKILL_NAME:
        return []
    try:
        names = sorted(_entries(folder.parent))
    except _NotPlainError:
        return []
    return [
        replace(place, name=name, install=False)
        for name in names
        if name != QA_SKILL_NAME and name.casefold() == QA_SKILL_NAME
    ]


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


def _overlaps(seen: list[_Seen]) -> list[QaPlace]:
    """Places that are, hold or lie inside an install folder they may not share."""
    places: list[QaPlace] = []
    for target in seen:
        for other in seen:
            if not target.place.install or other is target:
                continue
            same = other.lineage[-1] == target.lineage[-1]
            nested = (
                same or target.lineage[-1] in other.lineage or other.lineage[-1] in target.lineage
            )
            # One client's user folders may be one folder: an override equal to the default.
            alias = same and other.place.client is target.place.client and other.repo is None
            if nested and not alias:
                places += [target.place, other.place]
    return places


def _site(target: _Seen, seen: list[_Seen]) -> _Site:
    """Gather the client's other copies, one per folder; a profile in use wins a shared folder."""
    elsewhere = {
        other.lineage[-1]: other
        for other in sorted(seen, key=lambda other: other.place.active)
        if other.place.client is target.place.client
        and other.lineage[-1] != target.lineage[-1]
        and other.copy.state is not _State.EMPTY
    }
    return _Site(target.place.shown, target.folder, target.copy, tuple(elsewhere.values()))


def survey_qa_check(places: Sequence[QaPlace]) -> QaSurvey:
    """Inspect every known place and change nothing; a doubtful place blocks both clients."""
    bundle = load_qa_check_files()
    pending = list(places)
    seen: list[_Seen] = []
    doubts: dict[QaFindingKind, list[tuple[QaClient, Path]]] = {
        kind: [] for kind in (QaFindingKind.LINK, QaFindingKind.UNREADABLE, QaFindingKind.SHARED)
    }
    located: list[tuple[QaPlace, Path, list[tuple[object, ...]]]] = []
    for place in pending:
        try:
            folder = _anchored(place)
            link = _first_link(folder, place.shown)
            if link is None:
                located.append((place, folder, _lineage(folder)))
                pending += _other_spellings(place, folder)
            else:
                doubts[QaFindingKind.LINK].append((place.client, link))
        except _DanglingError as dangling:
            doubts[QaFindingKind.LINK].append((place.client, dangling.args[0]))
        except (OSError, RuntimeError, ValueError):
            doubts[QaFindingKind.UNREADABLE].append((place.client, place.shown))
    # A user folder that is, or lies inside, a folder that is not to be read is not read either.
    unread = {lineage[-1] for place, _folder, lineage in located if place.other_project}
    for place, folder, lineage in located:
        aliased = place.repo is None and not unread.isdisjoint(lineage)
        try:
            copy = _inspect(folder, None if place.other_project or aliased else bundle)
            seen.append(_Seen(place, folder, lineage, copy))
        except (OSError, RuntimeError, ValueError):
            doubts[QaFindingKind.UNREADABLE].append((place.client, place.shown))
    doubts[QaFindingKind.SHARED] = [(place.client, place.shown) for place in _overlaps(seen)]
    mine = [found for found in seen if found.repo is not None and not found.place.other_project]
    return QaSurvey(
        folders={place.client: place.shown for place in places if place.install},
        blockers=tuple(
            QaFinding(
                kind,
                tuple(dict.fromkeys(path for _client, path in found)),
                frozenset(client for client, _path in found),
            )
            for kind, found in doubts.items()
            if found
        ),
        sites={target.place.client: _site(target, seen) for target in seen if target.place.install},
        repos=tuple(dict.fromkeys(found.repo for found in mine if found.repo is not None)),
    )


def _withdraw(folder: Path) -> None:
    """Remove SKILL.md first, then the policy, the record and the folders they leave empty."""
    for rel in (QA_CHECK_SKILL_FILE, QA_CHECK_POLICY_FILE, RECORD_FILE):
        (folder / rel).unlink(missing_ok=True)
    for emptied in (folder / _POLICY_DIR, folder):
        if _lstat(emptied) is not None:
            emptied.rmdir()


def _place(folder: Path, bundle: dict[str, bytes]) -> None:
    """Write the policy, then SKILL.md, then the record that makes the folder Nauro's.
    A failure removes what this call created, SKILL.md before the policy, and nothing else.
    """
    digests = {rel: _digest(data) for rel, data in bundle.items()}
    made: list[Path] = []
    try:
        for path in (folder, folder / _POLICY_DIR):
            if _lstat(path) is None:
                path.mkdir(parents=True)
                made.append(path)
        for rel, data in bundle.items():
            made.append(folder / rel)
            atomic_write_bytes(folder / rel, data)
        record = _InstallRecord(folder=os.stat(folder).st_ino, files=digests)
        made.append(folder / RECORD_FILE)
        atomic_write_bytes(folder / RECORD_FILE, record.model_dump_json().encode("utf-8"))
    except OSError:
        with contextlib.suppress(OSError):
            for path in reversed(made):
                if path.is_dir():
                    path.rmdir()
                else:
                    path.unlink(missing_ok=True)
        raise


def _failed(site: _Site, exc: OSError) -> SkillOutcome:
    failure = WriteFailure.of(site.shown, exc)
    return SkillOutcome(SkillKind.WRITE_FAILED, target=site.shown, write_failure=failure)


def install_qa_check(survey: QaSurvey, client: QaClient) -> list[SkillOutcome | QaFinding]:
    """Install or refresh Nauro's copy for ``client``, or report why nothing was changed."""
    if survey.blockers:
        return list(survey.blockers)
    site = survey.sites[client]
    if site.elsewhere:
        paths = tuple(other.place.shown for other in site.elsewhere)
        return [QaFinding(QaFindingKind.EXISTING_COPY, paths)]
    if site.copy.state is _State.OTHER:
        return [QaFinding(QaFindingKind.NOT_NAUROS, (site.shown,))]
    bundle = load_qa_check_files()
    if site.copy.current:
        return [SkillOutcome(SkillKind.UNCHANGED, target=site.shown / rel) for rel in bundle]
    try:
        if site.copy.state is _State.MANAGED:
            _withdraw(site.folder)
        _place(site.folder, bundle)
    except OSError as exc:
        return [_failed(site, exc)]
    return [SkillOutcome(SkillKind.WROTE, target=site.shown / rel) for rel in bundle]


def remove_qa_check(
    survey: QaSurvey, client: QaClient, *, shared: bool
) -> list[SkillOutcome | QaFinding]:
    """Remove Nauro's complete copy for ``client`` unless ``shared``, or report why it was left."""
    site = survey.sites.get(client)
    if site is None or (survey.blockers and site.copy.state is not _State.EMPTY):
        return list(survey.blockers)
    if site.copy.state is _State.EMPTY:
        return [SkillOutcome(SkillKind.ABSENT, target=site.shown / QA_CHECK_SKILL_FILE)]
    if site.copy.state is _State.OTHER:
        return [QaFinding(QaFindingKind.NOT_NAUROS, (site.shown,))]
    if shared:
        return [QaFinding(QaFindingKind.IN_USE, (site.shown,))]
    try:
        _withdraw(site.folder)
    except OSError as exc:
        return [_failed(site, exc)]
    removed = (QA_CHECK_SKILL_FILE, QA_CHECK_POLICY_FILE)
    return [SkillOutcome(SkillKind.REMOVED, target=site.shown / rel) for rel in removed]


def qa_check_standing(survey: QaSurvey, client: QaClient, *, opted_in: bool) -> QaStanding:
    """Judge what a session of ``client`` finds in each registered repository.
    A copy in a profile not in use counts for nothing, and one Nauro did not install counts
    only once ``opted_in``. Every repository must find exactly one copy.
    """
    if any(client in blocker.clients for blocker in survey.blockers):
        return QaStanding.LEFT_ALONE if opted_in else QaStanding.ABSENT
    site = survey.sites[client]
    mine = site.copy.state is _State.MANAGED
    if not (opted_in or mine):
        return QaStanding.ABSENT
    own = [] if site.copy.state is _State.EMPTY else [site.copy]
    user = own + [o.copy for o in site.elsewhere if o.repo is None and o.place.active]
    views = [
        user + [o.copy for o in site.elsewhere if o.repo == repo] for repo in survey.repos
    ] or [user]
    if not any(views):
        return QaStanding.LEFT_ALONE if site.elsewhere else QaStanding.ABSENT
    if any(len(view) != 1 for view in views):
        return QaStanding.LEFT_ALONE
    if all(view[0].current for view in views):
        return QaStanding.CURRENT
    return QaStanding.OUTDATED if mine else QaStanding.LEFT_ALONE
