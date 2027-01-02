"""Tests for nauro import --memory-bank and --adr."""

import errno
import os
import sys
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from nauro_core.operations.propose_decision import _write_decision_direct
from typer.testing import CliRunner

from nauro.cli.commands.import_cmd import (
    _extract_adr_alternatives_strict,
    _extract_adr_rationale,
    _extract_section,
    _import_adrs,
    _import_memory_bank,
    _left_out,
)
from nauro.cli.main import app
from nauro.mcp.payloads import build_l0_payload
from nauro.store.filesystem_store import FilesystemStore
from nauro.store.registry import register_project_v2
from nauro.store.snapshot import list_snapshots
from nauro.templates.scaffolds import scaffold_project_store

runner = CliRunner()

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def full_memory_bank(tmp_path: Path) -> Path:
    """A complete .context/ directory with all Memory Bank files."""
    ctx = tmp_path / ".context"
    ctx.mkdir()

    (ctx / "projectBrief.md").write_text(
        "# Project Brief\n\nThis is a web app for task management.\n"
    )
    (ctx / "activeContext.md").write_text(
        "# Active Context\n\nCurrently building the auth module.\n"
    )
    (ctx / "techContext.md").write_text(
        "# Tech Context\n\nUsing React + Node.js with PostgreSQL.\n"
    )
    (ctx / "decisionLog.md").write_text(
        "# Decision Log\n\n"
        "## Decision: Use PostgreSQL\n"
        "We need ACID compliance and relational queries.\n\n"
        "## Decision: Use React for frontend\n"
        "Team has React experience, large ecosystem.\n"
    )
    (ctx / "progress.md").write_text(
        "# Progress\n\n"
        "- Set up project scaffolding\n"
        "- Implemented user registration\n"
        "- Added database migrations\n"
    )
    return ctx


@pytest.fixture
def partial_memory_bank(tmp_path: Path) -> Path:
    """A .context/ directory with only projectBrief.md."""
    ctx = tmp_path / ".context_partial"
    ctx.mkdir()
    (ctx / "projectBrief.md").write_text("# Project Brief\n\nA minimal project.\n")
    return ctx


# --- Full import ---


def test_import_complete_memory_bank(scaffolded_store: Path, full_memory_bank: Path):
    counts = _import_memory_bank(full_memory_bank, scaffolded_store)

    assert counts["files_merged"] == 4  # projectBrief, techContext, activeContext, progress
    assert counts["decisions"] == 2

    # project.md should have imported content appended
    project_content = (scaffolded_store / "project.md").read_text()
    assert "## Imported from Memory Bank" in project_content
    assert "task management" in project_content

    # state_current.md should have the composed activeContext + progress
    # (the legacy "## Imported from Memory Bank" header is no longer added —
    # active body lands directly under prepare_state_update's "# Current State").
    state_current = (scaffolded_store / "state_current.md").read_text()
    assert "auth module" in state_current
    assert "## Progress" in state_current
    assert "Set up project scaffolding" in state_current

    # stack.md should have tech context
    stack_content = (scaffolded_store / "stack.md").read_text()
    assert "## Imported from Memory Bank" in stack_content
    assert "React + Node.js" in stack_content

    # decisions/ should have new files (001 from scaffold + 2 imported)
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 3
    assert "use-postgresql" in decisions[1].name
    assert "use-react-for-frontend" in decisions[2].name

    # Verify decision content
    pg_decision = decisions[1].read_text()
    assert "ACID compliance" in pg_decision


# --- Partial import ---


def test_import_partial_memory_bank(scaffolded_store: Path, partial_memory_bank: Path):
    counts = _import_memory_bank(partial_memory_bank, scaffolded_store)

    assert counts["files_merged"] == 1  # only projectBrief
    assert counts["decisions"] == 0

    # project.md should have imported content
    project_content = (scaffolded_store / "project.md").read_text()
    assert "## Imported from Memory Bank" in project_content
    assert "minimal project" in project_content

    # state_current.md should NOT have import header (no activeContext.md)
    state_content = (scaffolded_store / "state_current.md").read_text()
    assert "## Imported from Memory Bank" not in state_content


# --- Append, not overwrite ---


def test_import_preserves_existing_content(scaffolded_store: Path, full_memory_bank: Path):
    # Write some custom content to project.md first
    project_md = scaffolded_store / "project.md"
    original = project_md.read_text()
    assert "testproj" in original  # scaffold content present

    _import_memory_bank(full_memory_bank, scaffolded_store)

    updated = project_md.read_text()
    # Original scaffold content still present
    assert "testproj" in updated
    # Imported content appended after
    assert "## Imported from Memory Bank" in updated
    assert "task management" in updated
    # Original comes before the import header
    assert updated.index("testproj") < updated.index("## Imported from Memory Bank")


def test_import_preserves_existing_decisions(scaffolded_store: Path, full_memory_bank: Path):
    """Existing decisions (e.g., 001-initial-setup) are not overwritten."""
    initial = (scaffolded_store / "decisions" / "001-initial-setup.md").read_text()

    _import_memory_bank(full_memory_bank, scaffolded_store)

    # Original decision unchanged
    assert (scaffolded_store / "decisions" / "001-initial-setup.md").read_text() == initial
    # New decisions start at 002
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert decisions[0].name == "001-initial-setup.md"
    assert decisions[1].name.startswith("002-")


# --- Error cases ---


def test_import_nonexistent_directory_cli(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["import", "--memory-bank", "/nonexistent/path"])
    assert result.exit_code == 1
    assert "not a directory" in result.output


def test_import_directory_without_project_brief_cli(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    empty_dir = tmp_path / "empty_context"
    empty_dir.mkdir()

    result = runner.invoke(app, ["import", "--memory-bank", str(empty_dir)])
    assert result.exit_code == 1
    assert "projectBrief.md" in result.output


def _store_files(store: Path) -> dict[str, bytes]:
    return {str(p.relative_to(store)): p.read_bytes() for p in store.rglob("*") if p.is_file()}


def test_import_refuses_a_folder_with_none_of_the_files_it_reads(
    myproj_store: Path, tmp_path: Path
):
    bank = tmp_path / "memory-bank"
    bank.mkdir()
    for name in ("productContext.md", "systemPatterns.md", "README.md"):
        (bank / name).write_text("# Notes\n\nSomething.\n")
    # A folder with the name of a file that is read is not that file.
    (bank / "progress.md").mkdir()
    before = _store_files(myproj_store)

    result = runner.invoke(app, ["import", "--memory-bank", "memory-bank"])

    assert result.exit_code == 1
    assert result.output == (
        "Error: 'memory-bank' has no projectBrief.md (or projectbrief.md), activeContext.md, "
        "techContext.md, decisionLog.md or progress.md. Not a valid Memory Bank directory.\n"
    )
    assert _store_files(myproj_store) == before


@pytest.mark.parametrize(
    ("name", "text", "merged", "decisions"),
    [
        ("activeContext.md", "# Active Context\n\nMoving search to PostgreSQL.\n", 1, 0),
        ("techContext.md", "# Tech Context\n\nMoving search to PostgreSQL.\n", 1, 0),
        ("decisionLog.md", "## Decision: Search\n\nMoving search to PostgreSQL.\n", 0, 1),
        ("progress.md", "# Progress\n\n- [x] Moving search to PostgreSQL.\n", 1, 0),
    ],
)
def test_import_accepts_a_folder_with_one_of_the_files_it_reads(
    myproj_store: Path, tmp_path: Path, name: str, text: str, merged: int, decisions: int
):
    bank = tmp_path / "memory-bank"
    bank.mkdir()
    (bank / name).write_text(text)

    result = runner.invoke(app, ["import", "--memory-bank", "memory-bank"])

    assert result.exit_code == 0, result.output
    assert f"  {merged} file(s) merged\n  {decisions} decision(s) imported\n" in result.output
    stored = [p.read_text(encoding="utf-8") for p in myproj_store.rglob("*.md")]
    assert any("Moving search to PostgreSQL." in body for body in stored)


def test_import_with_a_brief_prints_what_it_did_before(myproj_store: Path, full_memory_bank: Path):
    result = runner.invoke(app, ["import", "--memory-bank", str(full_memory_bank)])

    assert result.exit_code == 0
    assert result.output == (
        "Imported Memory Bank into myproj:\n"
        f"  Store: {myproj_store}\n"
        "  4 file(s) merged\n"
        "  2 decision(s) imported\n"
        "  Next: run 'nauro sync' to update AGENTS.md in associated repos\n"
    )


# --- CLI integration ---


def test_import_cli_full(tmp_path: Path, monkeypatch, full_memory_bank: Path):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["import", "--memory-bank", str(full_memory_bank)])
    assert result.exit_code == 0
    assert "Imported Memory Bank into myproj" in result.output
    assert "4 file(s) merged" in result.output
    assert "2 decision(s) imported" in result.output
    assert "progress item" not in result.output

    # Verify snapshot was captured
    snaps = list_snapshots(store)
    assert len(snaps) >= 1
    assert snaps[0]["trigger"] == "import: memory-bank"


@pytest.mark.parametrize(
    ("flag", "source_fixture", "summary"),
    [
        ("--memory-bank", "full_memory_bank", "Imported Memory Bank into myproj"),
        ("--adr", "madr_directory", "Imported ADRs into myproj"),
    ],
)
def test_import_reports_the_merge_when_the_snapshot_fails(
    tmp_path: Path, monkeypatch, request, flag: str, source_fixture: str, summary: str
):
    """A committed import always reports itself, so nobody re-runs it blind."""
    source = request.getfixturevalue(source_fixture)
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    def _boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("nauro.store.post_commit.capture_snapshot", _boom)

    result = runner.invoke(app, ["import", flag, str(source)])

    assert result.exit_code == 0
    assert summary in result.stdout
    assert "snapshot capture failed" in result.stderr
    imported = [f for f in (store / "decisions").glob("*.md") if f.name != "001-initial-setup.md"]
    assert imported
    assert list_snapshots(store) == []


def test_import_cli_partial(tmp_path: Path, monkeypatch, partial_memory_bank: Path):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["import", "--memory-bank", str(partial_memory_bank)])
    assert result.exit_code == 0
    assert "1 file(s) merged" in result.output
    assert "0 decision(s) imported" in result.output


def test_import_cli_no_flags(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["import"])
    assert result.exit_code == 1
    assert "--memory-bank" in result.output


def test_import_cli_with_project_flag(tmp_path: Path, monkeypatch, full_memory_bank: Path):
    _pid, store_a = register_project_v2("proj_a", [tmp_path / "a"])
    scaffold_project_store("proj_a", store_a)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app, ["import", "--memory-bank", str(full_memory_bank), "--project", "proj_a"]
    )
    assert result.exit_code == 0
    assert "proj_a" in result.output


# --- Edge cases ---


def test_import_decision_log_with_no_decisions(scaffolded_store: Path, tmp_path: Path):
    """decisionLog.md exists but has no ## Decision: blocks."""
    ctx = tmp_path / ".context_empty_decisions"
    ctx.mkdir()
    (ctx / "projectBrief.md").write_text("# Brief\n\nSomething.\n")
    (ctx / "decisionLog.md").write_text("# Decision Log\n\nNo decisions yet.\n")

    counts = _import_memory_bank(ctx, scaffolded_store)
    assert counts["decisions"] == 0


def test_import_empty_decision_heading_not_promoted_to_title(
    scaffolded_store: Path, tmp_path: Path
):
    """A malformed empty '## Decision:' heading must not consume the following
    body line as its title or fabricate a phantom decision; only the real,
    titled decision is imported and the count stays honest."""
    ctx = tmp_path / ".context_empty_heading"
    ctx.mkdir()
    (ctx / "projectBrief.md").write_text("# Brief\n\nSomething.\n")
    (ctx / "decisionLog.md").write_text(
        "# Decision Log\n\n"
        "## Decision: Use Redis cache\n"
        "Fast in-memory store.\n\n"
        "## Decision: \n"
        "This line must not become a decision title.\n"
    )

    counts = _import_memory_bank(ctx, scaffolded_store)

    assert counts["decisions"] == 1
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 2  # scaffold 001 + the one real import

    # Collect every decision's title line ("# NNN — ..."); decision files lead
    # with YAML frontmatter, so the title is not the first line.
    title_lines = [
        ln
        for d in decisions
        for ln in d.read_text().splitlines()
        if ln.startswith("# ") and ln[2:3].isdigit()
    ]
    # The real decision keeps its title; the orphaned body line is never
    # promoted to any decision's title (it stays in the prior decision's body).
    assert any("Use Redis cache" in ln for ln in title_lines)
    assert not any("must not become a decision title" in ln for ln in title_lines)


# --- v2 split-state composition (single update_state call) ---


def _mb_with(tmp_path: Path, name: str, **files: str) -> Path:
    """Build a Memory Bank dir with the given files. Always includes projectBrief."""
    ctx = tmp_path / name
    ctx.mkdir()
    (ctx / "projectBrief.md").write_text("# Brief\n\nA test project.\n")
    for filename, content in files.items():
        (ctx / filename).write_text(content, encoding="utf-8")
    return ctx


def test_active_context_lands_in_state_current_not_legacy(scaffolded_store: Path, tmp_path: Path):
    """Legacy stores may carry a state.md alongside state_current.md.
    Verify import writes only to state_current.md, never the legacy file."""
    legacy_marker = "# Legacy state — should not be touched\n"
    (scaffolded_store / "state.md").write_text(legacy_marker)
    mb = _mb_with(
        tmp_path,
        ".context_active_only",
        **{"activeContext.md": "# Active Context\n\nWiring up Stripe checkout.\n"},
    )

    _import_memory_bank(mb, scaffolded_store)

    state_current = (scaffolded_store / "state_current.md").read_text()
    assert "Wiring up Stripe checkout." in state_current
    # Legacy state.md remains untouched.
    assert (scaffolded_store / "state.md").read_text() == legacy_marker
    assert "Wiring up Stripe checkout." not in (scaffolded_store / "state.md").read_text()


def test_progress_items_land_under_progress_heading(scaffolded_store: Path, tmp_path: Path):
    mb = _mb_with(
        tmp_path,
        ".context_progress_only",
        **{"progress.md": "# Progress\n\n- Item one\n- Item two\n- Item three\n"},
    )

    _import_memory_bank(mb, scaffolded_store)

    state_current = (scaffolded_store / "state_current.md").read_text()
    assert "## Progress" in state_current
    assert "- Item one" in state_current
    assert "- Item two" in state_current
    assert "- Item three" in state_current


