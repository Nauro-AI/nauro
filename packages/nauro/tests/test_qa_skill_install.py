"""``qa-check`` ships as the standalone skill and installs only where that is safe.

The install tests drive ``nauro adopt`` and ``nauro setup all`` against a throwaway home and
compare every ``qa-check`` entry on disk, links included, before and after each command.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from nauro.agents import AGENT_NAMES
from nauro.cli._setup_options import FORCE_OVERWRITE_OPTION, WITH_SKILLS_OPTION
from nauro.cli.integrations import _qa_check, skills
from nauro.cli.integrations._qa_check import QaClient, QaFindingKind, QaPlace
from nauro.cli.integrations.skills import OPT_IN_SKILL_NAMES
from nauro.cli.main import app
from nauro.skills import load_qa_check_files
from nauro.store.home import registry_file
from nauro.store.registry import register_project_v2
from nauro.templates.scaffolds import scaffold_project_store
from tests._ansi import strip_ansi
from tests.conftest import git_init

pytestmark = pytest.mark.skipif(
    os.name == "nt", reason="env-based home redirection and symlink fixtures"
)

runner = CliRunner()

ROOT = Path(__file__).resolve().parents[3]
STANDALONE = ROOT / "skills" / "qa-check"
PACKAGED = ROOT / "packages" / "nauro" / "src" / "nauro" / "skills" / "qa-check"
SYNC_COMMAND = (
    "rm -rf packages/nauro/src/nauro/skills/qa-check && "
    "cp -R skills/qa-check packages/nauro/src/nauro/skills/qa-check"
)
BOTH = ("SKILL.md", "agents/openai.yaml")


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


BUNDLE = tree(STANDALONE)


# ── distribution ────────────────────────────────────────────────────────────


def test_packaged_copy_matches_the_standalone_skill():
    assert set(BUNDLE) == set(BOTH)
    assert tree(PACKAGED) == BUNDLE, f"the packaged copy drifted; run: {SYNC_COMMAND}"
    assert load_qa_check_files() == BUNDLE
    assert SYNC_COMMAND in (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")


def test_the_skill_keeps_its_explicit_invocation_controls():
    assert b"\ndisable-model-invocation: true\n" in BUNDLE["SKILL.md"]
    assert b"\n  allow_implicit_invocation: false\n" in BUNDLE["agents/openai.yaml"]


def test_wheel_and_sdist_carry_exactly_the_two_files(tmp_path):
    def build(source: Path, target: str, out: Path) -> Path:
        command = [sys.executable, "-m", "hatchling", "build", "-t", target, "-d", str(out)]
        subprocess.run(command, cwd=source, check=True, capture_output=True)
        return next(out.iterdir())

    def packaged_skill(wheel: Path) -> dict[str, bytes]:
        with zipfile.ZipFile(wheel) as archive:
            assert not [name for name in archive.namelist() if "youre-absolutely" in name]
            prefix = "nauro/skills/qa-check/"
            return {
                name.removeprefix(prefix): archive.read(name)
                for name in archive.namelist()
                if name.startswith(prefix)
            }

    source = ROOT / "packages" / "nauro"
    assert packaged_skill(build(source, "wheel", tmp_path / "wheel")) == BUNDLE
    with tarfile.open(build(source, "sdist", tmp_path / "sdist")) as archive:
        archive.extractall(tmp_path / "unpacked", filter="data")
    unpacked = next((tmp_path / "unpacked").iterdir())
    assert packaged_skill(build(unpacked, "wheel", tmp_path / "rebuilt")) == BUNDLE


# ── install, rerun, status, removal ─────────────────────────────────────────

RECORD = ".nauro-install.json"
POLICY = "agents/openai.yaml"
INSTALL = ["setup", "all", "--with-skills"]
REMOVE = ["setup", "all", "--remove"]
LEFT_ALONE = (
    "run 'nauro setup all --with-skills'; it will explain which qa-check copies it leaves unchanged"
)
STAYS = "stays until you move it out of the skills folder."
COMPLETE = "run 'nauro setup all --with-skills'"


def run(*args: str):
    return runner.invoke(app, list(args))


def qa_lines(result) -> list[str]:
    return [line for line in result.output.splitlines() if "qa-check" in line]


def skills_rows(status) -> list[str]:
    """The Skills row and every line below it, up to the Workflow row."""
    assert status.exit_code == 0, status.output
    lines = status.stdout.splitlines()
    labels = [line[:16] for line in lines]
    start, end = labels.index("  Skills        "), labels.index("  Workflow      ")
    assert labels[start - 1] == "  Codex hooks   "
    assert labels[end + 1] == "  AGENTS.md     "
    return lines[start:end]


def qa_tree(root: Path) -> dict[str, object]:
    """Every entry at or below a folder named like ``qa-check``, with links kept as links."""
    found: dict[str, object] = {}
    for current, folders, files in os.walk(root):
        for name in (*folders, *files):
            path = Path(current, name)
            rel = path.relative_to(root)
            if not any(part.casefold() == "qa-check" for part in rel.parts):
                continue
            if path.is_symlink():
                found[rel.as_posix()] = ("link", os.readlink(path))
            else:
                found[rel.as_posix()] = "folder" if path.is_dir() else path.read_bytes()
    return found


def installed(folder: Path) -> bool:
    files = tree(folder)
    return files.pop(RECORD, None) is not None and files == BUNDLE


def policy_comes_first(folder: Path) -> bool:
    return (folder / POLICY).exists() or not (folder / "SKILL.md").exists()


def no_backups(root: Path) -> bool:
    return not [path for path in root.rglob("*") if "backup" in path.name.casefold()]


def write_recorded(folder: Path, files: dict[str, bytes], recorded: dict[str, bytes]) -> None:
    """Lay down ``files`` with the record a Nauro install of ``recorded`` leaves."""
    folder.mkdir(parents=True)
    for rel, data in files.items():
        (folder / rel).parent.mkdir(exist_ok=True)
        (folder / rel).write_bytes(data)
    digests = {rel: hashlib.sha256(data).hexdigest() for rel, data in recorded.items()}
    record = {"folder": os.stat(folder).st_ino, "files": digests}
    (folder / RECORD).write_text(json.dumps(record), encoding="utf-8")


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


@pytest.fixture
def repo(tmp_path, monkeypatch, home) -> Path:
    """A git repository adopted without any opt-in flag."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git_init(repo)
    monkeypatch.chdir(repo)
    assert run("adopt", "--name", "demo").exit_code == 0
    return repo


@pytest.fixture
def dests(home) -> tuple[Path, Path]:
    """Where Nauro installs for Claude Code and for Codex."""
    return home / ".claude" / "skills" / "qa-check", home / ".agents" / "skills" / "qa-check"


@pytest.mark.parametrize(
    ("install", "remove"),
    [(["adopt", "--with-skills"], ["adopt", "--remove", "--yes"]), (INSTALL, REMOVE)],
    ids=["adopt", "setup-all"],
)
def test_opt_in_installs_reruns_counts_and_removes(install, remove, tmp_path, home, repo, dests):
    (home / ".cursor").mkdir()
    assert qa_tree(tmp_path) == {}

    first = run(*install)

    assert first.exit_code == 0, first.output
    for folder in dests:
        assert installed(folder)
        assert b"\ndisable-model-invocation: true\n" in (folder / "SKILL.md").read_bytes()
        assert b"\n  allow_implicit_invocation: false\n" in (folder / POLICY).read_bytes()
        wrote = [line for line in qa_lines(first) if str(folder) in line]
        assert wrote == [f"  wrote {folder / POLICY}", f"  wrote {folder / 'SKILL.md'}"]
    assert all(".cursor" not in entry for entry in qa_tree(tmp_path))
    assert set(qa_tree(tmp_path)) == {
        f"home/{base}/skills/qa-check{entry}"
        for base in (".claude", ".agents")
        for entry in ("", "/SKILL.md", "/agents", f"/{POLICY}", f"/{RECORD}")
    }

    before = qa_tree(tmp_path)
    again = run(*install)
    assert [line.split()[0] for line in qa_lines(again)] == ["unchanged"] * 4
    assert qa_tree(tmp_path) == before

    assert "  Skills        active (Claude 6/6; Cursor 5/5; Codex 6/6)" in run("status").output
    opt_in = json.loads(run("status", "--json", "--no-probe").stdout)["skills"]["opt_in"]
    full = len(OPT_IN_SKILL_NAMES)
    assert opt_in["cursor"] == {"present": full, "current": full, "expected": full}
    assert opt_in["claude"] == opt_in["codex"] == dict.fromkeys(opt_in["cursor"], full + 1)

    removed = run(*remove)
    assert removed.exit_code == 0, removed.output
    assert [line.split()[0] for line in qa_lines(removed)] == ["removed"] * 4
    assert qa_tree(tmp_path) == {}


