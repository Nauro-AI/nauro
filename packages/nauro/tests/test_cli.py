"""Tests for the Nauro CLI commands."""

from pathlib import Path

from typer.testing import CliRunner

from nauro.cli.main import app
from nauro.store.registry import register_project_v2
from nauro.store.snapshot import capture_snapshot
from nauro.templates.scaffolds import scaffold_project_store
from tests._ansi import strip_ansi

runner = CliRunner()


def test_app_shows_help():
    """Running nauro with no args should show help."""
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "nauro" in result.output.lower()
    normalized = " ".join(strip_ansi(result.output).split())
    assert (
        "Decision system for software built with AI. Keep your project's direction "
        "in human hands as agents do more of the work." in normalized
    )
    assert "doctrine once" not in result.output


def test_version_flag_matches_package_metadata():
    """`nauro --version` reports the installed package version.

    Regression guard: prior to 0.5.1 the version was hardcoded in
    __init__.py and drifted from pyproject.toml across releases.
    """
    from importlib.metadata import version

    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"nauro {version('nauro')}"


def test_init_command(tmp_path: Path, monkeypatch):
    """nauro init should create an id-keyed project store."""
    from nauro.store.registry import find_projects_by_name_v2

    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["init", "testproj"])
    assert result.exit_code == 0
    assert "Initialized project" in result.output
    assert "Next:" in result.output

    matches = find_projects_by_name_v2("testproj")
    assert len(matches) == 1
    pid, _entry = matches[0]
    assert (tmp_path / "projects" / pid / "project.md").exists()
    assert (tmp_path / "projects" / pid / "decisions" / "001-initial-setup.md").exists()


def test_note_command(tmp_path: Path, monkeypatch):
    """nauro note should accept a message."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "Use Postgres"])
    assert result.exit_code == 0
    assert "Decision recorded" in result.output
    # 002 because 001-initial-setup is scaffolded — now shows full path
    assert "002-use-postgres.md" in result.output


def test_note_refuses_a_question_over_the_store_limit(tmp_path: Path, monkeypatch):
    """Issue #806: `note -q` enforces the question limit that `flag-question` enforces."""
    from nauro_core.constants import MAX_QUESTION_LENGTH

    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    question = "x" * (MAX_QUESTION_LENGTH + 1) + "?"
    result = runner.invoke(app, ["note", "-q", question])

    assert result.exit_code == 1
    assert (
        f"Question exceeds maximum length of {MAX_QUESTION_LENGTH} characters "
        f"(got {len(question)})." in result.output
    )
    assert "Question added" not in result.output
    assert (
        not (store / "open-questions.md").exists()
        or "x" * 100 not in (store / "open-questions.md").read_text()
    )


def test_note_refuses_a_rationale_over_the_store_limit(tmp_path: Path, monkeypatch):
    """Issue #806: `note -r` enforces the rationale limit that `propose-decision` enforces."""
    from nauro_core.constants import MAX_RATIONALE_LENGTH

    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    rationale = "y" * (MAX_RATIONALE_LENGTH + 1)
    result = runner.invoke(app, ["note", "Pick sqlite", "-r", rationale])

    assert result.exit_code == 1
    assert (
        f"Rationale exceeds maximum length of {MAX_RATIONALE_LENGTH} characters "
        f"(got {len(rationale)})." in result.output
    )
    assert "Decision recorded" not in result.output
    assert [f.name for f in (store / "decisions").glob("002-*")] == []


def test_note_accepts_text_at_exactly_the_limits(tmp_path: Path, monkeypatch):
    """Issue #806: text at exactly the limit is accepted, as it is in the other commands."""
    from nauro_core.constants import MAX_QUESTION_LENGTH, MAX_RATIONALE_LENGTH

    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    question = "x" * (MAX_QUESTION_LENGTH - 1) + "?"
    assert len(question) == MAX_QUESTION_LENGTH
    result = runner.invoke(app, ["note", "-q", question])
    assert result.exit_code == 0, result.output
    assert "Question added" in result.output

    rationale = "y" * MAX_RATIONALE_LENGTH
    result = runner.invoke(app, ["note", "Pick sqlite", "-r", rationale])
    assert result.exit_code == 0, result.output
    assert "Decision recorded" in result.output


def test_note_ignores_the_rationale_limit_for_a_question(tmp_path: Path, monkeypatch):
    """Issue #806: --rationale is ignored for questions, so its limit does not apply."""
    from nauro_core.constants import MAX_RATIONALE_LENGTH

    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app, ["note", "-q", "Pick sqlite?", "-r", "y" * (MAX_RATIONALE_LENGTH + 1)]
    )
    assert result.exit_code == 0, result.output
    assert "Question added" in result.output


def test_sync_command(tmp_path: Path, monkeypatch):
    """nauro sync should capture a snapshot."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["sync"])
    assert result.exit_code == 0
    assert "local-only project; nothing to upload" in result.output


def test_log_command(tmp_path: Path, monkeypatch):
    """nauro log should list snapshots."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    capture_snapshot(store, trigger="test sync")

    result = runner.invoke(app, ["log"])
    assert result.exit_code == 0
    assert "v001" in result.output


# --- --project flag tests ---


