"""Tests for nauro note auto-regen of AGENTS.md and input validation.

`nauro note` writes a decision or question to the store and then regenerates
AGENTS.md in every associated repo so MCP-disconnected agents see the update
without requiring a separate `nauro sync`. These tests lock in the contract.
"""

from pathlib import Path

import pytest
from nauro_core.constants import MAX_QUESTION_LENGTH, MAX_RATIONALE_LENGTH
from typer.testing import CliRunner

from nauro.cli.main import app
from nauro.store.registry import register_project_v2
from nauro.templates.agents_md import generate_agents_md
from nauro.templates.scaffolds import scaffold_project_store

runner = CliRunner()


def test_note_decision_refreshes_agents_md(tmp_path: Path, monkeypatch):
    """A decision logged via `nauro note` shows up in the repo's AGENTS.md."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["note", "Use Postgres for v2 storage"])
    assert result.exit_code == 0, result.output

    agents_md = repo / "AGENTS.md"
    assert agents_md.exists()
    content = agents_md.read_text()
    # The new decision's title appears under Recent Decisions.
    assert "Use Postgres for v2 storage" in content
    # Per-repo regen line surfaced in the user's output.
    assert "Updated AGENTS.md" in result.output
    assert str(repo) in result.output
    # Ordering: store-write summary first, then regen lines. Locks in the
    # output shape so a future refactor that reorders echoes doesn't slip by.
    assert result.output.index("Decision recorded") < result.output.index("Updated AGENTS.md")


def test_note_question_refreshes_agents_md(tmp_path: Path, monkeypatch):
    """A question logged via `nauro note` shows up under Open Questions."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["note", "Should we use Postgres or SQLite?"])
    assert result.exit_code == 0, result.output

    agents_md = repo / "AGENTS.md"
    assert agents_md.exists()
    content = agents_md.read_text()
    assert "Should we use Postgres or SQLite?" in content
    assert "Updated AGENTS.md" in result.output


def test_note_decision_refreshes_all_associated_repos(tmp_path: Path, monkeypatch):
    """Multi-repo project: every associated repo's AGENTS.md gets refreshed."""
    repo1 = tmp_path / "repo1"
    repo2 = tmp_path / "repo2"
    repo1.mkdir()
    repo2.mkdir()
    _pid, store = register_project_v2("myproj", [repo1, repo2])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo1)

    result = runner.invoke(app, ["note", "Pick GraphQL over REST"])
    assert result.exit_code == 0, result.output

    for repo in (repo1, repo2):
        agents_md = repo / "AGENTS.md"
        assert agents_md.exists(), f"AGENTS.md missing in {repo}"
        assert "Pick GraphQL over REST" in agents_md.read_text()


def test_note_preserves_unmanaged_agents_md(tmp_path: Path, monkeypatch):
    """An AGENTS.md without Nauro's markers stays byte-identical across note."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    # The Manual heading alone does not establish ownership.
    sentinel = b"# AGENTS.md\n\n# Manual\n\nHand-written guidance the user wrote.\n"
    (repo / "AGENTS.md").write_bytes(sentinel)

    result = runner.invoke(app, ["note", "Adopt strict TypeScript"])
    assert result.exit_code == 0, result.output

    assert (repo / "AGENTS.md").read_bytes() == sentinel
    assert "existing AGENTS.md is not Nauro-generated" in result.output
    assert "left unchanged" in result.output


def test_note_refreshes_nauro_generated_agents_md(tmp_path: Path, monkeypatch):
    """A Nauro-generated AGENTS.md is still refreshed; `# Manual` survives."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    seeded = generate_agents_md(
        "myproj",
        "seed payload",
        manual_section="Hand-written guidance the user wrote.",
    )
    (repo / "AGENTS.md").write_text(seeded, encoding="utf-8")

    result = runner.invoke(app, ["note", "Adopt strict TypeScript"])
    assert result.exit_code == 0, result.output

    content = (repo / "AGENTS.md").read_text()
    assert "Adopt strict TypeScript" in content
    assert "Hand-written guidance the user wrote." in content
    assert "seed payload" not in content
    assert "Updated AGENTS.md" in result.output


