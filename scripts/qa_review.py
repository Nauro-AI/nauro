#!/usr/bin/env python3
"""Read a saved QA comparison report offline and explain what it records.

Usage::

    python scripts/qa_review.py examples/qa/shipping.json
    python scripts/qa_review.py examples/qa/shipping.json parcel-price

The report format is an experiment and may change. Comparisons come only from
the outcomes saved in the report: nothing is executed, fetched or verified.
Exits 0 on success, 1 for a report or finding it cannot show, 2 on bad usage.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import string
import sys
from typing import Annotated, Any, Literal, NoReturn

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

MAX_BYTES = 256 * 1024
MAX_QUOTED_CHARS = 120
ID_CHARS = frozenset(string.ascii_lowercase + string.digits + "-")
REVISION_CHARS = frozenset(string.ascii_letters + string.digits + "._/-")

Outcome = Literal["met", "missed", "blocked"]
Comparison = Literal["preserved", "regression", "improved", "missed on both", "inconclusive"]

COMPARISONS: dict[tuple[Outcome, Outcome], Comparison] = {
    ("met", "met"): "preserved",
    ("met", "missed"): "regression",
    ("missed", "met"): "improved",
    ("missed", "missed"): "missed on both",
}


class ReportError(Exception):
    """A report or finding that cannot be shown, with a message safe to print."""


def _check_text(value: str) -> str:
    if not value.strip():
        raise ValueError("text must not be blank")
    if not value.isprintable():
        raise ValueError("text must be one line of printable characters")
    return value


def _check_id(value: str) -> str:
    if not ID_CHARS.issuperset(value) or not value[:1].isalnum():
        raise ValueError(
            "an ID uses lowercase ASCII letters, digits and hyphens, "
            "and starts with a letter or digit"
        )
    return value


def _check_revision(value: str) -> str:
    if not REVISION_CHARS.issuperset(value) or not value[:1].isalnum():
        raise ValueError(
            "a revision label uses ASCII letters, digits and . _ / -, "
            "and starts with a letter or digit"
        )
    return value


Text = Annotated[str, Field(max_length=1000), AfterValidator(_check_text)]
FindingId = Annotated[str, Field(max_length=64), AfterValidator(_check_id)]
Revision = Annotated[str, Field(max_length=64), AfterValidator(_check_revision)]


class Record(BaseModel):
    """Shared strictness: exact types, no unknown fields, no mutation."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Observation(Record):
    """One saved outcome: evidence when it was observed, a reason when it was blocked."""

    outcome: Outcome
    evidence: Text | None = None
    reason: Text | None = None

    @model_validator(mode="after")
    def _explains_outcome(self) -> Observation:
        blocked = self.outcome == "blocked"
        if blocked and (self.reason is None or self.evidence is not None):
            raise ValueError("a blocked outcome needs a reason and no evidence")
        if not blocked and (self.evidence is None or self.reason is not None):
            raise ValueError("a met or missed outcome needs evidence and no reason")
        return self


class Recheck(Observation):
    """A separate observation on another revision; it never affects the comparison."""

    revision: Revision


class Finding(Record):
    """One expectation and what was recorded for it on each revision."""

    id: FindingId
    expectation: Text
    base: Observation
    changed: Observation
    recheck: Recheck | None = None


