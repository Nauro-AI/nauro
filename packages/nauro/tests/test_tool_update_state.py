"""Regression tests for `tool_update_state` keyword-overlap warning.

The current state lives in `state_current.md`; the hardcoded `state.md`
literal silently disabled the overlap-warning branch on every modern store.
"""

from pathlib import Path

import pytest

from nauro.mcp import tools
from nauro.mcp.tools import tool_update_state
from nauro.store.registry import register_project_v2
from nauro.templates.scaffolds import scaffold_project_store


def _setup_store(tmp_path) -> Path:
    _pid, store = register_project_v2("testproj", [tmp_path])
    scaffold_project_store("testproj", store)
    return store


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "_try_push", lambda _store_path: None)
    return _setup_store(tmp_path)


def test_overlap_warning_fires_on_state_current_md(store):
    (store / "state_current.md").write_text("- Implemented OAuth login flow with PKCE\n")
    result = tool_update_state(store, delta="Implemented OAuth refresh logic with PKCE")
    assert "warning" in result
    assert "keywords" in result["warning"].lower()


def test_no_warning_when_no_overlap(store):
    (store / "state_current.md").write_text("- Implemented OAuth login flow with PKCE\n")
    result = tool_update_state(store, delta="Reformatted README intro paragraph")
    assert "warning" not in result


BLANK_DELTA_REASON = (
    "Delta is blank. Pass the new current state as text. The current state was not changed."
)


def _snapshot_names(store: Path) -> list[str]:
    return sorted(f.name for f in (store / "snapshots").glob("v*.json"))


@pytest.mark.parametrize("delta", ["", "   ", "\n\t "])
def test_blank_delta_is_rejected_without_writing(store, delta):
    # Two real updates so both state files and a snapshot exist beforehand.
    tool_update_state(store, delta="Implemented OAuth login flow with PKCE")
    tool_update_state(store, delta="Shipping the importer this week.")
    current_before = (store / "state_current.md").read_bytes()
    history_before = (store / "state_history.md").read_bytes()
    snapshots_before = _snapshot_names(store)

    result = tool_update_state(store, delta=delta)

    assert result["store"] == "local"
    assert result["status"] == "rejected"
    assert result["error"] == {"kind": "rejected", "reason": BLANK_DELTA_REASON}
    assert (store / "state_current.md").read_bytes() == current_before
    assert (store / "state_history.md").read_bytes() == history_before
    assert _snapshot_names(store) == snapshots_before


def test_delta_with_surrounding_whitespace_is_stored_verbatim(store):
    delta = "  Shipping the importer this week.\n\t "

    result = tool_update_state(store, delta=delta)

    assert result["status"] == "ok"
    assert delta in (store / "state_current.md").read_text()
