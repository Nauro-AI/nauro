"""Tests for human-readable renderers for MCP read-tool responses.

Each renderer is a pure function: takes the result dict the read-tool
adapter produces, returns a formatted text block. The JSON envelope
itself is rendered by the dispatcher; these tests only cover the
human-formatted block.
"""

from __future__ import annotations

import json

from nauro_core.constants import LEXICAL_RANK_CAVEAT, NO_RELATED_DECISIONS
from nauro_core.operations.diff_since_last_session import (
    NO_SNAPSHOTS_AVAILABLE,
    NOT_ENOUGH_SNAPSHOTS,
    ONE_SNAPSHOT_COVERS_RANGE,
)
from nauro_core.renderers import (
    _id_to_label,
    render_check_decision,
    render_diff_since_last_session,
    render_get_context,
    render_get_decision,
    render_get_raw_file,
    render_list_decisions,
    render_list_projects,
    render_search_decisions,
)


class TestRenderCheckDecision:
    def test_empty_store_passes_through_assessment(self):
        """When the store has no decisions, the kernel returns its
        ``NO_DECISIONS_TO_CHECK`` assessment with an empty
        ``related_decisions`` list; the renderer surfaces that text
        verbatim."""
        result = {
            "store": "remote",
            "related_decisions": [],
            "assessment": (
                "No existing decisions to check against. Propose your decision when ready."
            ),
        }
        text = render_check_decision(result)
        assert "No existing decisions" in text

    def test_no_related_decisions_passes_through(self):
        result = {
            "store": "remote",
            "related_decisions": [],
            "assessment": NO_RELATED_DECISIONS,
        }
        text = render_check_decision(result)
        assert NO_RELATED_DECISIONS in text

    def test_single_related_decision(self):
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-145",
                    "title": "Adopt 1-hour prompt cache tier for planner",
                    "score": 19.07,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "Planner cache_control set to ttl: 1h.",
                    "confidence": "high",
                }
            ],
            "assessment": (
                'Top match: D145 "Adopt 1-hour prompt cache tier for planner" '
                "(status active, decided 2026-05-10, BM25 19.1). "
                "Its triage header is inline. "
                "Call get_decision(145) (mode=full) before proposing."
            ),
        }
        text = render_check_decision(result)
        assert "D145" in text
        assert "top match" in text
        assert "19.07" in text or "19.1" in text
        assert "Adopt 1-hour prompt cache tier" in text
        assert "Planner cache_control" in text
        # The triage line carries the header fields the hit provides.
        assert "decided 2026-05-10" in text
        assert "confidence high" in text
        # Lead-line call-to-action must mention get_decision
        assert "get_decision" in text

    def test_multi_hit_marks_top_and_lists_rest(self):
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-145",
                    "title": "Adopt 1-hour prompt cache tier for planner",
                    "score": 19.07,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": (
                        "Pareto sets the planner cache_control to ttl: 1h, "
                        "paying the documented write surcharge."
                    ),
                },
                {
                    "id": "decision-058",
                    "title": (
                        "Prompt cache strategy: planner always; "
                        "executor per-session; reviewer never"
                    ),
                    "score": 18.05,
                    "status": "active",
                    "date": "2026-03-22",
                    "rationale_preview": "Cache per role.",
                },
                {
                    "id": "decision-102",
                    "title": "Retire monolithic-agent mode by 2026-Q3",
                    "score": 5.95,
                    "status": "active",
                    "date": "2026-04-01",
                    "rationale_preview": "Modes go away.",
                },
            ],
            "assessment": (
                "3 matches. "
                'Top match: D145 "Adopt 1-hour prompt cache tier for planner" '
                "(status active, decided 2026-05-10, BM25 19.1). "
                "Triage headers are inline. Call get_decision (mode=full) on "
                "each decision you reason about before proposing."
            ),
        }
        text = render_check_decision(result)
        # The "<- top match" row marker appears on exactly one hit row; the
        # lead line no longer carries a "top match" phrase.
        assert text.count("<- top match") == 1
        # All three decision labels appear
        assert "D145" in text
        assert "D058" in text
        assert "D102" in text
        # All three titles appear
        assert "Adopt 1-hour prompt cache tier" in text
        assert "Prompt cache strategy" in text
        assert "Retire monolithic-agent mode" in text
        # Every hit renders its rationale lede — the inline triage block
        # replaces the old top-hit-only preview.
        assert "Pareto sets the planner" in text
        assert "Cache per role" in text
        assert "Modes go away" in text
        # Lead-line call-to-action mentions get_decision
        assert "get_decision" in text

    def test_takeaway_leads_before_list(self):
        """The honest takeaway (count + call-to-action + lexical caveat)
        leads the block, above the first hit row, and the lexical-rank
        caveat now reaches the rendered surface."""
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-145",
                    "title": "Adopt 1-hour prompt cache tier for planner",
                    "score": 19.07,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "Planner cache_control set to ttl: 1h.",
                },
                {
                    "id": "decision-058",
                    "title": "Prompt cache strategy per role",
                    "score": 18.05,
                    "status": "active",
                    "date": "2026-03-22",
                    "rationale_preview": "Cache per role.",
                },
            ],
            "assessment": (
                "2 matches. "
                'Top match: D145 "Adopt 1-hour prompt cache tier for planner" '
                "(status active, decided 2026-05-10, BM25 19.1). "
                "Triage headers are inline. Call get_decision (mode=full) on "
                "each decision you reason about before proposing."
            ),
        }
        text = render_check_decision(result)
        # The call-to-action lead appears before the first hit row.
        assert text.index("Call get_decision") < text.index("- D145")
        # The count also leads, above the list.
        assert text.index("2 matches.") < text.index("- D145")
        # The lexical-rank caveat now reaches the rendered surface.
        assert LEXICAL_RANK_CAVEAT in text

    def test_lead_counts_matches_for_single_and_multiple_results(self):
        single = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-010",
                    "title": "Store calendar times in UTC",
                    "score": 9.0,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "Offices span time zones.",
                },
            ],
            "assessment": (
                'Top match: D010 "Store calendar times in UTC" '
                "(status active, decided 2026-05-10, BM25 9.0). "
                f"{LEXICAL_RANK_CAVEAT} "
                "Its triage header is inline. Call get_decision(10) (mode=full) before proposing."
            ),
        }
        single_text = render_check_decision(single)
        assert single_text.startswith("1 match. Call get_decision(10)")
        assert "related decision" not in single_text

        multiple = {
            "store": "remote",
            "related_decisions": [
                single["related_decisions"][0],
                {
                    "id": "decision-011",
                    "title": "Run billing jobs nightly",
                    "score": 6.5,
                    "status": "active",
                    "date": "2026-05-09",
                    "rationale_preview": "Events arrive once a day.",
                },
            ],
            "assessment": (
                "2 matches. "
                'Top match: D010 "Store calendar times in UTC" '
                "(status active, decided 2026-05-10, BM25 9.0). "
                f"{LEXICAL_RANK_CAVEAT} "
                "Triage headers are inline. Call get_decision (mode=full) on each "
                "decision you reason about before proposing."
            ),
        }
        multi_text = render_check_decision(multiple)
        assert multi_text.startswith("2 matches. Call get_decision (mode=full)")
        assert "related decisions" not in multi_text

    def test_long_title_renders_untruncated(self):
        """check_decision hits are header-equivalent: the title renders in
        full, exempt from the tabular _TITLE_BUDGET truncation that
        list_decisions / search_decisions keep."""
        long_title = "x" * 200
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-001",
                    "title": long_title,
                    "score": 5.0,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "",
                }
            ],
            "assessment": "...",
        }
        text = render_check_decision(result)
        assert "D001" in text
        assert long_title in text

    def test_unicode_in_title(self):
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-007",
                    "title": "Adopt café-style 設計 patterns",
                    "score": 3.14,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "あいうえお",
                }
            ],
            "assessment": "...",
        }
        text = render_check_decision(result)
        assert "café" in text
        assert "設計" in text

    def test_missing_optional_fields_does_not_crash(self):
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-001",
                    "title": "A",
                    "score": 1.0,
                    "status": "active",
                    "date": "",
                    "rationale_preview": "",
                }
            ],
            "assessment": "...",
        }
        text = render_check_decision(result)
        assert "D001" in text

    def test_error_path_emits_error_header(self):
        result = {"store": "remote", "error": "Proposed approach exceeds 8000 chars"}
        text = render_check_decision(result)
        assert text.startswith("Error:")
        assert "Proposed approach exceeds" in text

    def test_lead_extracts_cta_from_reworded_assessment(self):
        """_extract_call_to_action keys off the literal "Call " prefix; the
        inline-header rewording keeps a trailing "Call ..." sentence, so the
        lead line carries the kernel CTA instead of the renderer fallback."""
        from nauro_core.renderers import _extract_call_to_action

        assessment = (
            "2 matches. "
            'Top match: D010 "First" (status active, decided 2026-05-10, BM25 9.0). '
            f"{LEXICAL_RANK_CAVEAT} "
            "Triage headers are inline. Call get_decision (mode=full) on each "
            "decision you reason about before proposing."
        )
        assert _extract_call_to_action(assessment) == (
            "Call get_decision (mode=full) on each decision you reason about before proposing."
        )

    def test_every_hit_renders_a_triage_block(self):
        """Each hit carries its own header-equivalent block: date/type/
        confidence line and the rationale lede, not just the top hit."""
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-010",
                    "title": "First",
                    "score": 9.0,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "First lede paragraph.",
                    "decision_type": "architecture",
                    "confidence": "high",
                },
                {
                    "id": "decision-011",
                    "title": "Second",
                    "score": 4.0,
                    "status": "active",
                    "date": "2026-06-01",
                    "rationale_preview": "Second lede paragraph.",
                    "confidence": "medium",
                },
            ],
            "assessment": "...",
        }
        text = render_check_decision(result)
        assert "decided 2026-05-10  type architecture  confidence high" in text
        assert "decided 2026-06-01  confidence medium" in text
        assert "First lede paragraph." in text
        assert "Second lede paragraph." in text

    def test_supersession_line_only_when_present(self):
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-010",
                    "title": "Superseding",
                    "score": 9.0,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "Lede.",
                    "supersedes": "7",
                },
                {
                    "id": "decision-011",
                    "title": "Plain",
                    "score": 4.0,
                    "status": "active",
                    "date": "2026-06-01",
                    "rationale_preview": "Lede.",
                },
            ],
            "assessment": "...",
        }
        text = render_check_decision(result)
        assert text.count("supersedes 7") == 1
        assert "superseded_by" not in text

    def test_long_lede_wraps_untruncated(self):
        """A full 300-char lede renders whole as a wrapped paragraph — no
        single-line truncation, no dropped characters."""
        lede = ("word " * 70).strip()[:299] + "z"
        assert len(lede) == 300
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-010",
                    "title": "Long lede",
                    "score": 9.0,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": lede,
                }
            ],
            "assessment": "...",
        }
        text = render_check_decision(result)
        hit_lines = [ln.strip() for ln in text.splitlines() if ln.startswith("    ")]
        # Drop the title line, rejoin the wrapped lede lines.
        assert hit_lines[0] == "Long lede"
        rejoined = " ".join(hit_lines[2:])
        assert rejoined == lede
        # Wrapped lede lines respect the 80-column render width.
        assert all(len(ln) <= 80 for ln in text.splitlines() if ln.startswith("    "))

    def test_empty_lede_omits_paragraph(self):
        """Empty-lede omission parity with header mode: a hit whose lede is
        empty renders no lede block at all."""
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-010",
                    "title": "No lede",
                    "score": 9.0,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "",
                }
            ],
            "assessment": "...",
        }
        text = render_check_decision(result)
        lines = text.splitlines()
        hit_lines = [ln for ln in lines if ln.startswith("    ")]
        assert hit_lines == ["    No lede", "    decided 2026-05-10"]

    def test_hit_title_matches_header_mode_title_bytes(self):
        """A >70-char title renders byte-identical to the title header mode
        projects for the same decision — the inline block is a full
        substitute for a mode=header follow-up."""
        from datetime import date as _date

        from conftest import _seed_decision, _store_with
        from nauro_core.operations import check_decision, get_decision

        long_title = "Adopt a very long deliberately verbose decision title that exceeds the budget"
        assert len(long_title) > 70
        store = _store_with(
            _seed_decision(
                42,
                long_title,
                "Verbose deliberately long budget decision rationale.",
                decision_date=_date(2026, 5, 10),
            ),
        )
        header = get_decision(store, 42, mode="header").content
        assert header is not None
        header_title = header.split("# 042 — ", 1)[1].split("\n", 1)[0]

        check_result = check_decision(store, "Adopt a deliberately verbose decision title")
        envelope = {
            "store": "local",
            **check_result.model_dump(mode="json", exclude_none=True),
        }
        text = render_check_decision(envelope)
        assert f"    {header_title}" in text.splitlines()
        assert header_title == long_title