def test_note_warns_about_missing_repo_paths(tmp_path: Path, monkeypatch):
    """Stale registry paths trigger the same warning `nauro sync` prints,
    and AGENTS.md is still written to the repos that do exist."""
    live_repo = tmp_path / "live"
    stale_repo = tmp_path / "stale"  # never mkdir'd
    live_repo.mkdir()
    _pid, store = register_project_v2("myproj", [live_repo, stale_repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(live_repo)

    result = runner.invoke(app, ["note", "Move billing to Stripe"])
    assert result.exit_code == 0, result.output

    # Warning surfaced for the stale path.
    assert "repo path does not exist" in result.output
    assert str(stale_repo) in result.output
    # The live repo still got its AGENTS.md refreshed.
    assert (live_repo / "AGENTS.md").exists()
    assert "Move billing to Stripe" in (live_repo / "AGENTS.md").read_text()


def test_note_question_with_rationale_warns(tmp_path: Path, monkeypatch):
    """--rationale on the question path is ignored, and the user is told so."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app, ["note", "Should we shard the database?", "--rationale", "scaling pressure"]
    )
    assert result.exit_code == 0, result.output
    assert "Warning: --rationale/--confidence apply to decisions only" in result.output
    # Still recorded as a question, not a decision.
    assert "Question added" in result.output


def test_note_question_with_confidence_warns(tmp_path: Path, monkeypatch):
    """A non-default --confidence on the question path triggers the warning."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "--question", "Which queue to use", "-c", "high"])
    assert result.exit_code == 0, result.output
    assert "Warning: --rationale/--confidence apply to decisions only" in result.output


@pytest.mark.parametrize("confidence", ["bogus", ""])
@pytest.mark.parametrize("args", [["Which cache?"], ["Which cache", "--question"]])
def test_note_question_ignores_an_invalid_confidence(
    tmp_path: Path, monkeypatch, args: list[str], confidence: str
):
    """A question is recorded whatever --confidence says, with the one warning."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    decisions_before = sorted((store / "decisions").glob("*.md"))

    result = runner.invoke(app, ["note", *args, "-c", confidence])
    assert result.exit_code == 0, result.output
    assert result.stderr == (
        "Warning: --rationale/--confidence apply to decisions only; ignored for this question.\n"
    )
    assert args[0] in (store / "open-questions.md").read_text()
    assert sorted((store / "decisions").glob("*.md")) == decisions_before


@pytest.mark.parametrize("confidence", ["bogus", ""])
@pytest.mark.parametrize("args", [["Use Redis"], ["Which cache?", "--decision"], [""]])
def test_note_decision_rejects_an_invalid_confidence(
    tmp_path: Path, monkeypatch, args: list[str], confidence: str
):
    """A decision with an invalid --confidence is a usage error and records nothing."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    decisions_before = sorted((store / "decisions").glob("*.md"))
    questions_before = (store / "open-questions.md").read_text()

    result = runner.invoke(app, ["note", *args, "-c", confidence])
    assert result.exit_code == 2, result.output
    assert result.stdout == ""
    assert (
        f"Error: Invalid value for '--confidence' / '-c': {confidence!r} "
        "is not one of high, medium, low.\n"
    ) in result.stderr
    assert sorted((store / "decisions").glob("*.md")) == decisions_before
    assert (store / "open-questions.md").read_text() == questions_before


def test_note_both_question_and_decision_warns(tmp_path: Path, monkeypatch):
    """--question and --decision together warn that --question wins."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "Pick a message broker", "--question", "--decision"])
    assert result.exit_code == 0, result.output
    assert "Warning: --question and --decision were both passed; --question wins" in result.output
    assert "Question added" in result.output


def test_note_plain_decision_no_warning(tmp_path: Path, monkeypatch):
    """The decision path with --rationale emits no flag-usage warning."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "Use Postgres", "--rationale", "battle-tested"])
    assert result.exit_code == 0, result.output
    assert "Warning: --rationale/--confidence apply to decisions only" not in result.output
    assert "Warning: --question and --decision" not in result.output


def _latest_decision_body(store) -> str:
    files = [f for f in (store / "decisions").glob("*.md") if f.name != "001-initial-setup.md"]
    assert len(files) == 1
    return files[0].read_text(encoding="utf-8")


def test_note_blank_rationale_falls_back_to_title(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "Use Z", "--rationale", "   "])

    assert result.exit_code == 0, result.output
    body = _latest_decision_body(store).split("## Decision", 1)[1].strip()
    assert body == "Use Z"


def test_note_empty_rationale_falls_back_to_title(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "Use Z", "--rationale", ""])

    assert result.exit_code == 0, result.output
    body = _latest_decision_body(store).split("## Decision", 1)[1].strip()
    assert body == "Use Z"