def test_active_context_and_progress_compose_into_single_state_current(
    scaffolded_store: Path, tmp_path: Path
):
    mb = _mb_with(
        tmp_path,
        ".context_both",
        **{
            "activeContext.md": "# Active Context\n\nReviewing payment flow.\n",
            "progress.md": "# Progress\n\n- A\n- B\n- C\n",
        },
    )

    _import_memory_bank(mb, scaffolded_store)

    state_current = (scaffolded_store / "state_current.md").read_text()
    assert "Reviewing payment flow." in state_current
    assert "## Progress" in state_current
    assert "- A" in state_current
    assert "- B" in state_current
    assert "- C" in state_current

    # state_history should NOT contain N entries (one per progress item).
    # update_state was called once, so at most one prior-state archive exists
    # (the migrated legacy scaffold).
    history_path = scaffolded_store / "state_history.md"
    if history_path.exists():
        # Count `## ` timestamp headers — there should be exactly one (or zero).
        history = history_path.read_text()
        timestamp_headers = [line for line in history.split("\n") if line.startswith("## 20")]
        assert len(timestamp_headers) <= 1


def test_build_l0_surfaces_imported_state(scaffolded_store: Path, tmp_path: Path):
    """Regression: imported activeContext + progress must reach the L0 payload.

    build_l0 passes include_history=False, so anything in state_history.md is
    invisible. This test fails if update_state is called per-progress-item
    (most items end up in history).
    """
    mb = _mb_with(
        tmp_path,
        ".context_l0",
        **{
            "activeContext.md": "# Active Context\n\nL0_ACTIVE_MARKER\n",
            "progress.md": "# Progress\n\n- L0_PROGRESS_MARKER\n",
        },
    )

    _import_memory_bank(mb, scaffolded_store)

    payload = build_l0_payload(scaffolded_store)
    assert "L0_ACTIVE_MARKER" in payload
    assert "L0_PROGRESS_MARKER" in payload


def test_progress_only_no_active_context(scaffolded_store: Path, tmp_path: Path):
    mb = _mb_with(
        tmp_path,
        ".context_progress_no_active",
        **{"progress.md": "# Progress\n\n- Only progress here\n"},
    )

    _import_memory_bank(mb, scaffolded_store)

    state_current = (scaffolded_store / "state_current.md").read_text()
    # State delta starts directly with the section header — no leading body.
    body_after_wrapper = state_current.split("# Current State", 1)[1].lstrip()
    assert body_after_wrapper.startswith("## Progress\n\n- Only progress here")


def test_active_only_no_progress(scaffolded_store: Path, tmp_path: Path):
    mb = _mb_with(
        tmp_path,
        ".context_active_no_progress",
        **{"activeContext.md": "# Active Context\n\nJust active body.\n"},
    )

    _import_memory_bank(mb, scaffolded_store)

    state_current = (scaffolded_store / "state_current.md").read_text()
    assert "Just active body." in state_current
    assert "## Progress" not in state_current


def test_neither_active_nor_progress_no_state_update(scaffolded_store: Path, tmp_path: Path):
    """Only projectBrief — no update_state call, scaffolded state_current.md untouched.

    When neither activeContext nor progress is imported, update_state is
    skipped entirely; the placeholder state_current.md from scaffold_project_store
    must remain unchanged.
    """
    state_before = (scaffolded_store / "state_current.md").read_text()
    mb = _mb_with(tmp_path, ".context_brief_only")  # only projectBrief.md

    _import_memory_bank(mb, scaffolded_store)

    assert (scaffolded_store / "state_current.md").read_text() == state_before
    assert not (scaffolded_store / "state.md").exists()


# --- progress.md is stored in its own words ---

_MIXED_PROGRESS_BODY = """\
Overall the invoicing app is usable, but not finished.

## What works ✅

- [x] Invoice PDFs
  - [x] Page numbers
  - Footer text
* Login

### Blocked ⛔

Everything is blocked until the API docs are fixed:

1. Import customers
2. Import orders

#### Waiting on others

- [ ] Payment provider keys

## What's Left to Build 🚧

- Dunning emails
    - Second reminder

## 次のマイルストーン

- 請求書の一括送信

## Known issues

- Totals are off by a cent

```bash
# reproduce
- not a list item
invoice --total 0.1 0.2
```

Last words."""

_UNFILLED_PROGRESS_TEMPLATE = (
    "# Progress\n\n## What works\n\n- [List working features]\n\n"
    "## What's left to build\n\n- [List remaining work]\n"
)


@pytest.fixture
def myproj_store(tmp_path: Path, monkeypatch) -> Path:
    """The store of a project that commands run in tmp_path resolve to, at a fixed time."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("nauro_core.state._utc_timestamp", lambda: "2026-01-02T03:04Z")
    return store


def _run_bank_import(tmp_path: Path, files: dict[str, str]) -> str:
    bank = _mb_with(tmp_path, "memory-bank", **files)
    result = runner.invoke(app, ["import", "--memory-bank", str(bank)])
    assert result.exit_code == 0, result.output
    return result.output


def _state(store: Path) -> str:
    return (store / "state_current.md").read_text(encoding="utf-8")


def _stored_state(body: str) -> str:
    return f"# Current State\n\n{body}\n\n*Last updated: 2026-01-02T03:04Z*\n"


def test_import_keeps_every_section_of_progress_in_its_own_words(
    myproj_store: Path, tmp_path: Path
):
    output = _run_bank_import(tmp_path, {"progress.md": f"# Progress\n\n{_MIXED_PROGRESS_BODY}\n"})

    state = _state(myproj_store)
    assert "Recently completed" not in state
    assert state == _stored_state(f"## Progress\n\n{_MIXED_PROGRESS_BODY}")
    assert "progress item" not in output


@pytest.mark.parametrize(
    ("files", "body", "merged"),
    [
        pytest.param(
            {"progress.md": "# Progress\n\n## Blocked\n\n- Docs\n"},
            "## Progress\n\n## Blocked\n\n- Docs",
            2,
            id="progress-only",
        ),
        pytest.param(
            {
                "activeContext.md": "# Active Context\n\n## Focus\n\nBilling.\n",
                "progress.md": "# Progress\n\n## Blocked\n\n- Docs\n",
            },
            "## Focus\n\nBilling.\n\n## Progress\n\n## Blocked\n\n- Docs",
            3,
            id="both",
        ),
        pytest.param(
            {"activeContext.md": "# Active Context\n\n## Focus\n\nBilling.\n"},
            "## Focus\n\nBilling.",
            2,
            id="active-only",
        ),
        pytest.param(
            {"activeContext.md": "# Active Context\n\nBilling.\n", "progress.md": "# Progress\n"},
            "Billing.",
            2,
            id="active-and-heading-only-progress",
        ),
        pytest.param(
            {"progress.md": "Notes without a title.\n\n# Later title\n"},
            "## Progress\n\nNotes without a title.\n\n# Later title",
            2,
            id="progress-without-first-heading",
        ),
    ],
)
def test_import_composes_the_whole_state(
    myproj_store: Path, tmp_path: Path, files: dict[str, str], body: str, merged: int
):
    output = _run_bank_import(tmp_path, files)

    assert _state(myproj_store) == _stored_state(body)
    assert f"{merged} file(s) merged" in output


@pytest.mark.parametrize("content", ["", " \n\n", "# Progress\n", "\n# Progress\n\n"])
def test_import_without_progress_text_leaves_the_state_alone(
    myproj_store: Path, tmp_path: Path, content: str
):
    state_before = _state(myproj_store)

    output = _run_bank_import(tmp_path, {"progress.md": content})

    assert _state(myproj_store) == state_before
    assert "1 file(s) merged" in output


def test_import_stores_a_long_progress_file_whole(myproj_store: Path, tmp_path: Path):
    items = "\n".join(f"- Item {n} with some words to make the line longer" for n in range(2000))
    body = f"FIRST_LINE\n\n{items}\n\nLAST_LINE"

    _run_bank_import(tmp_path, {"progress.md": f"# Progress\n\n{body}\n"})

    assert body in _state(myproj_store)
    assert body in build_l0_payload(myproj_store)


@pytest.mark.parametrize(
    "files",
    [
        {"progress.md": _UNFILLED_PROGRESS_TEMPLATE},
        {"progress.md": _UNFILLED_PROGRESS_TEMPLATE, "activeContext.md": "# Active\n\nBilling.\n"},
    ],
    ids=["unfilled-template-only", "with-active-context"],
)
def test_import_updates_the_state_once_and_archives_the_one_before(
    myproj_store: Path, tmp_path: Path, files: dict[str, str]
):
    (myproj_store / "state_current.md").write_text(_stored_state("State before the import."))
    history = myproj_store / "state_history.md"
    history_before = history.read_text(encoding="utf-8") if history.exists() else ""

    _run_bank_import(tmp_path, files)

    state = _state(myproj_store)
    assert "## Progress\n\n## What works\n\n- [List working features]" in state
    assert "State before the import." not in state
    entry = "## 2026-01-02T03:04Z\n\nState before the import.\n\n---\n"
    assert history.read_text(encoding="utf-8") == history_before + entry


# ===========================================================================
# ADR import tests
# ===========================================================================


@pytest.fixture
def madr_directory(tmp_path: Path) -> Path:
    """Directory with 3 MADR-format ADR files."""
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()

    (adr_dir / "0001-use-postgres.md").write_text(
        "# Use PostgreSQL as primary database\n\n"
        "## Context\n\n"
        "We need a relational database that supports ACID transactions.\n\n"
        "## Decision\n\n"
        "Use PostgreSQL for all persistent storage.\n\n"
        "## Consequences\n\n"
        "- Good, because it supports complex queries\n"
        "- Bad, because it requires more ops effort than SQLite\n"
    )
    (adr_dir / "0002-use-react.md").write_text(
        "# Use React for frontend\n\n"
        "## Context\n\n"
        "The team needs a frontend framework.\n\n"
        "## Decision\n\n"
        "Use React with TypeScript.\n\n"
        "## Consequences\n\n"
        "- Good, team already knows React\n"
    )
    (adr_dir / "0003-use-redis-for-caching.md").write_text(
        "# Use Redis for caching\n\n"
        "## Context\n\n"
        "API responses are slow without caching.\n\n"
        "## Decision\n\n"
        "Use Redis as a caching layer.\n\n"
        "## Rejected\n\n"
        "- Memcached\n"
        "- In-process cache\n\n"
        "## Consequences\n\n"
        "- Good, fast in-memory operations\n"
    )
    return adr_dir


@pytest.fixture
def nygard_directory(tmp_path: Path) -> Path:
    """Directory with Nygard-format ADR files."""
    adr_dir = tmp_path / "nygard_adrs"
    adr_dir.mkdir()

    (adr_dir / "001-use-microservices.md").write_text(
        "# 1. Use microservices architecture\n\n"
        "## Status\n\n"
        "Accepted\n\n"
        "## Context\n\n"
        "We need to scale different parts of the system independently.\n\n"
        "## Decision\n\n"
        "We will use a microservices architecture.\n\n"
        "## Consequences\n\n"
        "- We need service discovery\n"
        "- We rejected a monolith instead of microservices\n"
    )
    (adr_dir / "002-use-grpc.md").write_text(
        "# 2. Use gRPC for inter-service communication\n\n"
        "## Status\n\n"
        "Proposed\n\n"
        "## Context\n\n"
        "Services need to communicate efficiently.\n\n"
        "## Decision\n\n"
        "Use gRPC for all inter-service calls.\n\n"
        "## Consequences\n\n"
        "- Good, type-safe contracts via protobuf\n"
    )
    return adr_dir


def test_import_madr_format(scaffolded_store: Path, madr_directory: Path):
    """Test import of 3 MADR-format ADR files."""
    counts = _import_adrs(madr_directory, scaffolded_store)

    assert counts["imported"] == 3
    assert counts["skipped"] == 0

    # Check decisions were created (001 from scaffold + 3 imported)
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 4

    # Verify ordering preserved (postgres before react before redis)
    assert "use-postgresql" in decisions[1].name
    assert "use-react" in decisions[2].name
    assert "use-redis" in decisions[3].name

    # Verify content of first imported decision
    pg_content = decisions[1].read_text()
    assert "Use PostgreSQL as primary database" in pg_content
    assert "ACID transactions" in pg_content

    # Verify redis decision has rejected alternatives
    redis_content = decisions[3].read_text()
    assert "Memcached" in redis_content
    assert "In-process cache" in redis_content


@pytest.mark.parametrize("heading", ["##", "###"])
@pytest.mark.parametrize(
    ("status", "expected_reason"),
    [
        ("Superseded by another ADR", "superseded"),
        ("Deprecated", "deprecated"),
        ("Rejected", "rejected"),
        ("  rEjEcTeD  ", "rejected"),
        ("ABANDONED", "abandoned"),
        ("Reverted by [discussion 1](https://example.com/1)", "reverted"),
        ("❌ Rejected", "rejected"),
        ("❌ Deprecated", "deprecated"),
        ("\u231b\ufe0f Superseded by 0036", "superseded"),
    ],
)
def test_import_skips_inactive_adr_status(
    scaffolded_store: Path, tmp_path: Path, heading: str, status: str, expected_reason: str
):
    adr_dir = tmp_path / "inactive_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-use-mysql.md").write_text(
        f"# Use MySQL\n\n{heading} Status\n\n{status}\n\n{heading} Decision\n\nUse MySQL.\n",
        encoding="utf-8",
    )
    before = {p.name: p.read_bytes() for p in (scaffolded_store / "decisions").glob("*.md")}

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts == {
        "imported": 0,
        "skipped": 1,
        "_skipped_reasons": [f"0001-use-mysql.md: status is {expected_reason}"],
    }
    assert {p.name: p.read_bytes() for p in (scaffolded_store / "decisions").glob("*.md")} == before


def test_import_cli_skips_inactive_adrs(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    for name, title, status in [
        (
            "0002-use-mysql.md",
            "Use MySQL",
            "Superseded by [3. Use PostgreSQL](0003-use-postgresql.md)",
        ),
        (
            "0003-use-postgresql.md",
            "Use PostgreSQL",
            "Accepted\n\nSupersedes [2. Use MySQL](0002-use-mysql.md)",
        ),
        ("0004-use-graphql.md", "Use GraphQL", "Rejected"),
    ]:
        (adr_dir / name).write_text(
            f"# {title}\n\n## Status\n\n{status}\n\n## Decision\n\nUse it.\n", encoding="utf-8"
        )

    result = runner.invoke(app, ["import", "--adr", str(adr_dir)])

    assert result.exit_code == 0
    assert "1 ADR(s) imported" in result.output
    assert "2 ADR(s) skipped" in result.output
    assert "0002-use-mysql.md: status is superseded" in result.output
    assert "0004-use-graphql.md: status is rejected" in result.output
    assert sorted(p.name for p in (store / "decisions").glob("*.md")) == [
        "001-initial-setup.md",
        "002-use-postgresql.md",
    ]


def test_import_cli_skips_adr_tools_superceded_status(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-first-record.md").write_text(
        "# 1. First Record\n\n## Status\n\n"
        "Superceded by [2. Second Record](0002-second-record.md)\n\n"
        "## Decision\n\nUse the first record.\n",
        encoding="utf-8",
    )
    (adr_dir / "0002-second-record.md").write_text(
        "# 2. Second Record\n\n## Status\n\nAccepted\n\n"
        "Supercedes [1. First Record](0001-first-record.md)\n\n"
        "## Decision\n\nUse the second record.\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, ["import", "--adr", str(adr_dir)])

    assert result.exit_code == 0
    assert "1 ADR(s) imported" in result.output
    assert "1 ADR(s) skipped" in result.output
    assert "0001-first-record.md: status is superseded" in result.output
    assert sorted(p.name for p in (store / "decisions").glob("*.md")) == [
        "001-initial-setup.md",
        "002-second-record.md",
    ]


@pytest.mark.parametrize(
    ("status", "confidence"),
    [
        ("Accepted", "high"),
        ("Proposed", "medium"),
        (None, "medium"),
        ("✅ Accepted", "high"),
        ("\u201cRejected\u201d was the previous status. Now accepted.", "high"),
        ("<!-- Rejected, Accepted -->\n\nAccepted", "high"),
        ("~~Rejected~~ Accepted", "high"),
        ("✅\n\nRejected alternatives are listed below.", "medium"),
    ],
)
def test_import_current_adr_bytes_unchanged(
    scaffolded_store: Path, tmp_path: Path, status: str | None, confidence: str
):
    adr_dir = tmp_path / "current_adrs"
    adr_dir.mkdir()
    status_section = f"## Status\n\n{status}\n\n" if status is not None else ""
    (adr_dir / "0001-use-postgresql.md").write_text(
        f"# Use PostgreSQL\n\n{status_section}## Context\n\nNeed JSON.\n\n"
        "## Decision\n\nUse PostgreSQL.\n",
        encoding="utf-8",
    )

    module = sys.modules["nauro_core.operations.propose_decision"]
    with patch.object(module, "datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2025, 1, 2, tzinfo=timezone.utc)
        counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts == {"imported": 1, "skipped": 0, "_skipped_reasons": []}
    expected = (
        "---\ndate: 2025-01-02\nversion: 1\n"
        f"status: active\nconfidence: {confidence}\n"
        "decision_type: null\nreversibility: null\nsource: null\n"
        "files_affected: []\nsupersedes: null\n"
        "superseded_by: null\n---\n\n# 002 — Use PostgreSQL\n\n"
        "## Decision\n\nNeed JSON.\n\nUse PostgreSQL.\n"
    )
    actual = (scaffolded_store / "decisions" / "002-use-postgresql.md").read_bytes()
    assert actual == expected.replace("\n", os.linesep).encode("utf-8")


def test_import_nygard_format(scaffolded_store: Path, nygard_directory: Path):
    """Test import of Nygard-format ADR files with status-based confidence."""
    counts = _import_adrs(nygard_directory, scaffolded_store)

    assert counts["imported"] == 2
    assert counts["skipped"] == 0

    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 3  # 001 scaffold + 2 imported

    # First ADR has "Accepted" status → high confidence
    micro_content = decisions[1].read_text()
    assert "confidence: high" in micro_content
    # Title should have number prefix stripped
    assert "Use microservices architecture" in micro_content

    # Second ADR has "Proposed" status → medium confidence
    grpc_content = decisions[2].read_text()
    assert "confidence: medium" in grpc_content

    # Nygard consequences with "rejected" keyword should be extracted
    assert "monolith" in micro_content


@pytest.fixture
def h3_adr_directory(tmp_path: Path) -> Path:
    """Directory with an h3-heading ADR: h1 title, sections under ### headings."""
    adr_dir = tmp_path / "h3_adrs"
    adr_dir.mkdir()

    (adr_dir / "001-use-structured-logging.md").write_text(
        "# Use structured logging\n\n"
        "### Status\n\n"
        "Accepted\n\n"
        "### Context\n\n"
        "Plain-text logs are hard to query in aggregation tools.\n\n"
        "### Decision\n\n"
        "Emit logs as JSON with a stable field schema.\n\n"
        "### Consequences\n\n"
        "- Logs are machine-parseable\n"
        "- Local reading needs a pretty-printer\n"
    )
    return adr_dir