class TestRenderGetDecision:
    def test_content_passthrough_with_header(self):
        body = (
            "---\n"
            "date: 2026-05-10\n"
            "status: active\n"
            "---\n"
            "\n"
            "# 145 — Adopt 1-hour prompt cache tier for planner\n"
            "\n"
            "## Decision\nFoo.\n"
        )
        result = {"store": "remote", "content": body}
        text = render_get_decision(result)
        # Body must be present
        assert "Foo." in text
        # Title is surfaced as a header line for chat clients
        assert "145" in text
        assert "Adopt 1-hour prompt cache tier" in text

    def test_error_path(self):
        result = {"store": "remote", "error": "Decision 999 not found"}
        text = render_get_decision(result)
        assert text.startswith("Error:")
        assert "Decision 999 not found" in text

    def test_full_mode_default_matches_explicit_full(self):
        body = (
            "---\n"
            "date: 2026-05-10\n"
            "status: active\n"
            "---\n"
            "\n"
            "# 145 — Adopt 1-hour prompt cache tier for planner\n"
            "\n"
            "## Decision\nFoo.\n"
        )
        result = {"store": "remote", "content": body}
        assert render_get_decision(result) == render_get_decision(result, mode="full")

    def test_header_mode_emits_projection_as_sole_block(self):
        """Header mode surfaces the kernel's compact projection verbatim — no
        second title header layered on top of the projection's own title."""
        projection = (
            "status: active\n"
            "supersedes: 190\n"
            "date: 2026-05-28\n"
            "decision_type: api_design\n"
            "confidence: medium\n"
            "\n"
            "# 246 — Header projection mode\n"
            "\n"
            "Triage frontmatter plus a short lede."
        )
        result = {"store": "remote", "content": projection}
        text = render_get_decision(result, mode="header")
        assert text == projection
        # The projection's title appears exactly once (no duplicate header).
        assert text.count("# 246 — Header projection mode") == 1

    def test_header_mode_error_path(self):
        result = {"store": "remote", "error": "Decision 999 not found"}
        text = render_get_decision(result, mode="header")
        assert text.startswith("Error:")
        assert "Decision 999 not found" in text