@pytest.mark.parametrize(
    "args",
    [
        ["setup", "all"],
        ["setup", "all", "--with-subagents"],
        ["adopt", "--with-subagents"],
        ["setup", "claude-code"],
        ["setup", "codex"],
        ["setup", "claude-code", "--remove"],
        ["setup", "codex", "--remove"],
    ],
    ids=" ".join,
)
def test_commands_without_the_opt_in_leave_qa_check_alone(args, tmp_path, repo):
    assert run(*args).exit_code == 0
    assert qa_tree(tmp_path) == {}

    assert run(*INSTALL).exit_code == 0
    before = qa_tree(tmp_path)
    result = run(*args)

    assert result.exit_code == 0, result.output
    assert qa_lines(result) == []
    assert qa_tree(tmp_path) == before


def test_removal_waits_for_the_last_project(tmp_path, monkeypatch, repo, dests):
    other = tmp_path / "other"
    other.mkdir()
    git_init(other)
    assert run(*INSTALL).exit_code == 0
    monkeypatch.chdir(other)
    assert run("adopt", "--name", "second", "--with-skills").exit_code == 0
    before = qa_tree(tmp_path)

    kept = run("adopt", "--remove", "--yes")

    assert kept.exit_code == 0, kept.output
    assert qa_lines(kept) == [
        f"  preserved {folder} (other projects or uncertain registry evidence)" for folder in dests
    ]
    assert qa_tree(tmp_path) == before

    monkeypatch.chdir(repo)
    assert run("adopt", "--remove", "--yes").exit_code == 0
    assert qa_tree(tmp_path) == {}


def test_shared_removal_claims_nothing_about_a_copy_nauro_does_not_manage(
    tmp_path, monkeypatch, repo, dests
):
    other = tmp_path / "other"
    other.mkdir()
    git_init(other)
    monkeypatch.chdir(other)
    assert run("adopt", "--name", "second").exit_code == 0
    shutil.copytree(STANDALONE, dests[0])
    before = qa_tree(tmp_path)

    result = run("adopt", "--remove", "--yes")

    assert result.exit_code == 0, result.output
    assert qa_lines(result) == [
        f"  qa-check: left {dests[0]} as it is. It does not match a Nauro install record, "
        f"so Nauro does not update or remove it. It {STAYS}",
        f"  no skill at {dests[1] / 'SKILL.md'}",
    ]
    assert qa_tree(tmp_path) == before


# ── copies Nauro must not change ────────────────────────────────────────────


def _without_record(folder: Path) -> None:
    (folder / RECORD).unlink()


def _edited(folder: Path) -> None:
    (folder / "SKILL.md").write_bytes(BUNDLE["SKILL.md"] + b"\nMy own step.\n")


def _with_extra_file(folder: Path) -> None:
    (folder / "notes.md").write_text("mine\n", encoding="utf-8")


def _damaged_record(folder: Path) -> None:
    (folder / RECORD).write_text("{", encoding="utf-8")


def _foreign_record(folder: Path) -> None:
    (folder / RECORD).write_text('{"owner": "another tool"}', encoding="utf-8")


def _policy_deleted(folder: Path) -> None:
    (folder / POLICY).unlink()


def _policy_changed(folder: Path) -> None:
    (folder / POLICY).write_text("policy:\n  allow_implicit_invocation: true\n", encoding="utf-8")


def _copied_folder(folder: Path) -> None:
    copy = folder.with_name("copied")
    shutil.copytree(folder, copy)
    shutil.rmtree(folder)
    copy.rename(folder)


def _skill_file_only(folder: Path) -> None:
    shutil.rmtree(folder)
    folder.mkdir()
    (folder / "SKILL.md").write_bytes(BUNDLE["SKILL.md"])


def _skill_deleted(folder: Path) -> None:
    (folder / "SKILL.md").unlink()


def _only_the_record_left(folder: Path) -> None:
    shutil.rmtree(folder / "agents")
    (folder / "SKILL.md").unlink()


def _record_names_another_file(folder: Path) -> None:
    record = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    record["files"]["notes.md"] = "0" * 64
    (folder / RECORD).write_text(json.dumps(record), encoding="utf-8")


def _record_omits_the_policy(folder: Path) -> None:
    record = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    del record["files"][POLICY]
    (folder / RECORD).write_text(json.dumps(record), encoding="utf-8")


# These leave both files as packaged, so status still counts one complete skill.
COMPLETE_SKILLS = (
    _without_record,
    _with_extra_file,
    _damaged_record,
    _foreign_record,
    _copied_folder,
    _record_names_another_file,
    _record_omits_the_policy,
)


@pytest.mark.parametrize(
    "change",
    [
        _without_record,
        _edited,
        _with_extra_file,
        _damaged_record,
        _foreign_record,
        _policy_deleted,
        _policy_changed,
        _copied_folder,
        _skill_file_only,
        _skill_deleted,
        _only_the_record_left,
        _record_names_another_file,
        _record_omits_the_policy,
    ],
    ids=lambda change: change.__name__.strip("_"),
)
def test_a_copy_nauro_cannot_vouch_for_is_never_changed(change, tmp_path, repo, dests):
    assert run(*INSTALL).exit_code == 0
    for folder in dests:
        change(folder)
    before = qa_tree(tmp_path)

    forced = run(*INSTALL, "--force-overwrite")

    assert forced.exit_code == 0, forced.output
    assert qa_tree(tmp_path) == before
    assert len(qa_lines(forced)) == 2
    for folder, line in zip(dests, qa_lines(forced), strict=True):
        assert line.startswith(f"  qa-check: left {folder} as it is. ")
        assert line.endswith(
            "even with --force-overwrite. Keep it, or move it out of every skills folder "
            "and re-run to get Nauro's copy."
        )

    status = run("status", "--no-probe").output
    if change in COMPLETE_SKILLS:
        assert "  Skills        active (Claude 6/6; Codex 6/6)" in status
        assert "qa-check files" not in status
    else:
        assert (
            f"  Skills        partial (Claude 5/6; Codex 5/6) - {LEFT_ALONE}\n"
            "    qa-check files    Claude Code: not confirmed | Codex: not confirmed\n"
        ) in status

    removed = run(*REMOVE)

    assert removed.exit_code == 0, removed.output
    assert qa_tree(tmp_path) == before
    assert qa_lines(removed) == [
        f"  qa-check: left {folder} as it is. It does not match a Nauro install record, "
        f"so Nauro does not update or remove it. It {STAYS}"
        for folder in dests
    ]


def test_a_copy_of_nauros_folder_in_another_place_is_not_nauros(tmp_path, repo, dests):
    assert run(*INSTALL).exit_code == 0
    shutil.rmtree(dests[1])
    shutil.copytree(dests[0], dests[1])
    kept = tree(dests[1])

    forced = run(*INSTALL, "--force-overwrite")

    assert [line.split()[0] for line in qa_lines(forced)] == ["unchanged", "unchanged", "qa-check:"]
    assert f"  qa-check: left {dests[1]} as it is. " in forced.output
    assert run(*REMOVE).exit_code == 0
    assert not dests[0].exists()
    assert tree(dests[1]) == kept


OLDER = {rel: b"older\n" + data for rel, data in BUNDLE.items()}


