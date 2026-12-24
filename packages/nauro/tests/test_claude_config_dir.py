"""Exercise Claude Code integration with an isolated configuration profile."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from nauro.agents import AGENT_NAMES
from nauro.cli.integrations.agents import materialize_agents
from nauro.cli.integrations.claude_user_config import _prune_redundant_user_scope_mcp
from nauro.cli.integrations.skills import (
    OPT_IN_SKILL_NAMES,
    SKILL_NAMES,
    materialize_skills_claude_code,
)
from nauro.cli.main import app
from nauro.setup.render import render
from tests.conftest import git_init, register_v2_repo

runner = CliRunner()


@pytest.fixture
def claude_profile(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("USERPROFILE", str(home))
    profile = tmp_path / "claude profile"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(profile))
    return home, profile


def _status():
    result = runner.invoke(app, ["status", "--no-probe", "--json"])
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    return json.loads(result.stdout)


def test_setup_status_and_remove_use_claude_profile(claude_profile, tmp_path, monkeypatch):
    home, profile = claude_profile
    project = register_v2_repo(tmp_path, "profile-project", monkeypatch=monkeypatch)
    git_init(project.repo)

    setup = ["setup", "all", "--with-skills", "--with-subagents"]
    result = runner.invoke(app, setup)
    assert result.exit_code == 0, result.output

    skill_files = [
        profile / "skills" / name / "SKILL.md"
        for name in (*SKILL_NAMES, *OPT_IN_SKILL_NAMES, "qa-check")
    ]
    agent_files = [profile / "agents" / f"{name}.md" for name in AGENT_NAMES]
    assert all(path.is_file() for path in skill_files + agent_files)
    assert not (home / ".claude" / "skills").exists()
    assert not (home / ".claude" / "agents").exists()
    status = _status()
    assert status["skills"]["core"]["claude"]["current"] == len(SKILL_NAMES)
    assert status["skills"]["opt_in"]["claude"]["current"] == len(OPT_IN_SKILL_NAMES) + 1
    assert status["workflow_agents"]["claude"]["current"] == len(AGENT_NAMES)

    with monkeypatch.context() as default_profile:
        default_profile.delenv("CLAUDE_CONFIG_DIR")
        materialize_skills_claude_code(remove=False, with_skills=True)
        materialize_agents("claude_code", remove=False)

    result = runner.invoke(app, [*setup, "--remove"])
    assert result.exit_code == 0, result.output
    assert all(not path.exists() for path in skill_files + agent_files)
    assert (home / ".claude" / "skills" / SKILL_NAMES[0] / "SKILL.md").is_file()
    assert (home / ".claude" / "agents" / f"{AGENT_NAMES[0]}.md").is_file()
    status = _status()
    assert status["skills"]["core"]["claude"]["present"] == 0
    assert status["skills"]["opt_in"]["claude"]["present"] == 0
    assert status["workflow_agents"]["claude"]["present"] == 0


def test_prune_updates_only_the_selected_claude_config(claude_profile):
    home, profile = claude_profile
    payload = {"mcpServers": {"nauro": {"type": "http", "url": "https://example.test"}}}
    previous = json.dumps(payload)
    for root in (home, profile):
        root.mkdir()
        (root / ".claude.json").write_text(previous, encoding="utf-8")

    outcome = _prune_redundant_user_scope_mcp()

    assert outcome is not None
    assert json.loads((profile / ".claude.json").read_text(encoding="utf-8")) == {}
    assert (home / ".claude.json").read_text(encoding="utf-8") == previous
    assert str(profile / ".claude.json") in render(outcome)[0]


@pytest.mark.parametrize("configured", [None, ""])
def test_default_profile_with_unset_or_empty_override(
    claude_profile, tmp_path, monkeypatch, configured
):
    home, _profile = claude_profile
    register_v2_repo(tmp_path, "profile-project", monkeypatch=monkeypatch)
    if configured is None:
        monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    else:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", configured)

    materialize_skills_claude_code(remove=False)
    materialize_agents("claude_code", remove=False)

    assert (home / ".claude" / "skills" / SKILL_NAMES[0] / "SKILL.md").is_file()
    assert (home / ".claude" / "agents" / f"{AGENT_NAMES[0]}.md").is_file()
    result = runner.invoke(app, ["status", "--no-probe"])
    assert result.exit_code == 0, result.output
    if configured is None:
        assert "CLAUDE_CONFIG_DIR" not in result.stderr
    else:
        assert "  Note: CLAUDE_CONFIG_DIR is set but empty" in result.stderr
    _status()


def test_literal_tilde_profile_is_used_and_reported(claude_profile, tmp_path, monkeypatch):
    home, _profile = claude_profile
    project = register_v2_repo(tmp_path, "profile-project", monkeypatch=monkeypatch)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "~/profile")

    materialize_skills_claude_code(remove=False)
    materialize_agents("claude_code", remove=False)

    target = project.repo / Path("~/profile")
    assert (target / "skills" / SKILL_NAMES[0] / "SKILL.md").is_file()
    assert (target / "agents" / f"{AGENT_NAMES[0]}.md").is_file()
    assert not (home / "profile").exists()
    assert not (home / ".claude").exists()
    result = runner.invoke(app, ["status", "--no-probe"])
    assert result.exit_code == 0, result.output
    assert "  Warning: CLAUDE_CONFIG_DIR is not an absolute path" in result.stderr
    assert str(target) in result.stderr
    _status()