class TestRenderSearchDecisions:
    def test_empty_results(self):
        result = {
            "store": "remote",
            "results": [],
            "total_matches": 0,
            "truncated": False,
            "query": "nothing matches",
        }
        text = render_search_decisions(result)
        assert "No matches" in text or "no matches" in text
        assert "nothing matches" in text

    def test_single_hit(self):
        result = {
            "store": "remote",
            "results": [
                {
                    "number": 145,
                    "title": "Adopt 1-hour prompt cache tier for planner",
                    "date": "2026-05-10",
                    "status": "active",
                    "relevance_snippet": "Planner cache_control set to ttl: 1h.",
                    "score": 19.07,
                }
            ],
            "total_matches": 1,
            "truncated": False,
            "query": "prompt cache",
        }
        text = render_search_decisions(result)
        assert "D145" in text
        assert "Adopt 1-hour prompt cache tier" in text
        assert "Planner cache_control" in text
        assert "19.07" in text or "19.1" in text
        assert "prompt cache" in text

    def test_truncated_flag_surfaces(self):
        result = {
            "store": "remote",
            "results": [
                {
                    "number": n,
                    "title": f"Decision {n}",
                    "date": "2026-05-10",
                    "status": "active",
                    "relevance_snippet": "snippet",
                    "score": 10.0 - n,
                }
                for n in range(1, 6)
            ],
            "total_matches": 5,
            "truncated": True,
            "query": "something",
        }
        text = render_search_decisions(result)
        for n in range(1, 6):
            assert f"D00{n}" in text
        assert "truncated" in text.lower() or "more" in text.lower()

    def test_error_path(self):
        result = {"store": "remote", "error": "Query must be non-empty"}
        text = render_search_decisions(result)
        assert text.startswith("Error:")
        assert "non-empty" in text

    def _local_envelope(self):
        """A local-transport envelope: no echoed ``query`` key (kernel prune)."""
        return {
            "store": "local",
            "results": [
                {
                    "number": 7,
                    "title": "Adopt BM25 ranking",
                    "date": "2026-05-10",
                    "status": "active",
                    "relevance_snippet": "snippet",
                    "score": 9.0,
                }
            ],
        }

    def test_query_kwarg_renders_header_without_dict_key(self):
        # The local envelope carries no "query" key; the kwarg must supply it.
        text = render_search_decisions(self._local_envelope(), query="lexical ranking")
        assert 'for "lexical ranking"' in text

    def test_missing_query_falls_back_to_empty_header(self):
        # Without the kwarg and without a dict key, the header degrades to the
        # empty string (the pre-fix local behavior) rather than raising.
        text = render_search_decisions(self._local_envelope())
        assert 'for ""' in text

    def test_query_kwarg_takes_precedence_over_dict_key(self):
        result = {**self._local_envelope(), "query": "dict-query"}
        text = render_search_decisions(result, query="kwarg-query")
        assert 'for "kwarg-query"' in text
        assert "dict-query" not in text

    def test_dict_query_still_renders_when_no_kwarg(self):
        # Backward compatibility: the remote calls renderer(result) positionally
        # and relies on the echoed "query" key in its wire envelope.
        result = {**self._local_envelope(), "query": "remote-query"}
        text = render_search_decisions(result)
        assert 'for "remote-query"' in text