def test_an_unmodified_older_nauro_install_is_refreshed_and_removed(tmp_path, repo, dests):
    for folder in dests:
        write_recorded(folder, OLDER, OLDER)
    status = run("status", "--no-probe").output
    assert "  Skills        BROKEN - " in status
    assert (
        "differ from this release; run 'nauro setup all --with-skills'\n"
        "    qa-check files    Claude Code: managed copy differs | Codex: managed copy differs\n"
    ) in status

    result = run(*INSTALL)

    assert result.exit_code == 0, result.output
    assert [line.split()[0] for line in qa_lines(result)] == ["wrote"] * 4
    assert all(installed(folder) for folder in dests)

    shutil.rmtree(dests[0])
    write_recorded(dests[0], OLDER, OLDER)
    assert run(*REMOVE).exit_code == 0
    assert qa_tree(tmp_path) == {}


@pytest.mark.parametrize(
    ("where", "blocked", "env"),
    [
        ("repo/.claude/skills/qa-check", 0, {}),
        ("repo/.agents/skills/qa-check", 1, {}),
        ("home/.codex/skills/qa-check", 1, {}),
        ("home/codex-profile/skills/qa-check", 1, {"CODEX_HOME": "home/codex-profile"}),
        ("home/.claude/skills/qa-check", 0, {"CLAUDE_CONFIG_DIR": "home/claude-profile"}),
    ],
    ids=[
        "project-claude",
        "project-codex",
        "former-codex",
        "former-codex-profile",
        "default-claude",
    ],
)
def test_an_existing_copy_blocks_a_second_one_for_that_client(
    where, blocked, env, tmp_path, monkeypatch, home, repo
):
    for name, value in env.items():
        monkeypatch.setenv(name, str(tmp_path / value))
    claude = tmp_path / env.get("CLAUDE_CONFIG_DIR", "home/.claude") / "skills" / "qa-check"
    folders = (claude, home / ".agents" / "skills" / "qa-check")
    copy = tmp_path / where
    shutil.copytree(STANDALONE, copy)
    _edited(copy)
    before = qa_tree(tmp_path)

    result = run(*INSTALL, "--force-overwrite")

    assert result.exit_code == 0, result.output
    client = ("Claude Code", "Codex")[blocked]
    assert (
        f"  qa-check: nothing changed for {client}. A copy already exists in {copy}, and Nauro "
        "does not add or update one beside it. Keep it, or move it out of every skills folder "
        "and re-run to get Nauro's copy."
    ) in result.output
    assert not folders[blocked].exists()
    assert installed(folders[1 - blocked])
    mine = folders[1 - blocked].relative_to(tmp_path).as_posix()
    assert {k: v for k, v in qa_tree(tmp_path).items() if not k.startswith(mine)} == before
    assert no_backups(tmp_path)
    payload = json.loads(run("status", "--json", "--no-probe").stdout)["skills"]
    assert payload["legacy_codex_copies"] == 0
    assert set(payload) == {"core", "opt_in", "legacy_codex_copies", "unreadable"}
    counts = ["Claude 6/6; Codex 6/6", "Claude 5/6; Codex 6/6", "Claude 6/6; Codex 5/6"]
    row = f"  Skills        partial ({counts[1 + blocked]}) - {LEFT_ALONE}"
    findings = ["match this package", "match this package"]
    findings[blocked] = "not confirmed"
    detail = f"    qa-check files    Claude Code: {findings[0]} | Codex: {findings[1]}"
    assert skills_rows(run("status", "--no-probe")) == [row, detail]

    assert run(*REMOVE).exit_code == 0
    assert qa_tree(tmp_path) == before


def test_status_counts_what_each_repository_of_the_project_finds(tmp_path, monkeypatch, home):
    repos = [tmp_path / "one", tmp_path / "two"]
    for repo in repos:
        repo.mkdir()
        git_init(repo)
    _pid, store = register_project_v2("demo", repos)
    scaffold_project_store("demo", store)
    monkeypatch.chdir(repos[0])
    shutil.copytree(STANDALONE, repos[0] / ".claude" / "skills" / "qa-check")

    assert run(*INSTALL).exit_code == 0

    claude_unconfirmed = [
        f"  Skills        partial (Claude 5/6; Codex 6/6) - {LEFT_ALONE}",
        "    qa-check files    Claude Code: not confirmed | Codex: match this package",
    ]
    assert skills_rows(run("status", "--no-probe")) == claude_unconfirmed
    shutil.copytree(STANDALONE, repos[1] / ".claude" / "skills" / "qa-check")
    assert "  Skills        active (Claude 6/6; Codex 6/6)" in run("status", "--no-probe").output
    shutil.copytree(STANDALONE, home / ".claude" / "skills" / "qa-check")
    assert skills_rows(run("status", "--no-probe")) == claude_unconfirmed


def test_a_repository_registered_in_two_letter_cases_is_counted_once(tmp_path, monkeypatch, home):
    if not folds_case(tmp_path):
        pytest.skip("needs a volume that ignores case")
    one = tmp_path / "one"
    one.mkdir()
    git_init(one)
    _pid, store = register_project_v2("demo", [one, tmp_path / "ONE"])
    scaffold_project_store("demo", store)
    monkeypatch.chdir(one)
    shutil.copytree(STANDALONE, one / ".claude" / "skills" / "qa-check")

    assert run(*INSTALL).exit_code == 0

    assert "  Skills        active (Claude 6/6; Codex 6/6)" in run("status", "--no-probe").output


def test_a_doubt_about_one_client_keeps_the_other_clients_count(repo, dests):
    assert run(*INSTALL).exit_code == 0
    link = repo / ".agents" / "skills" / "qa-check" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(repo / "absent.md")

    counts = json.loads(run("status", "--json", "--no-probe").stdout)["skills"]["opt_in"]

    assert skills_rows(run("status", "--no-probe")) == [
        f"  Skills        partial (Claude 6/6; Codex 5/6) - {LEFT_ALONE}",
        "    qa-check files    Claude Code: match this package | Codex: not confirmed",
    ]
    full = len(OPT_IN_SKILL_NAMES) + 1
    assert (counts["claude"]["present"], counts["claude"]["current"]) == (full, full)
    assert (counts["codex"]["present"], counts["codex"]["current"]) == (full - 1, full - 1)
    assert "nothing changed for Claude Code: a known skills path is a link" in run(*INSTALL).output


def test_a_sibling_in_another_letter_case_counts_as_a_copy(tmp_path, home, repo, dests):
    if folds_case(tmp_path):
        pytest.skip("needs a volume that tells letter cases apart")
    sibling = dests[0].with_name("QA-Check")
    shutil.copytree(STANDALONE, sibling)
    before = qa_tree(tmp_path)

    result = run(*INSTALL)

    assert f"nothing changed for Claude Code. A copy already exists in {sibling}," in result.output
    assert not dests[0].exists()
    assert installed(dests[1])
    mine = dests[1].relative_to(tmp_path).as_posix()
    assert {k: v for k, v in qa_tree(tmp_path).items() if not k.startswith(mine)} == before
    assert "  Skills        active (Claude 6/6; Codex 6/6)" in run("status", "--no-probe").output
    shutil.copytree(STANDALONE, repo / ".claude" / "skills" / "Qa-Check")
    status = run("status", "--no-probe").output
    assert f"  Skills        partial (Claude 5/6; Codex 6/6) - {LEFT_ALONE}" in status


def test_status_does_not_promise_a_refresh_that_a_doubt_would_stop(repo, dests):
    write_recorded(dests[0], OLDER, OLDER)
    link = repo / ".agents" / "skills" / "qa-check" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(repo / "absent.md")

    row = next(line for line in run("status", "--no-probe").output.splitlines() if "Skills" in line)

    assert row.startswith("  Skills        BROKEN - ")
    assert row.endswith(f"differ from this release; {LEFT_ALONE}")
    assert "nothing changed for Claude Code: a known skills path is a link" in run(*INSTALL).output
    assert tree(dests[0]).keys() == {RECORD, *OLDER}