class Report(Record):
    """A whole saved comparison between two revisions."""

    format: Literal["experimental-qa-report/1"]
    synthetic: bool
    title: Text
    base_revision: Revision
    changed_revision: Revision
    findings: Annotated[list[Finding], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _names_are_distinct(self) -> Report:
        compared = {self.base_revision, self.changed_revision}
        if len(compared) != 2:
            raise ValueError("base_revision and changed_revision must differ")
        if len({finding.id for finding in self.findings}) != len(self.findings):
            raise ValueError("finding IDs must be unique")
        if any(item.recheck and item.recheck.revision in compared for item in self.findings):
            raise ValueError("a recheck revision must differ from the compared revisions")
        return self


def quoted(value: str) -> str:
    """Return untrusted text as a short ASCII literal that is safe in a terminal."""
    if len(value) > MAX_QUOTED_CHARS:
        value = value[:MAX_QUOTED_CHARS] + "..."
    return ascii(value)


def read_bounded(path: str) -> bytes:
    """Read a regular file of at most ``MAX_BYTES`` without waiting on a pipe or device."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        with open(os.open(path, flags), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ReportError(f"{quoted(path)} is not a regular file")
            data = stream.read(MAX_BYTES + 1)
    except OSError as exc:
        raise ReportError(f"cannot read {quoted(path)}: {exc.strerror}") from exc
    if len(data) > MAX_BYTES:
        raise ReportError(f"{quoted(path)} is larger than {MAX_BYTES} bytes")
    return data


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    record: dict[str, Any] = {}
    for key, value in pairs:
        if key in record:
            raise ReportError(f"duplicate JSON key {quoted(key)}")
        record[key] = value
    return record


def _describe(exc: ValidationError) -> str:
    errors = exc.errors(include_url=False, include_context=False, include_input=False)
    where = ".".join(str(part) for part in errors[0]["loc"])
    message = errors[0]["msg"].removeprefix("Value error, ")
    more = f" ({len(errors) - 1} more)" if len(errors) > 1 else ""
    return f"invalid report at {quoted(where or 'top level')}: {message}{more}"


def parse_report(data: bytes) -> Report:
    """Validate a whole document, or raise ``ReportError``."""
    try:
        document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_keys)
    except UnicodeDecodeError as exc:
        raise ReportError("the report is not valid UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise ReportError(
            f"the report is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise ReportError("the report has a number or nesting too large to read") from exc
    try:
        return Report.model_validate(document)
    except ValidationError as exc:
        raise ReportError(_describe(exc)) from exc


def compare(base: Outcome, changed: Outcome) -> Comparison:
    """Compare two recorded outcomes for the same expectation."""
    if "blocked" in (base, changed):
        return "inconclusive"
    return COMPARISONS[base, changed]


def _header(report: Report) -> list[str]:
    return [
        f"QA report: {report.title}",
        f"Synthetic data: {'yes' if report.synthetic else 'no'} (as stated in the report)",
        f"Base revision: {report.base_revision}",
        f"Changed revision: {report.changed_revision}",
        "",
    ]


def _observation(label: str, revision: str, item: Observation) -> list[str]:
    detail = f"Reason: {item.reason}" if item.reason else f"Evidence: {item.evidence}"
    return [f"{label} ({revision}): {item.outcome}", f"  {detail}"]


def render_list(report: Report) -> list[str]:
    """Render every finding as a short summary."""
    lines = [*_header(report), f"Findings: {len(report.findings)}"]
    for item in report.findings:
        base, changed = item.base.outcome, item.changed.outcome
        lines += [
            "",
            f"{item.id}: {compare(base, changed)}",
            f"  Expectation: {item.expectation}",
            f"  Recorded: {base} on base, {changed} on changed",
        ]
        if item.recheck:
            lines.append(f"  Separate recheck: {item.recheck.outcome} on {item.recheck.revision}")
    return lines


def render_finding(report: Report, item: Finding) -> list[str]:
    """Render one finding with its saved evidence."""
    lines = [
        *_header(report),
        f"Finding: {item.id}",
        f"Expectation: {item.expectation}",
        "",
        *_observation("Base", report.base_revision, item.base),
        *_observation("Changed", report.changed_revision, item.changed),
        f"Comparison: {compare(item.base.outcome, item.changed.outcome)}",
    ]
    if item.recheck:
        lines += [
            "",
            *_observation("Separate recheck", item.recheck.revision, item.recheck),
            "  The recheck does not change the comparison above.",
        ]
    return lines


def select(report: Report, finding_id: str) -> Finding:
    """Return the finding with this ID, or raise ``ReportError``."""
    for item in report.findings:
        if item.id == finding_id:
            return item
    raise ReportError(
        f"no finding {quoted(finding_id)}; run without a finding ID to list the IDs in this report"
    )


class Parser(argparse.ArgumentParser):
    """Argument parser whose errors never echo raw control characters."""

    def error(self, message: str) -> NoReturn:
        super().error(quoted(message))


def main(argv: list[str] | None = None) -> int:
    parser = Parser(description="Read a saved QA comparison report offline.")
    parser.add_argument("report", help="path to a report JSON file")
    parser.add_argument("finding_id", nargs="?", help="show the evidence for one finding")
    args = parser.parse_args(argv)
    try:
        report = parse_report(read_bounded(args.report))
        if args.finding_id is None:
            lines = render_list(report)
        else:
            lines = render_finding(report, select(report, args.finding_id))
    except ReportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    lines += ["", "Based only on recorded outcomes. No checks were run and no facts were verified."]
    sys.stdout.reconfigure(errors="backslashreplace")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