class TestRenderListDecisions:
    def test_empty_returns_guidance(self):
        result = {
            "store": "remote",
            "decisions": [],
            "total": 0,
            "truncated": False,
            "guidance": (
                "No decisions recorded yet for this project.\n"
                "\n"
                "Use propose_decision to record your first..."
            ),
        }
        text = render_list_decisions(result)
        # Empty-state guidance flows through unchanged.
        assert "No decisions recorded yet" in text

    def test_lists_decisions(self):
        result = {
            "store": "remote",
            "decisions": [
                {
                    "number": 42,
                    "title": "Use JSON-RPC transport",
                    "date": "2026-03-14",
                    "status": "active",
                    "type": "api_design",
                    "confidence": "high",
                },
                {
                    "number": 2,
                    "title": "Chose FastAPI",
                    "date": "2026-03-12",
                    "status": "active",
                    "type": "pattern",
                    "confidence": "high",
                },
            ],
            "total": 2,
            "truncated": False,
        }
        text = render_list_decisions(result)
        assert "D042" in text
        assert "D002" in text
        assert "Use JSON-RPC transport" in text
        assert "Chose FastAPI" in text

    def test_truncated_surfaces(self):
        result = {
            "store": "remote",
            "decisions": [
                {
                    "number": n,
                    "title": f"Decision {n}",
                    "date": "2026-03-14",
                    "status": "active",
                    "confidence": "high",
                }
                for n in range(50, 30, -1)
            ],
            "total": 100,
            "truncated": True,
        }
        text = render_list_decisions(result)
        assert "truncated" in text.lower() or "more" in text.lower() or "100" in text

    def test_without_total_the_header_counts_shown_decisions(self):
        result = {
            "store": "local",
            "decisions": [
                {"number": 2, "title": "Use PostgreSQL", "status": "active"},
                {"number": 1, "title": "Initial setup", "status": "active"},
            ],
        }
        lines = render_list_decisions(result).split("\n")
        assert lines[0] == "Decisions (2 shown):"

    def test_with_total_the_header_and_footer_name_the_total(self):
        result = {
            "store": "remote",
            "decisions": [
                {"number": n, "title": f"Decision {n}", "status": "active"}
                for n in range(100, 80, -1)
            ],
            "total": 100,
            "truncated": True,
        }
        lines = render_list_decisions(result).split("\n")
        assert lines[0] == "Decisions (100 total):"
        assert lines[-1].startswith("Showing 20 of 100 decisions")

    def test_long_title_renders(self):
        long_title = "Very long decision title " * 10
        result = {
            "store": "remote",
            "decisions": [
                {
                    "number": 1,
                    "title": long_title.strip(),
                    "date": "2026-03-14",
                    "status": "active",
                    "confidence": "high",
                }
            ],
            "total": 1,
            "truncated": False,
        }
        text = render_list_decisions(result)
        assert "D001" in text

    def test_error_path(self):
        result = {"store": "remote", "error": "List decisions failed"}
        text = render_list_decisions(result)
        assert text.startswith("Error:")


