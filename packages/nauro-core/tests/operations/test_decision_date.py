"""The date ``_write_decision_direct`` stores, with and without ``decision_date``."""

from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest
from nauro_core.decision_model import parse_decision
from nauro_core.operations import InMemoryStore
from nauro_core.operations.propose_decision import _write_decision_direct

_TODAY = date(2025, 1, 2)
_OWN_DATE = date(2017, 9, 4)


@pytest.mark.parametrize(
    ("proposal_extra", "arguments", "expected"),
    [
        pytest.param({}, {"decision_date": _OWN_DATE}, _OWN_DATE, id="with-the-argument"),
        pytest.param({}, {}, _TODAY, id="without-the-argument"),
        pytest.param({}, {"decision_date": None}, _TODAY, id="argument-is-none"),
        pytest.param({"decision_date": _OWN_DATE}, {}, _TODAY, id="date-key-in-the-proposal"),
        pytest.param({"decision_date": "2017-09-04"}, {}, _TODAY, id="text-key-in-the-proposal"),
        pytest.param(
            {"decision_date": date(2016, 1, 1)},
            {"decision_date": _OWN_DATE},
            _OWN_DATE,
            id="argument-over-the-proposal-key",
        ),
    ],
)
def test_write_decision_direct_date(proposal_extra: dict, arguments: dict, expected: date) -> None:
    store = InMemoryStore()
    proposal = {
        "title": "Adopt Redis",
        "rationale": "In-memory cache for the hot read paths across the API tier.",
        **proposal_extra,
    }
    module = sys.modules["nauro_core.operations.propose_decision"]
    with patch.object(module, "datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2025, 1, 2, tzinfo=timezone.utc)
        decision_id = _write_decision_direct(store, proposal, **arguments)

    body = store.read_decision(decision_id)
    assert body is not None
    assert "decision_date" not in body
    assert parse_decision(body, f"{decision_id}.md").date == expected