def test_import_h3_heading_adr(scaffolded_store: Path, h3_adr_directory: Path):
    """h3-heading ADRs (h1 title + ### sections) capture rationale and status.

    Before the fix ### sections were not matched, so these imported title-only
    with rationale None and default (medium) confidence.
    """
    counts = _import_adrs(h3_adr_directory, scaffolded_store)

    assert counts["imported"] == 1
    assert counts["skipped"] == 0

    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 2  # 001 scaffold + 1 imported

    content = decisions[1].read_text()
    assert "Use structured logging" in content
    # Rationale captures both the ### Context and ### Decision bodies.
    assert "Plain-text logs are hard to query in aggregation tools." in content
    assert "Emit logs as JSON with a stable field schema." in content
    # ### Status "Accepted" maps to high confidence.
    assert "confidence: high" in content


def test_extract_section_mixed_h2_context_h3_decision():
    """A mixed-level ADR extracts an h3 subsection heading as its own section.

    The h3 heading is independently extractable (was None before the fix),
    while an h3 nested under an h2 stays inside the h2 body (unchanged
    boundary at level 2).
    """
    content = (
        "# Mixed heading levels\n\n"
        "## Context\n\n"
        "The context section text.\n\n"
        "### Decision\n\n"
        "The decision section text.\n"
    )
    assert _extract_section(content, "Decision") == "The decision section text."

    context = _extract_section(content, "Context")
    assert context is not None
    assert context.startswith("The context section text.")
    assert "### Decision" in context


def test_extract_section_prefers_h2_over_earlier_h3():
    """When a heading name exists at both h3 and h2, the h2 body wins even if
    the h3 appears first, so h2 extraction is byte-identical to the h2-only rule.
    """
    content = (
        "# Title\n\n"
        "## Decision\n\n"
        "Use the daemon.\n\n"
        "### Context\n\n"
        "A nested detail that must not shadow the top-level section.\n\n"
        "## Context\n\n"
        "The real top-level context body.\n"
    )
    assert _extract_section(content, "Context") == "The real top-level context body."


def test_import_skips_non_adr_markdown(scaffolded_store: Path, tmp_path: Path):
    """Test that non-ADR markdown files in the directory are skipped."""
    adr_dir = tmp_path / "mixed_dir"
    adr_dir.mkdir()

    # ADR file
    (adr_dir / "001-real-adr.md").write_text(
        "# Use something\n\n## Context\n\nSome context.\n\n## Decision\n\nSome decision.\n"
    )
    # Non-ADR files (no NNN- prefix)
    (adr_dir / "README.md").write_text("# README\n\nThis is not an ADR.\n")
    (adr_dir / "template.md").write_text("# Template\n\nADR template.\n")
    (adr_dir / "index.md").write_text("# Index\n\n- ADR 1\n")

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == 1
    assert counts["skipped"] == 0

    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 2  # 001 scaffold + 1 imported


def _write_adr(path: Path) -> None:
    path.write_text(
        "# Use Postgres\n\n## Context\n\nWe need a database.\n\n## Decision\n\nPostgres.\n",
        encoding="utf-8",
    )


def test_import_adr_names_files_left_out_by_name(scaffolded_store: Path, tmp_path: Path):
    adr_dir = tmp_path / "named_adrs"
    adr_dir.mkdir()
    _write_adr(adr_dir / "0001-use-postgres.md")
    _write_adr(adr_dir / "adr-0002-use-kafka.md")
    _write_adr(adr_dir / "20240115-use-redis.md")
    (adr_dir / "README.md").write_text("# README\n", encoding="utf-8")
    (adr_dir / "template.md").write_text("# Template\n", encoding="utf-8")

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == 1
    assert counts["skipped"] == 0
    assert counts["_skipped_reasons"] == []
    assert counts["_ignored_files"] == [
        "20240115-use-redis.md",
        "README.md",
        "adr-0002-use-kafka.md",
        "template.md",
    ]


def test_import_cli_lists_adr_files_left_out_by_name(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    _write_adr(adr_dir / "0001-use-postgres.md")
    _write_adr(adr_dir / "adr-0002-use-kafka.md")
    _write_adr(adr_dir / "20240115-use-redis.md")
    (adr_dir / "README.md").write_text("# README\n", encoding="utf-8")
    (adr_dir / "template.md").write_text("# Template\n", encoding="utf-8")

    result = runner.invoke(app, ["import", "--adr", str(adr_dir)])

    assert result.exit_code == 0
    assert "1 ADR(s) imported" in result.output
    assert "0 ADR(s) skipped" in result.output
    assert (
        "  4 .md file(s) not imported: ADR files must be named '<NNN>-title.md' "
        "(e.g. 0001-use-postgres.md)\n"
        "    - 20240115-use-redis.md\n"
        "    - README.md\n"
        "    - adr-0002-use-kafka.md\n"
        "    - template.md\n"
    ) in result.output


def test_import_cli_output_unchanged_when_every_adr_name_matches(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    _write_adr(adr_dir / "0001-use-postgres.md")

    result = runner.invoke(app, ["import", "--adr", str(adr_dir)])

    assert result.exit_code == 0
    lines = result.output.splitlines()
    skipped = lines.index("  0 ADR(s) skipped")
    assert lines[skipped - 1] == "  1 ADR(s) imported"
    assert lines[skipped + 1].startswith("  Next: run 'nauro sync'")
    assert "not imported" not in result.output


def test_import_adr_empty_directory(scaffolded_store: Path, tmp_path: Path):
    """Test import from empty directory."""
    empty_dir = tmp_path / "empty_adrs"
    empty_dir.mkdir()

    counts = _import_adrs(empty_dir, scaffolded_store)

    assert counts["imported"] == 0
    assert counts["skipped"] == 0

    # Only scaffold decision should exist
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 1


@pytest.mark.parametrize(
    "content",
    [
        "#\n\n## Context\n\nLocal only.\n",
        "#   \n\nSome ordinary text.\n",
        "#\n# Other\n",
    ],
)
def test_import_adr_empty_title_heading_is_skipped(
    scaffolded_store: Path, tmp_path: Path, content: str
):
    """An empty '#' heading has no title; the next line is not promoted to one."""
    adr_dir = tmp_path / "empty_title_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-empty.md").write_text(content, encoding="utf-8")

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts == {
        "imported": 0,
        "skipped": 1,
        "_skipped_reasons": ["0001-empty.md: no title heading found"],
    }
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 1  # only the scaffold decision


def test_import_adr_non_breaking_space_after_hash(scaffolded_store: Path, tmp_path: Path):
    """A non-breaking space after '#' still separates the title."""
    adr_dir = tmp_path / "nbsp_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-redis.md").write_text(
        "#\u00a01. Use Redis\n\n## Decision\n\nUse Redis.\n", encoding="utf-8"
    )
    counts = _import_adrs(adr_dir, scaffolded_store)
    assert counts["imported"] == 1
    assert counts["skipped"] == 0
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 2
    assert decisions[1].name == "002-use-redis.md"
    imported = decisions[1].read_text(encoding="utf-8")
    from nauro_core.decision_model import parse_decision

    assert parse_decision(imported, decisions[1].name).title == "Use Redis"


def test_import_adr_form_feed_after_hash(scaffolded_store: Path, tmp_path: Path):
    """A form feed after '#' does not end the heading line."""
    adr_dir = tmp_path / "form_feed_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-redis.md").write_text("#\f1. Use Redis\n", encoding="utf-8")
    counts = _import_adrs(adr_dir, scaffolded_store)
    assert counts["imported"] == 1
    assert counts["skipped"] == 0
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 2
    assert decisions[1].name == "002-use-redis.md"
    imported = decisions[1].read_text(encoding="utf-8")
    from nauro_core.decision_model import parse_decision

    assert parse_decision(imported, decisions[1].name).title == "Use Redis"


MADR_TEMPLATE_RATIONALE = (
    "Decisions are scattered across chat threads.\n\n"
    "Chosen option: MADR, because it is lightweight.\n\n"
    "### Consequences\n\n"
    "- Good, because records look the same\n\n"
    "### Confirmation\n\n"
    "Reviewers check the template."
)


@pytest.fixture
def madr_template_directory(tmp_path: Path) -> Path:
    """Directory with one ADR that uses the headings of the real MADR template."""
    adr_dir = tmp_path / "madr_template_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-use-madr.md").write_text(
        "# Use MADR for decision records\n\n"
        "## Context and Problem Statement\n\n"
        "Decisions are scattered across chat threads.\n\n"
        "## Considered Options\n\n"
        "- MADR\n"
        "- Free-form notes\n\n"
        "## Decision Outcome\n\n"
        "Chosen option: MADR, because it is lightweight.\n\n"
        "### Consequences\n\n"
        "- Good, because records look the same\n\n"
        "### Confirmation\n\n"
        "Reviewers check the template.\n\n"
        "## More Information\n\n"
        "See the MADR project.\n"
    )
    return adr_dir


def test_import_madr_template_keeps_title_and_rationale(
    scaffolded_store: Path, madr_template_directory: Path
):
    """A MADR-template ADR imports its title and both rationale sections."""
    counts = _import_adrs(madr_template_directory, scaffolded_store)
    assert counts["imported"] == 1

    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert decisions[1].name == "002-use-madr-for-decision-records.md"
    imported = decisions[1].read_text()
    assert "Use MADR for decision records\n" in imported
    assert imported.split("## Decision\n\n", 1)[1].strip() == MADR_TEMPLATE_RATIONALE


def test_extract_adr_rationale_exact_for_madr_template(madr_template_directory: Path):
    """The ### subsections stay in Decision Outcome, up to the next ## heading."""
    content = (madr_template_directory / "0001-use-madr.md").read_text()

    assert _extract_adr_rationale(content) == MADR_TEMPLATE_RATIONALE


def test_extract_adr_rationale_falls_back_per_section():
    """Each section falls back on its own, so the two heading styles can mix."""
    content = "# Title\n\n## Context\n\nLegacy context.\n\n## Decision Outcome\n\nMADR outcome.\n"

    assert _extract_adr_rationale(content) == "Legacy context.\n\nMADR outcome."


def test_extract_adr_rationale_legacy_heading_wins():
    """Context beats Context and Problem Statement when an ADR has both."""
    content = (
        "# Title\n\n"
        "## Context and Problem Statement\n\nMADR context.\n\n"
        "## Context\n\nLegacy context.\n\n"
        "## Decision\n\nLegacy decision.\n"
    )

    assert _extract_adr_rationale(content) == "Legacy context.\n\nLegacy decision."


