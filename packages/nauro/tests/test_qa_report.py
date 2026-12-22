"""Tests for the standalone QA report reader in ``scripts/``.

Each test runs the script as a user would, in a child process, and checks its
exit code, stdout and stderr.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "qa_review.py"
EXAMPLE = REPO_ROOT / "examples" / "qa" / "shipping.json"
MAX_BYTES = 256 * 1024

# Runs the script with an audit hook that aborts on any write, network use or child process.
GUARDED_RUN = """
import os, runpy, sys

WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
BLOCKED = ("socket.", "subprocess.", "os.system", "os.exec", "os.posix_spawn", "os.fork",
           "os.mkdir", "os.remove", "os.rename", "webbrowser.", "urllib.")

def guard(event, args):
    if event.startswith(BLOCKED) or (event == "open" and args[2] & WRITES):
        os.write(2, f"FORBIDDEN {event}".encode())
        os._exit(99)

sys.addaudithook(guard)
sys.argv = sys.argv[1:]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    assert not {"nauro", "nauro_core"} & set(sys.modules)
"""


def _run(*args: object, prefix: tuple[str, ...] = (), **kwargs: Any) -> Any:
    return subprocess.run(
        [sys.executable, "-B", *prefix, str(SCRIPT), *map(str, args)],
        capture_output=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=60,
        **kwargs,
    )


def _observed(outcome: str) -> dict[str, str]:
    key = "reason" if outcome == "blocked" else "evidence"
    return {"outcome": outcome, key: f"saved note for {outcome}"}


def _report(base: str = "met", changed: str = "missed") -> dict[str, Any]:
    return {
        "format": "experimental-qa-report/1",
        "synthetic": True,
        "title": "Parcel quotes",
        "base_revision": "rev-a",
        "changed_revision": "rev-b",
        "findings": [
            {
                "id": "price",
                "expectation": "A parcel costs $5.",
                "base": _observed(base),
                "changed": _observed(changed),
            }
        ],
    }


def _write(tmp_path: Path, document: object) -> Path:
    path = tmp_path / "report.json"
    text = document if isinstance(document, str) else json.dumps(document)
    path.write_text(text, encoding="utf-8")
    return path


def _assert_rejected(result: Any, expected: str) -> None:
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("error: ")
    assert expected in result.stderr
    assert result.stderr.count("\n") == 1
    assert result.stderr.rstrip("\n").isprintable()
    assert result.stderr.isascii()


def test_example_list_summarizes_every_finding() -> None:
    result = _run("examples/qa/shipping.json", cwd=REPO_ROOT)
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == (
        "QA report: Synthetic example: parcel shipping quotes\n"
        "Synthetic data: yes (as stated in the report)\n"
        "Base revision: shipping-base\n"
        "Changed revision: shipping-change\n"
        "\n"
        "Findings: 2\n"
        "\n"
        "parcel-price: regression\n"
        "  Expectation: A 500 g parcel costs $5 to ship.\n"
        "  Recorded: met on base, missed on changed\n"
        "  Separate recheck: met on shipping-repair\n"
        "\n"
        "carrier-pickup: inconclusive\n"
        "  Expectation: A carrier pickup can be booked for the next working day.\n"
        "  Recorded: met on base, blocked on changed\n"
        "\n"
        "Based only on recorded outcomes. No checks were run and no facts were verified.\n"
    )


def test_example_price_detail_keeps_recheck_separate() -> None:
    result = _run(EXAMPLE, "parcel-price")
    assert (result.returncode, result.stderr) == (0, "")
    assert (
        "Finding: parcel-price\n"
        "Expectation: A 500 g parcel costs $5 to ship.\n"
        "\n"
        "Base (shipping-base): met\n"
        "  Evidence: Quote for a 500 g parcel: $5.\n"
        "Changed (shipping-change): missed\n"
        "  Evidence: Quote for a 500 g parcel: $8.\n"
        "Comparison: regression\n"
        "\n"
        "Separate recheck (shipping-repair): met\n"
        "  Evidence: Quote for a 500 g parcel: $5.\n"
        "  The recheck does not change the comparison above.\n"
    ) in result.stdout
    assert "carrier-pickup" not in result.stdout


def test_example_blocked_detail_gives_the_reason() -> None:
    result = _run(EXAMPLE, "carrier-pickup")
    assert result.returncode == 0
    assert "Changed (shipping-change): blocked\n  Reason: The carrier test" in result.stdout
    assert "Comparison: inconclusive\n" in result.stdout
    assert "parcel-price" not in result.stdout


@pytest.mark.parametrize(
    ("base", "changed", "comparison"),
    [
        ("met", "met", "preserved"),
        ("met", "missed", "regression"),
        ("missed", "met", "improved"),
        ("missed", "missed", "missed on both"),
        ("met", "blocked", "inconclusive"),
        ("missed", "blocked", "inconclusive"),
        ("blocked", "met", "inconclusive"),
        ("blocked", "missed", "inconclusive"),
        ("blocked", "blocked", "inconclusive"),
    ],
)
def test_comparison_matrix(tmp_path: Path, base: str, changed: str, comparison: str) -> None:
    path = _write(tmp_path, _report(base, changed))
    assert f"\nprice: {comparison}\n" in _run(path).stdout
    detail = _run(path, "price").stdout
    assert f"\nComparison: {comparison}\n" in detail
    assert "recheck" not in detail


@pytest.mark.parametrize("outcome", ["met", "missed", "blocked"])
def test_recheck_never_changes_the_comparison(tmp_path: Path, outcome: str) -> None:
    document = _report()
    document["findings"][0]["recheck"] = {"revision": "rev-c", **_observed(outcome)}
    path = _write(tmp_path, document)
    listing = _run(path).stdout
    assert "\nprice: regression\n" in listing
    assert f"\n  Separate recheck: {outcome} on rev-c\n" in listing
    detail = _run(path, "price").stdout
    assert "\nComparison: regression\n" in detail
    assert f"\nSeparate recheck (rev-c): {outcome}\n" in detail


def test_unmarked_data_is_not_called_synthetic(tmp_path: Path) -> None:
    result = _run(_write(tmp_path, {**_report(), "synthetic": False}))
    assert "Synthetic data: no (as stated in the report)\n" in result.stdout


def _changed(path: tuple[str | int, ...], value: object) -> dict[str, Any]:
    document = _report()
    target: Any = document
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    return document


FINDING = ("findings", 0)


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        pytest.param([], "top level", id="not-an-object"),
        pytest.param({}, "Field required", id="empty-object"),
        pytest.param(_changed(("format",), "other/1"), "'format'", id="unknown-format"),
        pytest.param(_changed(("synthetic",), "yes"), "'synthetic'", id="synthetic-not-bool"),
        pytest.param(_changed(("synthetic",), 1), "'synthetic'", id="synthetic-number"),
        pytest.param(_changed(("title",), " "), "must not be blank", id="blank-title"),
        pytest.param(_changed(("title",), 5), "'title'", id="number-title"),
        pytest.param(_changed(("title",), "x" * 1001), "at most 1000", id="long-title"),
        pytest.param(_changed(("findings",), []), "'findings'", id="no-findings"),
        pytest.param(_changed(("base_revision",), ""), "revision label", id="empty-revision"),
        pytest.param(_changed(("base_revision",), "a b"), "revision label", id="spaced-revision"),
        pytest.param(_changed(("base_revision",), "-a"), "revision label", id="dash-revision"),
        pytest.param(_changed(("base_revision",), "r\u00e9v"), "revision label", id="non-ascii"),
        pytest.param(_changed(("base_revision",), "rev-b"), "must differ", id="same-revisions"),
        pytest.param(_changed((*FINDING, "id"), ""), "an ID uses", id="empty-id"),
        pytest.param(_changed((*FINDING, "id"), "Price"), "an ID uses", id="uppercase-id"),
        pytest.param(_changed((*FINDING, "expectation"), ""), "blank", id="no-expectation"),
        pytest.param(
            _changed((*FINDING, "base", "outcome"), "passed"),
            "'findings.0.base.outcome'",
            id="unknown-outcome",
        ),
        pytest.param(
            _changed((*FINDING, "base"), {"outcome": "met"}), "needs evidence", id="no-evidence"
        ),
        pytest.param(
            _changed((*FINDING, "base", "reason"), "why"), "no reason", id="met-with-reason"
        ),
        pytest.param(
            _changed((*FINDING, "base", "outcome"), "blocked"), "needs a reason", id="no-reason"
        ),
        pytest.param(
            _changed((*FINDING, "recheck"), _observed("met")), "recheck", id="unnamed-recheck"
        ),
        pytest.param(
            _changed((*FINDING, "recheck"), {"revision": "rev-b", **_observed("met")}),
            "a recheck revision must differ",
            id="recheck-on-compared-revision",
        ),
        pytest.param(
            _changed(("findings",), _report()["findings"] * 2), "must be unique", id="same-ids"
        ),
        pytest.param(
            _changed(("comparison",), "improved"), "'comparison'", id="claimed-comparison"
        ),
    ],
)
def test_invalid_records_are_rejected(tmp_path: Path, document: object, expected: str) -> None:
    _assert_rejected(_run(_write(tmp_path, document)), expected)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("", "not valid JSON", id="empty-file"),
        pytest.param('{"format": ', "not valid JSON", id="truncated"),
        pytest.param('{"title": "a", "title": "b"}', "duplicate JSON key", id="duplicate-key"),
        pytest.param(
            json.dumps(_report()).replace('"id"', '"id": "other", "id"'),
            "duplicate JSON key 'id'",
            id="nested-duplicate-key",
        ),
    ],
)
def test_malformed_json_is_rejected(tmp_path: Path, text: str, expected: str) -> None:
    _assert_rejected(_run(_write(tmp_path, text)), expected)


@pytest.mark.parametrize(
    ("closing", "error_when_parsed"),
    [("", "not valid JSON"), ("]" * 100_000, "'top level'")],
    ids=["unclosed", "closed"],
)
def test_deep_nesting_is_rejected(tmp_path: Path, closing: str, error_when_parsed: str) -> None:
    """The nesting Python can parse depends on its version and the platform's stack size."""
    result = _run(_write(tmp_path, "[" * 100_000 + closing))
    too_deep = "nesting too large" in result.stderr
    _assert_rejected(result, "nesting too large" if too_deep else error_when_parsed)