def test_status_says_some_copies_stay_when_only_one_client_is_refreshed(repo, dests):
    assert run(*INSTALL).exit_code == 0
    shutil.rmtree(dests[0])
    write_recorded(dests[0], OLDER, OLDER)
    _edited(dests[1])
    edited = tree(dests[1])

    row, detail = skills_rows(run("status", "--no-probe"))
    assert row.startswith("  Skills        BROKEN - Claude 5/6; Codex 5/6; ")
    assert row.endswith(f"; {LEFT_ALONE}")
    assert detail == (
        "    qa-check files    Claude Code: managed copy differs | Codex: not confirmed"
    )

    result = run(*INSTALL)

    assert [line.split()[0] for line in qa_lines(result)] == ["wrote", "wrote", "qa-check:"]
    assert installed(dests[0])
    assert tree(dests[1]) == edited
    status = run("status", "--no-probe").output
    assert f"  Skills        partial (Claude 6/6; Codex 5/6) - {LEFT_ALONE}" in status


def test_a_copy_added_beside_nauros_stops_updates_and_shows_in_status(tmp_path, repo, dests):
    assert run(*INSTALL).exit_code == 0
    copy = repo / ".claude" / "skills" / "qa-check"
    shutil.copytree(STANDALONE, copy)
    before = qa_tree(tmp_path)

    result = run(*INSTALL)

    assert f"nothing changed for Claude Code. A copy already exists in {copy}," in result.output
    assert qa_tree(tmp_path) == before
    status = run("status", "--no-probe").output
    assert f"  Skills        partial (Claude 5/6; Codex 6/6) - {LEFT_ALONE}" in status


def test_a_manual_copy_does_not_change_a_core_only_status(repo, dests):
    before = run("status", "--no-probe").output
    shutil.copytree(STANDALONE, dests[0])

    status = run("status", "--no-probe").output

    assert status == before
    assert "opt-in skills not installed - 'nauro setup all --with-skills' adds them" in status
    assert "  Workflow      not installed (opt-in)" in status


@pytest.mark.parametrize(
    ("missing", "finding"),
    [("nauro-interview", "match this package"), ("qa-check", "not found in checked locations")],
)
def test_status_tells_a_missing_qa_check_from_another_missing_skill(missing, finding, repo, dests):
    assert run(*INSTALL).exit_code == 0
    shutil.rmtree(dests[0].with_name(missing))

    assert skills_rows(run("status", "--no-probe")) == [
        f"  Skills        partial (Claude 5/6; Codex 6/6) - {COMPLETE}",
        f"    qa-check files    Claude Code: {finding} | Codex: match this package",
    ]


@pytest.mark.parametrize("blocked", [False, True], ids=["nothing found", "blocked"])
@pytest.mark.parametrize("shown", [0, 1], ids=["claude", "codex"])
def test_status_omits_a_client_without_any_opt_in_skill(shown, blocked, repo, dests):
    assert run(*INSTALL).exit_code == 0
    omitted = 1 - shown
    for name in (*OPT_IN_SKILL_NAMES, "qa-check"):
        shutil.rmtree(dests[omitted].with_name(name))
    if blocked:
        root = (".claude", ".agents")[omitted]
        link = repo / root / "skills" / "qa-check" / "SKILL.md"
        link.parent.mkdir(parents=True)
        link.symlink_to(repo / "absent.md")

    counts = ("Claude 6/6; Codex 1/6", "Claude 1/6; Codex 6/6")[shown]
    client = ("Claude Code", "Codex")[shown]
    assert skills_rows(run("status", "--no-probe")) == [
        f"  Skills        partial ({counts}) - {LEFT_ALONE if blocked else COMPLETE}",
        f"    qa-check files    {client}: match this package",
    ]


@pytest.mark.parametrize(
    ("rule", "stale", "row"),
    [
        (None, False, "partial (Claude 5/6; Cursor 5/5; Codex 6/6) - run 'nauro setup all'"),
        (
            "nauro-adopt",
            False,
            "partial (Claude 6/6; Cursor 4/5; Codex 6/6) - run 'nauro setup all'",
        ),
        ("nauro-interview", False, f"partial (Claude 6/6; Cursor 4/5; Codex 6/6) - {COMPLETE}"),
        (
            "nauro-adopt",
            True,
            "BROKEN - Claude 6/6; Cursor 4/5; Codex 6/6; installed Nauro skill files differ "
            "from this release; run 'nauro setup all'",
        ),
    ],
    ids=["claude core", "cursor core", "cursor opt-in", "stale cursor"],
)
def test_status_reports_matching_files_when_another_skill_is_the_gap(
    rule, stale, row, home, repo, dests
):
    (home / ".cursor").mkdir()
    assert run(*INSTALL).exit_code == 0
    if rule is None:
        shutil.rmtree(dests[0].with_name("nauro-adopt"))
    elif stale:
        (repo / ".cursor" / "rules" / f"{rule}.mdc").write_text("stale\n", encoding="utf-8")
    else:
        (repo / ".cursor" / "rules" / f"{rule}.mdc").unlink()

    assert skills_rows(run("status", "--no-probe")) == [
        f"  Skills        {row}",
        "    qa-check files    Claude Code: match this package | Codex: match this package",
    ]


@pytest.mark.parametrize("manual", [False, True], ids=["no copy", "manual copy"])
@pytest.mark.parametrize("stale", [False, True], ids=["missing", "stale"])
def test_status_adds_no_files_line_when_neither_client_qualifies(stale, manual, repo, dests):
    if manual:
        shutil.copytree(STANDALONE, dests[0])
    core = dests[0].with_name("nauro-adopt") / "SKILL.md"
    core.unlink()
    if stale:
        core.write_text("stale\n", encoding="utf-8")

    (row,) = skills_rows(run("status", "--no-probe"))

    assert row.startswith(f"  Skills        {'BROKEN - ' if stale else 'partial ('}Claude 0/6; ")


def test_status_adds_no_files_line_to_a_complete_install(repo):
    assert run(*INSTALL).exit_code == 0

    assert skills_rows(run("status", "--no-probe")) == [
        "  Skills        active (Claude 6/6; Codex 6/6)"
    ]


@pytest.mark.parametrize("stale", [False, True], ids=["partial", "stale"])
@pytest.mark.parametrize("hidden", ["legacy", "unreadable"])
def test_status_adds_no_files_line_to_a_legacy_or_unreadable_row(hidden, stale, home, repo, dests):
    assert run(*INSTALL).exit_code == 0
    shutil.rmtree(dests[0])
    if stale:
        write_recorded(dests[0], OLDER, OLDER)
    if hidden == "legacy":
        legacy = home / ".codex" / "skills" / "nauro-adopt" / "SKILL.md"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("legacy\n", encoding="utf-8")
        expected = "  Skills        BROKEN - 1 legacy Nauro skill copy under "
    else:
        skill = dests[1].with_name("nauro-interview") / "SKILL.md"
        skill.unlink()
        skill.mkdir()
        expected = f"  Skills        {'BROKEN - Claude 5/6; ' if stale else 'unknown - '}"

    (row,) = skills_rows(run("status", "--no-probe"))

    assert row.startswith(expected)
    assert ("could not read" in row) is (hidden == "unreadable")


