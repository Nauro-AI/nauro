"""The packaged ``qa-check`` skill is the standalone one, in the source tree and in builds."""

from __future__ import annotations

import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

from nauro.skills import load_qa_check_files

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