def test_invalid_utf8_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    path.write_bytes(b'{"title": "\xff"}')
    _assert_rejected(_run(path), "not valid UTF-8")


@pytest.mark.parametrize(
    "unsafe",
    ["\x1b[2J", "\n", "\r", "\x00", "\x7f", "\x9b", "\u202e", "\u200b", "\u2028", "\ud800"],
    ids=ascii,
)
def test_display_controls_are_rejected_and_never_echoed(tmp_path: Path, unsafe: str) -> None:
    text = f"cost {unsafe} five"
    evidence = _changed((*FINDING, "changed", "evidence"), text)
    _assert_rejected(_run(_write(tmp_path, evidence)), "findings.0.changed.evidence")
    unknown_key = _changed((text,), "value")
    _assert_rejected(_run(_write(tmp_path, unknown_key)), "invalid report")
    duplicate = json.dumps(text)
    _assert_rejected(_run(_write(tmp_path, f"{{{duplicate}: 1, {duplicate}: 2}}")), "duplicate")


def test_selecting_a_valid_finding_still_validates_the_others(tmp_path: Path) -> None:
    document = _report()
    broken = copy.deepcopy(document["findings"][0])
    broken["id"] = "other"
    broken["changed"]["outcome"] = "unknown"
    document["findings"].append(broken)
    _assert_rejected(_run(_write(tmp_path, document), "price"), "findings.1.changed.outcome")