def test_note_rationale_with_text_is_stored_as_given(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "Use Z", "--rationale", " because "])

    assert result.exit_code == 0, result.output
    body = _latest_decision_body(store).split("## Decision", 1)[1].strip()
    assert body == "because"


def test_note_empty_string_rejects(tmp_path: Path, monkeypatch):
    """Empty text is rejected before any store write."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", ""])
    assert result.exit_code == 1
    assert "cannot be empty" in result.output
    decisions_dir = store / "decisions"
    decision_files = sorted(decisions_dir.glob("*.md"))
    assert decision_files == [decisions_dir / "001-initial-setup.md"]


def test_note_whitespace_only_rejects(tmp_path: Path, monkeypatch):
    """Whitespace-only text is rejected before any store write."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "   "])
    assert result.exit_code == 1
    assert "cannot be empty" in result.output
    decisions_dir = store / "decisions"
    decision_files = sorted(decisions_dir.glob("*.md"))
    assert decision_files == [decisions_dir / "001-initial-setup.md"]


def test_note_nonempty_text_succeeds(tmp_path: Path, monkeypatch):
    """Non-empty text records a decision — the guard does not block valid input."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "Use Redis for session storage"])
    assert result.exit_code == 0, result.output
    decisions_dir = store / "decisions"
    # Count only decision documents: depending on the filelock version, the
    # write may leave <name>.lock / .lock artifacts behind in the directory.
    new_files = [f for f in decisions_dir.glob("*.md") if f.name != "001-initial-setup.md"]
    assert len(new_files) == 1
    assert "use-redis-for-session-storage" in new_files[0].name


def test_note_survives_a_failing_agents_md_regen(tmp_path: Path, monkeypatch):
    """The decision is recorded and reported even when the regen fails."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    def _boom(*_args, **_kwargs):
        raise OSError("AGENTS.md is not writable")

    monkeypatch.setattr("nauro.store.post_commit.warn_then_regen", _boom)

    result = runner.invoke(app, ["note", "Use Postgres for v2 storage"])

    assert result.exit_code == 0, result.output
    assert "Decision recorded" in result.stdout
    assert "AGENTS.md regeneration failed" in result.stderr
    new_files = [f for f in (store / "decisions").glob("*.md") if f.name != "001-initial-setup.md"]
    assert len(new_files) == 1