def test_status_json_is_unchanged_and_each_call_surveys_once(monkeypatch, repo, dests):
    assert run(*INSTALL).exit_code == 0
    shutil.rmtree(dests[0])
    _edited(dests[1])
    surveys = []
    survey = skills.survey_qa_check_places

    def counted(*args):
        surveys.append(args)
        return survey(*args)

    monkeypatch.setattr(skills, "survey_qa_check_places", counted)

    assert skills_rows(run("status", "--no-probe")) == [
        f"  Skills        partial (Claude 5/6; Codex 5/6) - {LEFT_ALONE}",
        "    qa-check files    Claude Code: not found in checked locations | Codex: not confirmed",
    ]
    assert len(surveys) == 1
    result = run("status", "--json", "--no-probe")
    assert len(surveys) == 2

    assert result.exit_code == 0
    (store,) = (registry_file().parent / "projects").iterdir()
    none = {"present": 0, "current": 0, "expected": 0}
    core = {"present": 1, "current": 1, "expected": 1}
    opt_in = {"present": 4, "current": 4, "expected": 5}
    agents = {"present": 0, "current": 0, "expected": len(AGENT_NAMES)}
    assert json.loads(result.stdout) == {
        "project": "demo",
        "project_id": store.name,
        "store_path": str(store),
        "shared_name_count": 0,
        "sync": {"cloud": False, "authenticated": False, "active": False},
        "mcp": {
            "repo_count": 1,
            "wired_repos": 1,
            "codex_global": True,
            "cursor_global": False,
            "legacy_cursor_repos": 0,
            "probed": False,
            "healthy": None,
            "untrusted_commands": 0,
            "unreadable": [],
        },
        "codex_hooks": {
            "repo_count": 1,
            "configured_repos": 0,
            "complete": None,
            "probed": False,
            "healthy": None,
            "untrusted_commands": 0,
            "unreadable": [],
        },
        "skills": {
            "core": {"claude": core, "cursor": none, "codex": core},
            "opt_in": {"claude": opt_in, "cursor": none, "codex": opt_in},
            "legacy_codex_copies": 0,
            "unreadable": [],
        },
        "workflow_agents": {
            "claude": agents,
            "cursor": none,
            "codex": agents,
            "unreadable": [],
        },
        "agents_md": {"repo_count": 1, "generated_repos": 1, "unreadable": []},
        "decisions": {
            "local": 1,
            "remote": None,
            "in_sync": None,
            "last_full_sync": None,
            "quarantined_collisions": [],
        },
    }


# ── other registered projects ───────────────────────────────────────────────


@pytest.fixture
def second(tmp_path, monkeypatch, repo) -> Path:
    """A second repository to adopt as another project; ``repo`` stays registered as the first."""
    second = tmp_path / "second"
    second.mkdir()
    git_init(second)
    monkeypatch.chdir(second)
    return second


OTHER_SPELLINGS = pytest.mark.parametrize("name", ["qa-check", "QA-Check"])


def needs_exact_names(name: str, folder: Path) -> None:
    if name != "qa-check" and folds_case(folder):
        pytest.skip("needs a volume that tells letter cases apart")


@OTHER_SPELLINGS
def test_a_link_in_another_registered_project_stops_the_install(
    name, tmp_path, repo, second, dests
):
    needs_exact_names(name, tmp_path)
    link = repo / ".agents" / "skills" / name / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(dests[0] / "SKILL.md")
    before = qa_tree(tmp_path)

    result = run("adopt", "--name", "second", "--with-skills")

    assert result.exit_code == 0, result.output
    assert qa_tree(tmp_path) == before
    assert not link.exists()
    assert qa_lines(result) == [
        f"  qa-check: nothing changed for {client}: a known skills path is a link or junction "
        f"({link}). Nauro changes qa-check only when every known location is a separate plain "
        f"folder.{BY_HAND}"
        for client in ("Claude Code", "Codex")
    ]


@OTHER_SPELLINGS
def test_a_copy_in_another_registered_project_blocks_a_second_one_unread(
    name, tmp_path, repo, second, dests
):
    needs_exact_names(name, tmp_path)
    copy = repo / ".claude" / "skills" / name
    shutil.copytree(STANDALONE, copy)
    shutil.copytree(STANDALONE, repo / ".agents" / "skills" / "QA-Check-notes")
    before = qa_tree(tmp_path)
    (copy / "SKILL.md").chmod(0)
    try:
        result = run("adopt", "--name", "second", "--with-skills")
    finally:
        (copy / "SKILL.md").chmod(0o644)

    assert result.exit_code == 0, result.output
    assert f"nothing changed for Claude Code. A copy already exists in {copy}," in result.output
    assert not dests[0].exists()
    assert installed(dests[1])
    mine = dests[1].relative_to(tmp_path).as_posix()
    assert {k: v for k, v in qa_tree(tmp_path).items() if not k.startswith(mine)} == before
    status = run("status", "--no-probe").output
    assert "  Skills        partial (Claude 5/6; Codex 6/6) - " in status
    assert LEFT_ALONE not in status


@pytest.mark.parametrize(
    "entry",
    [
        {"name": "broken", "mode": "cloud"},
        {"name": "broken", "mode": "local", "repo_paths": ["/x\x00y"]},
        {"name": "broken", "mode": "local", "repo_paths": ["relative/repo"]},
        {"name": "broken", "mode": "local", "repo_paths": ["/x\ud800y"]},
        "not an entry",
    ],
    ids=["invalid-entry", "path-with-a-null", "relative-path", "unencodable-path", "not-an-entry"],
)
def test_a_registry_that_cannot_name_other_projects_repositories_stops_only_qa_check(
    entry, tmp_path, home, repo, dests
):
    registry = json.loads(registry_file().read_text(encoding="utf-8"))
    registry["projects"]["01BROKEN0000000000000000000"] = entry
    registry_file().write_text(json.dumps(registry), encoding="utf-8")

    result = run(*INSTALL)

    assert result.exit_code == 0, result.output
    assert qa_tree(tmp_path) == {}
    assert "broken" not in result.output and "/x" not in result.output
    assert [line.split(". ")[0] for line in qa_lines(result)] == [
        f"  qa-check: nothing changed for {client}: the registry does not reliably name other "
        f"projects' repositories ({registry_file()})"
        for client in ("Claude Code", "Codex")
    ]
    for name in OPT_IN_SKILL_NAMES:
        assert (dests[0].parent / name / "SKILL.md").is_file()
        assert (dests[1].parent / name / "SKILL.md").is_file()


def _moved(tmp_path: Path, repo: Path) -> Path:
    return repo.rename(tmp_path / "moved")


def _second_checkout(tmp_path: Path, repo: Path) -> Path:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    git_init(checkout)
    shutil.copytree(repo / ".nauro", checkout / ".nauro")
    return checkout


@pytest.mark.parametrize("unregistered", [_moved, _second_checkout], ids=lambda f: f.__name__)
@pytest.mark.parametrize(
    "command", ["adopt --repo from outside", "setup all inside", "setup all --project inside"]
)
def test_the_checkout_the_command_runs_for_is_inspected_when_the_registry_lacks_it(
    unregistered, command, tmp_path, monkeypatch, repo, dests
):
    monkeypatch.chdir(tmp_path)
    checkout = unregistered(tmp_path, repo)
    link = checkout / ".agents" / "skills" / "qa-check" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(dests[0] / "SKILL.md")
    before = qa_tree(tmp_path)

    if command.startswith("adopt"):
        result = run("adopt", "--repo", str(checkout), "--with-skills")
    else:
        monkeypatch.chdir(checkout)
        result = run(*INSTALL, *(["--project", "demo"] if "--project" in command else []))

    assert qa_tree(tmp_path) == before
    assert not link.exists()
    assert [line.split(": ")[1] for line in qa_lines(result)] == [
        "nothing changed for Claude Code",
        "nothing changed for Codex",
    ]
    assert all(
        f"a known skills path is a link or junction ({link})" in line for line in qa_lines(result)
    )


def add_worktree(repo: Path, worktree: Path) -> Path:
    """A second Git work tree of ``repo``; the untracked ``.nauro`` folder does not come along."""
    author = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    for args in (["commit", "--allow-empty", "-q", "-m", "start"], ["worktree", "add", "-q"]):
        tail = [str(worktree)] if args[0] == "worktree" else []
        subprocess.run(["git", *author, *args, *tail], cwd=repo, check=True, capture_output=True)
    assert (worktree / ".git").is_file() and not (worktree / ".nauro").exists()
    return worktree


@pytest.mark.parametrize(
    ("where", "named"),
    [("worktree", True), ("repo/.claude/worktrees/x", True), ("repo/.claude/worktrees/x", False)],
    ids=["sibling --project", "nested --project", "nested"],
)
def test_a_git_work_tree_without_its_own_config_is_inspected(
    where, named, tmp_path, monkeypatch, repo, dests
):
    worktree = add_worktree(repo, tmp_path / where)
    link = worktree / ".agents" / "skills" / "qa-check" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(dests[0] / "SKILL.md")
    before = qa_tree(tmp_path)
    monkeypatch.chdir(worktree)

    result = run(*INSTALL, *(["--project", "demo"] if named else []))

    assert result.exit_code == 0, result.output
    assert qa_tree(tmp_path) == before
    assert not link.exists()
    assert [line.split(". ")[0] for line in qa_lines(result)] == [
        f"  qa-check: nothing changed for {client}: a known skills path is a link or junction "
        f"({link})"
        for client in ("Claude Code", "Codex")
    ]


