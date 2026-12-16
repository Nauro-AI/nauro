"""Every regeneration path preserves a repository's own AGENTS.md."""

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from nauro.cli.main import app
from nauro.store.registry import register_project_v2
from nauro.store.snapshot import list_snapshots
from nauro.templates.agents_md import generate_agents_md, regenerate_agents_md_for_project
from nauro.templates.scaffolds import scaffold_project_store
from tests.conftest import register_v2_repo

runner = CliRunner()

SENTINEL = b"# Hand-written agent rules\n\nKeep these instructions.\n"


def test_regenerate_preserves_unmanaged_agents_md(tmp_path: Path):
    v2 = register_v2_repo(tmp_path, "preserveproj", chdir=False)
    (v2.repo / "AGENTS.md").write_bytes(SENTINEL)

    updated = regenerate_agents_md_for_project(v2.pid, v2.store_path)

    assert updated == []
    assert (v2.repo / "AGENTS.md").read_bytes() == SENTINEL


@pytest.mark.parametrize(
    "original",
    [
        b"",
        SENTINEL,
        b"# Our rules\r\nLegacy: caf\xe9\r\n\r\n## Skills\r\nRead me.\r\n# Manual\r\nKeep me.",
        f"# Our rules\n\n```md\n{generate_agents_md('example', 'payload')}```\n".encode(),
        f"{generate_agents_md('example', 'payload')}\n# Extra project rules\nKeep me.\n".encode(),
    ],
    ids=["empty", "handwritten", "manual-and-skills", "quoted-example", "appended-rules"],
)
def test_sync_keeps_custom_instructions_until_owner_moves_them(tmp_path, monkeypatch, original):
    project = register_v2_repo(tmp_path, "myproj", monkeypatch=monkeypatch)
    path = project.repo / "AGENTS.md"
    path.write_bytes(original)

    result = runner.invoke(app, ["sync"])

    assert result.exit_code == 0, result.output
    assert path.read_bytes() == original
    assert f"left unchanged: {path}" in result.stderr
    assert "Updated AGENTS.md" not in result.stdout
    assert not (project.repo / "CLAUDE.md").exists()
    assert list_snapshots(project.store_path)

    backup = path.with_suffix(".md.bak")
    path.rename(backup)
    result = runner.invoke(app, ["sync"])
    assert result.exit_code == 0, result.output
    assert "## Project: myproj" in path.read_text(encoding="utf-8")
    assert backup.read_bytes() == original


@pytest.mark.parametrize(
    "prefix,domain", [("# AGENTS.md\n", "nauro.dev"), ("\ufeff# AGENTS.md\n\n", "nauro.ai")]
)
def test_sync_recognizes_formatted_and_legacy_guidance(tmp_path, monkeypatch, prefix, domain):
    project = register_v2_repo(tmp_path, "myproj", monkeypatch=monkeypatch)
    path = project.repo / "AGENTS.md"
    previous = generate_agents_md("myproj", "Stale content", manual_section="Keep me.")
    previous = previous.replace("# AGENTS.md\n", prefix, 1).replace("nauro.ai", domain)
    path.write_bytes(previous.replace("\n", "\r\n").encode())

    status = runner.invoke(app, ["status", "--no-probe"])
    assert status.exit_code == 0, status.output
    assert "AGENTS.md     active (1/1 repos)" in status.output
    result = runner.invoke(app, ["sync"])
    assert result.exit_code == 0, result.output
    refreshed = path.read_text(encoding="utf-8")
    assert "Stale content" not in refreshed
    assert "Keep me." in refreshed


def test_sync_checks_ownership_in_every_associated_repo(tmp_path, monkeypatch):
    managed, custom, missing = [tmp_path / name for name in ("managed", "custom", "missing")]
    for repo in (managed, custom, missing):
        repo.mkdir()
    _, store = register_project_v2("myproj", [managed, custom, missing])
    scaffold_project_store("myproj", store)
    (managed / "AGENTS.md").write_text(
        generate_agents_md("myproj", "Stale content", manual_section="Keep my note."),
        encoding="utf-8",
    )
    (custom / "AGENTS.md").write_bytes(SENTINEL)
    (custom / "CLAUDE.md").write_bytes(b"# Claude rules\n")
    monkeypatch.chdir(managed)

    result = runner.invoke(app, ["sync", "--push-only"])

    assert result.exit_code == 0, result.output
    assert (custom / "AGENTS.md").read_bytes() == SENTINEL
    assert (custom / "CLAUDE.md").read_bytes() == b"# Claude rules\n"
    assert f"left unchanged: {custom / 'AGENTS.md'}" in result.stderr
    assert f"Updated AGENTS.md: {custom}" not in result.stdout
    refreshed = (managed / "AGENTS.md").read_text(encoding="utf-8")
    assert "Stale content" not in refreshed
    assert "Keep my note." in refreshed
    assert "## Project: myproj" in (missing / "AGENTS.md").read_text(encoding="utf-8")
    assert list_snapshots(store)


@pytest.mark.skipif(os.name == "nt", reason="symlink creation requires extra Windows privileges")
def test_sync_refuses_symlink(tmp_path: Path, monkeypatch):
    v2 = register_v2_repo(tmp_path, "linkproj", monkeypatch=monkeypatch)
    outside = tmp_path / "outside-agents.md"
    outside.write_text("untouchable")
    (v2.repo / "AGENTS.md").symlink_to(outside)

    result = runner.invoke(app, ["sync"])

    assert result.exit_code == 0, result.output
    assert "refused to modify" in result.stderr
    assert (v2.repo / "AGENTS.md").is_symlink()
    assert outside.read_text() == "untouchable"


def test_setup_all_preserves_hand_written_agents_md(tmp_path: Path, monkeypatch):
    """``setup all`` leaves a hand-written AGENTS.md byte-identical and warns."""
    monkeypatch.setenv("HOME", str(tmp_path))
    repo = tmp_path / "myrepo"
    repo.mkdir()
    _, store_path = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store_path)
    monkeypatch.chdir(repo)
    (repo / "AGENTS.md").write_bytes(SENTINEL)

    result = runner.invoke(app, ["setup", "all"])
    assert result.exit_code == 0, result.output

    assert (repo / "AGENTS.md").read_bytes() == SENTINEL
    assert "existing AGENTS.md is not Nauro-generated" in result.output
    assert "regenerated AGENTS.md" not in result.output