def test_note_decision_over_max_title_length_rejects(tmp_path: Path, monkeypatch):
    """A 301-character decision title exits 1, reports limit and length, and writes nothing."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    agents_md = repo / "AGENTS.md"
    agents_md.write_text("# Seed AGENTS.md\n", encoding="utf-8")
    overlong_title = "A" * 301

    result = runner.invoke(app, ["note", overlong_title])

    assert result.exit_code == 1
    assert "300" in result.stderr
    assert "301" in result.stderr
    assert "--rationale" in result.stderr
    decisions_dir = store / "decisions"
    assert sorted(decisions_dir.glob("*.md")) == [decisions_dir / "001-initial-setup.md"]
    assert agents_md.read_text(encoding="utf-8") == "# Seed AGENTS.md\n"


def test_note_question_over_max_length_rejects(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)
    open_questions = store / "open-questions.md"
    before = open_questions.read_text(encoding="utf-8")

    question = "x" * MAX_QUESTION_LENGTH + "?"
    result = runner.invoke(app, ["note", "-q", question])

    assert result.exit_code == 1
    assert result.stderr == (
        f"Question exceeds maximum length of {MAX_QUESTION_LENGTH} characters "
        f"(got {MAX_QUESTION_LENGTH + 1}).\n"
    )
    assert open_questions.read_text(encoding="utf-8") == before


def test_note_question_at_max_length_succeeds(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    question = "x" * (MAX_QUESTION_LENGTH - 1) + "?"
    result = runner.invoke(app, ["note", "-q", question])

    assert result.exit_code == 0, result.output


def test_note_rationale_over_max_length_rejects(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)
    decisions_dir = store / "decisions"
    before = sorted(decisions_dir.glob("*.md"))

    result = runner.invoke(app, ["note", "Pick sqlite", "-r", "y" * (MAX_RATIONALE_LENGTH + 1)])

    assert result.exit_code == 1
    assert result.stderr == (
        f"Rationale exceeds maximum length of {MAX_RATIONALE_LENGTH} characters "
        f"(got {MAX_RATIONALE_LENGTH + 1}).\n"
    )
    assert sorted(decisions_dir.glob("*.md")) == before


def test_note_rationale_at_max_length_succeeds(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["note", "Pick sqlite", "-r", "y" * MAX_RATIONALE_LENGTH])

    assert result.exit_code == 0, result.output


def test_note_decision_at_max_title_length_succeeds(tmp_path: Path, monkeypatch):
    """A decision title of exactly 300 characters is accepted and recorded."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    boundary_title = "A" * 300
    result = runner.invoke(app, ["note", boundary_title])

    assert result.exit_code == 0, result.output
    assert "Decision recorded" in result.output
    decisions_dir = store / "decisions"
    new_files = [f for f in decisions_dir.glob("*.md") if f.name != "001-initial-setup.md"]
    assert len(new_files) == 1
    assert boundary_title in new_files[0].read_text(encoding="utf-8")


def test_note_question_over_max_title_length_succeeds(tmp_path: Path, monkeypatch):
    """A 400-character note ending in '?' is still recorded as a question."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    long_question = ("Q" * 399) + "?"
    result = runner.invoke(app, ["note", long_question])

    assert result.exit_code == 0, result.output
    assert "Question added" in result.output
    assert long_question in (store / "open-questions.md").read_text(encoding="utf-8")


def test_note_rejects_newline_in_decision(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    decisions_before = sorted((store / "decisions").glob("*.md"))
    result = runner.invoke(app, ["note", "First line\nSecond line"])

    assert result.exit_code == 1
    assert "Note text must be a single line; put details in --rationale." in result.output
    assert sorted((store / "decisions").glob("*.md")) == decisions_before


def test_note_rejects_newline_in_question(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    questions_path = store / "open-questions.md"
    questions_before = questions_path.read_text(encoding="utf-8")
    result = runner.invoke(app, ["note", "-q", "Question?\nMore detail"])

    assert result.exit_code == 1
    assert "Note text must be a single line; put details in --rationale." in result.output
    assert questions_path.read_text(encoding="utf-8") == questions_before


def test_note_rejects_crlf_in_decision(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    decisions_before = sorted((store / "decisions").glob("*.md"))
    result = runner.invoke(app, ["note", "First line\r\nSecond line"])

    assert result.exit_code == 1
    assert "Note text must be a single line; put details in --rationale." in result.output
    assert sorted((store / "decisions").glob("*.md")) == decisions_before


def test_note_accepts_single_line_decision_and_question(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    dec_res = runner.invoke(app, ["note", "Single-line decision"])
    q_res = runner.invoke(app, ["note", "-q", "Single-line question?"])

    assert dec_res.exit_code == 0, dec_res.output
    assert q_res.exit_code == 0, q_res.output


def test_note_refuses_a_title_an_active_decision_already_has(tmp_path: Path, monkeypatch):
    """A second decision with an active decision's title is refused and nothing is written.

    The comparison matches `propose-decision` and `nauro doctor`: case-insensitive,
    whitespace collapsed. The refusal leaves the decisions directory, the journal and
    AGENTS.md untouched.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    first = runner.invoke(app, ["note", "Use Postgres", "--rationale", "Relational data"])
    assert first.exit_code == 0, first.output

    agents_md = repo / "AGENTS.md"
    agents_before = agents_md.read_text(encoding="utf-8")
    decisions_before = sorted((store / "decisions").glob("*.md"))
    journal = store / "journal" / "events.jsonl"
    journal_before = journal.read_bytes()

    result = runner.invoke(app, ["note", "use  postgres", "--rationale", "Another reason"])

    assert result.exit_code == 1
    assert result.stderr == (
        "Error: An active decision already has this title: D2 "
        "(decisions/002-use-postgres.md). Nothing was recorded.\n"
    )
    assert sorted((store / "decisions").glob("*.md")) == decisions_before
    assert journal.read_bytes() == journal_before
    assert agents_md.read_text(encoding="utf-8") == agents_before