def test_unknown_finding_is_an_error() -> None:
    _assert_rejected(_run(EXAMPLE, "parcel"), "no finding 'parcel'")
    _assert_rejected(_run(EXAMPLE, "\x1b[2J\u202e"), r"no finding '\x1b[2J\u202e'")


def test_usage_errors_do_not_echo_controls() -> None:
    result = _run(EXAMPLE, "parcel-price", "\x1b[2J")
    assert (result.returncode, result.stdout) == (2, "")
    assert "\x1b" not in result.stderr
    assert "unrecognized arguments" in result.stderr


def test_size_limit_is_exact(tmp_path: Path) -> None:
    text = json.dumps(_report())
    assert _run(_write(tmp_path, text.ljust(MAX_BYTES))).returncode == 0
    _assert_rejected(_run(_write(tmp_path, text.ljust(MAX_BYTES + 1))), "larger than")


def test_missing_file_and_directory_are_rejected(tmp_path: Path) -> None:
    _assert_rejected(_run(tmp_path / "absent.json"), "cannot read")
    _assert_rejected(_run(tmp_path), "cannot read")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="named pipes need POSIX")
def test_named_pipe_is_rejected_without_waiting(tmp_path: Path) -> None:
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    _assert_rejected(_run(pipe), "not a regular file")


@pytest.mark.parametrize("selection", [(), ("price",)], ids=["list", "detail"])
def test_report_content_stays_inert(tmp_path: Path, selection: tuple[str, ...]) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("do not follow", encoding="utf-8")
    text = f"$(touch ran) `touch ran` {{0}} %s {secret.as_uri()} http://127.0.0.1:9/"
    document = _changed((*FINDING, "changed", "evidence"), text)
    document["findings"][0]["expectation"] = text
    path = _write(tmp_path, document)
    before = sorted(tmp_path.iterdir())
    result = _run(path, *selection, prefix=("-c", GUARDED_RUN), cwd=tmp_path)
    assert (result.returncode, result.stderr) == (0, "")
    assert text in result.stdout
    assert "do not follow" not in result.stdout
    assert sorted(tmp_path.iterdir()) == before


def test_text_the_terminal_cannot_encode_is_escaped(tmp_path: Path) -> None:
    path = _write(tmp_path, {**_report(), "title": "Caf\u00e9 parcels"})
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), str(path)],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
        timeout=60,
    )
    assert (result.returncode, result.stderr) == (0, b"")
    assert rb"Caf\xe9 parcels" in result.stdout