@pytest.mark.parametrize("later", [False, True], ids=["adopt", "setup all from elsewhere"])
def test_the_work_tree_above_an_adopted_subfolder_is_inspected(
    later, tmp_path, monkeypatch, home, dests
):
    package = tmp_path / "top" / "package"
    package.mkdir(parents=True)
    git_init(package.parent)
    monkeypatch.chdir(tmp_path)
    if later:
        assert run("adopt", "--repo", str(package), "--name", "demo").exit_code == 0
    link = package.parent / ".agents" / "skills" / "qa-check" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(dests[0] / "SKILL.md")
    before = qa_tree(tmp_path)

    if later:
        result = run(*INSTALL, "--project", "demo")
    else:
        result = run("adopt", "--repo", str(package), "--name", "demo", "--with-skills")

    assert result.exit_code == 0, result.output
    assert qa_tree(tmp_path) == before
    assert not link.exists()
    assert len(qa_lines(result)) == 2
    assert all(f"is a link or junction ({link})" in line for line in qa_lines(result))


def test_a_registered_path_that_loops_stops_only_the_qa_check_install(
    tmp_path, monkeypatch, repo, dests
):
    monkeypatch.chdir(tmp_path)
    _moved(tmp_path, repo)
    repo.symlink_to(repo)

    result = run(*INSTALL, "--project", "demo")

    assert not isinstance(result.exception, RuntimeError), result.exception
    assert not dests[0].exists() and not dests[1].exists()
    assert qa_lines(result) and all(str(repo) in line for line in qa_lines(result))
    assert any("could not be inspected" in line for line in qa_lines(result))
    assert all((dests[0].parent / name / "SKILL.md").is_file() for name in OPT_IN_SKILL_NAMES)


def test_a_registered_path_that_loops_stops_only_the_qa_check_removal(
    tmp_path, monkeypatch, repo, dests
):
    assert run("adopt", "--with-skills").exit_code == 0
    monkeypatch.chdir(tmp_path)
    _moved(tmp_path, repo)
    repo.symlink_to(repo)

    result = run(*REMOVE, "--project", "demo")

    assert result.exit_code == 0, result.output
    assert all(installed(folder) for folder in dests)
    assert qa_lines(result) and all(str(repo) in line for line in qa_lines(result))
    assert any("could not be inspected" in line for line in qa_lines(result))
    assert not any((dests[0].parent / name).exists() for name in OPT_IN_SKILL_NAMES)


def test_a_checkout_that_cannot_be_looked_at_stops_only_qa_check(
    tmp_path, monkeypatch, repo, dests
):
    if os.geteuid() == 0:
        pytest.skip("root reads through the permission bits")
    monkeypatch.chdir(tmp_path)
    checkout = _moved(tmp_path, repo)
    link = checkout / ".agents" / "skills" / "qa-check" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(dests[0] / "SKILL.md")
    monkeypatch.chdir(checkout)
    (checkout / ".nauro").chmod(0)
    try:
        result = run(*INSTALL, "--project", "demo")
    finally:
        (checkout / ".nauro").chmod(0o755)

    assert result.exit_code == 0, result.output
    assert not link.exists() and not dests[0].exists() and not dests[1].exists()
    assert [line.split(". ")[0] for line in qa_lines(result)] == [
        f"  qa-check: nothing changed for {client}: a known location could not be inspected "
        f"({checkout / '.nauro' / 'config.json'})"
        for client in ("Claude Code", "Codex")
    ]
    assert all((dests[0].parent / name / "SKILL.md").is_file() for name in OPT_IN_SKILL_NAMES)


def test_a_home_folder_under_git_is_not_taken_for_a_checkout(
    tmp_path, monkeypatch, home, repo, dests
):
    git_init(home)
    (home / "notes").mkdir()
    monkeypatch.chdir(home / "notes")

    result = run(*INSTALL, "--project", "demo")

    assert result.exit_code == 0, result.output
    assert all(installed(folder) for folder in dests)


def test_the_folder_holding_nauros_own_config_is_not_taken_for_a_checkout(
    tmp_path, monkeypatch, home, dests
):
    work = tmp_path / "work"
    monkeypatch.setenv("NAURO_HOME", str(work / ".nauro"))
    (work / "repo").mkdir(parents=True)
    git_init(work / "repo")
    monkeypatch.chdir(work / "repo")
    assert run("adopt", "--name", "demo").exit_code == 0
    (work / ".nauro" / "config.json").write_text("{}", encoding="utf-8")
    (work / ".agents" / "skills" / "qa-check").mkdir(parents=True)
    (work / ".agents" / "skills" / "qa-check" / "SKILL.md").write_bytes(b"mine\n")
    (work / "notes").mkdir()
    monkeypatch.chdir(work / "notes")

    result = run(*INSTALL, "--project", "demo")

    assert result.exit_code == 0, result.output
    assert all(installed(folder) for folder in dests)


def adopt_other(folder: Path) -> Path:
    """Adopt ``folder`` as a second project, ``other``, and return to where the caller stood."""
    here = Path.cwd()
    folder.mkdir(parents=True, exist_ok=True)
    os.chdir(folder)
    assert run("adopt", "--name", "other").exit_code == 0
    os.chdir(here)
    return folder


def test_the_work_tree_above_another_projects_subfolder_is_inspected(tmp_path, repo, dests):
    top = tmp_path / "top"
    top.mkdir()
    git_init(top)
    adopt_other(top / "package")
    link = top / ".agents" / "skills" / "qa-check" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(dests[0] / "SKILL.md")
    before = qa_tree(tmp_path)

    result = run(*INSTALL)

    assert result.exit_code == 0, result.output
    assert qa_tree(tmp_path) == before
    assert not link.exists()
    assert len(qa_lines(result)) == 2
    assert all(f"is a link or junction ({link})" in line for line in qa_lines(result))


@pytest.mark.parametrize(
    ("variable", "root", "name", "said"),
    [
        ("CLAUDE_CONFIG_DIR", ".claude", "qa-check", "known skills folders overlap"),
        ("CLAUDE_CONFIG_DIR", ".claude", "QA-Check", "known skills folders overlap"),
        ("CODEX_HOME", ".agents", "qa-check", "nothing changed for Codex. A copy already exists"),
    ],
    ids=["claude profile", "claude profile, other case", "codex home"],
)
def test_a_profile_inside_another_project_does_not_get_that_projects_copy_read(
    variable, root, name, said, tmp_path, monkeypatch, repo
):
    other = tmp_path / "other"
    other.mkdir()
    git_init(other)
    adopt_other(other)
    copy = other / root / "skills" / name
    copy.mkdir(parents=True)
    (copy / "SKILL.md").write_bytes(b"theirs\n")
    monkeypatch.setenv(variable, str(other / root))
    opened: list[Path] = []
    read_bytes = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: opened.append(self) or read_bytes(self))

    result = run(*INSTALL)
    theirs = [path for path in opened if other in path.parents]

    assert result.exit_code == 0, result.output
    assert theirs == []
    assert any(said in line for line in qa_lines(result))
    assert tree(copy) == {"SKILL.md": b"theirs\n"}


def _moved_checkout_of_another_project(tmp_path: Path, repo: Path) -> Path:
    other = tmp_path / "other"
    other.mkdir()
    git_init(other)
    os.chdir(other)
    assert run("adopt", "--name", "other").exit_code == 0
    os.chdir(tmp_path)
    return other.rename(tmp_path / "other-moved")