def test_note_records_a_title_whose_decision_is_superseded(tmp_path: Path, monkeypatch):
    """A title that matches only a superseded decision is still recorded."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    first = runner.invoke(app, ["note", "Use Postgres", "--rationale", "Relational data"])
    assert first.exit_code == 0, first.output

    superseded = runner.invoke(
        app,
        [
            "propose-decision",
            "The service is single-tenant and runs on one machine, so a server is unnecessary.",
            "--title",
            "Use SQLite",
            "--operation",
            "supersede",
            "--affected-decision-id",
            "D2",
        ],
    )
    assert superseded.exit_code == 0, superseded.output

    result = runner.invoke(app, ["note", "Use Postgres", "--rationale", "Revisited"])

    assert result.exit_code == 0, result.output
    assert "Decision recorded" in result.output


def test_note_records_a_question_whose_text_matches_a_decision_title(tmp_path: Path, monkeypatch):
    """The duplicate-title refusal covers decisions only, never questions."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    first = runner.invoke(app, ["note", "Use Postgres", "--rationale", "Relational data"])
    assert first.exit_code == 0, first.output

    result = runner.invoke(app, ["note", "--question", "Use Postgres"])

    assert result.exit_code == 0, result.output
    assert "Question added" in result.output
    assert "Use Postgres" in (store / "open-questions.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("title", ["!!!", "🎉", "---"])
def test_note_warns_on_decision_title_without_word_chars(tmp_path: Path, monkeypatch, title: str):
    """A decision title whose slug is empty still saves, with a warning on stderr."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["note", "--rationale", "no word in title", "--", title])

    assert result.exit_code == 0, result.output
    saved = store / "decisions" / "002-.md"
    assert saved.exists()
    assert f"# 002 — {title}" in saved.read_text(encoding="utf-8").splitlines()
    assert (
        "Warning: The title has no letter or digit, so the file is named 002-.md." in result.stderr
    )


def test_note_accepts_decision_title_with_trailing_punctuation(tmp_path: Path, monkeypatch):
    """Titles that still keep at least one letter or digit in their slug succeed."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["note", "a!!!"])

    assert result.exit_code == 0, result.output
    assert "has no letter or digit" not in result.stderr
    new_files = [f for f in (store / "decisions").glob("*.md") if f.name != "001-initial-setup.md"]
    assert [f.name for f in new_files] == ["002-a.md"]


def test_note_accepts_question_without_word_chars(tmp_path: Path, monkeypatch):
    """The empty-slug warning applies to decisions only; questions have no filename slug."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _pid, store = register_project_v2("myproj", [repo])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["note", "???"])

    assert result.exit_code == 0, result.output
    assert "has no letter or digit" not in result.stderr
    assert "Question added" in result.output