class TestRenderGetContext:
    def test_passthrough_when_present(self):
        result = {
            "store": "remote",
            "context": (
                "# Current State\n\nWorking on MCP renderer.\n\n## Recent Decisions\n- D215\n"
            ),
        }
        text = render_get_context(result)
        assert "Current State" in text
        assert "Recent Decisions" in text

    def test_empty_state_passthrough(self):
        # Representative empty-state guidance. Both the remote MCP server
        # (mcp_server.onboarding.NO_CONTEXT_YET) and the local CLI
        # (nauro.onboarding.NO_CONTEXT_YET) emit text that satisfies the
        # marker assertions below; the renderer is a passthrough so the
        # exact upstream wording is not under test here.
        empty_state = (
            "This project has no context data yet.\n\n"
            "Use propose_decision or update_state to record context directly here."
        )
        result = {"store": "remote", "context": empty_state}
        text = render_get_context(result)
        # Empty-state guidance comes through unchanged.
        assert "no context" in text.lower() or "propose_decision" in text

    def test_local_envelope_content_key(self):
        """The local stdio surface keys the assembled markdown under
        ``content`` (matching the kernel ``GetContextResult.content``
        field), while the remote MCP server keys it under ``context``.
        The shared renderer must accept either so both transports can
        wire the same registry."""
        result = {
            "store": "local",
            "content": "# Current State\n\nLocal envelope path.\n",
        }
        text = render_get_context(result)
        assert "Current State" in text
        assert "Local envelope path" in text

    def test_error_path(self):
        result = {"store": "remote", "error": "Invalid level: L9"}
        text = render_get_context(result)
        assert text.startswith("Error:")
        assert "Invalid level" in text