@pytest.mark.parametrize(
    "unregistered",
    [_second_checkout, _moved_checkout_of_another_project],
    ids=lambda f: f.__name__,
)
def test_a_copy_where_a_project_is_named_from_is_seen_unread_and_the_place_left_alone(
    unregistered, tmp_path, monkeypatch, repo, dests
):
    monkeypatch.chdir(tmp_path)
    checkout = unregistered(tmp_path, repo)
    copy = checkout / ".claude" / "skills" / "qa-check"
    shutil.copytree(STANDALONE, copy)
    (copy / "SKILL.md").chmod(0)
    entries = sorted(checkout.rglob("*"))
    monkeypatch.chdir(checkout)
    try:
        result = run(*INSTALL, "--project", "demo")
    finally:
        (copy / "SKILL.md").chmod(0o644)

    assert result.exit_code == 0, result.output
    assert "for project 'demo'" in result.output
    assert f"nothing changed for Claude Code. A copy already exists in {copy}," in result.output
    assert not dests[0].exists()
    assert installed(dests[1])
    assert sorted(checkout.rglob("*")) == entries
    assert (repo / ".mcp.json").is_file()


def test_a_project_named_from_a_folder_that_is_gone_still_installs(
    tmp_path, monkeypatch, repo, dests
):
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()

    result = run(*INSTALL, "--project", "demo")

    assert result.exit_code == 0, result.output
    assert all(installed(folder) for folder in dests)


# ── layouts Nauro declines to judge ─────────────────────────────────────────


BY_HAND = (
    " To use the skill anyway, copy it by hand as docs/qa-check.md in the Nauro repository "
    "describes."
)


def folds_case(folder: Path) -> bool:
    (folder / "case-probe").touch()
    return (folder / "CASE-PROBE").exists()


def _dangling_file_link_to_another_spelling(tmp_path, home, repo, monkeypatch):
    link = home / ".agents" / "skills" / "qa-check" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(home / ".claude" / "skills" / "QA-check" / "SKILL.md")
    return "a known skills path is a link or junction", [link]


def _project_file_link_into_a_backup_folder(tmp_path, home, repo, monkeypatch):
    shutil.copytree(STANDALONE, home / ".codex" / "skills" / "qa-check")
    link = repo / ".agents" / "skills" / "qa-check" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(home / ".codex" / "Nauro-skill-backups" / "qa-check" / "SKILL.md")
    return "a known skills path is a link or junction", [link]


def _linked_install_folder(tmp_path, home, repo, monkeypatch):
    shutil.copytree(STANDALONE, tmp_path / "elsewhere")
    link = home / ".claude" / "skills" / "qa-check"
    link.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    return "a known skills path is a link or junction", [link]


def _linked_policy_folder(tmp_path, home, repo, monkeypatch):
    shutil.copytree(STANDALONE, tmp_path / "elsewhere")
    folder = home / ".agents" / "skills" / "qa-check"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(BUNDLE["SKILL.md"])
    (folder / "agents").symlink_to(tmp_path / "elsewhere" / "agents", target_is_directory=True)
    return "a known skills path is a link or junction", [folder / "agents"]


def _linked_project_config_root(tmp_path, home, repo, monkeypatch):
    (tmp_path / "elsewhere").mkdir()
    (repo / ".agents").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    return "a known skills path is a link or junction", [repo / ".agents"]


def _codex_home_spelled_into_the_claude_profile(tmp_path, home, repo, monkeypatch):
    (home / ".codex").mkdir(exist_ok=True)
    monkeypatch.setenv("CODEX_HOME", f"{home}/.codex/../.claude")
    shared = home / ".claude" / "skills" / "qa-check"
    return "known skills folders overlap", [shared, f"{home}/.codex/../.claude/skills/qa-check"]


def _claude_profile_spelled_into_the_project(tmp_path, home, repo, monkeypatch):
    (repo / "sub").mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", f"{repo}/sub/../.agents")
    shared = repo / ".agents" / "skills" / "qa-check"
    return "known skills folders overlap", [shared, f"{repo}/sub/../.agents/skills/qa-check"]


def _codex_home_in_another_case_of_the_claude_profile(tmp_path, home, repo, monkeypatch):
    if not folds_case(tmp_path):
        pytest.skip("needs a volume that ignores case")
    monkeypatch.setenv("CODEX_HOME", str(home / ".Claude"))
    return "known skills folders overlap", [home / ".Claude" / "skills" / "qa-check"]


def _profile_below_a_link_that_leads_nowhere(tmp_path, home, repo, monkeypatch):
    (home / "alias").symlink_to(tmp_path / "absent", target_is_directory=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "alias" / "claude"))
    return "a known skills path is a link or junction", [home / "alias"]


def _profile_through_a_missing_folder(tmp_path, home, repo, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", f"{home}/missing/../.claude")
    unresolved = f"{home}/missing/../.claude/skills/qa-check"
    return "a known location could not be inspected", [unresolved]


def _folder_that_cannot_be_read(tmp_path, home, repo, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("root reads every folder")
    folder = home / ".agents" / "skills" / "qa-check"
    shutil.copytree(STANDALONE, folder)
    folder.chmod(0)
    return "a known location could not be inspected", [folder]


@pytest.mark.parametrize(
    "layout",
    [
        _dangling_file_link_to_another_spelling,
        _project_file_link_into_a_backup_folder,
        _linked_install_folder,
        _linked_policy_folder,
        _linked_project_config_root,
        _codex_home_spelled_into_the_claude_profile,
        _claude_profile_spelled_into_the_project,
        _codex_home_in_another_case_of_the_claude_profile,
        _profile_below_a_link_that_leads_nowhere,
        _profile_through_a_missing_folder,
        _folder_that_cannot_be_read,
    ],
    ids=lambda layout: layout.__name__.strip("_"),
)
def test_a_doubtful_layout_stops_every_qa_check_change(layout, tmp_path, monkeypatch, home, repo):
    assert run(*INSTALL).exit_code == 0
    assert run(*REMOVE).exit_code == 0
    reason, named = layout(tmp_path, home, repo, monkeypatch)
    try:
        before = qa_tree(tmp_path)
        readable = [os.path.exists(path) for path in named]

        result = run(*INSTALL, "--force-overwrite")

        assert qa_tree(tmp_path) == before
        assert [os.path.exists(path) for path in named] == readable
        assert not (tmp_path / "absent").exists()
        assert no_backups(home / ".codex")
        lines = qa_lines(result)
        assert [line.split(": ")[1] for line in lines] == [
            "nothing changed for Claude Code",
            "nothing changed for Codex",
        ]
        for line in lines:
            assert f": {reason} (" in line
            assert all(str(path) in line for path in named)
            assert line.endswith(
                "). Nauro changes qa-check only when every known location is a separate "
                f"plain folder.{BY_HAND}"
            )
        assert "6/6" not in run("status", "--no-probe").output

        removed = run(*REMOVE)

        assert qa_tree(tmp_path) == before
        assert [os.path.exists(path) for path in named] == readable
        for line in qa_lines(removed):
            if not line.startswith("  no skill at "):
                assert ": nothing removed for " in line
                assert f": {reason} (" in line
                assert line.endswith(f"alone; a copy there {STAYS}")
    finally:
        if layout is _folder_that_cannot_be_read:
            named[0].chmod(0o755)


def test_a_path_with_nothing_existing_above_it_is_reported_not_walked_forever(monkeypatch):
    place = QaPlace(QaClient.CODEX, Path("/offline/repo/.agents/skills"), install=True)
    volume = [Path("/"), *reversed(place.base.parents), place.base]
    asked: list[Path] = []
    real = Path.exists

    def exists(self: Path) -> bool:
        if self not in volume:
            return real(self)
        asked.append(self)
        assert len(asked) < 50, "the walk above a missing volume did not stop"
        return False

    monkeypatch.setattr(Path, "exists", exists)

    survey = _qa_check.survey_qa_check([place])

    assert [(found.kind, found.paths) for found in survey.blockers] == [
        (QaFindingKind.UNREADABLE, (place.shown,))
    ]
    assert survey.sites == {}


def test_a_refused_removal_names_the_copy_that_stays(tmp_path, home, repo, dests):
    assert run("adopt", "--with-skills").exit_code == 0
    (home / ".agents").rename(tmp_path / "moved")
    (home / ".agents").symlink_to(tmp_path / "moved", target_is_directory=True)
    before = qa_tree(tmp_path)

    result = run("adopt", "--remove", "--yes")

    assert qa_tree(tmp_path) == before
    assert installed(dests[0])
    assert qa_lines(result) == [
        f"  qa-check: nothing removed for {client}: a known skills path is a link or junction "
        f"({home / '.agents'}). Nauro left {folder} alone; a copy there {STAYS}"
        for client, folder in zip(("Claude Code", "Codex"), dests, strict=True)
    ]


def test_a_copy_in_a_profile_not_in_use_blocks_the_install_but_is_not_counted(
    tmp_path, monkeypatch, home, repo, dests
):
    assert run(*INSTALL).exit_code == 0
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "work"))
    before = qa_tree(tmp_path)

    result = run(*INSTALL)

    assert f"nothing changed for Claude Code. A copy already exists in {dests[0]}," in result.output
    assert qa_tree(tmp_path) == before
    status = run("status", "--no-probe").output
    assert f"  Skills        partial (Claude 5/6; Codex 6/6) - {LEFT_ALONE}" in status


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CLAUDE_CONFIG_DIR", "{home}/.claude"),
        ("CODEX_HOME", "{home}/.codex"),
        ("CLAUDE_CONFIG_DIR", "{home}/.agents/../.claude"),
        ("CODEX_HOME", "{home}/.claude/../.codex"),
        ("CLAUDE_CONFIG_DIR", "{alias}/.claude"),
        ("CODEX_HOME", "{alias}/.codex"),
    ],
)
def test_an_override_naming_a_default_folder_behaves_like_the_default(
    name, value, tmp_path, monkeypatch, home, repo, dests
):
    alias = tmp_path / "alias"
    alias.symlink_to(home, target_is_directory=True)
    monkeypatch.setenv(name, value.format(home=home, alias=alias))

    first = run(*INSTALL)

    assert first.exit_code == 0, first.output
    assert [line.split()[0] for line in qa_lines(first)] == ["wrote"] * 4
    assert all(installed(folder) for folder in dests)
    assert [line.split()[0] for line in qa_lines(run(*INSTALL))] == ["unchanged"] * 4

    monkeypatch.delenv(name)
    assert [line.split()[0] for line in qa_lines(run(*REMOVE))] == ["removed"] * 4
    assert qa_tree(tmp_path) == {}


