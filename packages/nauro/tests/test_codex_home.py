"""Exercise user-global Codex wiring with an isolated configuration root."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from nauro.cli.integrations.agents import agent_path, materialize_agents
from nauro.cli.integrations.codex_config import (
    _configure_codex,
    codex_config_path,
    recorded_codex_command,
)
from nauro.cli.integrations.skills import materialize_skills_codex
from nauro.cli.main import app
from nauro.setup.outcomes import CodexConfigKind
from nauro.setup.render import render
from nauro.store.registry import register_project_v2
from nauro.templates.scaffolds import scaffold_project_store

runner = CliRunner()


@pytest.fixture
def codex_profile(tmp_path, monkeypatch):
    home = tmp_path / "user"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    profile = tmp_path / "codex profile"
    monkeypatch.setenv("CODEX_HOME", str(profile))
    return home, profile


def test_setup_status_and_remove_use_codex_home(codex_profile):
    home, profile = codex_profile
    config = profile / "config.toml"
    assert codex_config_path() == config

    result = runner.invoke(app, ["setup", "codex"])
    assert result.exit_code == 0, result.output
    assert f"it reads {config} on start." in result.output
    assert "[mcp_servers.nauro]" in config.read_text(encoding="utf-8")
    wired, recorded = recorded_codex_command()
    assert wired and recorded

    assert _configure_codex(remove=True).kind is CodexConfigKind.REMOVED
    assert recorded_codex_command() == (False, None)
    assert not (home / ".codex").exists()


def test_setup_remove_preserves_shared_entry_in_codex_home(codex_profile, tmp_path):
    home, profile = codex_profile
    repo = tmp_path / "registered-repo"
    repo.mkdir()
    register_project_v2("still-here", [repo])
    assert _configure_codex(remove=False).kind is CodexConfigKind.WROTE

    result = runner.invoke(app, ["setup", "codex", "--remove"])
    assert result.exit_code == 0, result.output
    assert f"preserved nauro entry in {profile / 'config.toml'}" in result.output
    assert recorded_codex_command()[0]
    assert not (home / ".codex").exists()


def _register_one_project(tmp_path):
    repo = tmp_path / "registered-repo"
    repo.mkdir(exist_ok=True)
    register_project_v2("still-here", [repo])


def test_setup_remove_without_codex_config_reports_nothing_to_remove(codex_profile, tmp_path):
    home, profile = codex_profile
    _register_one_project(tmp_path)

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert f"Codex: no nauro entry to remove in {profile / 'config.toml'}" in result.output
    assert "preserved nauro entry" not in result.output
    assert not profile.exists()
    assert not (home / ".codex").exists()


def test_setup_remove_with_only_other_codex_entries_reports_nothing_to_remove(
    codex_profile, tmp_path
):
    home, profile = codex_profile
    _register_one_project(tmp_path)
    profile.mkdir(parents=True)
    config = profile / "config.toml"
    config.write_text('[mcp_servers.other]\ncommand = "other"\n', encoding="utf-8")
    before = config.read_bytes()

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert f"Codex: no nauro entry to remove in {config}" in result.output
    assert "preserved nauro entry" not in result.output
    assert config.read_bytes() == before
    assert not (home / ".codex").exists()


def test_setup_remove_with_nauro_entry_present_preserves_it_unchanged(codex_profile, tmp_path):
    home, profile = codex_profile
    _register_one_project(tmp_path)
    assert _configure_codex(remove=False).kind is CodexConfigKind.WROTE
    config = profile / "config.toml"
    before = config.read_bytes()

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert f"preserved nauro entry in {config}" in result.output
    assert config.read_bytes() == before
    assert not (home / ".codex").exists()


def test_setup_remove_with_invalid_codex_config_keeps_preserved_line(codex_profile, tmp_path):
    home, profile = codex_profile
    _register_one_project(tmp_path)
    profile.mkdir(parents=True)
    config = profile / "config.toml"
    config.write_text("this is [not valid toml\n", encoding="utf-8")
    before = config.read_bytes()

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert f"preserved nauro entry in {config}" in result.output
    assert config.read_bytes() == before
    assert not (home / ".codex").exists()


def test_setup_remove_with_duplicate_codex_key_keeps_preserved_line(codex_profile, tmp_path):
    home, profile = codex_profile
    _register_one_project(tmp_path)
    profile.mkdir(parents=True)
    config = profile / "config.toml"
    config.write_text(
        '[mcp_servers.nauro]\ncommand = "nauro"\ncommand = "nauro"\n', encoding="utf-8"
    )
    before = config.read_bytes()

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert f"preserved nauro entry in {config}" in result.output
    assert config.read_bytes() == before
    assert not (home / ".codex").exists()


def test_setup_remove_with_split_duplicate_key_keeps_preserved_line(codex_profile, tmp_path):
    home, profile = codex_profile
    _register_one_project(tmp_path)
    profile.mkdir(parents=True)
    config = profile / "config.toml"
    config.write_text(
        '[mcp_servers]\nnauro = {}\n[other]\n[mcp_servers.nauro]\ncommand = "x"\n', encoding="utf-8"
    )
    before = config.read_bytes()

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert f"preserved nauro entry in {config}" in result.output
    assert config.read_bytes() == before
    assert not (home / ".codex").exists()


def test_setup_remove_with_split_duplicate_tools_table_keeps_preserved_line(
    codex_profile, tmp_path
):
    home, profile = codex_profile
    _register_one_project(tmp_path)
    profile.mkdir(parents=True)
    config = profile / "config.toml"
    config.write_text(
        "[[mcp_servers.nauro.tools]]\n[other]\n[[mcp_servers.nauro.tools]]\n", encoding="utf-8"
    )
    before = config.read_bytes()

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert f"preserved nauro entry in {config}" in result.output
    assert config.read_bytes() == before
    assert not (home / ".codex").exists()


def test_setup_remove_with_split_duplicate_unrelated_table_keeps_preserved_line(
    codex_profile, tmp_path
):
    home, profile = codex_profile
    _register_one_project(tmp_path)
    profile.mkdir(parents=True)
    config = profile / "config.toml"
    config.write_text("[profiles]\nwork = {}\n[other]\n[profiles.work]\n", encoding="utf-8")
    before = config.read_bytes()

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert f"preserved nauro entry in {config}" in result.output
    assert config.read_bytes() == before
    assert not (home / ".codex").exists()


def test_setup_remove_with_deeply_nested_codex_config_keeps_preserved_line(codex_profile, tmp_path):
    home, profile = codex_profile
    _register_one_project(tmp_path)
    profile.mkdir(parents=True)
    config = profile / "config.toml"
    config.write_text("x = " + "[" * 1000 + "\n", encoding="utf-8")
    before = config.read_bytes()

    result = runner.invoke(app, ["setup", "codex", "--remove"])

    assert result.exit_code == 0, result.output
    assert f"preserved nauro entry in {config}" in result.output
    assert config.read_bytes() == before
    assert not (home / ".codex").exists()


def test_agents_paths_and_preservation_use_codex_home(codex_profile):
    home, profile = codex_profile
    assert agent_path("codex", "nauro-planner") == profile / "agents" / "nauro-planner.toml"
    [outcome] = materialize_agents("codex", remove=True, clear_user_scope=False)
    assert f"preserved {profile / 'agents'}/nauro-*" in render(outcome)[0]
    assert not (home / ".codex").exists()


def test_only_active_codex_home_is_migrated(codex_profile, tmp_path, monkeypatch):
    home, profile = codex_profile
    repo = tmp_path / "registered-repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    _, store = register_project_v2("project", [repo])
    scaffold_project_store("project", store)
    legacy = profile / "skills" / "nauro-adopt"
    other = home / ".codex" / "skills" / "nauro-adopt"
    for directory in (legacy, other):
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text("legacy skill", encoding="utf-8")

    result = runner.invoke(app, ["status", "--no-probe"])
    assert result.exit_code == 0, result.output
    assert f"1 legacy Nauro skill copy under {profile / 'skills'}" in result.output

    materialize_skills_codex(remove=False)

    assert not legacy.exists()
    backup = profile / "nauro-skill-backups" / "nauro-adopt" / "SKILL.md"
    assert backup.read_text(encoding="utf-8") == "legacy skill"
    assert (other / "SKILL.md").read_text(encoding="utf-8") == "legacy skill"
    assert (home / ".agents" / "skills" / "nauro-adopt" / "SKILL.md").is_file()
    result = runner.invoke(app, ["status", "--no-probe"])
    assert result.exit_code == 0, result.output
    assert "legacy Nauro skill" not in result.output


@pytest.mark.parametrize("override", [None, ""])
def test_default_codex_home(tmp_path, monkeypatch, override):
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    if override is not None:
        monkeypatch.setenv("CODEX_HOME", override)
    assert codex_config_path() == Path.home() / ".codex" / "config.toml"