class TestRenderListProjects:
    def test_empty_state(self):
        result = {"projects": []}
        text = render_list_projects(result)
        assert "no projects" in text.lower() or "No projects" in text

    def test_lists_projects(self):
        result = {
            "projects": [
                {
                    "project_id": "01KQ6AZGNA0B3QBF67NBXP3S45",
                    "name": "nauro",
                    "role": "owner",
                    "created_at": "2026-01-01T00:00:00+00:00",
                },
                {
                    "project_id": "01KREWKMPDW2EVR66F9XXNERGB",
                    "name": "throwaway-supersede-1778616226",
                    "role": "member",
                    "created_at": "2026-04-01T00:00:00+00:00",
                },
            ]
        }
        text = render_list_projects(result)
        assert "nauro" in text
        assert "throwaway-supersede" in text
        assert "01KQ6AZGNA0B3QBF67NBXP3S45" in text
        assert "01KREWKMPDW2EVR66F9XXNERGB" in text
        assert "owner" in text
        assert "member" in text


class TestRendererPurity:
    """Renderers must be pure functions of the result dict.

    They cannot read S3, hit DDB, or import anything that would. Each call
    must be deterministic for a given input.
    """

    def test_same_input_same_output(self):
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-001",
                    "title": "A decision",
                    "score": 1.0,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "Rationale.",
                }
            ],
            "assessment": "...",
        }
        first = render_check_decision(result)
        second = render_check_decision(result)
        assert first == second

    def test_result_dict_not_mutated(self):
        result = {
            "store": "remote",
            "related_decisions": [
                {
                    "id": "decision-001",
                    "title": "A decision",
                    "score": 1.0,
                    "status": "active",
                    "date": "2026-05-10",
                    "rationale_preview": "Rationale.",
                }
            ],
            "assessment": "...",
        }
        snapshot = json.dumps(result, sort_keys=True)
        render_check_decision(result)
        assert json.dumps(result, sort_keys=True) == snapshot