def test_note_with_project_flag_overrides_cwd(tmp_path: Path, monkeypatch):
    """--project flag should resolve the named project regardless of cwd."""
    # Register two projects
    _pid_a, store_a = register_project_v2("alpha", [tmp_path / "repo_a"])
    _pid_b, store_b = register_project_v2("beta", [tmp_path / "repo_b"])
    scaffold_project_store("alpha", store_a)
    scaffold_project_store("beta", store_b)

    # cwd is repo_a, but --project targets beta
    (tmp_path / "repo_a").mkdir(exist_ok=True)
    monkeypatch.chdir(tmp_path / "repo_a")

    result = runner.invoke(app, ["note", "--project", "beta", "Targeted decision"])
    assert result.exit_code == 0
    assert "beta" in result.output
    # Decision should be in beta's store (002+), not alpha's (only 001-initial-setup)
    beta_decisions = [
        f for f in (store_b / "decisions").glob("*.md") if not f.name.startswith("001-")
    ]
    alpha_decisions = [
        f for f in (store_a / "decisions").glob("*.md") if not f.name.startswith("001-")
    ]
    assert beta_decisions
    assert not alpha_decisions


def test_project_flag_unknown_name_gives_error(tmp_path: Path, monkeypatch):
    """--project with an unknown name should error and list available projects."""
    _pid, store = register_project_v2("realproj", [tmp_path])
    scaffold_project_store("realproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["note", "--project", "nope", "Test"])
    assert result.exit_code == 1
    assert "Unknown project 'nope'" in result.output
    assert "realproj" in result.output


def test_no_project_flag_no_cwd_match_gives_error(tmp_path: Path, monkeypatch):
    """Missing --project and no cwd match should error with available projects."""
    _pid, store = register_project_v2("faraway", [tmp_path / "elsewhere"])
    scaffold_project_store("faraway", store)

    # cwd doesn't match any registered repo
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    monkeypatch.chdir(unrelated)

    result = runner.invoke(app, ["note", "Orphan decision"])
    assert result.exit_code == 1
    assert "No project found" in result.output
    assert "faraway" in result.output
    assert "--project" in result.output


def test_no_cwd_match_suggests_project_by_dirname(tmp_path: Path, monkeypatch):
    """When cwd dirname matches a local project name, suggest init --add-repo."""
    old_repo = tmp_path / "old_location" / "myapp"
    old_repo.mkdir(parents=True)
    _pid, store = register_project_v2("myapp", [old_repo])
    scaffold_project_store("myapp", store)

    # Clone/move to a new location with same dirname
    new_repo = tmp_path / "new_location" / "myapp"
    new_repo.mkdir(parents=True)
    monkeypatch.chdir(new_repo)

    result = runner.invoke(app, ["note", "test"])
    assert result.exit_code == 1
    assert "project 'myapp' exists but this path is not registered" in result.output
    assert "nauro init myapp --add-repo" in result.output


def test_no_suggestion_for_ambiguous_project_name(tmp_path: Path, monkeypatch):
    """Two projects sharing the matching name suppress the hint entirely:
    the hinted init --add-repo command refuses duplicate names."""
    repo_a = tmp_path / "a" / "myapp"
    repo_a.mkdir(parents=True)
    _pid_a, store_a = register_project_v2("myapp", [repo_a])
    scaffold_project_store("myapp", store_a)
    repo_b = tmp_path / "b" / "myapp"
    repo_b.mkdir(parents=True)
    _pid_b, store_b = register_project_v2("myapp", [repo_b])
    scaffold_project_store("myapp", store_b)

    elsewhere = tmp_path / "elsewhere" / "myapp"
    elsewhere.mkdir(parents=True)
    monkeypatch.chdir(elsewhere)

    result = runner.invoke(app, ["note", "test"])
    assert result.exit_code == 1
    assert "exists but this path is not registered" not in result.output
    assert "Available projects" in result.output


def test_no_cwd_match_suggests_attach_for_cloud_project(tmp_path: Path, monkeypatch):
    """A cloud-mode suggestion hints nauro attach, since init --add-repo
    intentionally rejects cloud-scoped projects."""
    from nauro.constants import REPO_CONFIG_MODE_CLOUD

    old_repo = tmp_path / "old_location" / "cloudapp"
    old_repo.mkdir(parents=True)
    pid, store = register_project_v2(
        "cloudapp",
        [old_repo],
        mode=REPO_CONFIG_MODE_CLOUD,
        server_url="https://api.example.test",
    )
    scaffold_project_store("cloudapp", store)

    new_repo = tmp_path / "new_location" / "cloudapp"
    new_repo.mkdir(parents=True)
    monkeypatch.chdir(new_repo)

    result = runner.invoke(app, ["note", "test"])
    assert result.exit_code == 1
    assert "project 'cloudapp' exists but this path is not registered" in result.output
    assert f"nauro attach {pid}" in result.output
    assert "--add-repo" not in result.output


def test_sync_with_project_flag(tmp_path: Path, monkeypatch):
    """nauro sync --project should target the named project."""
    _pid, store = register_project_v2("myproj", [tmp_path / "repo"])
    scaffold_project_store("myproj", store)

    # cwd is unrelated
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)

    result = runner.invoke(app, ["sync", "--project", "myproj"])
    assert result.exit_code == 0
    assert "local-only project; nothing to upload" in result.output


def test_log_with_project_flag(tmp_path: Path, monkeypatch):
    """nauro log --project should target the named project."""
    _pid, store = register_project_v2("myproj", [tmp_path / "repo"])
    scaffold_project_store("myproj", store)
    capture_snapshot(store, trigger="test")

    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)

    result = runner.invoke(app, ["log", "--project", "myproj"])
    assert result.exit_code == 0
    assert "v001" in result.output