def test_an_install_is_recognised_under_another_spelling_of_its_folder(
    tmp_path, monkeypatch, home, repo, dests
):
    if not folds_case(tmp_path):
        pytest.skip("needs a volume that ignores case")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".CLAUDE"))
    assert run(*INSTALL).exit_code == 0
    assert all(installed(folder) for folder in dests)

    monkeypatch.delenv("CLAUDE_CONFIG_DIR")

    assert [line.split()[0] for line in qa_lines(run(*INSTALL))] == ["unchanged"] * 4
    assert [line.split()[0] for line in qa_lines(run(*REMOVE))] == ["removed"] * 4
    assert qa_tree(tmp_path) == {}


# ── interrupted writes ──────────────────────────────────────────────────────


@pytest.mark.parametrize("failing", range(1, 7))
def test_a_failed_install_is_undone_and_never_shows_the_skill_without_its_policy(
    failing, monkeypatch, repo, dests
):
    real = _qa_check.atomic_write_bytes
    written: list[Path] = []

    def write(path: Path, data: bytes) -> None:
        written.append(path)
        if len(written) == failing:
            assert all(policy_comes_first(folder) for folder in dests)
            raise OSError(errno.ENOSPC, "No space left on device")
        real(path, data)

    monkeypatch.setattr(_qa_check, "atomic_write_bytes", write)
    result = run(*INSTALL)

    stopped, finished = dests if failing <= 3 else dests[::-1]
    assert result.exit_code == 1
    assert f"could not write {stopped} - No space left on device" in result.output
    assert not stopped.exists()
    assert installed(finished)
    order = [path.name for path in written if finished in path.parents]
    assert order == ["openai.yaml", "SKILL.md", RECORD]

    monkeypatch.setattr(_qa_check, "atomic_write_bytes", real)
    assert run(*INSTALL).exit_code == 0
    assert all(installed(folder) for folder in dests)


@pytest.mark.parametrize("locked", [True, False], ids=["read-only", "write-fails"])
def test_a_failed_install_keeps_an_empty_folder_that_was_already_there(
    locked, monkeypatch, repo, dests
):
    for folder in dests:
        folder.mkdir(parents=True)
    if locked:
        dests[1].chmod(0o555)
    else:
        monkeypatch.setattr(_qa_check, "atomic_write_bytes", write_fails)
    try:
        result = run(*INSTALL)

        assert result.exit_code == 1
        assert f"could not write {dests[1]}" in result.output
        assert dests[1].is_dir() and not list(dests[1].iterdir())
        assert stat.S_IMODE(dests[1].stat().st_mode) == (0o555 if locked else 0o755)
        assert installed(dests[0]) is locked
        assert dests[0].is_dir()
    finally:
        dests[1].chmod(0o755)


def write_fails(path: Path, data: bytes) -> None:
    raise OSError(errno.ENOSPC, "No space left on device")


def test_a_failed_refresh_leaves_no_half_written_folder(monkeypatch, repo, dests):
    for folder in dests:
        write_recorded(folder, OLDER, OLDER)
    monkeypatch.setattr(_qa_check, "atomic_write_bytes", write_fails)
    result = run(*INSTALL)

    assert result.exit_code == 1
    for folder in dests:
        assert f"could not write {folder} - No space left on device" in result.output
        assert not folder.exists()


@pytest.mark.parametrize("stuck", ["SKILL.md", "openai.yaml", RECORD])
def test_a_failed_removal_takes_the_skill_first_and_is_not_assumed_finished_later(
    stuck, tmp_path, monkeypatch, repo, dests
):
    assert run(*INSTALL).exit_code == 0
    real = Path.unlink

    def unlink(self: Path, *args, **kwargs) -> None:
        if self.name == stuck and dests[0] in self.parents:
            raise PermissionError(errno.EACCES, "Permission denied")
        real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    result = run(*REMOVE)

    assert result.exit_code == 1
    assert f"could not write {dests[0]} - Permission denied" in result.output
    assert (dests[0] / RECORD).exists()
    assert (dests[0] / "SKILL.md").exists() is (stuck == "SKILL.md")
    assert not dests[1].exists()

    monkeypatch.setattr(Path, "unlink", real)
    left = qa_tree(tmp_path)
    again = run(*REMOVE)

    assert again.exit_code == 0, again.output
    if stuck == "SKILL.md":
        assert qa_tree(tmp_path) == {}
    else:
        assert qa_tree(tmp_path) == left
        assert f"  qa-check: left {dests[0]} as it is. " in again.output


# ── help ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("command", [["adopt"], ["setup", "all"]], ids=" ".join)
def test_help_says_what_the_opt_in_adds_and_what_force_never_does(command):
    def unwrapped(text: str) -> str:
        return "".join(strip_ansi(text).replace("\u2502", "").split())

    result = runner.invoke(app, [*command, "--help"])
    assert result.exit_code == 0, result.output
    shown = unwrapped(result.output)
    skills_help = unwrapped(WITH_SKILLS_OPTION.help)

    assert skills_help in shown
    assert unwrapped(FORCE_OVERWRITE_OPTION.help) in shown
    for sentence in (
        "For Claude Code and Codex, this can install the standalone qa-check skill when no copy "
        "is found and refresh unmodified copies installed by Nauro.",
        "Manual and edited copies stay untouched, even with --force-overwrite.",
    ):
        assert unwrapped(sentence) in skills_help
        assert unwrapped(sentence) in shown
    outdated = unwrapped("where no copy of it exists yet")
    assert outdated not in skills_help
    assert outdated not in shown
    assert "Never applies to qa-check" in FORCE_OVERWRITE_OPTION.help