class TestNoProjectGuidance:
    """The local stdio server emits ``{"status": "error", "guidance": ...}``
    when no project resolves (e.g. a read tool called at session start in a
    repo that has not run ``nauro init``). That envelope has no ``error`` key
    and no payload key, so every read renderer must surface the guidance text
    rather than returning an empty string or a misleading "no results" line.
    """

    GUIDANCE = (
        "Welcome to Nauro! No project store found.\n\n"
        "To get started:\n1. Run: nauro init <project-name>\n"
    )

    def _envelope(self) -> dict:
        return {"store": "local", "status": "error", "guidance": self.GUIDANCE}

    def test_get_context_surfaces_guidance(self):
        # The session-start tool must not return an empty content block.
        text = render_get_context(self._envelope())
        assert "Welcome to Nauro" in text
        assert text != ""

    def test_get_decision_surfaces_guidance(self):
        text = render_get_decision(self._envelope())
        assert "Welcome to Nauro" in text

    def test_check_decision_surfaces_guidance_not_false_clear(self):
        # Must NOT fall through to the no-keyword-match assessment — that would
        # tell the agent the history is clear when no store was read.
        text = render_check_decision(self._envelope())
        assert "Welcome to Nauro" in text
        assert NO_RELATED_DECISIONS not in text

    def test_search_decisions_surfaces_guidance_not_false_empty(self):
        text = render_search_decisions(self._envelope())
        assert "Welcome to Nauro" in text
        assert "No matches" not in text

    def test_list_decisions_still_surfaces_guidance(self):
        text = render_list_decisions(self._envelope())
        assert "Welcome to Nauro" in text

    def test_remote_empty_store_guidance_unaffected(self):
        # The remote empty-store path (decisions empty + guidance, no
        # status:error) must keep flowing through unchanged.
        result = {
            "store": "remote",
            "decisions": [],
            "guidance": "No decisions recorded yet for this project.",
        }
        assert "No decisions recorded yet" in render_list_decisions(result)


class TestDisconnectedProjectGuidance:
    def test_renderers_prefer_exact_connection_guidance(self):
        result = {
            "store": "local",
            "status": "error",
            "error": {"kind": "error", "reason": "internal structured reason"},
            "guidance": "Run `nauro reconnect` to restore this project.",
            "project_id": "01KQ6AZGNA0B3QBF67NBXP3S45",
            "project_name": "Pareto",
            "project_mode": "local",
            "reason_code": "connected_record_missing",
            "recovery_actions": ["locate", "continue"],
        }

        assert render_get_context(result) == result["guidance"]
        assert render_get_decision(result) == result["guidance"]
        assert render_check_decision(result) == result["guidance"]
        assert render_search_decisions(result) == result["guidance"]
        assert render_list_decisions(result) == result["guidance"]


