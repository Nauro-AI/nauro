"""Characterization pins for the ``nauro setup`` command surface.

Pins the observable behavior of ``setup claude-code``, ``setup cursor``,
``setup codex``, and ``setup all`` ahead of the internal restructuring of
the setup module, so move-only changes can be verified behavior-neutral.
Transcripts are pinned as they stand today, including asymmetries (e.g.
``.mcp.json`` re-reports "wrote" on a no-op re-run while codex and hooks
report no-op statuses); a failure here after a refactor means observable
behavior changed, not that this file is wrong.

Rules for this module:

- Every test drives the CLI through ``CliRunner`` on ``nauro.cli.main.app``.
- Expected strings are inline literals; nothing is imported from
  ``nauro.cli.commands.setup`` so a refactor cannot rewrite the expectations
  it is being checked against.
- Projects are registered via ``register_project_v2`` without ``git init``
  so git-hygiene notes stay out of the transcripts.
- stdout and stderr are asserted separately, plus the exact exit code.
- Volatile values are masked via ``normalize_transcript``: the pytest tmp
  dir as ``{TMP}`` and the resolved nauro entrypoint as ``{NAURO_CMD}``.

Seam note: the resolver-warning tests override the conftest probe seam
(``nauro_command.probe_nauro_command`` / ``nauro_command._is_durable_install_path``)
patched by the autouse ``_neutralize_nauro_command_probe`` fixture. They ride
that fixture's existing retarget obligation: if the seam moves, retarget
these overrides together with the fixture.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from nauro.cli.main import app
from nauro.store.registry import register_project_v2
from nauro.store.repo_config import save_repo_config
from nauro.templates.scaffolds import scaffold_project_store
from tests.conftest import git_init, normalize_transcript, snapshot_tree

pytestmark = [
    pytest.mark.skipif(
        os.name == "nt",
        reason="POSIX-shaped transcripts, env-based home redirection, symlink fixtures",
    ),
    pytest.mark.usefixtures("home_at_tmp_path", "cursor_configured"),
]

runner = CliRunner()


# ─── shared notice lines (inline literals, one place per repeated line) ──────

TRY_IT_LINE = 'Try it now from this shell: nauro check-decision "<approach>"\n'

CLAUDE_NEXT_LINE = (
    "Next: start a Claude Code session in one of the repos."
    " The MCP server will start automatically.\n"
)

CURSOR_NEXT_LINE = "Next: open this repo in Cursor and verify that Nauro MCP connects.\n"

CODEX_NEXT_LINE = "Next: run a Codex session - it reads ~/.codex/config.toml on start.\n"

ALL_RESTART_LINE = (
    "Next: start a fresh agent session (Claude Code, Cursor, or Codex) - MCP config and"
    " installed workflow files are read at session start.\n"
)

HOOKS_NOTICE_LINE = (
    "The advisory hook surfaces related decisions as context on each turn (BM25 retrieval)"
    " and never blocks. Start a new Claude Code session in a wired repo for it to take"
    " effect.\n"
)

CODEX_HOOKS_NOTICE_LINE = (
    "Codex skips new or changed hooks until you review and trust them. Start Codex in a"
    " wired repo, then open `/hooks` to review the project hooks.\n"
)

CONNECTOR_NOTICE_LINE = (
    "Claude Code cloud users: name the remote MCP connector exactly `Nauro` so the bundled"
    " @nauro-* subagents' `mcp__claude_ai_Nauro__*` tools resolve.\n"
)

SKILLS_NEEDS_SUBAGENTS_LINE = (
    "nauro-ship-task requires the bundled nauro-* workflow agents (and nauro-loop dispatches"
    " that chain); pass `--with-subagents` to install them too.\n"
)


def _bridge_line(repo: str = "repo") -> str:
    """The bridge status line for a freshly-wired repo, riding the AGENTS.md write."""
    return f"  {{TMP}}/{repo}: CLAUDE.md imports AGENTS.md (Claude Code bridge)\n"


def _register_project(tmp_path: Path, monkeypatch, name="proj", repos=("repo",)):
    """Register a v2 project without ``git init`` and chdir into its first repo.

    No git repo means ``public_surface_git_warnings`` stays silent, keeping
    the pinned transcripts free of environment-dependent hygiene notes.
    """
    paths = []
    for rel in repos:
        p = tmp_path / rel
        p.mkdir()
        paths.append(p)
    pid, store = register_project_v2(name, paths)
    scaffold_project_store(name, store)
    for p in paths:
        save_repo_config(p, {"mode": "local", "id": pid, "name": name})
    monkeypatch.chdir(paths[0])
    return pid, store, paths


def _norm(text: str, tmp_path: Path) -> str:
    return normalize_transcript(text, {str(tmp_path): "{TMP}"})


def _all_add_plain_expected() -> str:
    """The ``setup all`` add transcript for a single-repo project, no flags."""
    return (
        "Configured Nauro for project 'proj' across all surfaces:\n"
        "\n"
        "  {TMP}/repo: wrote nauro to .mcp.json\n"
        "  wrote {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
        "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
        "  {TMP}/repo: no nauro entry to remove\n"
        "  wrote {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
        "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
        "  wrote {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
        "  {TMP}/repo: regenerated AGENTS.md\n"
        + _bridge_line()
        + "\n"
        + ALL_RESTART_LINE
        + "\n"
        + TRY_IT_LINE
    )


# ─── transcript pins ─────────────────────────────────────────────────────────


class TestClaudeCodeTranscripts:
    def test_add(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "claude-code"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj':\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "\n"
            "AGENTS.md:\n"
            "  {TMP}/repo: regenerated AGENTS.md\n"
            + _bridge_line()
            + "\n"
            + CLAUDE_NEXT_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_add_with_hooks(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj':\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "\n"
            "Hooks:\n"
            "  {TMP}/repo: wrote nauro hook to .claude/settings.local.json\n"
            "\n"
            "AGENTS.md:\n"
            "  {TMP}/repo: regenerated AGENTS.md\n"
            + _bridge_line()
            + "\n"
            + CLAUDE_NEXT_LINE
            + "\n"
            + HOOKS_NOTICE_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_add_failed_write_says_setup_did_not_complete(self, tmp_path: Path, monkeypatch):
        """A write that did not land gets the incomplete header, exit 1 and no Next lines."""
        _, _, (repo,) = _register_project(tmp_path, monkeypatch)
        (repo / ".claude").write_text("not a directory\n", encoding="utf-8")

        result = runner.invoke(app, ["setup", "claude-code", "--with-hooks"])

        assert result.exit_code == 1
        assert _norm(result.stdout, tmp_path) == (
            "Nauro setup for project 'proj' did not complete:\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "\n"
            "Hooks:\n"
            "  {TMP}/repo: could not write {TMP}/repo/.claude - File exists\n"
            "\n"
            "AGENTS.md:\n"
            "  {TMP}/repo: regenerated AGENTS.md\n" + _bridge_line()
        )
        assert result.stderr == ""

    def test_remove_after_plain_add(self, tmp_path: Path, monkeypatch):
        """The remove path emits a Hooks section even when no hook was wired."""
        _register_project(tmp_path, monkeypatch)
        assert runner.invoke(app, ["setup", "claude-code"]).exit_code == 0

        result = runner.invoke(app, ["setup", "claude-code", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Removed Nauro for project 'proj':\n"
            "\n"
            "  {TMP}/repo: removed nauro from .mcp.json\n"
            "\n"
            "Hooks:\n"
            "  {TMP}/repo: no nauro hook to remove\n"
        )
        assert result.stderr == ""

    def test_remove_without_prior_setup_reports_nothing_to_remove(
        self, tmp_path: Path, monkeypatch
    ):
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "claude-code", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Nothing to remove for project 'proj':\n"
            "\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "\n"
            "Hooks:\n"
            "  {TMP}/repo: no nauro hook to remove\n"
        )
        assert result.stderr == ""

    def test_remove_of_gitignore_entry_alone_reports_removed(self, tmp_path: Path, monkeypatch):
        """Removing only the managed .gitignore line still counts as a removal.

        After setup in a git repo, the nauro entry is gone from .mcp.json but
        .gitignore still lists it. The header says Nauro was removed, matching
        the gitignore line under it, not "Nothing to remove".
        """
        _, _, (repo,) = _register_project(tmp_path, monkeypatch)
        git_init(repo)
        assert runner.invoke(app, ["setup", "claude-code"]).exit_code == 0
        (repo / ".mcp.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")

        result = runner.invoke(app, ["setup", "claude-code", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Removed Nauro for project 'proj':\n"
            "\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "    removed .mcp.json from .gitignore\n"
            "\n"
            "Hooks:\n"
            "  {TMP}/repo: no nauro hook to remove\n"
        )
        assert result.stderr == ""

    def test_add_preserves_handwritten_agents_md_warns_on_stderr(self, tmp_path: Path, monkeypatch):
        """A marker-less AGENTS.md is preserved and warned about on stderr.

        The only claude_code path that emits stderr routes warn_then_regen's
        warn callback (``typer.echo(msg, err=True)``). A hand-written AGENTS.md
        without Nauro's generation markers is left unchanged, no ``AGENTS.md:``
        stdout section is printed, and the preserve warning lands on stderr.
        Both streams are pinned separately so the warn routing is verified, not
        assumed.
        """
        _pid, _store, paths = _register_project(tmp_path, monkeypatch)
        (paths[0] / "AGENTS.md").write_text("# My AGENTS\n\nhand-written\n", encoding="utf-8")

        result = runner.invoke(app, ["setup", "claude-code"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj':\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "\n" + CLAUDE_NEXT_LINE + "\n" + TRY_IT_LINE
        )
        assert _norm(result.stderr, tmp_path) == (
            "  Warning: existing AGENTS.md is not Nauro-generated; "
            "left unchanged: {TMP}/repo/AGENTS.md\n"
        )
        # The hand-written file is preserved byte-for-byte.
        assert (paths[0] / "AGENTS.md").read_text(
            encoding="utf-8"
        ) == "# My AGENTS\n\nhand-written\n"


class TestCursorTranscripts:
    def test_add(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "cursor"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro (Cursor) for project 'proj':\n"
            "\n"
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "\n"
            + CURSOR_NEXT_LINE
            + "This command writes ~/.cursor/mcp.json and removes owned legacy wiring. "
            "Install Cursor rules and "
            "project agents with 'nauro setup all --with-skills --with-subagents'.\n"
            "\n" + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_remove_after_add(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)
        assert runner.invoke(app, ["setup", "cursor"]).exit_code == 0

        result = runner.invoke(app, ["setup", "cursor", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Removed Nauro (Cursor) for project 'proj':\n"
            "\n"
            "  {TMP}: removed nauro from {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
        )
        assert result.stderr == ""

    def test_remove_without_prior_setup_reports_nothing_to_remove(
        self, tmp_path: Path, monkeypatch
    ):
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "cursor", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Nothing to remove (Cursor) for project 'proj':\n"
            "\n"
            "  {TMP}: no nauro entry to remove\n"
            "  {TMP}/repo: no nauro entry to remove\n"
        )
        assert result.stderr == ""


class TestCodexTranscripts:
    def test_add(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "codex"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
            "\n" + CODEX_NEXT_LINE + "\n" + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_add_with_hooks(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "codex", "--with-hooks"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
            "\n"
            "Hooks:\n"
            "  {TMP}/repo: wrote nauro hooks to .codex/hooks.json\n"
            "\n" + CODEX_NEXT_LINE + "\n" + CODEX_HOOKS_NOTICE_LINE + "\n" + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_remove_with_project_remaining_preserves_entry(self, tmp_path: Path, monkeypatch):
        """With a project still registered, the user-global entry is preserved."""
        _register_project(tmp_path, monkeypatch)
        assert runner.invoke(app, ["setup", "codex", "--with-hooks"]).exit_code == 0

        result = runner.invoke(app, ["setup", "codex", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Codex: preserved nauro entry in {TMP}/.codex/config.toml (1 nauro project"
            " registered; run 'nauro setup all --remove' on the last project to clear this"
            " user-global entry)\n"
            "\n"
            "Hooks:\n"
            "  {TMP}/repo: removed nauro hooks from .codex/hooks.json\n"
        )
        assert result.stderr == ""
        assert (tmp_path / ".codex" / "config.toml").is_file()

    def test_remove_with_empty_registry_clears_entry(self, tmp_path: Path, monkeypatch):
        """No registered projects: the entry is cleared and hook cleanup punts."""
        add = runner.invoke(app, ["setup", "codex"])
        assert add.exit_code == 0

        result = runner.invoke(app, ["setup", "codex", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Codex: removed nauro from {TMP}/.codex/config.toml\n"
            "\n"
            "Hooks:\n"
            "  Project-scoped Codex hooks were not removed because no Nauro project resolves"
            " from this directory. Run this command from each wired repo to remove them.\n"
        )
        assert result.stderr == ""


class TestSetupAllTranscripts:
    def test_add_plain(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "all"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == _all_add_plain_expected()
        assert result.stderr == ""

    def test_add_full_flags(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(
            app, ["setup", "all", "--with-skills", "--with-subagents", "--with-hooks"]
        )

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "  wrote {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/nauro-ship-task/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/nauro-context/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/nauro-loop/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/nauro-interview/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/qa-check/agents/openai.yaml\n"
            "  wrote {TMP}/.claude/skills/qa-check/SKILL.md\n"
            "  installed {TMP}/.claude/agents/nauro-planner.md\n"
            "  installed {TMP}/.claude/agents/nauro-executor.md\n"
            "  installed {TMP}/.claude/agents/nauro-reviewer.md\n"
            "  installed {TMP}/.claude/agents/nauro-tech-lead.md\n"
            "  installed {TMP}/.claude/agents/nauro-investigator.md\n"
            "  {TMP}/repo: wrote nauro hook to .claude/settings.local.json\n"
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-ship-task.mdc\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-context.mdc\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-loop.mdc\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-interview.mdc\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-planner.md\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-executor.md\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-reviewer.md\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-tech-lead.md\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-investigator.md\n"
            "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
            "  wrote {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/nauro-ship-task/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/nauro-context/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/nauro-loop/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/nauro-interview/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/qa-check/agents/openai.yaml\n"
            "  wrote {TMP}/.agents/skills/qa-check/SKILL.md\n"
            "  installed {TMP}/.codex/agents/nauro-planner.toml\n"
            "  installed {TMP}/.codex/agents/nauro-executor.toml\n"
            "  installed {TMP}/.codex/agents/nauro-reviewer.toml\n"
            "  installed {TMP}/.codex/agents/nauro-tech-lead.toml\n"
            "  installed {TMP}/.codex/agents/nauro-investigator.toml\n"
            "  {TMP}/repo: wrote nauro hooks to .codex/hooks.json\n"
            "  {TMP}/repo: regenerated AGENTS.md\n"
            + _bridge_line()
            + "\n"
            + CONNECTOR_NOTICE_LINE
            + "\n"
            + HOOKS_NOTICE_LINE
            + "\n"
            + CODEX_HOOKS_NOTICE_LINE
            + "\n"
            + ALL_RESTART_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_remove_as_last_project(self, tmp_path: Path, monkeypatch):
        """Last project on the machine: user-scope artifacts are cleared too."""
        _register_project(tmp_path, monkeypatch)
        assert runner.invoke(app, ["setup", "all"]).exit_code == 0

        result = runner.invoke(app, ["setup", "all", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Removed Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: removed nauro from .mcp.json\n"
            "  removed {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  no skill at {TMP}/.claude/skills/nauro-ship-task/SKILL.md\n"
            "  no skill at {TMP}/.claude/skills/nauro-context/SKILL.md\n"
            "  no skill at {TMP}/.claude/skills/nauro-loop/SKILL.md\n"
            "  no skill at {TMP}/.claude/skills/nauro-interview/SKILL.md\n"
            "  no skill at {TMP}/.claude/skills/qa-check/SKILL.md\n"
            "  no agent at {TMP}/.claude/agents/nauro-planner.md\n"
            "  no agent at {TMP}/.claude/agents/nauro-executor.md\n"
            "  no agent at {TMP}/.claude/agents/nauro-reviewer.md\n"
            "  no agent at {TMP}/.claude/agents/nauro-tech-lead.md\n"
            "  no agent at {TMP}/.claude/agents/nauro-investigator.md\n"
            "  {TMP}/repo: no nauro hook to remove\n"
            "  {TMP}: removed nauro from {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  no skill at {TMP}/repo/.cursor/rules/nauro-ship-task.mdc\n"
            "  no skill at {TMP}/repo/.cursor/rules/nauro-context.mdc\n"
            "  no skill at {TMP}/repo/.cursor/rules/nauro-loop.mdc\n"
            "  no skill at {TMP}/repo/.cursor/rules/nauro-interview.mdc\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-planner.md\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-executor.md\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-reviewer.md\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-tech-lead.md\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-investigator.md\n"
            "Codex: removed nauro from {TMP}/.codex/config.toml\n"
            "  removed {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  no skill at {TMP}/.agents/skills/nauro-ship-task/SKILL.md\n"
            "  no skill at {TMP}/.agents/skills/nauro-context/SKILL.md\n"
            "  no skill at {TMP}/.agents/skills/nauro-loop/SKILL.md\n"
            "  no skill at {TMP}/.agents/skills/nauro-interview/SKILL.md\n"
            "  no skill at {TMP}/.agents/skills/qa-check/SKILL.md\n"
            "  no agent at {TMP}/.codex/agents/nauro-planner.toml\n"
            "  no agent at {TMP}/.codex/agents/nauro-executor.toml\n"
            "  no agent at {TMP}/.codex/agents/nauro-reviewer.toml\n"
            "  no agent at {TMP}/.codex/agents/nauro-tech-lead.toml\n"
            "  no agent at {TMP}/.codex/agents/nauro-investigator.toml\n"
            "  {TMP}/repo: no nauro Codex hooks to remove\n"
            "  {TMP}/repo: removed generated AGENTS.md\n"
            "  {TMP}/repo: removed CLAUDE.md bridge\n"
        )
        assert result.stderr == ""

    def test_remove_with_other_project_registered(self, tmp_path: Path, monkeypatch):
        """Shared user-scope artifacts are preserved while another project remains."""
        _register_project(tmp_path, monkeypatch)
        other = tmp_path / "other"
        other.mkdir()
        register_project_v2("other", [other])
        assert runner.invoke(app, ["setup", "all"]).exit_code == 0

        result = runner.invoke(app, ["setup", "all", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Removed Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: removed nauro from .mcp.json\n"
            "  preserved ~/.claude/skills/nauro-* (other projects or uncertain registry evidence)\n"
            "  preserved {TMP}/.claude/skills/qa-check "
            "(other projects or uncertain registry evidence)\n"
            "  preserved ~/.claude/agents/nauro-* (other projects or uncertain registry evidence)\n"
            "  {TMP}/repo: no nauro hook to remove\n"
            "  {TMP}: preserved .cursor/mcp.json: other projects or unreadable registry evidence\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  no skill at {TMP}/repo/.cursor/rules/nauro-ship-task.mdc\n"
            "  no skill at {TMP}/repo/.cursor/rules/nauro-context.mdc\n"
            "  no skill at {TMP}/repo/.cursor/rules/nauro-loop.mdc\n"
            "  no skill at {TMP}/repo/.cursor/rules/nauro-interview.mdc\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-planner.md\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-executor.md\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-reviewer.md\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-tech-lead.md\n"
            "  no agent at {TMP}/repo/.cursor/agents/nauro-investigator.md\n"
            "Codex: preserved nauro entry in {TMP}/.codex/config.toml "
            "(other projects or uncertain registry evidence)\n"
            "  preserved ~/.agents/skills/nauro-* (other projects or uncertain registry evidence)\n"
            "  preserved {TMP}/.agents/skills/qa-check "
            "(other projects or uncertain registry evidence)\n"
            "  preserved ~/.codex/agents/nauro-* (other projects or uncertain registry evidence)\n"
            "  {TMP}/repo: no nauro Codex hooks to remove\n"
            "  {TMP}/repo: removed generated AGENTS.md\n"
            "  {TMP}/repo: removed CLAUDE.md bridge\n"
        )
        assert result.stderr == ""
        assert (tmp_path / ".claude" / "skills" / "nauro-adopt" / "SKILL.md").is_file()
        assert (tmp_path / ".agents" / "skills" / "nauro-adopt" / "SKILL.md").is_file()

    def test_add_multi_repo_interleaving(self, tmp_path: Path, monkeypatch):
        """Write global Cursor once, then clean legacy wiring before per-repo rules."""
        _register_project(tmp_path, monkeypatch, repos=("repo1", "repo2"))

        result = runner.invoke(app, ["setup", "all"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo1: wrote nauro to .mcp.json\n"
            "  {TMP}/repo2: wrote nauro to .mcp.json\n"
            "  wrote {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo1: no nauro entry to remove\n"
            "  {TMP}/repo2: no nauro entry to remove\n"
            "  wrote {TMP}/repo1/.cursor/rules/nauro-adopt.mdc\n"
            "  wrote {TMP}/repo2/.cursor/rules/nauro-adopt.mdc\n"
            "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
            "  wrote {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  {TMP}/repo1: regenerated AGENTS.md\n"
            + _bridge_line("repo1")
            + "  {TMP}/repo2: regenerated AGENTS.md\n"
            + _bridge_line("repo2")
            + "\n"
            + ALL_RESTART_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_add_with_skills_only(self, tmp_path: Path, monkeypatch):
        """--with-skills alone installs opt-in skills but no subagents or hooks.

        Opt-in skills land in both skill roots with their Cursor rules; no agents
        are installed, no hooks wired, and the transcript warns that the ship-task
        chain still needs --with-subagents.
        """
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "all", "--with-skills"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "  wrote {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/nauro-ship-task/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/nauro-context/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/nauro-loop/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/nauro-interview/SKILL.md\n"
            "  wrote {TMP}/.claude/skills/qa-check/agents/openai.yaml\n"
            "  wrote {TMP}/.claude/skills/qa-check/SKILL.md\n"
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-ship-task.mdc\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-context.mdc\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-loop.mdc\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-interview.mdc\n"
            "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
            "  wrote {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/nauro-ship-task/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/nauro-context/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/nauro-loop/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/nauro-interview/SKILL.md\n"
            "  wrote {TMP}/.agents/skills/qa-check/agents/openai.yaml\n"
            "  wrote {TMP}/.agents/skills/qa-check/SKILL.md\n"
            "  {TMP}/repo: regenerated AGENTS.md\n"
            + _bridge_line()
            + "\n"
            + SKILLS_NEEDS_SUBAGENTS_LINE
            + "\n"
            + ALL_RESTART_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_add_with_subagents_only(self, tmp_path: Path, monkeypatch):
        """--with-subagents alone installs the four agents but no opt-in skills.

        Only the adopt skill and rule are written, no hooks are wired, and the
        transcript emits the connector-naming notice.
        """
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "all", "--with-subagents"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "  wrote {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  installed {TMP}/.claude/agents/nauro-planner.md\n"
            "  installed {TMP}/.claude/agents/nauro-executor.md\n"
            "  installed {TMP}/.claude/agents/nauro-reviewer.md\n"
            "  installed {TMP}/.claude/agents/nauro-tech-lead.md\n"
            "  installed {TMP}/.claude/agents/nauro-investigator.md\n"
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-planner.md\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-executor.md\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-reviewer.md\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-tech-lead.md\n"
            "  installed {TMP}/repo/.cursor/agents/nauro-investigator.md\n"
            "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
            "  wrote {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  installed {TMP}/.codex/agents/nauro-planner.toml\n"
            "  installed {TMP}/.codex/agents/nauro-executor.toml\n"
            "  installed {TMP}/.codex/agents/nauro-reviewer.toml\n"
            "  installed {TMP}/.codex/agents/nauro-tech-lead.toml\n"
            "  installed {TMP}/.codex/agents/nauro-investigator.toml\n"
            "  {TMP}/repo: regenerated AGENTS.md\n"
            + _bridge_line()
            + "\n"
            + CONNECTOR_NOTICE_LINE
            + "\n"
            + ALL_RESTART_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_add_with_hooks_only(self, tmp_path: Path, monkeypatch):
        """--with-hooks alone wires the Claude and Codex hooks but no subagents.

        Only the adopt skill and rule are written, and the transcript emits both
        hook notices.
        """
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "all", "--with-hooks"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "  wrote {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  {TMP}/repo: wrote nauro hook to .claude/settings.local.json\n"
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
            "  wrote {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  {TMP}/repo: wrote nauro hooks to .codex/hooks.json\n"
            "  {TMP}/repo: regenerated AGENTS.md\n"
            + _bridge_line()
            + "\n"
            + HOOKS_NOTICE_LINE
            + "\n"
            + CODEX_HOOKS_NOTICE_LINE
            + "\n"
            + ALL_RESTART_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert result.stderr == ""

    def test_subagents_rerun_refresh_saves_bak(self, tmp_path: Path, monkeypatch):
        """Re-running --with-subagents over a user-edited agent stashes a .bak.

        Without --force-overwrite the differing file is updated and its prior
        content saved to <name>.md.bak; the unchanged agents report "unchanged".
        """
        _register_project(tmp_path, monkeypatch)
        assert runner.invoke(app, ["setup", "all", "--with-subagents"]).exit_code == 0
        (tmp_path / ".claude" / "agents" / "nauro-planner.md").write_text(
            "USER EDIT\n", encoding="utf-8"
        )

        result = runner.invoke(app, ["setup", "all", "--with-subagents"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "  unchanged {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  updated {TMP}/.claude/agents/nauro-planner.md"
            " (previous saved to nauro-planner.md.bak)\n"
            "  unchanged {TMP}/.claude/agents/nauro-executor.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-reviewer.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-tech-lead.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-investigator.md\n"
            "  {TMP}: {TMP}/.cursor/mcp.json already configured\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  unchanged {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-planner.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-executor.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-reviewer.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-tech-lead.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-investigator.md\n"
            "Codex: nauro already configured in {TMP}/.codex/config.toml\n"
            "  unchanged {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  unchanged {TMP}/.codex/agents/nauro-planner.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-executor.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-reviewer.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-tech-lead.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-investigator.toml\n"
            "\n" + CONNECTOR_NOTICE_LINE + "\n" + ALL_RESTART_LINE + "\n" + TRY_IT_LINE
        )
        assert result.stderr == ""
        assert (tmp_path / ".claude" / "agents" / "nauro-planner.md.bak").read_text(
            encoding="utf-8"
        ) == "USER EDIT\n"

    def test_subagents_rerun_force_overwrite_no_bak(self, tmp_path: Path, monkeypatch):
        """--force-overwrite overwrites a user-edited agent in place with no .bak.

        Re-running --with-subagents --force-overwrite replaces the differing file
        directly and leaves no .bak sibling behind.
        """
        _register_project(tmp_path, monkeypatch)
        assert runner.invoke(app, ["setup", "all", "--with-subagents"]).exit_code == 0
        (tmp_path / ".claude" / "agents" / "nauro-planner.md").write_text(
            "USER EDIT\n", encoding="utf-8"
        )

        result = runner.invoke(app, ["setup", "all", "--with-subagents", "--force-overwrite"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "  unchanged {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  overwrote {TMP}/.claude/agents/nauro-planner.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-executor.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-reviewer.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-tech-lead.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-investigator.md\n"
            "  {TMP}: {TMP}/.cursor/mcp.json already configured\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  unchanged {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-planner.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-executor.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-reviewer.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-tech-lead.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-investigator.md\n"
            "Codex: nauro already configured in {TMP}/.codex/config.toml\n"
            "  unchanged {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  unchanged {TMP}/.codex/agents/nauro-planner.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-executor.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-reviewer.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-tech-lead.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-investigator.toml\n"
            "\n" + CONNECTOR_NOTICE_LINE + "\n" + ALL_RESTART_LINE + "\n" + TRY_IT_LINE
        )
        assert result.stderr == ""
        assert not (tmp_path / ".claude" / "agents" / "nauro-planner.md.bak").exists()

    def test_remove_without_flags_clears_optin_artifacts(self, tmp_path: Path, monkeypatch):
        """Plain --remove clears opt-in skills and workflow agents.

        The flags are implied on teardown. Byte-equal copies are removed.
        User-scope copies are a separate guard, covered when another project
        remains registered.
        """
        _register_project(tmp_path, monkeypatch)
        assert (
            runner.invoke(app, ["setup", "all", "--with-skills", "--with-subagents"]).exit_code == 0
        )

        result = runner.invoke(app, ["setup", "all", "--remove"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Removed Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: removed nauro from .mcp.json\n"
            "  removed {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  removed {TMP}/.claude/skills/nauro-ship-task/SKILL.md\n"
            "  removed {TMP}/.claude/skills/nauro-context/SKILL.md\n"
            "  removed {TMP}/.claude/skills/nauro-loop/SKILL.md\n"
            "  removed {TMP}/.claude/skills/nauro-interview/SKILL.md\n"
            "  removed {TMP}/.claude/skills/qa-check/SKILL.md\n"
            "  removed {TMP}/.claude/skills/qa-check/agents/openai.yaml\n"
            "  removed {TMP}/.claude/agents/nauro-planner.md\n"
            "  removed {TMP}/.claude/agents/nauro-executor.md\n"
            "  removed {TMP}/.claude/agents/nauro-reviewer.md\n"
            "  removed {TMP}/.claude/agents/nauro-tech-lead.md\n"
            "  removed {TMP}/.claude/agents/nauro-investigator.md\n"
            "  {TMP}/repo: no nauro hook to remove\n"
            "  {TMP}: removed nauro from {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-ship-task.mdc\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-context.mdc\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-loop.mdc\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-interview.mdc\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-planner.md\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-executor.md\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-reviewer.md\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-tech-lead.md\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-investigator.md\n"
            "Codex: removed nauro from {TMP}/.codex/config.toml\n"
            "  removed {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  removed {TMP}/.agents/skills/nauro-ship-task/SKILL.md\n"
            "  removed {TMP}/.agents/skills/nauro-context/SKILL.md\n"
            "  removed {TMP}/.agents/skills/nauro-loop/SKILL.md\n"
            "  removed {TMP}/.agents/skills/nauro-interview/SKILL.md\n"
            "  removed {TMP}/.agents/skills/qa-check/SKILL.md\n"
            "  removed {TMP}/.agents/skills/qa-check/agents/openai.yaml\n"
            "  removed {TMP}/.codex/agents/nauro-planner.toml\n"
            "  removed {TMP}/.codex/agents/nauro-executor.toml\n"
            "  removed {TMP}/.codex/agents/nauro-reviewer.toml\n"
            "  removed {TMP}/.codex/agents/nauro-tech-lead.toml\n"
            "  removed {TMP}/.codex/agents/nauro-investigator.toml\n"
            "  {TMP}/repo: no nauro Codex hooks to remove\n"
            "  {TMP}/repo: removed generated AGENTS.md\n"
            "  {TMP}/repo: removed CLAUDE.md bridge\n"
        )
        assert result.stderr == ""
        for root in (".claude/skills", ".agents/skills"):
            directory = tmp_path / root
            assert not directory.exists() or not any(directory.iterdir())
        rules_dir = tmp_path / "repo" / ".cursor" / "rules"
        assert not rules_dir.exists() or not any(rules_dir.iterdir())
        for agents_dir in (
            tmp_path / ".claude" / "agents",
            tmp_path / ".codex" / "agents",
            tmp_path / "repo" / ".cursor" / "agents",
        ):
            assert not agents_dir.exists() or not any(agents_dir.iterdir())

    def test_remove_with_flags_clears_optin_artifacts(self, tmp_path: Path, monkeypatch):
        """Re-passing the opt-in flags on remove clears every opt-in artifact.

        Complement to the orphan case: --remove --with-skills --with-subagents
        strips the opt-in skills (both roots), their Cursor rules, and the four
        subagents alongside the always-installed adopt artifacts, leaving no
        opt-in residue.
        """
        _register_project(tmp_path, monkeypatch)
        assert (
            runner.invoke(app, ["setup", "all", "--with-skills", "--with-subagents"]).exit_code == 0
        )

        result = runner.invoke(
            app, ["setup", "all", "--remove", "--with-skills", "--with-subagents"]
        )

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Removed Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: removed nauro from .mcp.json\n"
            "  removed {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  removed {TMP}/.claude/skills/nauro-ship-task/SKILL.md\n"
            "  removed {TMP}/.claude/skills/nauro-context/SKILL.md\n"
            "  removed {TMP}/.claude/skills/nauro-loop/SKILL.md\n"
            "  removed {TMP}/.claude/skills/nauro-interview/SKILL.md\n"
            "  removed {TMP}/.claude/skills/qa-check/SKILL.md\n"
            "  removed {TMP}/.claude/skills/qa-check/agents/openai.yaml\n"
            "  removed {TMP}/.claude/agents/nauro-planner.md\n"
            "  removed {TMP}/.claude/agents/nauro-executor.md\n"
            "  removed {TMP}/.claude/agents/nauro-reviewer.md\n"
            "  removed {TMP}/.claude/agents/nauro-tech-lead.md\n"
            "  removed {TMP}/.claude/agents/nauro-investigator.md\n"
            "  {TMP}/repo: no nauro hook to remove\n"
            "  {TMP}: removed nauro from {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-ship-task.mdc\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-context.mdc\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-loop.mdc\n"
            "  removed {TMP}/repo/.cursor/rules/nauro-interview.mdc\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-planner.md\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-executor.md\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-reviewer.md\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-tech-lead.md\n"
            "  removed {TMP}/repo/.cursor/agents/nauro-investigator.md\n"
            "Codex: removed nauro from {TMP}/.codex/config.toml\n"
            "  removed {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  removed {TMP}/.agents/skills/nauro-ship-task/SKILL.md\n"
            "  removed {TMP}/.agents/skills/nauro-context/SKILL.md\n"
            "  removed {TMP}/.agents/skills/nauro-loop/SKILL.md\n"
            "  removed {TMP}/.agents/skills/nauro-interview/SKILL.md\n"
            "  removed {TMP}/.agents/skills/qa-check/SKILL.md\n"
            "  removed {TMP}/.agents/skills/qa-check/agents/openai.yaml\n"
            "  removed {TMP}/.codex/agents/nauro-planner.toml\n"
            "  removed {TMP}/.codex/agents/nauro-executor.toml\n"
            "  removed {TMP}/.codex/agents/nauro-reviewer.toml\n"
            "  removed {TMP}/.codex/agents/nauro-tech-lead.toml\n"
            "  removed {TMP}/.codex/agents/nauro-investigator.toml\n"
            "  {TMP}/repo: no nauro Codex hooks to remove\n"
            "  {TMP}/repo: removed generated AGENTS.md\n"
            "  {TMP}/repo: removed CLAUDE.md bridge\n"
        )
        assert result.stderr == ""
        # No opt-in residue: skill roots gone, cursor rules dir emptied, no agents.
        for root in (".claude/skills", ".agents/skills"):
            d = tmp_path / root
            assert not d.exists() or not any(d.iterdir())
        rules_dir = tmp_path / "repo" / ".cursor" / "rules"
        assert not rules_dir.exists() or not any(rules_dir.iterdir())
        agents_dir = tmp_path / ".claude" / "agents"
        assert not agents_dir.exists() or not any(agents_dir.iterdir())
        codex_agents_dir = tmp_path / ".codex" / "agents"
        assert not codex_agents_dir.exists() or not any(codex_agents_dir.iterdir())


# ─── command-level idempotency ───────────────────────────────────────────────


def _tree_bytes(root: Path) -> dict[str, bytes]:
    return {rel: (root / rel).read_bytes() for rel in snapshot_tree(root)}


_AGENTS_TS_PREFIX = "<!-- Auto-generated by Nauro ("


def _mask_agents_md_timestamp(data: bytes) -> bytes:
    """Mask the single UTC-timestamp comment line in an AGENTS.md body."""
    lines = data.decode("utf-8").splitlines(keepends=True)
    masked = [
        "<!-- Auto-generated by Nauro ({TS}). -->\n" if line.startswith(_AGENTS_TS_PREFIX) else line
        for line in lines
    ]
    return "".join(masked).encode("utf-8")


def _assert_trees_identical(first: dict[str, bytes], second: dict[str, bytes]) -> None:
    """Byte-identity across runs; AGENTS.md compared with its timestamp masked.

    AGENTS.md regen is content-conditional, so a rerun normally skips it and
    plain byte-equality would hold; the timestamp mask keeps this assertion
    valid for runs that do rewrite the file.
    """
    assert sorted(first) == sorted(second)
    for rel, before in first.items():
        after = second[rel]
        if rel.rsplit("/", 1)[-1] == "AGENTS.md":
            assert _mask_agents_md_timestamp(before) == _mask_agents_md_timestamp(after), rel
        else:
            assert before == after, rel


class TestCommandIdempotency:
    def test_claude_code_rerun(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        first = runner.invoke(app, ["setup", "claude-code"])
        assert first.exit_code == 0
        tree_first = _tree_bytes(tmp_path)

        second = runner.invoke(app, ["setup", "claude-code"])
        assert second.exit_code == 0

        _assert_trees_identical(tree_first, _tree_bytes(tmp_path))
        # The second run re-reports "wrote" for the JSON MCP sink, but the
        # unchanged AGENTS.md is skipped, so its section disappears entirely.
        assert _norm(second.stdout, tmp_path) == (
            "Configured Nauro for project 'proj':\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "\n" + CLAUDE_NEXT_LINE + "\n" + TRY_IT_LINE
        )
        assert second.stderr == ""

    def test_cursor_rerun(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        first = runner.invoke(app, ["setup", "cursor"])
        assert first.exit_code == 0
        tree_first = _tree_bytes(tmp_path)

        second = runner.invoke(app, ["setup", "cursor"])
        assert second.exit_code == 0

        _assert_trees_identical(tree_first, _tree_bytes(tmp_path))
        assert second.stdout == first.stdout.replace(
            f"wrote nauro to {tmp_path}/.cursor/mcp.json",
            f"{tmp_path}/.cursor/mcp.json already configured",
        )
        assert second.stderr == ""

    def test_codex_rerun(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)

        first = runner.invoke(app, ["setup", "codex"])
        assert first.exit_code == 0
        tree_first = _tree_bytes(tmp_path)

        second = runner.invoke(app, ["setup", "codex"])
        assert second.exit_code == 0

        _assert_trees_identical(tree_first, _tree_bytes(tmp_path))
        # Codex reports an explicit no-op.
        assert _norm(second.stdout, tmp_path) == (
            "Codex: nauro already configured in {TMP}/.codex/config.toml\n"
            "\n" + CODEX_NEXT_LINE + "\n" + TRY_IT_LINE
        )
        assert second.stderr == ""

    def test_all_full_flags_rerun(self, tmp_path: Path, monkeypatch):
        _register_project(tmp_path, monkeypatch)
        args = ["setup", "all", "--with-skills", "--with-subagents", "--with-hooks"]

        first = runner.invoke(app, args)
        assert first.exit_code == 0
        tree_first = _tree_bytes(tmp_path)

        second = runner.invoke(app, args)
        assert second.exit_code == 0

        _assert_trees_identical(tree_first, _tree_bytes(tmp_path))
        # Claude MCP re-reports "wrote". Skills, agents, hooks, Cursor and Codex
        # report explicit no-op statuses. The unchanged AGENTS.md is skipped,
        # so its regen section disappears from the rerun transcript.
        assert _norm(second.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: wrote nauro to .mcp.json\n"
            "  unchanged {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  unchanged {TMP}/.claude/skills/nauro-ship-task/SKILL.md\n"
            "  unchanged {TMP}/.claude/skills/nauro-context/SKILL.md\n"
            "  unchanged {TMP}/.claude/skills/nauro-loop/SKILL.md\n"
            "  unchanged {TMP}/.claude/skills/nauro-interview/SKILL.md\n"
            "  unchanged {TMP}/.claude/skills/qa-check/agents/openai.yaml\n"
            "  unchanged {TMP}/.claude/skills/qa-check/SKILL.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-planner.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-executor.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-reviewer.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-tech-lead.md\n"
            "  unchanged {TMP}/.claude/agents/nauro-investigator.md\n"
            "  {TMP}/repo: nauro hook already present in .claude/settings.local.json\n"
            "  {TMP}: {TMP}/.cursor/mcp.json already configured\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  unchanged {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "  unchanged {TMP}/repo/.cursor/rules/nauro-ship-task.mdc\n"
            "  unchanged {TMP}/repo/.cursor/rules/nauro-context.mdc\n"
            "  unchanged {TMP}/repo/.cursor/rules/nauro-loop.mdc\n"
            "  unchanged {TMP}/repo/.cursor/rules/nauro-interview.mdc\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-planner.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-executor.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-reviewer.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-tech-lead.md\n"
            "  unchanged {TMP}/repo/.cursor/agents/nauro-investigator.md\n"
            "Codex: nauro already configured in {TMP}/.codex/config.toml\n"
            "  unchanged {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  unchanged {TMP}/.agents/skills/nauro-ship-task/SKILL.md\n"
            "  unchanged {TMP}/.agents/skills/nauro-context/SKILL.md\n"
            "  unchanged {TMP}/.agents/skills/nauro-loop/SKILL.md\n"
            "  unchanged {TMP}/.agents/skills/nauro-interview/SKILL.md\n"
            "  unchanged {TMP}/.agents/skills/qa-check/agents/openai.yaml\n"
            "  unchanged {TMP}/.agents/skills/qa-check/SKILL.md\n"
            "  unchanged {TMP}/.codex/agents/nauro-planner.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-executor.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-reviewer.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-tech-lead.toml\n"
            "  unchanged {TMP}/.codex/agents/nauro-investigator.toml\n"
            "  {TMP}/repo: nauro hooks already present in .codex/hooks.json\n"
            "\n"
            + CONNECTOR_NOTICE_LINE
            + "\n"
            + HOOKS_NOTICE_LINE
            + "\n"
            + CODEX_HOOKS_NOTICE_LINE
            + "\n"
            + ALL_RESTART_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert second.stderr == ""


# ─── partial failure end-to-end ──────────────────────────────────────────────


class TestPartialFailure:
    def test_cursor_symlink_in_one_repo_of_two(self, tmp_path: Path, monkeypatch):
        """A symlinked .cursor in repo1 refuses only that repo's Cursor artifacts.

        Everything else (both .mcp.json files, global Cursor, repo2's rules, codex,
        skills, both AGENTS.md files) is still configured, and the command
        exits 0.
        """
        _pid, _store, paths = _register_project(tmp_path, monkeypatch, repos=("repo1", "repo2"))
        outside = tmp_path / "outside"
        outside.mkdir()
        (paths[0] / ".cursor").symlink_to(outside)

        result = runner.invoke(app, ["setup", "all"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo1: wrote nauro to .mcp.json\n"
            "  {TMP}/repo2: wrote nauro to .mcp.json\n"
            "  wrote {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo1: refused to modify {TMP}/repo1/.cursor/mcp.json:"
            " {TMP}/repo1/.cursor is a symlink; Nauro does not write through symlinks in a"
            " repo checkout\n"
            "  {TMP}/repo2: no nauro entry to remove\n"
            "  {TMP}/repo1: refused to modify {TMP}/repo1/.cursor/rules/nauro-adopt.mdc:"
            " {TMP}/repo1/.cursor is a symlink; Nauro does not write through symlinks in a"
            " repo checkout\n"
            "  wrote {TMP}/repo2/.cursor/rules/nauro-adopt.mdc\n"
            "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
            "  wrote {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  {TMP}/repo1: regenerated AGENTS.md\n"
            + _bridge_line("repo1")
            + "  {TMP}/repo2: regenerated AGENTS.md\n"
            + _bridge_line("repo2")
            + "\n"
            + ALL_RESTART_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert result.stderr == ""
        # Refused path untouched: nothing written through the planted link.
        assert (paths[0] / ".cursor").is_symlink()
        assert list(outside.iterdir()) == []
        # Everything else configured.
        assert (paths[0] / ".mcp.json").is_file()
        assert (paths[0] / "AGENTS.md").is_file()
        assert (tmp_path / ".cursor" / "mcp.json").is_file()
        assert not (paths[1] / ".cursor" / "mcp.json").exists()
        assert (paths[1] / ".cursor" / "rules" / "nauro-adopt.mdc").is_file()
        assert (tmp_path / ".codex" / "config.toml").is_file()
        assert (tmp_path / ".claude" / "skills" / "nauro-adopt" / "SKILL.md").is_file()

    def test_mcp_json_symlink_single_repo(self, tmp_path: Path, monkeypatch):
        """A symlinked .mcp.json refuses only that artifact; the rest proceeds."""
        _pid, _store, paths = _register_project(tmp_path, monkeypatch)
        outside = tmp_path / "outside.json"
        outside.write_text("{}")
        (paths[0] / ".mcp.json").symlink_to(outside)

        result = runner.invoke(app, ["setup", "all"])

        assert result.exit_code == 0
        assert _norm(result.stdout, tmp_path) == (
            "Configured Nauro for project 'proj' across all surfaces:\n"
            "\n"
            "  {TMP}/repo: refused to modify {TMP}/repo/.mcp.json: it is a symlink; Nauro"
            " does not write through symlinks in a repo checkout\n"
            "  wrote {TMP}/.claude/skills/nauro-adopt/SKILL.md\n"
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n"
            "  wrote {TMP}/repo/.cursor/rules/nauro-adopt.mdc\n"
            "Codex: wrote nauro to {TMP}/.codex/config.toml\n"
            "  wrote {TMP}/.agents/skills/nauro-adopt/SKILL.md\n"
            "  {TMP}/repo: regenerated AGENTS.md\n"
            + _bridge_line()
            + "\n"
            + ALL_RESTART_LINE
            + "\n"
            + TRY_IT_LINE
        )
        assert result.stderr == ""
        assert (paths[0] / ".mcp.json").is_symlink()
        assert outside.read_text() == "{}"
        assert (tmp_path / ".cursor" / "mcp.json").is_file()
        assert not (paths[0] / ".cursor" / "mcp.json").exists()
        assert (paths[0] / "AGENTS.md").is_file()


# ─── resolver warning shape ──────────────────────────────────────────────────


def _interpreter_sibling() -> str:
    """The nauro console script next to the running interpreter.

    Mirrors the resolver's sibling discovery so the expected {NAURO_CMD}
    value can be computed without importing the setup module. Both warning
    variants resolve to the sibling when one exists; skip when the test
    interpreter has none, since the resolver would then pick a different
    fallback shape.
    """
    bindir = Path(sys.executable).parent
    for name in ("nauro", "nauro.exe"):
        candidate = bindir / name
        if candidate.is_file():
            return str(candidate)
    pytest.skip("no nauro console script next to the test interpreter")


class TestResolverWarningShape:
    def test_fragile_path_warning_once_on_stderr(self, tmp_path: Path, monkeypatch):
        """Nothing durable but the sibling runs: one fragile warning per invocation."""
        from nauro.cli import nauro_command

        sibling = _interpreter_sibling()
        monkeypatch.setattr(nauro_command, "_is_durable_install_path", lambda path: False)
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "all"])

        assert result.exit_code == 1
        assert _norm(result.stdout, tmp_path) == _all_add_plain_expected().removesuffix(
            "\n" + ALL_RESTART_LINE + "\n" + TRY_IT_LINE
        ).replace(
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n",
            "  {TMP}: could not configure {TMP}/.cursor/mcp.json: "
            "no working durable absolute Nauro executable; "
            "run 'pipx install nauro' or 'uv tool install nauro', then retry\n",
        ).replace(
            "Configured Nauro for project 'proj' across all surfaces:\n",
            "Nauro setup for project 'proj' across all surfaces did not complete:\n",
        )
        assert not (tmp_path / ".cursor" / "mcp.json").exists()
        assert normalize_transcript(
            result.stderr, {sibling: "{NAURO_CMD}", str(tmp_path): "{TMP}"}
        ) == (
            "WARNING: recording nauro from a project virtualenv ({NAURO_CMD}).\n"
            "  This path breaks if the repo's virtualenv is rebuilt, moved, or corrupted,"
            " silently killing Nauro's MCP server and hooks. Install nauro durably (pipx"
            " install nauro, or uv tool install nauro) and re-run 'nauro setup all'.\n"
        )

    def test_unresolved_warning_once_on_stderr(self, tmp_path: Path, monkeypatch):
        """No candidate runs at all: one unresolved warning per invocation."""
        from nauro.cli import nauro_command

        sibling = _interpreter_sibling()
        monkeypatch.setattr(nauro_command, "probe_nauro_command", lambda cmd, **kwargs: False)
        _register_project(tmp_path, monkeypatch)

        result = runner.invoke(app, ["setup", "all"])

        assert result.exit_code == 1
        assert _norm(result.stdout, tmp_path) == _all_add_plain_expected().removesuffix(
            "\n" + ALL_RESTART_LINE + "\n" + TRY_IT_LINE
        ).replace(
            "  {TMP}: wrote nauro to {TMP}/.cursor/mcp.json\n"
            "  {TMP}/repo: no nauro entry to remove\n",
            "  {TMP}: could not configure {TMP}/.cursor/mcp.json: "
            "no working durable absolute Nauro executable; "
            "run 'pipx install nauro' or 'uv tool install nauro', then retry\n",
        ).replace(
            "Configured Nauro for project 'proj' across all surfaces:\n",
            "Nauro setup for project 'proj' across all surfaces did not complete:\n",
        )
        assert not (tmp_path / ".cursor" / "mcp.json").exists()
        assert normalize_transcript(
            result.stderr, {sibling: "{NAURO_CMD}", str(tmp_path): "{TMP}"}
        ) == (
            "WARNING: could not validate a working nauro; recorded '{NAURO_CMD}'.\n"
            "  Nauro's MCP server and hooks will not work until nauro is installed on a"
            " durable PATH (pipx install nauro, or uv tool install nauro), then re-run"
            " 'nauro setup all'.\n"
        )