def test_extract_adr_rationale_without_madr_headings_is_unchanged():
    """ADRs with neither MADR heading keep their exact rationale string."""
    content = (
        "# Title\n\n"
        "## Context\n\nLegacy context.\n\n"
        "## Decision\n\nLegacy decision.\n\n"
        "## Consequences\n\n- Good\n"
    )

    assert _extract_adr_rationale(content) == "Legacy context.\n\nLegacy decision."


def test_import_adr_cli_skips_titles_over_the_limit(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    boundary_title = "é" * 300
    titles = [
        ("0001-long.md", "x" * 301),
        ("0002-boundary.md", f"2. {boundary_title}"),
        ("0003-short.md", "Use SQLite"),
    ]
    for filename, title in titles:
        (adr_dir / filename).write_text(f"# {title}\n\n## Decision\n\nDo it.\n", encoding="utf-8")

    result = runner.invoke(app, ["import", "--adr", str(adr_dir)])

    assert result.exit_code == 0
    assert "2 ADR(s) imported" in result.output
    assert "1 ADR(s) skipped" in result.output
    assert "0001-long.md: title exceeds 300 characters (got 301)" in result.output
    decisions = sorted((store / "decisions").glob("*.md"))
    assert len(decisions) == 3
    assert f"# 002 — {boundary_title}\n" in decisions[1].read_text(encoding="utf-8")
    assert "# 003 — Use SQLite\n" in decisions[2].read_text(encoding="utf-8")


def test_import_adr_cli_integration(tmp_path: Path, monkeypatch, madr_directory: Path):
    """Test ADR import via CLI."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["import", "--adr", str(madr_directory)])
    assert result.exit_code == 0
    assert "Imported ADRs into myproj" in result.output
    assert "3 ADR(s) imported" in result.output
    assert "0 ADR(s) skipped" in result.output

    # Verify snapshot was captured
    snaps = list_snapshots(store)
    assert len(snaps) >= 1
    assert snaps[0]["trigger"] == "import: adr"


# --- Hardening: non-UTF-8 sources and honest zero-import warnings ---


def test_import_adr_non_utf8_does_not_crash(scaffolded_store: Path, tmp_path: Path):
    """A legacy-encoded byte in an ADR file must not abort the migration."""
    adr_dir = tmp_path / "legacy_adrs"
    adr_dir.mkdir()
    # Valid ADR structure with a lone 0xe9 ("é" in latin-1) in the body.
    (adr_dir / "0001-legacy.md").write_bytes(
        b"# Use a legacy thing\n\n## Context\n\nThe caf" + b"\xe9" + b" service is slow.\n"
    )

    counts = _import_adrs(adr_dir, scaffolded_store)
    assert counts["imported"] == 1  # no UnicodeDecodeError; the ADR imports


def _adr_cli(tmp_path: Path, monkeypatch, adr_dir: Path):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    return runner.invoke(app, ["import", "--adr", str(adr_dir)])


def test_import_adr_cp1252_still_imports_and_names_the_file(tmp_path: Path, monkeypatch):
    """A Windows-1252 ADR is imported with replaced characters and the output says which file."""
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-cafe.md").write_bytes(
        b"# 1. Use a caf\xe9 queue\n\n## Decision\n\nWe use the caf\xe9 queue.\n"
    )
    result = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert result.exit_code == 0, result.output
    assert "1 ADR(s) imported" in result.output
    assert "- 0001-cafe.md: not valid UTF-8, some characters were replaced" in result.output
    lines = result.output.splitlines()
    replaced = lines.index("    - 0001-cafe.md: not valid UTF-8, some characters were replaced")
    assert lines[replaced - 1] == "  1 ADR(s) imported"
    assert replaced < lines.index("  0 ADR(s) skipped")


def test_import_adr_replaced_note_stays_above_the_ignored_files_list(tmp_path: Path, monkeypatch):
    """With another .md file ignored, the replaced-characters note is not part of that list."""
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-cafe.md").write_bytes(b"# 1. Use a caf\xe9 queue\n\n## Decision\n\nYes.\n")
    (adr_dir / "README.md").write_text("# Notes\n", encoding="utf-8")
    result = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    replaced = lines.index("    - 0001-cafe.md: not valid UTF-8, some characters were replaced")
    assert replaced < next(i for i, line in enumerate(lines) if "not imported" in line)
    assert lines.index("    - README.md") > replaced


def test_import_adr_warns_on_unclosed_code_fence(tmp_path: Path, monkeypatch):
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-install-tools.md").write_bytes(
        b"# Install tools with make\n\n## Decision\n\nRun:\n\n"
        b"```sh\n## install the tools\nmake tools\n```\n\nNever install them by hand.\n"
    )
    result = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    note = (
        "    - 0001-install-tools.md: Context or Decision ends inside a code block, "
        "text may be missing"
    )
    assert note in lines
    assert lines.index(note) > lines.index("  1 ADR(s) imported")
    assert lines.index(note) < lines.index("  0 ADR(s) skipped")


@pytest.mark.parametrize(
    "body",
    [
        "## Decision\n\n~~~sh\n## comment\nmake\n~~~\n",
        "## Context\n\n```sh\n## cut here\n```\n\n## Decision\n\n```sh\nok\n```\n",
        "## Context and Problem Statement\n\n```sh\n## cut here\n```\n\n"
        "## Decision Outcome\n\nUse make.\n",
        "## Decision\r\n\r\n```sh\r\n## crlf comment\r\nmake\r\n```\r\n",
        "## Decision\n\n```sh\nnever closed\n",
    ],
)
def test_import_adr_unclosed_fence_variants(tmp_path: Path, monkeypatch, body: str):
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-var.md").write_bytes(f"# Variant\n\n{body}".encode())
    result = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert result.exit_code == 0, result.output
    assert "Context or Decision ends inside a code block, text may be missing" in result.output


def test_import_adr_closed_and_skipped_fences_stay_quiet(tmp_path: Path, monkeypatch):
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-nested.md").write_text(
        "# Nested fence\n\n## Decision\n\n````md\n```\ninner\n````\n",
        encoding="utf-8",
    )
    first = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert first.exit_code == 0, first.output
    assert "ends inside a code block" not in first.output

    # Re-importing a skipped ADR with an unclosed fence prints no warning.
    (adr_dir / "0001-nested.md").write_text(
        "# Nested fence\n\n## Decision\n\n```sh\n## cut\n```\n",
        encoding="utf-8",
    )
    second = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert second.exit_code == 0, second.output
    assert "ends inside a code block" not in second.output


def test_import_adr_unclosed_fence_and_invalid_utf8_both_reported(tmp_path: Path, monkeypatch):
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-both.md").write_bytes(
        b"# Caf\xe9 setup\n\n## Decision\n\n```sh\n## cut\n```\n"
    )
    result = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert result.exit_code == 0, result.output
    assert "0001-both.md: not valid UTF-8, some characters were replaced" in result.output
    assert (
        "0001-both.md: Context or Decision ends inside a code block, text may be missing"
        in result.output
    )


def test_import_adr_unclosed_fence_stored_bytes_unchanged(scaffolded_store: Path, tmp_path: Path):
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-install-tools.md").write_bytes(
        b"# Install tools with make\n\n## Decision\n\nRun:\n\n"
        b"```sh\n## install the tools\nmake tools\n```\n\nNever install them by hand.\n"
    )
    module = sys.modules["nauro_core.operations.propose_decision"]
    with patch.object(module, "datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2025, 1, 2, tzinfo=timezone.utc)
        counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == 1
    assert counts["_unclosed_fence_files"] == ["0001-install-tools.md"]
    expected = (
        "---\ndate: 2025-01-02\nversion: 1\n"
        "status: active\nconfidence: medium\n"
        "decision_type: null\nreversibility: null\nsource: null\n"
        "files_affected: []\nsupersedes: null\n"
        "superseded_by: null\n---\n\n# 002 — Install tools with make\n\n"
        "## Decision\n\nRun:\n\n```sh\n"
    )
    actual = (scaffolded_store / "decisions" / "002-install-tools-with-make.md").read_bytes()
    assert actual == expected.replace("\n", os.linesep).encode("utf-8")


def test_import_adr_complete_context_and_unclosed_decision_fence(tmp_path: Path, monkeypatch):
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-decision-cut.md").write_text(
        "# Decision cut\n\n## Context\n\nAll good here.\n\n## Decision\n\n```sh\n## cut\n```\n",
        encoding="utf-8",
    )
    result = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert result.exit_code == 0, result.output
    assert (
        "0001-decision-cut.md: Context or Decision ends inside a code block, text may be missing"
        in result.output
    )


def test_import_adr_utf16_is_skipped_with_encoding_reason(tmp_path: Path, monkeypatch):
    """A UTF-16 ADR has a title the reader cannot see; the reason names the encoding."""
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-utf16.md").write_bytes(
        "# 1. Use Postgres\n\n## Decision\n\nYes.\n".encode("utf-16")
    )
    result = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert result.exit_code == 0, result.output
    assert "0001-utf16.md: not valid UTF-8, no title heading found" in result.output


@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"])
def test_import_adr_utf8_prints_no_encoding_line(tmp_path: Path, monkeypatch, bom: bytes):
    """Valid UTF-8, with or without a BOM, produces no encoding line."""
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    (adr_dir / "0001-ok.md").write_bytes(
        bom + "# 1. Use caf\u00e9 queue\n\n## Decision\n\nYes.\n".encode()
    )
    result = _adr_cli(tmp_path, monkeypatch, adr_dir)
    assert result.exit_code == 0, result.output
    assert "1 ADR(s) imported" in result.output
    assert "not valid UTF-8" not in result.output


def test_import_memory_bank_unparsed_decisionlog_warns(tmp_path: Path, monkeypatch):
    """A non-empty decisionLog in Cline's native (non '## Decision:') format
    imports zero decisions but must say so, not report a silent success."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    mb = tmp_path / ".context_native"
    mb.mkdir()
    (mb / "projectBrief.md").write_text("# Brief\n\nA project.\n")
    (mb / "decisionLog.md").write_text(
        "# Decision Log\n\n"
        "[2024-05-01 10:30:00] - Chose REST over GraphQL\n"
        "[2024-05-02 09:00:00] - Adopted Postgres\n"
    )

    result = runner.invoke(app, ["import", "--memory-bank", str(mb)])
    assert result.exit_code == 0
    assert "0 decision(s) imported" in result.output
    assert "Warning" in result.output
    assert "## Decision:" in result.output  # names the expected format


def test_import_memory_bank_proper_heading_no_warning(
    tmp_path: Path, monkeypatch, full_memory_bank: Path
):
    """A decisionLog that uses the expected heading imports without the warning."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["import", "--memory-bank", str(full_memory_bank)])
    assert result.exit_code == 0
    assert "2 decision(s) imported" in result.output
    assert "Warning" not in result.output


def test_import_adr_no_matching_files_warns(tmp_path: Path, monkeypatch):
    """An ADR dir with only non-'<NNN>-title.md' files imports nothing and says why."""
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)

    adr_dir = tmp_path / "loose_adrs"
    adr_dir.mkdir()
    (adr_dir / "decision-records.md").write_text("# Notes\n\nSome unstructured notes.\n")

    result = runner.invoke(app, ["import", "--adr", str(adr_dir)])
    assert result.exit_code == 0
    assert "0 ADR(s) imported" in result.output
    assert "Warning" in result.output
    assert "<NNN>-title.md" in result.output


# ===========================================================================
# Strict, alternatives-aware ADR extractor (opt-in; default-False path)
# ===========================================================================


def test_strict_extractor_named_rejections_verbatim_drops_conditional():
    """The `### `-aware extractor on a MADR `## Alternatives Considered` section.

    The 0003 ADR fixture names three `### ` options. Two are genuine
    rejections; the third ("Use the Embedded Engine's Daemon Directly") opens
    with a conditional "This may become a valid storage transport ..." and is an
    option held open, not a named rejection. The strict extractor returns the
    two rejections with their bodies verbatim, drops the conditional, and never
    scrapes `## Consequences`.
    """
    content = (FIXTURES / "adr" / "0003-shared-store-daemon.md").read_text()

    result = _extract_adr_alternatives_strict(content)
    assert result is not None
    alternatives = [entry["alternative"] for entry in result]

    # Two named rejections; the conditional "may become" option is excluded.
    assert alternatives == [
        "Keep CLI-Only Embedded Access",
        "Add a Local File Lock Around CLI Writes",
    ]
    assert "Use the Embedded Engine's Daemon Directly" not in alternatives

    # Reason text is the verbatim subsection body — quoted, never composed.
    first = result[0]
    assert first["reason"].startswith("This is the simplest short-term shape")
    assert "central place for request ordering" in first["reason"]
    second = result[1]
    assert second["reason"].startswith("This is a useful emergency guard")

    # The offset points at the `### ` heading line so a caller can cite file:line.
    assert content[first["offset"] :].startswith("### Keep CLI-Only Embedded Access")

    # No `## Consequences` scraping: nothing from the Consequences list leaks in.
    reasons = " ".join(entry["reason"] for entry in result)
    assert "one serialization and recovery boundary" not in reasons


def test_strict_extractor_no_alternatives_section_yields_none():
    """An ADR with no `## Alternatives`/`## Options Considered` section yields
    None — no fabricated rejection, no `## Consequences` fallback."""
    content = (
        "# Use PostgreSQL\n\n"
        "## Context\n\nWe need ACID.\n\n"
        "## Decision\n\nUse PostgreSQL.\n\n"
        "## Consequences\n\n"
        "- Bad, because it rules out SQLite as an alternative\n"
    )
    assert _extract_adr_alternatives_strict(content) is None


def test_strict_extractor_options_considered_heading_supported():
    """`## Options Considered` is recognized alongside `## Alternatives Considered`."""
    content = (
        "# Choose a queue\n\n"
        "## Decision\n\nUse SQS.\n\n"
        "## Options Considered\n\n"
        "### RabbitMQ\n\n"
        "Heavier ops burden for our load.\n\n"
        "### Kafka\n\n"
        "Overkill for low-volume events.\n"
    )
    result = _extract_adr_alternatives_strict(content)
    assert result is not None
    assert [e["alternative"] for e in result] == ["RabbitMQ", "Kafka"]
    assert result[0]["reason"] == "Heavier ops burden for our load."
    assert result[1]["reason"] == "Overkill for low-volume events."


def test_strict_extractor_excludes_held_open_revisit_after_marker():
    """A held-open option phrased "Revisit after v2 ..." is excluded, not recorded
    as a rejection — matching the adopt skill's advertised "revisit after v2"
    held-open example. Guards the deferred-marker set against fabricating a
    rejection from a deferral the source left open."""
    content = (
        "# Choose a transport\n\n"
        "## Decision\n\nUse SSE now.\n\n"
        "## Alternatives Considered\n\n"
        "### WebSockets\n\n"
        "Needs sticky sessions our proxies do not support.\n\n"
        "### A gRPC streaming layer\n\n"
        "Revisit after v2 ships; the streaming primitives are not in place yet.\n"
    )
    result = _extract_adr_alternatives_strict(content)
    assert result is not None
    alternatives = [e["alternative"] for e in result]
    # The genuine rejection is kept; the "revisit after v2" option is held open.
    assert alternatives == ["WebSockets"]
    assert "A gRPC streaming layer" not in alternatives


def test_strict_extractor_keeps_rejection_that_narrates_revisiting():
    """A genuine rejection whose body recounts that the option was revisited and
    reconsidered before being ruled out is KEPT. The deferred markers match
    forward-looking held-open phrasings ("revisit after"), not past-tense
    rejection narration ("we revisited X and rejected it")."""
    content = (
        "# Choose a store\n\n"
        "## Decision\n\nUse the daemon.\n\n"
        "## Alternatives Considered\n\n"
        "### A shared connection pool\n\n"
        "We revisited and reconsidered a pool of embedded handles, then rejected "
        "it: it multiplies store owners instead of defining one.\n"
    )
    result = _extract_adr_alternatives_strict(content)
    assert result is not None
    assert [e["alternative"] for e in result] == ["A shared connection pool"]


def test_strict_extractor_import_omits_rejected_when_none_named(
    scaffolded_store: Path, tmp_path: Path
):
    """On the strict path, an ADR with no alternatives section imports a
    decision with no rejected list — no placeholder reason."""
    adr_dir = tmp_path / "strict_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-no-alternatives.md").write_text(
        "# Use a thing\n\n## Context\n\nC.\n\n## Decision\n\nDo it.\n\n"
        "## Consequences\n\n- Good, it is simple\n"
    )

    counts = _import_adrs(adr_dir, scaffolded_store, strict_alternatives=True)
    assert counts["imported"] == 1

    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    imported = decisions[1].read_text()
    # No fabricated placeholder reason leaks onto the strict path.
    assert "Rejected reason not available in source ADR." not in imported
    assert "## Rejected Alternatives" not in imported


def test_strict_extractor_import_records_named_rejections(scaffolded_store: Path):
    """The strict path imports the fixture's two named rejections with
    their verbatim reasons and skips the conditional option."""
    adr_dir = FIXTURES / "adr"

    counts = _import_adrs(adr_dir, scaffolded_store, strict_alternatives=True)
    assert counts["imported"] == 1

    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    imported = decisions[1].read_text()
    assert "## Rejected Alternatives" in imported
    assert "### Keep CLI-Only Embedded Access" in imported
    assert "### Add a Local File Lock Around CLI Writes" in imported
    assert "### Use the Embedded Engine's Daemon Directly" not in imported
    assert "This is the simplest short-term shape" in imported


# --- UTF-8 BOM sources ---


def test_import_memory_bank_with_utf8_bom(scaffolded_store: Path, tmp_path: Path):
    """Windows editors save with a UTF-8 BOM; a BOM must not hide the first
    heading, drop the first decision, or leak U+FEFF into the store."""
    ctx = tmp_path / ".context_bom"
    ctx.mkdir()
    (ctx / "projectBrief.md").write_bytes(b"\xef\xbb\xbf# Project Brief\n\nA brief with a BOM.\n")
    (ctx / "techContext.md").write_bytes(b"\xef\xbb\xbf# Tech Context\n\nPython with SQLite.\n")
    (ctx / "activeContext.md").write_bytes(
        b"\xef\xbb\xbf# Active Context\n\nWorking on the importer.\n"
    )
    (ctx / "progress.md").write_bytes(b"\xef\xbb\xbf# Progress\n\n- Finished the BOM fix\n")
    (ctx / "decisionLog.md").write_bytes(
        b"\xef\xbb\xbf## Decision: Use SQLite\n"
        b"Embedded storage keeps setup simple.\n\n"
        b"## Decision: Use Click\n"
        b"The CLI already depends on it.\n"
    )

    counts = _import_memory_bank(ctx, scaffolded_store)

    assert counts["decisions"] == 2
    assert counts["decisionlog_unparsed"] == 0
    assert counts["files_merged"] == 4

    project_content = (scaffolded_store / "project.md").read_text()
    assert "A brief with a BOM." in project_content
    assert "\ufeff" not in project_content

    stack_content = (scaffolded_store / "stack.md").read_text()
    assert "Python with SQLite." in stack_content
    assert "\ufeff" not in stack_content

    state_current = (scaffolded_store / "state_current.md").read_text()
    assert "Working on the importer." in state_current
    assert "Finished the BOM fix" in state_current
    assert "\ufeff" not in state_current
    # The source H1 is stripped rather than copied after the BOM.
    assert "# Active Context" not in state_current

    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(decisions) == 3
    from nauro_core.decision_model import parse_decision

    titles = [parse_decision(p.read_text(encoding="utf-8"), p.name).title for p in decisions[1:]]
    assert titles == ["Use SQLite", "Use Click"]


def test_import_adr_with_utf8_bom(scaffolded_store: Path, tmp_path: Path):
    adr_dir = tmp_path / "adr_bom"
    adr_dir.mkdir()
    (adr_dir / "0001-bom.md").write_bytes(
        b"\xef\xbb\xbf# 1. Use Postgres\n\n## Context\n\nBOM files exist.\n"
        b"\n## Decision\n\nStrip it.\n"
    )

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == 1
    assert counts["skipped"] == 0
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))
    imported = decisions[1].read_text(encoding="utf-8")
    from nauro_core.decision_model import parse_decision

    assert parse_decision(imported, decisions[1].name).title == "Use Postgres"
    assert "Strip it." in imported


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_import_madr_front_matter_titles(scaffolded_store: Path, tmp_path: Path, newline: str):
    adr_dir = tmp_path / "front_matter_adrs"
    adr_dir.mkdir()
    for number, title in enumerate(("Use React for the web frontend", "Use PostgreSQL"), 1):
        content = (
            "---\n# These are optional metadata elements. Feel free to remove any of them.\n"
            "status: accepted\ndate: 2023-09-14\n---\n\n"
            f"# {title}\n\n## Context and Problem Statement\n\nWe need a UI library.\n\n"
            "## Decision Outcome\n\nChosen option: React.\n"
        )
        (adr_dir / f"{number:04d}-decision.md").write_bytes(content.replace("\n", newline).encode())
    counts = _import_adrs(adr_dir, scaffolded_store)
    assert counts["imported"] == 2
    decisions = sorted((scaffolded_store / "decisions").glob("*.md"))[1:]
    assert [path.name for path in decisions] == [
        "002-use-react-for-the-web-frontend.md",
        "003-use-postgresql.md",
    ]
    for path in decisions:
        imported = path.read_text(encoding="utf-8")
        assert "These are optional metadata elements" not in imported
        assert imported.split("## Decision\n\n", 1)[1].strip() == (
            "We need a UI library.\n\nChosen option: React."
        )


@pytest.mark.parametrize(
    "prefix",
    [
        "",
        "---\n# Metadata comment\n",
        " ---\n",
        "\n---\n",
        "---\n# Metadata comment\n ---\n",
        "---\n# Metadata comment\n--- \n",
    ],
)
def test_import_without_closed_front_matter_is_byte_identical(
    scaffolded_store: Path, tmp_path: Path, monkeypatch, prefix: str
):
    import shutil
    import sys
    from datetime import datetime, timezone
    from unittest.mock import patch

    from nauro.cli.commands import import_cmd

    before_store = tmp_path / "before_store"
    shutil.copytree(scaffolded_store, before_store)
    adr_dir = tmp_path / "unchanged_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-decision.md").write_text(
        prefix + "# Use React\n\n## Context\n\nNeed a UI.\n\n## Decision\n\nUse React.\n",
        encoding="utf-8",
    )
    module = sys.modules["nauro_core.operations.propose_decision"]
    with patch.object(module, "datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2025, 1, 2, tzinfo=timezone.utc)
        with monkeypatch.context() as legacy:
            legacy.setattr(
                import_cmd, "_strip_adr_front_matter", lambda content: content, raising=False
            )
            _import_adrs(adr_dir, before_store)
        _import_adrs(adr_dir, scaffolded_store)
    assert {
        path.name: path.read_bytes() for path in (scaffolded_store / "decisions").glob("*.md")
    } == {path.name: path.read_bytes() for path in (before_store / "decisions").glob("*.md")}


def test_import_memory_bank_keeps_existing_store_bom(scaffolded_store: Path, tmp_path: Path):
    """An existing store file that starts with a BOM keeps its bytes on import."""
    existing = scaffolded_store / "project.md"
    existing.write_bytes(b"\xef\xbb\xbf# Project\n\nKept verbatim.\n")
    ctx = tmp_path / ".context_existing_bom"
    ctx.mkdir()
    (ctx / "projectBrief.md").write_text("# Project Brief\n\nImported brief.\n")

    _import_memory_bank(ctx, scaffolded_store)

    raw = existing.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    content = raw.decode("utf-8")
    assert "Kept verbatim." in content
    assert "Imported brief." in content


def test_import_adrs_second_run_skips_existing(scaffolded_store: Path, madr_directory: Path):
    """Running _import_adrs twice skips already-imported decisions without creating duplicates."""
    first = _import_adrs(madr_directory, scaffolded_store)
    before = sorted((scaffolded_store / "decisions").glob("*.md"))

    second = _import_adrs(madr_directory, scaffolded_store)
    after = sorted((scaffolded_store / "decisions").glob("*.md"))

    assert first["imported"] >= 1
    assert second["imported"] == 0
    assert second["skipped"] == first["imported"]
    assert after == before


def test_import_adrs_edited_adr_is_skipped_once_its_title_is_active(
    scaffolded_store: Path, madr_directory: Path
):
    """Editing an imported ADR's body does not re-import it under the same title.

    An ADR whose title matches an active decision is skipped. A recorded decision
    evolves through `propose-decision --operation update`, not through a second import.
    """
    first = _import_adrs(madr_directory, scaffolded_store)
    adr_files = sorted(madr_directory.glob("*.md"))
    edited_adr = adr_files[0]
    original = edited_adr.read_text(encoding="utf-8")
    edited_adr.write_text(
        original.replace(
            "Use PostgreSQL for all persistent storage.",
            "Use PostgreSQL 17 with pgvector for all persistent storage.",
        ),
        encoding="utf-8",
    )
    before = {p.name: p.read_bytes() for p in (scaffolded_store / "decisions").glob("*.md")}

    second = _import_adrs(madr_directory, scaffolded_store)

    assert second["imported"] == 0
    assert second["skipped"] == first["imported"]
    assert {p.name: p.read_bytes() for p in (scaffolded_store / "decisions").glob("*.md")} == (
        before
    )
    assert (
        "0001-use-postgres.md: an active decision already has this title: D2"
        in second["_skipped_reasons"]
    )


def test_import_memory_bank_second_run_skips_duplicate_blocks_and_decisions(
    scaffolded_store: Path, full_memory_bank: Path
):
    """Running _import_memory_bank twice skips duplicate project/stack blocks and decisions."""
    first = _import_memory_bank(full_memory_bank, scaffolded_store)
    assert first["decisions"] >= 1
    decisions_after_first = sorted((scaffolded_store / "decisions").glob("*.md"))
    project_after_first = (scaffolded_store / "project.md").read_text(encoding="utf-8")
    stack_after_first = (scaffolded_store / "stack.md").read_text(encoding="utf-8")

    second = _import_memory_bank(full_memory_bank, scaffolded_store)

    # activeContext.md and progress.md still processed; brief/tech skipped
    assert second["files_merged"] == 2
    assert second["decisions"] == 0
    assert second["decisionlog_unparsed"] == 0
    assert (scaffolded_store / "project.md").read_text(encoding="utf-8") == project_after_first
    assert (scaffolded_store / "stack.md").read_text(encoding="utf-8") == stack_after_first
    assert sorted((scaffolded_store / "decisions").glob("*.md")) == decisions_after_first


def test_import_memory_bank_empty_project_brief_preserves_first_import_count(
    scaffolded_store: Path, tmp_path: Path
):
    """An empty projectBrief.md still counts toward files_merged on import."""
    ctx = tmp_path / ".context_empty_brief"
    ctx.mkdir()
    (ctx / "projectBrief.md").write_text("   \n", encoding="utf-8")

    counts = _import_memory_bank(ctx, scaffolded_store)

    assert counts["files_merged"] == 1


def test_import_memory_bank_prefix_block_is_not_skipped(scaffolded_store: Path, tmp_path: Path):
    """A new block that is a prefix of an earlier imported block is still appended."""
    ctx1 = tmp_path / ".context_long"
    ctx1.mkdir()
    (ctx1 / "projectBrief.md").write_text("# Brief\n\nPart one\n\nPart two\n", encoding="utf-8")
    _import_memory_bank(ctx1, scaffolded_store)

    ctx2 = tmp_path / ".context_prefix"
    ctx2.mkdir()
    (ctx2 / "projectBrief.md").write_text("# Brief\n\nPart one\n", encoding="utf-8")
    second = _import_memory_bank(ctx2, scaffolded_store)

    content = (scaffolded_store / "project.md").read_text(encoding="utf-8")
    assert second["files_merged"] == 1
    assert content.count("## Imported from Memory Bank") == 2


def test_import_adrs_ignores_malformed_decision_file(scaffolded_store: Path, madr_directory: Path):
    """A malformed decision file in the store does not break hash-index deduplication."""
    (scaffolded_store / "decisions" / "999-malformed.md").write_text(
        "not a valid decision format\n", encoding="utf-8"
    )
    first = _import_adrs(madr_directory, scaffolded_store)
    second = _import_adrs(madr_directory, scaffolded_store)

    assert first["imported"] >= 1
    assert second["imported"] == 0
    assert second["skipped"] == first["imported"]


def test_import_memory_bank_deleted_decision_reimports(
    scaffolded_store: Path, full_memory_bank: Path
):
    """Deleting a previously imported decision allows re-importing it on the next run."""
    _import_memory_bank(full_memory_bank, scaffolded_store)
    before = sorted((scaffolded_store / "decisions").glob("*.md"))
    assert len(before) >= 2
    before[-1].unlink()

    second = _import_memory_bank(full_memory_bank, scaffolded_store)
    after = sorted((scaffolded_store / "decisions").glob("*.md"))

    assert second["decisions"] == 1
    assert len(after) == len(before)


def test_import_lowercase_project_brief_cli(tmp_path: Path, monkeypatch):
    _pid, store = register_project_v2("myproj", [tmp_path])
    scaffold_project_store("myproj", store)
    monkeypatch.chdir(tmp_path)
    bank = tmp_path / "memory-bank"
    bank.mkdir()
    (bank / "projectbrief.md").write_text("# Project Brief\n\nLowercase brief content.\n")
    result = runner.invoke(app, ["import", "--memory-bank", str(bank)])
    assert result.exit_code == 0, result.output
    assert "1 file(s) merged" in result.output
    assert "not imported" not in result.output
    assert "Lowercase brief content." in (store / "project.md").read_text()


@pytest.mark.parametrize(
    "scan",
    [
        pytest.param({}, id="whole-folder"),
        pytest.param({"unreadable": "projectBrief.md"}, id="brief-cannot-be-looked-at"),
        pytest.param({"stop_after": "projectbrief.md"}, id="reading-the-folder-stops"),
    ],
)
def test_import_prefers_camel_case_brief(
    myproj_store: Path, tmp_path: Path, monkeypatch, scan: dict[str, str]
):
    bank = tmp_path / "both-briefs"
    bank.mkdir()
    camel = bank / "projectBrief.md"
    lower = bank / "projectbrief.md"
    camel.write_text("Preferred camel case brief.")
    lower.write_text("Unused lowercase brief.")
    if camel.samefile(lower):
        pytest.skip("requires distinct names on a case-sensitive filesystem")
    (bank / "PROJECTbRIEF.MD").write_text("A separate file under the swapped name.")
    _patch_scan(monkeypatch, bank, **scan)
    result = runner.invoke(app, ["import", "--memory-bank", str(bank)])
    assert result.exit_code == 0, result.output
    assert "  1 file(s) merged\n" in result.output
    assert "  1 .md file(s) not imported:\n    - projectbrief.md\n  Next: " in result.output
    content = (myproj_store / "project.md").read_text()
    assert "Preferred camel case brief." in content
    assert "Unused lowercase brief." not in content


# ===========================================================================
# Memory Bank files that the import leaves out
# ===========================================================================

_NEXT_LINE = "  Next: run 'nauro sync' to update AGENTS.md in associated repos\n"


def _bank_summary(store: Path, merged: int, decisions: int, left_out: str = "") -> str:
    return (
        "Imported Memory Bank into myproj:\n"
        f"  Store: {store}\n"
        f"  {merged} file(s) merged\n"
        f"  {decisions} decision(s) imported\n"
        f"{left_out}{_NEXT_LINE}"
    )


def _import_bank(bank: Path, cli: CliRunner = runner) -> str:
    result = cli.invoke(app, ["import", "--memory-bank", str(bank)])
    assert result.exit_code == 0, result.output
    return result.stdout


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("requires permission to create symbolic links")


def test_import_names_the_memory_bank_files_left_out(
    myproj_store: Path, tmp_path: Path, full_memory_bank: Path
):
    """The list stands directly above the next step, and a second import repeats it."""
    (full_memory_bank / "systemPatterns.md").write_text("# System Patterns\n")
    (full_memory_bank / "productContext.md").write_text("# Product Context\n")
    left_out = "  2 .md file(s) not imported:\n    - productContext.md\n    - systemPatterns.md\n"

    assert _import_bank(full_memory_bank) == _bank_summary(myproj_store, 4, 2, left_out)
    assert _import_bank(full_memory_bank) == _bank_summary(myproj_store, 2, 0, left_out)


def test_import_output_unchanged_when_every_memory_bank_file_is_read(
    myproj_store: Path, full_memory_bank: Path
):
    result = runner.invoke(app, ["import", "--memory-bank", str(full_memory_bank)])

    assert result.exit_code == 0
    assert result.output == _bank_summary(myproj_store, 4, 2)


def test_import_does_not_list_read_files_that_gave_nothing(myproj_store: Path, tmp_path: Path):
    bank = _mb_with(
        tmp_path,
        "memory-bank",
        **{
            "activeContext.md": "",
            "decisionLog.md": "# Decision Log\n\nNo matching heading.\n",
            "systemPatterns.md": "# System Patterns\n",
        },
    )

    left_out = "  1 .md file(s) not imported:\n    - systemPatterns.md\n"
    assert _import_bank(bank) == _bank_summary(myproj_store, 1, 0, left_out)


def test_import_lists_only_md_files_directly_in_the_memory_bank(myproj_store: Path, tmp_path: Path):
    bank = _mb_with(tmp_path, "memory-bank", **{"systemPatterns.md": "x", "notes.txt": "x"})
    (bank / "x.md").mkdir()
    (bank / "archive").mkdir()
    (bank / "archive" / "old.md").write_text("x")

    left_out = "  1 .md file(s) not imported:\n    - systemPatterns.md\n"
    assert _import_bank(bank) == _bank_summary(myproj_store, 1, 0, left_out)


def test_import_does_not_list_broken_links_or_links_to_read_files(
    myproj_store: Path, tmp_path: Path
):
    bank = _mb_with(tmp_path, "memory-bank", **{"systemPatterns.md": "x"})
    _symlink(bank / "broken.md", bank / "missing.md")
    _symlink(bank / "brief.md", bank / "projectBrief.md")

    left_out = "  1 .md file(s) not imported:\n    - systemPatterns.md\n"
    assert _import_bank(bank) == _bank_summary(myproj_store, 1, 0, left_out)


def test_import_does_not_list_a_read_file_spelled_in_another_case(
    myproj_store: Path, tmp_path: Path
):
    bank = _mb_with(tmp_path, "memory-bank", **{"ActiveContext.md": "Working on auth."})
    if not (bank / "activeContext.md").exists():
        pytest.skip("requires a file system that ignores case")

    assert _import_bank(bank) == _bank_summary(myproj_store, 2, 0)


class _Unreadable(type(Path())):
    """A path whose details cannot be read."""

    def stat(self, **_kwargs):
        raise PermissionError(errno.EACCES, "Permission denied", str(self))


def _patch_scan(
    monkeypatch,
    bank: Path,
    unreadable: str = "",
    stop_after: str = "",
    then: Callable[[], None] = lambda: None,
) -> None:
    """Make the import meet a problem, or a change by ``then``, as it goes through the bank."""
    glob = Path.glob

    def _scan(paths: Iterator[Path]) -> Iterator[Path]:
        for path in sorted(paths, key=lambda path: (path.name != stop_after, path.name)):
            yield _Unreadable(path) if path.name == unreadable else path
            if path.name == stop_after:
                raise OSError(errno.EIO, "Input/output error", str(bank))
        then()

    def _glob(self: Path, pattern: str, **kwargs) -> Iterator[Path]:
        paths = glob(self, pattern, **kwargs)
        return _scan(paths) if self == bank else iter(paths)

    monkeypatch.setattr(Path, "glob", _glob)


def _listed(*names: str) -> str:
    lines = "".join(f"    - {name}\n" for name in names)
    return f"  {len(names)} .md file(s) not imported:\n{lines}"


def _snapshot_triggers(store: Path) -> list[str]:
    return [snap["trigger"] for snap in list_snapshots(store)]


@pytest.mark.parametrize(
    "scan",
    [
        pytest.param({"unreadable": "locked.md"}, id="entry-cannot-be-looked-at"),
        pytest.param({"stop_after": "systemPatterns.md"}, id="reading-the-folder-stops"),
    ],
)
def test_import_lists_what_it_could_look_at(
    myproj_store: Path, tmp_path: Path, monkeypatch, scan: dict[str, str]
):
    bank = _mb_with(tmp_path, "memory-bank", **{"locked.md": "x", "systemPatterns.md": "x"})
    _patch_scan(monkeypatch, bank, **scan)

    assert _import_bank(bank) == _bank_summary(myproj_store, 1, 0, _listed("systemPatterns.md"))
    assert _snapshot_triggers(myproj_store) == ["import: memory-bank"]


@pytest.mark.parametrize("unreadable", ["", "activeContext.md"])
def test_import_does_not_list_a_hard_link_to_a_read_file(
    myproj_store: Path, tmp_path: Path, monkeypatch, unreadable: str
):
    bank = _mb_with(tmp_path, "memory-bank", **{"activeContext.md": "x", "systemPatterns.md": "x"})
    os.link(bank / "activeContext.md", bank / "alias.md")
    _patch_scan(monkeypatch, bank, unreadable=unreadable)

    assert _import_bank(bank) == _bank_summary(myproj_store, 2, 0, _listed("systemPatterns.md"))


def test_import_lists_files_next_to_a_source_that_links_to_itself(
    myproj_store: Path, tmp_path: Path
):
    bank = _mb_with(tmp_path, "memory-bank", **{"systemPatterns.md": "x"})
    _symlink(bank / "progress.md", bank / "progress.md")

    assert _import_bank(bank) == _bank_summary(myproj_store, 1, 0, _listed("systemPatterns.md"))


@pytest.mark.parametrize("name", ["activeContext.md", "ActiveContext.md"])
def test_import_does_not_list_a_source_replaced_before_it_is_read(
    myproj_store: Path, tmp_path: Path, monkeypatch, name: str
):
    bank = _mb_with(tmp_path, "memory-bank", **{name: "Before.", "systemPatterns.md": "x"})
    if not (bank / "activeContext.md").exists():
        pytest.skip("requires a file system that ignores case")
    (bank / "new.tmp").write_text("After.")
    _patch_scan(monkeypatch, bank, then=lambda: os.replace(bank / "new.tmp", bank / name))

    assert _import_bank(bank) == _bank_summary(myproj_store, 2, 0, _listed("systemPatterns.md"))
    assert "After." in _state(myproj_store)


def test_left_out_takes_only_a_difference_in_case_for_the_same_name():
    files = {"ActiveContext.md": None, "progreß.md": None}
    seen = {"activeContext.md": None, "progress.md": None}

    assert _left_out(files, seen, ignores_case=True) == ["progreß.md"]
    assert _left_out(files, seen, ignores_case=False) == ["ActiveContext.md", "progreß.md"]


def test_import_goes_on_when_an_open_file_has_no_details(
    myproj_store: Path, tmp_path: Path, monkeypatch
):
    bank = _mb_with(tmp_path, "memory-bank", **{"activeContext.md": "Auth.", "other.md": "x"})
    bank_files = [path.stat() for path in bank.iterdir()]
    fstat = os.fstat

    def _fstat(fd: int) -> os.stat_result:
        info = fstat(fd)
        if any(os.path.samestat(info, known) for known in bank_files):
            raise OSError(errno.EIO, "Input/output error")
        return info

    monkeypatch.setattr(os, "fstat", _fstat)

    assert _import_bank(bank) == _bank_summary(myproj_store, 2, 0, _listed("other.md"))
    assert "Auth." in _state(myproj_store)
    assert _snapshot_triggers(myproj_store) == ["import: memory-bank"]


def test_import_does_not_take_file_number_zero_for_an_identity(
    myproj_store: Path, tmp_path: Path, monkeypatch
):
    bank = _mb_with(tmp_path, "memory-bank", **{"activeContext.md": "Auth.", "other.md": "x"})
    bank_files = [path.stat() for path in bank.iterdir()]

    def _without_number(look: Callable[..., os.stat_result]) -> Callable[..., os.stat_result]:
        def _look(*args, **kwargs) -> os.stat_result:
            info = look(*args, **kwargs)
            if not any(os.path.samestat(info, known) for known in bank_files):
                return info
            return os.stat_result((info.st_mode, 0, *info[2:10]))

        return _look

    monkeypatch.setattr(os, "fstat", _without_number(os.fstat))
    monkeypatch.setattr(os, "stat", _without_number(os.stat))

    assert _import_bank(bank) == _bank_summary(myproj_store, 2, 0, _listed("other.md"))
    assert "Auth." in _state(myproj_store)
    assert _snapshot_triggers(myproj_store) == ["import: memory-bank"]


def _bank_with_names(tmp_path: Path, *names: str) -> Path:
    bank = _mb_with(tmp_path, "memory-bank")
    try:
        for name in names:
            (bank / name).write_text("x")
    except OSError:
        pytest.skip("requires a file system that allows these names")
    return bank


@pytest.mark.parametrize(
    ("charset", "names", "listed"),
    [
        pytest.param(
            "iso2022_jp",
            ["notes\x1b$.md", "notes.md"],
            [r"'notes\x1b$.md'", "notes.md"],
            id="escape-character",
        ),
        pytest.param(
            "utf-8",
            ["notes\x1b[0m.md", "notes.md"],
            [r"'notes\x1b[0m.md'", "notes.md"],
            id="terminal-sequence",
        ),
        pytest.param(
            "utf-8",
            ["設計.md", "設計\n.md"],
            [r"'\u8a2d\u8a08\n.md'", "設計.md"],
            id="line-break",
        ),
        pytest.param(
            "cp1252",
            ["é.md", "設計.md"],
            ["é.md", r"'\u8a2d\u8a08.md'"],
            id="encoding-lacks-the-characters",
        ),
        pytest.param("cp864", ["100%.md"], [r"'100\x25.md'"], id="encoding-lacks-an-ascii-one"),
        pytest.param(
            "shift_jis_2004",
            [r"か\u309a.md", "か\u309a.md"],
            [r"か\u309a.md", "か\u309a.md"],
            id="characters-that-encode-together",
        ),
        pytest.param(
            "euc_kr",
            ["notes.md", "notes\u3164.md"],
            ["notes.md", r"'notes\u3164.md'"],
            id="encodes-but-does-not-decode",
        ),
    ],
)
def test_import_quotes_a_name_the_output_cannot_show_exactly(
    myproj_store: Path, tmp_path: Path, charset: str, names: list[str], listed: list[str]
):
    output = _import_bank(_bank_with_names(tmp_path, *names), CliRunner(charset=charset))

    assert output == _bank_summary(myproj_store, 1, 0, _listed(*listed))
    assert _snapshot_triggers(myproj_store) == ["import: memory-bank"]


def test_import_survives_an_unusual_output_encoding(myproj_store: Path, tmp_path: Path):
    bank = _bank_with_names(tmp_path, "設計.md")

    result = CliRunner(charset="punycode").invoke(app, ["import", "--memory-bank", str(bank)])

    assert result.exit_code == 0
    assert _snapshot_triggers(myproj_store) == ["import: memory-bank"]


# ===========================================================================
# An imported title that an active decision already carries
# ===========================================================================


def _record_active_decision(store_path: Path, title: str, rationale: str) -> str:
    """Record a decision through the kernel, the way `nauro note` does."""
    return _write_decision_direct(
        FilesystemStore(store_path), {"title": title, "rationale": rationale}
    )


def _mark_superseded(store_path: Path, stem: str, replaced_by: int) -> None:
    """Flip a decision file to superseded, pointing at the replacing decision."""
    path = next((store_path / "decisions").glob(f"{stem}-*.md"))
    text = path.read_text(encoding="utf-8")
    text = text.replace("status: active", "status: superseded")
    text = text.replace("superseded_by: null", f"superseded_by: '{replaced_by}'")
    path.write_text(text, encoding="utf-8")


def test_import_adr_with_an_active_decisions_title_is_skipped(
    scaffolded_store: Path, tmp_path: Path
):
    """An ADR titled like an active decision is skipped and no record is written.

    The heading differs from the stored title only in case and spacing.
    """
    _record_active_decision(scaffolded_store, "Use Redis for cache", "Fast")
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-redis.md").write_text(
        "# 1. USE  Redis for cache\n\n## Decision\n\nAnother reason.\n", encoding="utf-8"
    )
    before = {p.name: p.read_bytes() for p in (scaffolded_store / "decisions").glob("*.md")}

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == 0
    assert counts["skipped"] == 1
    assert counts["_skipped_reasons"] == [
        "0001-redis.md: an active decision already has this title: D2"
    ]
    assert {p.name: p.read_bytes() for p in (scaffolded_store / "decisions").glob("*.md")} == before


def test_import_two_adrs_with_one_title_imports_the_first_only(
    scaffolded_store: Path, tmp_path: Path
):
    """Two ADRs sharing a title: the first is imported, the second names it as the clash."""
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-redis.md").write_text(
        "# 1. Use Redis for cache\n\n## Decision\n\nFast reads.\n", encoding="utf-8"
    )
    (adr_dir / "0002-redis-again.md").write_text(
        "# 1. Use Redis for cache\n\n## Decision\n\nAnother reason.\n", encoding="utf-8"
    )

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == 1
    assert counts["skipped"] == 1
    assert counts["_skipped_reasons"] == [
        "0002-redis-again.md: an active decision already has this title: D2"
    ]


def test_import_superseded_adr_leaves_its_title_to_the_accepted_one(
    scaffolded_store: Path, tmp_path: Path
):
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    for name, status, rationale in [
        ("021-multi-cluster.md", "\u231b\ufe0f Superseded by 0036", "One cluster for each team."),
        ("036-multi-cluster.md", "✅ Accepted", "One cluster for each environment."),
    ]:
        (adr_dir / name).write_text(
            f"# Multi-cluster\n\n## Status\n\n{status}\n\n## Decision\n\n{rationale}\n",
            encoding="utf-8",
        )

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts == {
        "imported": 1,
        "skipped": 1,
        "_skipped_reasons": ["021-multi-cluster.md: status is superseded"],
    }
    stored = (scaffolded_store / "decisions" / "002-multi-cluster.md").read_text(encoding="utf-8")
    assert "One cluster for each environment." in stored
    assert "One cluster for each team." not in stored


def test_import_repeat_run_still_reports_already_in_store(
    scaffolded_store: Path, madr_directory: Path
):
    """An exact duplicate keeps its own reason; the title check does not take it over."""
    _import_adrs(madr_directory, scaffolded_store)

    counts = _import_adrs(madr_directory, scaffolded_store)

    assert counts["imported"] == 0
    assert counts["_skipped_reasons"] == [
        "0001-use-postgres.md: already in store",
        "0002-use-react.md: already in store",
        "0003-use-redis-for-caching.md: already in store",
    ]


def test_import_adr_whose_title_matches_a_superseded_decision_is_imported(
    scaffolded_store: Path, tmp_path: Path
):
    """A superseded decision does not hold its title: the ADR is imported."""
    _record_active_decision(scaffolded_store, "Use Redis for cache", "Fast")
    _record_active_decision(scaffolded_store, "Use Memcached for cache", "Familiar")
    _mark_superseded(scaffolded_store, "002", replaced_by=3)
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-redis.md").write_text(
        "# 1. Use Redis for cache\n\n## Decision\n\nRevisited.\n", encoding="utf-8"
    )

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == 1
    assert counts["skipped"] == 0


def test_import_memory_bank_decision_with_an_active_title_is_not_counted(
    scaffolded_store: Path, tmp_path: Path
):
    """The Memory Bank path skips the decision too, and does not count it."""
    _record_active_decision(scaffolded_store, "Use Postgres", "Relational data")
    ctx = tmp_path / "mb"
    ctx.mkdir()
    (ctx / "decisionLog.md").write_text(
        "# Decision Log\n\n## Decision: Use Postgres\n\nAnother reason.\n", encoding="utf-8"
    )
    before = {p.name: p.read_bytes() for p in (scaffolded_store / "decisions").glob("*.md")}

    counts = _import_memory_bank(ctx, scaffolded_store)

    assert counts["decisions"] == 0
    assert {p.name: p.read_bytes() for p in (scaffolded_store / "decisions").glob("*.md")} == before


def test_import_madr_front_matter_and_bullet_statuses(scaffolded_store: Path, tmp_path: Path):
    adr_dir = tmp_path / "madr"
    adr_dir.mkdir()
    (adr_dir / "0001-use-mysql.md").write_text(
        '---\nstatus: "superseded by ADR-0003"\n---\n\n# Use MySQL\n\n'
        "## Context and Problem Statement\n\nWe need a database.\n\n"
        "## Decision Outcome\n\nUse MySQL.\n",
        encoding="utf-8",
    )
    (adr_dir / "0002-use-graphql.md").write_text(
        "# Use GraphQL\n\n* Status: rejected\n* Date: 2024-01-10\n\n"
        "## Context and Problem Statement\n\nClients want flexible queries.\n\n"
        "## Decision Outcome\n\nUse GraphQL.\n",
        encoding="utf-8",
    )
    (adr_dir / "0003-use-postgresql.md").write_text(
        "---\nstatus: accepted\n---\n\n# Use PostgreSQL\n\n"
        "## Context and Problem Statement\n\nWe need JSON columns.\n\n"
        "## Decision Outcome\n\nUse PostgreSQL.\n",
        encoding="utf-8",
    )

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == 1
    assert counts["skipped"] == 2
    assert counts["_skipped_reasons"] == [
        "0001-use-mysql.md: status is superseded",
        "0002-use-graphql.md: status is rejected",
    ]


@pytest.mark.parametrize(
    ("content", "expected_imported", "expected_reason"),
    [
        ('---\nstatus: "rejected"\n---\n\n# Double quoted\n\n## Decision\n\nNo.\n', 0, "rejected"),
        (
            "---\nstatus: 'deprecated'\n---\n\n# Single quoted\n\n## Decision\n\nNo.\n",
            0,
            "deprecated",
        ),
        ("---\nstatus: superseded\n---\n\n# Unquoted\n\n## Decision\n\nNo.\n", 0, "superseded"),
        ("---\nstatus: ❌ Rejected\n---\n\n# Emoji fm\n\n## Decision\n\nNo.\n", 0, "rejected"),
        ("# Bullet dash\n\n- status: rejected\n\n## Decision\n\nNo.\n", 0, "rejected"),
        ("# Emoji bullet\n\n* Status: ❌ Rejected\n\n## Decision\n\nNo.\n", 0, "rejected"),
        (
            "# Bullet star upper\n\n* STATUS: Deprecated by v2\n\n## Decision\n\nNo.\n",
            0,
            "deprecated",
        ),
        (
            "# Context bullet ignored\n\n### Context\n\n"
            "- Status: rejected\n\n## Decision\n\nYes.\n",
            1,
            None,
        ),
        (
            "```md\n# Fake title\n\n- Status: rejected\n```\n\n"
            "# Real title\n\n## Decision\n\nYes.\n",
            1,
            None,
        ),
        (
            "  ```md\n# Example decision\n\n- Status: rejected\n  ```\n\n"
            "# Use PostgreSQL\n\n## Decision\n\nUse PostgreSQL.\n",
            1,
            None,
        ),
        (
            "# Real title\n\n```md\n- Status: rejected\n```\n\n## Decision\n\nYes.\n",
            1,
            None,
        ),
        (
            "---\nstatus: rejected\n---\n\n# Section wins h2\n\n"
            "## Status\n\nAccepted\n\n## Decision\n\nYes.\n",
            1,
            None,
        ),
        (
            "---\nstatus: rejected\n---\n\n# Section wins h3\n\n"
            "### Status\n\nAccepted\n\n## Decision\n\nYes.\n",
            1,
            None,
        ),
        (
            "---\nstatus: rejected\n---\n\n# Fm beats bullet skip\n\n"
            "- Status: accepted\n\n## Decision\n\nNo.\n",
            0,
            "rejected",
        ),
        (
            "---\nstatus: accepted\n---\n\n# Fm beats bullet import\n\n"
            "- Status: rejected\n\n## Decision\n\nYes.\n",
            1,
            None,
        ),
        (
            "---\nstatus:\n---\n\n# Empty fm falls through\n\n"
            "- Status: rejected\n\n## Decision\n\nNo.\n",
            0,
            "rejected",
        ),
        (
            "---\nstatus: # optional\n---\n\n# Comment fm falls through\n\n"
            "- Status: rejected\n\n## Decision\n\nNo.\n",
            0,
            "rejected",
        ),
        (
            '---\nstatus: " " # optional\n---\n\n# Blank quoted fm falls through\n\n'
            "* Status: superseded\n\n## Decision\n\nNo.\n",
            0,
            "superseded",
        ),
    ],
)
def test_import_madr_status_precedence_and_edge_cases(
    scaffolded_store: Path,
    tmp_path: Path,
    content: str,
    expected_imported: int,
    expected_reason: str | None,
):
    adr_dir = tmp_path / "edge_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-edge.md").write_text(content, encoding="utf-8")

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == expected_imported
    if expected_reason is None:
        assert counts["skipped"] == 0
    else:
        assert counts["skipped"] == 1
        assert counts["_skipped_reasons"] == [f"0001-edge.md: status is {expected_reason}"]


def test_import_cli_skips_status_lines_below_the_title(tmp_path: Path, monkeypatch):
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    for name, title, metadata in [
        (
            "0001-use-mysql.md",
            "Use MySQL",
            "**Date:** 2024-01-10\n**Status:** Superseded by ADR-0004",
        ),
        ("0002-use-graphql.md", "Use GraphQL", "- **Status**: Rejected"),
        ("0003-use-redis.md", "Use Redis", "Status: Deprecated"),
        ("0004-use-postgresql.md", "Use PostgreSQL", "**Status:** Accepted"),
    ]:
        (adr_dir / name).write_text(
            f"# {title}\n\n{metadata}\n\n## Context\n\nWhy.\n\n## Decision\n\nUse it.\n",
            encoding="utf-8",
        )

    result = _adr_cli(tmp_path, monkeypatch, adr_dir)

    assert result.exit_code == 0
    assert "1 ADR(s) imported" in result.output
    assert "3 ADR(s) skipped" in result.output
    assert "0001-use-mysql.md: status is superseded" in result.output
    assert "0002-use-graphql.md: status is rejected" in result.output
    assert "0003-use-redis.md: status is deprecated" in result.output


@pytest.mark.parametrize(
    ("metadata", "expected_reason"),
    [
        ("**Status:** Rejected", "rejected"),
        ("**Status**: Rejected", "rejected"),
        ("Status: Rejected", "rejected"),
        ("- **Status:** Rejected", "rejected"),
        ("* **Status**: Rejected", "rejected"),
        ("Status: **Rejected**", "rejected"),
        ("**STATUS:** Rejected", "rejected"),
        ("status: rejected", "rejected"),
        ("**Status:** ❌ Rejected", "rejected"),
        ("**Status:** Superseded in part by ADR-0003", "superseded"),
        ("**Status:** Superceded by ADR-0003", "superseded"),
        ("**Date:** 2024-01-10\n**Status:** Rejected", "rejected"),
        ("**Date**: 2024-01-10\n**Status**: Rejected", "rejected"),
        ("- Deciders:\n  - Ana\n- **Status:** Rejected", "rejected"),
        ("- Status:\n- **Status:** Rejected", "rejected"),
        ("**Status:** Rejected\n**Status:**", "rejected"),
        ("**Date:** 2024-01-10 <!-- day -->\n**Status:** Rejected", "rejected"),
        ("**Status:** Rejected <!-- or accepted -->", "rejected"),
        ("**Status:** Rejected\n\n## Rollout\n\n**Status:** Done", "rejected"),
        ("**Status:** Superseded by ADR-0004\n\n##\tMigration\n\n**Status:** Done", "superseded"),
        ("**Status:** Rejected\n\n**Status:** ", "rejected"),
    ],
)
def test_import_skips_status_line_below_the_title(
    scaffolded_store: Path, tmp_path: Path, metadata: str, expected_reason: str
):
    adr_dir = tmp_path / "status_line_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-edge.md").write_text(
        f"# Use MySQL\n\n{metadata}\n\n## Decision\n\nUse MySQL.\n", encoding="utf-8"
    )

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts == {
        "imported": 0,
        "skipped": 1,
        "_skipped_reasons": [f"0001-edge.md: status is {expected_reason}"],
    }


@pytest.mark.parametrize(
    "content",
    [
        "# T\n\nThe old service was slow.\n**Status:** Rejected\n",
        "# T\n\n**Example** response from the old service.\n**Status:** Rejected\n",
        "# T\n\n**Unclosed bold label:\n**Status:** Rejected\n",
        "# T\n\n## Context\n**Status:** Rejected\n",
        "# T\n\n- Related: ADR-0003\n  - **Status:** Rejected\n",
        "# T\n\n    **Status:** Rejected\n",
        "```md\n# Example\n\n**Status:** Rejected\n```\n\n# T\n",
        "# T\n\n```md\n**Status:** Rejected\n```\n",
        "# T\n\n**Status:** Rejected\n\n## Status\n\nAccepted\n",
        "---\nstatus: accepted\n---\n\n# T\n\n**Status:** Rejected\n",
        "# T\n\n- **Status:** Rejected\n- Status: Accepted\n",
        "# T\n\n**Status:** Rejected\n- Status: Accepted\n",
        "# T\n\n**Status:** Rejected\n- Status:\n",
        "# T\n\n**Date**: 2024-01-10\n\n**Status**: Rejected\n",
        "# T\n\n**Status:** Rejected\n**Status:** Rejected\n",
        "# T\n\n**Status:** Accepted\n\n* * *\n\n**Previous decision:** [Use MySQL](0002.md)\n\n"
        "- Status: Superseded by this ADR\n",
        "# T\n\n**Status:** Accepted\n\n**Previous decision:** [Use MySQL](0002.md)\n\n"
        "- Status: Superseded by this ADR\n",
        "# T\n\n**Previous decision:** [Use MySQL](0002.md)\n\n- Status: Superseded by this ADR\n\n"
        "---\n\n**Status:** Accepted\n",
        "# T\n\n**Status:**\n- Accepted\n\n**Previous decision:** [Use MySQL](0002.md)\n\n"
        "- Status: Superseded by this ADR\n",
        "# T\n\n**Decision status:** Accepted\n\n**Previous decision:** [Use MySQL](0002.md)\n\n"
        "- Status: Superseded by this ADR\n",
        "# T\n\n**Previous decision:** [Use MySQL](0002.md)\n**Status:** Superseded by this ADR\n\n"
        "**Status:** Accepted\n",
        "# T\n\n- **Status:** Rejected on 2024-01-10\n\n"
        "- **Status:** Accepted on 2024-02-01 after review of the migration plan\n",
        "# T\n\n- **Status:** Rejected on 2024-01-10\n- \t**Status:** Accepted on 2024-02-01\n",
        "# T\n\n**Status:** Superseded by ADR-0004\n\n"
        "**Related decision:** [Use Redis](0003.md)\n\n- Status: Accepted\n",
        "# T\n\n**Status:** Rejected\n\nReopened in May.\n\n  - Status: Accepted | [Notes](n.md)\n",
        "# T\n\n**Date:** 2025-10-02 <!--\n**Status:** Rejected\n-->\n**Status:** Accepted\n",
        "# T\n\n**Date:** 2025-10-02 <!--\n**Status:** Rejected\n-->\n",
        "# T\n\n**Status:** Rejected | **Status:** Accepted\n--- | ---\nMySQL | PostgreSQL\n",
        "# T\n\n**Example:** The old gateway returned this header:\n\nStatus: Rejected\n",
        "# T\n\n**Example:** The old gateway returned this header:\nStatus: Rejected\n",
        "# T\n\n**Status:** Rejected | Accepted\n",
    ],
)
def test_import_keeps_adr_when_status_text_does_not_decide(
    scaffolded_store: Path, tmp_path: Path, content: str
):
    adr_dir = tmp_path / "kept_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-edge.md").write_text(
        f"{content}\n## Decision\n\nUse PostgreSQL.\n", encoding="utf-8"
    )

    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts == {"imported": 1, "skipped": 0, "_skipped_reasons": []}


@pytest.mark.parametrize(
    "content",
    [
        "---\nstatus: accepted\n---\n\n# Use PostgreSQL\n\n"
        "## Context\n\nNeed JSON.\n\n## Decision\n\nUse PostgreSQL.\n",
        "# Use PostgreSQL\n\n* Status: accepted\n\n"
        "## Context\n\nNeed JSON.\n\n## Decision\n\nUse PostgreSQL.\n",
        "# Use PostgreSQL\n\n**Status:** Accepted\n\n"
        "## Context\n\nNeed JSON.\n\n## Decision\n\nUse PostgreSQL.\n",
        "---\nstatus: ✅ Accepted\n---\n\n# Use PostgreSQL\n\n"
        "## Context\n\nNeed JSON.\n\n## Decision\n\nUse PostgreSQL.\n",
        "# Use PostgreSQL\n\n* Status: ✅ Accepted\n\n"
        "## Context\n\nNeed JSON.\n\n## Decision\n\nUse PostgreSQL.\n",
        "# Use PostgreSQL\n\n**Status:** ✅ Accepted\n\n"
        "## Context\n\nNeed JSON.\n\n## Decision\n\nUse PostgreSQL.\n",
    ],
)
def test_import_madr_bytes_unchanged(scaffolded_store: Path, tmp_path: Path, content: str):
    adr_dir = tmp_path / "madr_adrs"
    adr_dir.mkdir()
    (adr_dir / "0001-use-postgresql.md").write_text(content, encoding="utf-8")

    module = sys.modules["nauro_core.operations.propose_decision"]
    with patch.object(module, "datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2025, 1, 2, tzinfo=timezone.utc)
        counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts == {"imported": 1, "skipped": 0, "_skipped_reasons": []}
    expected = (
        "---\ndate: 2025-01-02\nversion: 1\n"
        "status: active\nconfidence: medium\n"
        "decision_type: null\nreversibility: null\nsource: null\n"
        "files_affected: []\nsupersedes: null\n"
        "superseded_by: null\n---\n\n# 002 — Use PostgreSQL\n\n"
        "## Decision\n\nNeed JSON.\n\nUse PostgreSQL.\n"
    )
    actual = (scaffolded_store / "decisions" / "002-use-postgresql.md").read_bytes()
    assert actual == expected.replace("\n", os.linesep).encode("utf-8")


_IMPORT_DAY = "2025-01-02"


def _import_one_adr(store: Path, adr_dir: Path, content: str) -> str:
    """Import one ADR with the clock fixed to ``_IMPORT_DAY`` and return the stored text."""
    adr_dir.mkdir(exist_ok=True)
    (adr_dir / "0001-use-postgresql.md").write_bytes(content.encode("utf-8"))
    module = sys.modules["nauro_core.operations.propose_decision"]
    with patch.object(module, "datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2025, 1, 2, tzinfo=timezone.utc)
        counts = _import_adrs(adr_dir, store)
    assert counts == {"imported": 1, "skipped": 0, "_skipped_reasons": []}
    return (store / "decisions" / "002-use-postgresql.md").read_text(encoding="utf-8")


def _stored_date(stored: str) -> str:
    return next(line for line in stored.splitlines() if line.startswith("date: "))[6:]


def _adr_with_block(block: str) -> str:
    return (
        f"# 1. Use PostgreSQL\n\n{block}\n\n"
        "## Context\n\nNeed JSON.\n\n## Decision\n\nUse PostgreSQL.\n"
    )


@pytest.mark.parametrize(
    "line",
    [
        "Date: 2017-09-04",
        "date: 2017-09-04",
        "DATE: 2017-09-04",
        "Date:2017-09-04",
        "**Date:** 2017-09-04",
        "**date:** 2017-09-04",
        "**Date**: 2017-09-04",
        "**DATE**: 2017-09-04",
        "* Date: 2017-09-04",
        "- Date: 2017-09-04",
        "* **Date:** 2017-09-04",
        "- **Date**: 2017-09-04",
        "-   Date: 2017-09-04",
    ],
)
def test_import_adr_reads_each_form_of_the_date_line(
    scaffolded_store: Path, tmp_path: Path, line: str
):
    stored = _import_one_adr(scaffolded_store, tmp_path / "adr", _adr_with_block(line))
    assert _stored_date(stored) == "2017-09-04"


@pytest.mark.parametrize(
    "line",
    [
        " Date: 2017-09-04",
        "    Date: 2017-09-04",
        "\tDate: 2017-09-04",
        "  * Date: 2017-09-04",
        "-Date: 2017-09-04",
        "*Date: 2017-09-04",
        "+ Date: 2017-09-04",
        "Created: 2017-09-04",
        "Decided: 2017-09-04",
        "Last update date: 2017-09-04",
        "| Date: 2017-09-04 |",
        "2017-09-04",
        "## Date\n\n2017-09-04",
    ],
)
def test_import_adr_does_not_read_other_lines_as_a_date(
    scaffolded_store: Path, tmp_path: Path, line: str
):
    stored = _import_one_adr(scaffolded_store, tmp_path / "adr", _adr_with_block(line))
    assert _stored_date(stored) == _IMPORT_DAY


@pytest.mark.parametrize(
    "template",
    [
        pytest.param("---\ndate: {}\n---\n\n# Use PostgreSQL\n", id="front-matter"),
        pytest.param("# Use PostgreSQL\n\nDate: {}\n", id="title-block"),
    ],
)
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2017-09-04", "2017-09-04"),
        ('"2026-12-14"', "2026-12-14"),
        ("'2026-12-14'", "2026-12-14"),
        ('" 2026-12-14"', "2026-12-14"),
        ("   2026-12-14", "2026-12-14"),
        ("2019-05-13, updated 2023-02-05", "2019-05-13"),
        ("2024-01-10T09:00:00Z", "2024-01-10"),
        ("2017-09-04 | Status: Accepted", "2017-09-04"),
        ("2099-01-01", "2099-01-01"),
        ("2020-02-29", "2020-02-29"),
        ("05/06/2018", _IMPORT_DAY),
        ("25/06/2018", _IMPORT_DAY),
        ("4 September 2017", _IMPORT_DAY),
        ("20170904", _IMPORT_DAY),
        ("2017-W36-1", _IMPORT_DAY),
        ("2017-02-30", _IMPORT_DAY),
        ("2017-09-041", _IMPORT_DAY),
        ("2017-09-04\u00b2", _IMPORT_DAY),
        ("2017-9-4", _IMPORT_DAY),
        ("2017-**09**-04", _IMPORT_DAY),
        ('""2017-09-04', _IMPORT_DAY),
        ("YYYY-MM-DD", _IMPORT_DAY),
        ("on 2017-09-04", _IMPORT_DAY),
        ("", _IMPORT_DAY),
    ],
)
def test_import_adr_uses_only_a_real_iso_date(
    scaffolded_store: Path, tmp_path: Path, template: str, value: str, expected: str
):
    stored = _import_one_adr(scaffolded_store, tmp_path / "adr", template.format(value))
    assert _stored_date(stored) == expected


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param(
            "---\ndate: 2016-01-01\n---\n" + _adr_with_block("Date: 2017-09-04"),
            "2016-01-01",
            id="front-matter-wins",
        ),
        pytest.param(
            "---\ndate: 05/06/2018\n---\n" + _adr_with_block("Date: 2017-09-04"),
            "2017-09-04",
            id="unusable-front-matter-then-body",
        ),
        pytest.param(
            "---\ndate: TBD\nstatus: accepted\ndate: 2016-01-01\ndate: 2016-02-02\n---\n"
            "# Use PostgreSQL\n",
            "2016-01-01",
            id="first-usable-front-matter-line",
        ),
        pytest.param(
            "---\nreview:\n  date: 2016-01-01\n---\n" + _adr_with_block("Date: 2017-09-04"),
            "2017-09-04",
            id="indented-front-matter-line",
        ),
        pytest.param(
            _adr_with_block("Date: 05/06/2018\nDate: 2018-06-05\nDate: 2019-01-01"),
            "2018-06-05",
            id="first-usable-line-in-the-block",
        ),
        pytest.param(
            "Date: 2016-01-01\n\n" + _adr_with_block("Date: 2017-09-04"),
            "2017-09-04",
            id="line-above-the-title",
        ),
        pytest.param(
            _adr_with_block("Some text.\n\n* Status: accepted\n\nMore text.\n\nDate: 2017-09-04"),
            "2017-09-04",
            id="below-blank-lines-and-text",
        ),
        pytest.param(
            _adr_with_block("#hashtag\n    ## Code\nDate: 2017-09-04"),
            "2017-09-04",
            id="below-hashes-that-are-no-heading",
        ),
        pytest.param(
            _adr_with_block("```example```\nDate: 2017-09-04"),
            "2017-09-04",
            id="below-inline-code",
        ),
        pytest.param(
            "```example```\n\n" + _adr_with_block("Date: 2017-09-04"),
            "2017-09-04",
            id="title-below-inline-code",
        ),
        pytest.param(
            "```\ncode\n```\n\n" + _adr_with_block("Date: 2017-09-04"),
            "2017-09-04",
            id="title-below-a-closed-fence",
        ),
        pytest.param(
            _adr_with_block("<!-- one line -->\nDate: 2017-09-04"),
            "2017-09-04",
            id="below-a-closed-comment",
        ),
        pytest.param(
            "\ufeff---\r\ndate: 2016-01-01\r\n---\r\n# Use PostgreSQL\r\n",
            "2016-01-01",
            id="front-matter-crlf-bom",
        ),
        pytest.param(
            _adr_with_block("Date: 2017-09-04").replace("\n", "\r\n"), "2017-09-04", id="body-crlf"
        ),
    ],
)
def test_import_adr_takes_the_first_usable_date(
    scaffolded_store: Path, tmp_path: Path, content: str, expected: str
):
    stored = _import_one_adr(scaffolded_store, tmp_path / "adr", content)
    assert _stored_date(stored) == expected


@pytest.mark.parametrize(
    "block",
    [
        "## Notes\nDate: 2017-09-04",
        "##\tNotes\nDate: 2017-09-04",
        "  ## Notes\nDate: 2017-09-04",
        "   ###### Notes\nDate: 2017-09-04",
        "# Notes\nDate: 2017-09-04",
        "```\nDate: 2017-09-04\n```",
        "~~~text\nDate: 2017-09-04\n~~~",
        "```\ncode\n```\nDate: 2017-09-04",
        "<!--\nDate: 2017-09-04\n-->",
        "<!-- closed --> <!-- open\nDate: 2017-09-04\n-->",
    ],
)
def test_import_adr_reads_no_date_after_the_title_block(
    scaffolded_store: Path, tmp_path: Path, block: str
):
    stored = _import_one_adr(scaffolded_store, tmp_path / "adr", _adr_with_block(block))
    assert _stored_date(stored) == _IMPORT_DAY


@pytest.mark.parametrize(
    ("block", "expected"), [("Date: 2017-09-04", "2017-09-04"), ("No date.", _IMPORT_DAY)]
)
def test_import_adr_date_changes_only_the_date_line(
    scaffolded_store: Path, tmp_path: Path, block: str, expected: str
):
    _import_one_adr(scaffolded_store, tmp_path / "adr", _adr_with_block(block))

    stored = (
        f"---\ndate: {expected}\nversion: 1\n"
        "status: active\nconfidence: medium\n"
        "decision_type: null\nreversibility: null\nsource: null\n"
        "files_affected: []\nsupersedes: null\n"
        "superseded_by: null\n---\n\n# 002 \u2014 Use PostgreSQL\n\n"
        "## Decision\n\nNeed JSON.\n\nUse PostgreSQL.\n"
    )
    actual = (scaffolded_store / "decisions" / "002-use-postgresql.md").read_bytes()
    assert actual == stored.replace("\n", os.linesep).encode("utf-8")


def test_import_adr_second_import_keeps_the_stored_date(scaffolded_store: Path, tmp_path: Path):
    adr_dir = tmp_path / "adr"
    _import_one_adr(scaffolded_store, adr_dir, _adr_with_block("Date: 2017-09-04"))
    decisions = scaffolded_store / "decisions"
    before = {path.name: path.read_bytes() for path in decisions.iterdir()}

    (adr_dir / "0001-use-postgresql.md").write_text(
        _adr_with_block("Date: 2020-01-01"), encoding="utf-8"
    )
    counts = _import_adrs(adr_dir, scaffolded_store)

    assert counts["imported"] == 0
    assert counts["_skipped_reasons"] == ["0001-use-postgresql.md: already in store"]
    assert {path.name: path.read_bytes() for path in decisions.iterdir()} == before


def test_import_memory_bank_decision_keeps_the_import_day(scaffolded_store: Path, tmp_path: Path):
    log = "# Decision Log\n\n## Decision: Use PostgreSQL\nDate: 2017-09-04\n\nNeed JSON.\n"
    memory_bank = _mb_with(tmp_path, "dated", **{"decisionLog.md": log})
    module = sys.modules["nauro_core.operations.propose_decision"]
    with patch.object(module, "datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2025, 1, 2, tzinfo=timezone.utc)
        _import_memory_bank(memory_bank, scaffolded_store)
    stored = (scaffolded_store / "decisions" / "002-use-postgresql.md").read_text(encoding="utf-8")
    assert _stored_date(stored) == _IMPORT_DAY