class TestRenderGetRawFile:
    def test_hit_passes_content_through_verbatim(self):
        content = "# Stack\n\n- **Python 3.11** - primary language\n"
        result = {"store": "local", "content": content}
        assert render_get_raw_file(result) == content

    def test_empty_file_renders_empty_string(self):
        result = {"store": "local", "content": ""}
        assert render_get_raw_file(result) == ""

    def test_miss_renders_error_line_then_hint_in_order(self):
        result = {
            "store": "local",
            "error": {"kind": "error", "reason": "File not found: nope.md"},
            "available_files": [
                "project.md",
                "state_current.md",
                "stack.md",
                "decisions/002-use-fastapi.md",
                "decisions/ (2 files)",
            ],
        }
        text = render_get_raw_file(result)
        lines = text.split("\n")
        assert lines[0] == "Error: File not found: nope.md"
        assert lines[1] == ""
        assert lines[2] == "Available files:"
        # The adapter-composed hint order is a contract: canonical root files
        # first, then remaining root markdown, then per-directory anchors.
        assert lines[3:] == [
            "  - project.md",
            "  - state_current.md",
            "  - stack.md",
            "  - decisions/002-use-fastapi.md",
            "  - decisions/ (2 files)",
        ]

    def test_error_without_hint_renders_error_line_only(self):
        result = {
            "store": "local",
            "error": {"kind": "error", "reason": "Invalid path: ../../etc/passwd"},
        }
        assert render_get_raw_file(result) == "Error: Invalid path: ../../etc/passwd"

    def test_no_project_guidance_surfaces(self):
        result = {"store": "local", "status": "error", "guidance": "Welcome to Nauro."}
        assert render_get_raw_file(result) == "Welcome to Nauro."

    def test_disconnected_guidance_preferred(self):
        result = {
            "store": "local",
            "status": "error",
            "error": {"kind": "error", "reason": "internal structured reason"},
            "guidance": "Run `nauro reconnect` to restore this project.",
            "reason_code": "connected_record_missing",
        }
        assert render_get_raw_file(result) == result["guidance"]


class TestRenderDiffSinceLastSession:
    def test_diff_body_passes_through_verbatim(self):
        diff = (
            "Changes from v001 → v002\n"
            "  (2026-05-01T10:00:00 → 2026-05-02T10:00:00)\n"
            "\n"
            "  ~ stack.md\n"
            "    + - PostgreSQL"
        )
        result = {"store": "local", "diff": diff}
        assert render_diff_since_last_session(result) == diff

    def test_sentinels_pass_through_byte_identical(self):
        # The canonical sentinel strings are a cross-surface contract; the
        # renderer must stay byte-transparent to them.
        for sentinel in (
            NO_SNAPSHOTS_AVAILABLE,
            NOT_ENOUGH_SNAPSHOTS,
            ONE_SNAPSHOT_COVERS_RANGE,
        ):
            result = {"store": "local", "diff": sentinel}
            assert render_diff_since_last_session(result) == sentinel

    def test_anchor_line_passes_through(self):
        diff = (
            "Changes from v001 → v002\n"
            "Anchor: requested ≤ 2026-04-24T10:00:00+00:00; resolved to baseline "
            "2026-05-01T10:00:00 (most-recent snapshot at-or-before cutoff; "
            "oldest-snapshot fallback)\n"
            "\n"
            "  No changes detected."
        )
        result = {"store": "local", "diff": diff, "cutoff_date_used": "2026-04-24T10:00:00+00:00"}
        assert render_diff_since_last_session(result) == diff

    def test_error_renders_error_line(self):
        result = {"store": "local", "error": {"kind": "error", "reason": "boom"}}
        assert render_diff_since_last_session(result) == "Error: boom"

    def test_no_project_guidance_surfaces(self):
        result = {"store": "local", "status": "error", "guidance": "Welcome to Nauro."}
        assert render_diff_since_last_session(result) == "Welcome to Nauro."

    def test_disconnected_guidance_preferred(self):
        result = {
            "store": "local",
            "status": "error",
            "error": {"kind": "error", "reason": "internal structured reason"},
            "guidance": "Run `nauro reconnect` to restore this project.",
            "reason_code": "connected_record_missing",
        }
        assert render_diff_since_last_session(result) == result["guidance"]


class TestIdToLabel:
    def test_ascii_id_becomes_a_label(self):
        assert _id_to_label("decision-145") == "D145"

    def test_a_non_ascii_number_falls_back_to_the_raw_id(self):
        # str.isdigit passes these; int() raises on the first one and reads the
        # second as 12, a number no id here could have been written with.
        assert _id_to_label("decision-\u00b2") == "decision-\u00b2"
        assert _id_to_label("decision-\u0661\u0662") == "decision-\u0661\u0662"

    def test_a_mixed_script_number_falls_back_to_the_raw_id(self):
        # The suffix is tested whole, so a number that continues in another
        # script was already refused rather than cut short.
        assert _id_to_label("decision-12\u0661") == "decision-12\u0661"
