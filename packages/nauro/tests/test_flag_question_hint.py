"""Tests for the flag_question similar-decision hint threshold.

The hint fires when the top BM25 match scores above
``FLAG_QUESTION_HINT_MIN_SCORE`` (a raw BM25 score, not a normalized 0-1
similarity). These tests pin the threshold behavior and the named constants
that replaced the previously-inlined literals.
"""

import logging
from unittest.mock import patch

import pytest

from nauro.constants import (
    FLAG_QUESTION_HINT_MIN_SCORE,
    FLAG_QUESTION_HINT_TITLE_LENGTH,
    POINTER_FLAG_PREFIXES,
)
from nauro.mcp.tools import tool_flag_question


def test_hint_constants_exist():
    assert FLAG_QUESTION_HINT_MIN_SCORE == 0.7
    assert FLAG_QUESTION_HINT_TITLE_LENGTH == 100


def _stub_similar(score: float) -> tuple[str, list[dict]]:
    return (
        "needs_review",
        [{"number": 7, "title": "Existing decision", "similarity": score}],
    )


def test_hint_fires_above_threshold(scaffolded_store):
    """A top score above the threshold annotates the flag with a hint."""
    above = FLAG_QUESTION_HINT_MIN_SCORE + 0.1
    with (
        patch("nauro.mcp.tools.check_bm25_similarity", return_value=_stub_similar(above)),
        patch("nauro.mcp.tools._try_push"),
    ):
        result = tool_flag_question(scaffolded_store, question="Should we cache hot reads?")

    assert "hint" in result
    assert "decision-007" in result["hint"]


def test_hint_absent_below_threshold(scaffolded_store):
    """A top score at or below the threshold leaves the flag without a hint."""
    below = FLAG_QUESTION_HINT_MIN_SCORE - 0.1
    with (
        patch("nauro.mcp.tools.check_bm25_similarity", return_value=_stub_similar(below)),
        patch("nauro.mcp.tools._try_push"),
    ):
        result = tool_flag_question(scaffolded_store, question="Should we cache hot reads?")

    assert "hint" not in result


def test_hint_failure_is_logged_and_flag_still_lands(scaffolded_store, caplog):
    """A hint lookup that fails is logged at debug and the question is still flagged."""
    caplog.set_level(logging.DEBUG, logger="nauro.mcp.tools")
    with (
        patch("nauro.store.reader._list_decisions", side_effect=RuntimeError("index gone")),
        patch("nauro.mcp.tools._try_push"),
    ):
        result = tool_flag_question(scaffolded_store, question="Should we cache hot reads?")

    assert "hint" not in result
    assert result["store"] == "local"
    assert any("similar-decision hint skipped" in record.message for record in caplog.records)


def test_pointer_flag_prefixes_constant():
    assert POINTER_FLAG_PREFIXES == ("BRIEF:", "RESUME:", "SELECT:")


@pytest.mark.parametrize(
    "pointer",
    [
        "BRIEF: context/origin-topic-20260605-ab12.md — a shared brief",
        "RESUME: context/auth-cutover-20260605-cd34.md — wip resume brief",
        "SELECT: context/origin-select-20260619-ef56.md — a loop checkpoint",
        "  BRIEF: context/x.md — leading whitespace still skips the hint",
    ],
)
def test_hint_skipped_for_discovery_pointers(scaffolded_store, pointer):
    """BRIEF:/RESUME:/SELECT: discovery pointers are file pointers, not
    questions for review, so the similar-decision hint is skipped even when
    BM25 scores above threshold. The flag itself still logs."""
    above = FLAG_QUESTION_HINT_MIN_SCORE + 0.1
    with (
        patch("nauro.mcp.tools.check_bm25_similarity", return_value=_stub_similar(above)),
        patch("nauro.mcp.tools._try_push"),
    ):
        result = tool_flag_question(scaffolded_store, question=pointer)

    assert "hint" not in result
    assert result["status"] == "ok"  # the pointer still logged; only the hint is skipped


def test_tool_flag_question_context_line_break_rejects(scaffolded_store):
    oq = scaffolded_store / "open-questions.md"
    before = oq.read_text() if oq.exists() else None
    with patch("nauro.mcp.tools._try_push"):
        res = tool_flag_question(scaffolded_store, question="Cache reads?", context="a\nb")
    assert res["status"] == "rejected" and res["error"]["reason"] == "Question must be a single line (no line breaks)."
    assert (oq.read_text() if oq.exists() else None) == before
