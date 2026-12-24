"""Filesystem inventory pins for the onboarding commands.

Pins the full set of files each onboarding flow (``adopt``, ``init``,
``attach``) leaves behind across the repo and the fake home directory, ahead
of the internal restructuring of the setup module. Inventories are asserted
with set equality over ``snapshot_tree`` plus ordered section-marker checks
on the output; full transcripts are not pinned here because ``adopt``
requires a real git repo, whose hygiene notes vary with the environment.

Setup and removal also retain the per-store migration lock when they acquire it.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from typer.testing import CliRunner

from nauro.cli.main import app
from nauro.store.migration_admission import migration_lock_path
from nauro.store.registry import register_project_v2
from nauro.sync import cloud_projects
from nauro.templates.scaffolds import scaffold_project_store
from tests.conftest import git_init, seed_auth_config, snapshot_tree

runner = CliRunner()

EXAMPLE_PID = "01KQ6AZGNA0B3QBF67NBXP3S45"

# Written by every flow below: the registry and its filelock sibling, both
# under NAURO_HOME (tmp_path here).
BOOKKEEPING = {"registry.json", "registry.lock"}


pytestmark = pytest.mark.usefixtures("home_at_tmp_path", "cursor_configured")


def _make_git_repo(tmp_path: Path, monkeypatch) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git_init(repo)
    monkeypatch.chdir(repo)
    return repo


def _repo_pid(repo: Path) -> str:
    return json.loads((repo / ".nauro" / "config.json").read_text(encoding="utf-8"))["id"]


def _store_files(pid: str) -> set[str]:
    """The scaffolded store files for a project id, relative to NAURO_HOME."""
    return {
        f"projects/{pid}/decisions/001-initial-setup.md",
        f"projects/{pid}/open-questions.md",
        f"projects/{pid}/project.md",
        f"projects/{pid}/stack.md",
        f"projects/{pid}/state_current.md",
    }


def _assert_markers_in_order(text: str, markers: list[str]) -> None:
    pos = 0
    for marker in markers:
        idx = text.find(marker, pos)
        assert idx != -1, f"marker missing or out of order: {marker!r}\n---\n{text}"
        pos = idx + len(marker)


def test_adopt_default_inventory(tmp_path: Path, monkeypatch):
    repo = _make_git_repo(tmp_path, monkeypatch)

    result = runner.invoke(app, ["adopt", "--name", "proj"])

    assert result.exit_code == 0
    pid = _repo_pid(repo)
    assert snapshot_tree(tmp_path) == sorted(
        BOOKKEEPING
        | _store_files(pid)
        | {
            ".agents/skills/nauro-adopt/SKILL.md",
            ".claude/skills/nauro-adopt/SKILL.md",
            ".codex/config.toml",
            ".cursor/mcp.json",
            "repo/.cursor/rules/nauro-adopt.mdc",
            "repo/.gitignore",
            "repo/.mcp.json",
            "repo/.nauro/config.json",
            "repo/AGENTS.md",
            "repo/CLAUDE.md",
        }
    )
    _assert_markers_in_order(
        result.stdout,
        [
            "Adopted project 'proj' (id: ",
            "Wiring MCP and installing skills across surfaces:",
            "wrote nauro to .mcp.json",
            "added .mcp.json to .gitignore",
            f"wrote nauro to {tmp_path / '.cursor/mcp.json'}",
            "no nauro entry to remove",
            "Codex: wrote nauro to ",
            "regenerated AGENTS.md",
            "CLAUDE.md imports AGENTS.md (Claude Code bridge)",
            "Next: restart your agent and invoke the nauro-adopt skill",
        ],
    )


def test_adopt_with_skills_and_subagents_inventory(tmp_path: Path, monkeypatch):
    repo = _make_git_repo(tmp_path, monkeypatch)

    result = runner.invoke(app, ["adopt", "--name", "proj", "--with-skills", "--with-subagents"])

    assert result.exit_code == 0
    pid = _repo_pid(repo)
    assert snapshot_tree(tmp_path) == sorted(
        BOOKKEEPING
        | _store_files(pid)
        | {
            ".agents/skills/nauro-adopt/SKILL.md",
            ".agents/skills/nauro-context/SKILL.md",
            ".agents/skills/nauro-interview/SKILL.md",
            ".agents/skills/nauro-loop/SKILL.md",
            ".agents/skills/nauro-ship-task/SKILL.md",
            ".agents/skills/qa-check/.nauro-install.json",
            ".agents/skills/qa-check/SKILL.md",
            ".agents/skills/qa-check/agents/openai.yaml",
            ".claude/agents/nauro-executor.md",
            ".claude/agents/nauro-planner.md",
            ".claude/agents/nauro-reviewer.md",
            ".claude/agents/nauro-tech-lead.md",
            ".claude/agents/nauro-investigator.md",
            ".claude/skills/nauro-adopt/SKILL.md",
            ".claude/skills/nauro-context/SKILL.md",
            ".claude/skills/nauro-interview/SKILL.md",
            ".claude/skills/nauro-loop/SKILL.md",
            ".claude/skills/nauro-ship-task/SKILL.md",
            ".claude/skills/qa-check/.nauro-install.json",
            ".claude/skills/qa-check/SKILL.md",
            ".claude/skills/qa-check/agents/openai.yaml",
            ".codex/agents/nauro-executor.toml",
            ".codex/agents/nauro-planner.toml",
            ".codex/agents/nauro-reviewer.toml",
            ".codex/agents/nauro-tech-lead.toml",
            ".codex/agents/nauro-investigator.toml",
            ".codex/config.toml",
            "repo/.cursor/agents/nauro-executor.md",
            "repo/.cursor/agents/nauro-planner.md",
            "repo/.cursor/agents/nauro-reviewer.md",
            "repo/.cursor/agents/nauro-tech-lead.md",
            "repo/.cursor/agents/nauro-investigator.md",
            ".cursor/mcp.json",
            "repo/.cursor/rules/nauro-adopt.mdc",
            "repo/.cursor/rules/nauro-context.mdc",
            "repo/.cursor/rules/nauro-interview.mdc",
            "repo/.cursor/rules/nauro-loop.mdc",
            "repo/.cursor/rules/nauro-ship-task.mdc",
            "repo/.gitignore",
            "repo/.mcp.json",
            "repo/.nauro/config.json",
            "repo/AGENTS.md",
            "repo/CLAUDE.md",
        }
    )
    _assert_markers_in_order(
        result.stdout,
        [
            "Adopted project 'proj' (id: ",
            "Wiring MCP and installing skills across surfaces:",
            "wrote nauro to .mcp.json",
            "installed ",
            "Claude Code cloud users: name the remote MCP connector exactly `Nauro`",
            "Next: restart your agent and invoke the nauro-adopt skill",
        ],
    )


def test_adopt_no_setup_and_skills_inventory(tmp_path: Path, monkeypatch):
    repo = _make_git_repo(tmp_path, monkeypatch)

    result = runner.invoke(app, ["adopt", "--name", "proj", "--no-setup-and-skills"])

    assert result.exit_code == 0
    pid = _repo_pid(repo)
    # Registration + store only: no surface wiring and no AGENTS.md.
    assert snapshot_tree(tmp_path) == sorted(
        BOOKKEEPING | _store_files(pid) | {"repo/.nauro/config.json"}
    )
    _assert_markers_in_order(
        result.stdout,
        [
            "Adopted project 'proj' (id: ",
            "Next: restart your agent and invoke the nauro-adopt skill",
        ],
    )
    assert "Wiring MCP and installing skills across surfaces:" not in result.stdout


def test_adopt_remove_round_trip_inventory(tmp_path: Path, monkeypatch):
    """Un-adopt inverts adoption up to the pinned residue.

    The residue: the store (left intact by design), the registry, and
    ``~/.codex/config.toml``, whose nauro entry is removed while the emptied
    file survives teardown.
    """
    repo = _make_git_repo(tmp_path, monkeypatch)
    pre = snapshot_tree(tmp_path)

    adopt = runner.invoke(app, ["adopt", "--name", "proj"])
    assert adopt.exit_code == 0
    pid = _repo_pid(repo)

    result = runner.invoke(app, ["adopt", "--remove", "--yes"])

    assert result.exit_code == 0
    assert snapshot_tree(tmp_path) == sorted(
        set(pre)
        | BOOKKEEPING
        | _store_files(pid)
        | {".codex/config.toml", migration_lock_path(tmp_path / "projects" / pid).name}
    )
    _assert_markers_in_order(
        result.stdout,
        [
            "Removing Nauro integration across surfaces:",
            "removed nauro from .mcp.json",
            f"removed nauro from {tmp_path / '.cursor/mcp.json'}",
            "Codex: removed nauro from ",
            "removed generated AGENTS.md",
            f"removed project registry entry {pid}",
            "store left intact: ",
            "Done. Restart your agent so it drops the Nauro MCP server.",
        ],
    )


def test_init_with_repo_association_inventory(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()

    result = runner.invoke(app, ["init", "myproj", "--add-repo", str(repo)])

    assert result.exit_code == 0
    pid = _repo_pid(repo)
    # init registers and scaffolds but wires no surfaces; AGENTS.md and its
    # Claude Code bridge (written at the shared regen seam) are the only repo
    # artifacts beyond the per-repo config.
    assert snapshot_tree(tmp_path) == sorted(
        BOOKKEEPING
        | _store_files(pid)
        | {"repo/.nauro/config.json", "repo/AGENTS.md", "repo/CLAUDE.md"}
    )
    _assert_markers_in_order(
        result.stdout,
        [
            "Initialized project 'myproj'",
            "  Project id: ",
            "  Store: ",
            "  Repo:  ",
            "Next: run 'nauro setup claude-code' to connect your agent",
        ],
    )


def test_attach_happy_path_inventory(tmp_path: Path, monkeypatch):
    """Cloud attach installs a complete record before local registration."""
    seed_auth_config()
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    monkeypatch.setenv("NAURO_API_URL", "https://example.test")

    def handler(method, url, **kwargs):
        return httpx.Response(
            200,
            json=[
                {
                    "project_id": EXAMPLE_PID,
                    "name": "team-proj",
                    "role": "viewer",
                    "created_at": "2026-04-27T00:00:00Z",
                }
            ],
            request=httpx.Request(method, url),
        )

    def restore(_project_id, destination, _reporter=None):
        scaffold_project_store("team-proj", destination)
        return destination

    with (
        patch.object(cloud_projects.httpx, "request", side_effect=handler),
        patch("nauro.cli.commands.attach.restore_cloud_store", side_effect=restore),
    ):
        result = runner.invoke(app, ["attach", EXAMPLE_PID])

    assert result.exit_code == 0
    assert snapshot_tree(tmp_path) == sorted(
        BOOKKEEPING
        | {"config.json", "repo/.nauro/config.json", "repo/AGENTS.md", "repo/CLAUDE.md"}
        | _store_files(EXAMPLE_PID)
        | {migration_lock_path(tmp_path / "projects" / EXAMPLE_PID).name}
    )
    _assert_markers_in_order(
        result.stdout,
        [
            "Attached 'team-proj' to ",
            f"  Project id: {EXAMPLE_PID}",
            "  Store: ",
        ],
    )


def test_adopt_remove_last_repo_keeps_user_scope_for_other_project(tmp_path: Path, monkeypatch):
    """Removing a project's last repo preserves user-scope artifacts while a
    second project remains registered.

    The gate is registry-wide, not project-scoped: the other project never
    wired any surface, yet its bare registry entry is enough to preserve the
    shared skills and the codex entry.
    """
    repo = _make_git_repo(tmp_path, monkeypatch)
    adopt = runner.invoke(app, ["adopt", "--name", "proj"])
    assert adopt.exit_code == 0
    pid = _repo_pid(repo)

    other = tmp_path / "other"
    other.mkdir()
    register_project_v2("other", [other])

    result = runner.invoke(app, ["adopt", "--remove", "--yes"])

    assert result.exit_code == 0
    assert snapshot_tree(tmp_path) == sorted(
        BOOKKEEPING
        | _store_files(pid)
        | {migration_lock_path(tmp_path / "projects" / pid).name}
        | {
            ".agents/skills/nauro-adopt/SKILL.md",
            ".claude/skills/nauro-adopt/SKILL.md",
            ".codex/config.toml",
            ".cursor/mcp.json",
        }
    )
    # The preserved codex file still carries the nauro entry, not an
    # emptied table.
    assert "[mcp_servers.nauro]" in (tmp_path / ".codex" / "config.toml").read_text(
        encoding="utf-8"
    )
    _assert_markers_in_order(
        result.stdout,
        [
            "Removing Nauro integration across surfaces:",
            "preserved ~/.claude/skills/nauro-* (other projects or uncertain registry evidence)",
            "preserved ~/.claude/agents/nauro-* (other projects or uncertain registry evidence)",
            "Codex: preserved nauro entry in ",
            "preserved ~/.agents/skills/nauro-* (other projects or uncertain registry evidence)",
            f"removed project registry entry {pid}",
        ],
    )
