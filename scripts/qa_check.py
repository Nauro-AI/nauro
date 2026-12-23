"""Run one prepared check file against two trusted local programs.

Usage::

    python /absolute/scripts/qa_check.py CHECK.json \\
        BASE_LABEL BASE_EXE CHANGED_LABEL CHANGED_EXE -- [ARG ...]

The check file is data. Programs, labels and arguments come only from the command line, and
the file must list the same arguments. Exits 0 with the whole report on stdout whatever the
outcomes are, 2 when nothing was launched, and 3 when programs may have run but there is no
usable report. ``docs/qa-check.md`` gives the rules, limits and an example.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, TextIO

from pydantic import AfterValidator, BeforeValidator, Field, ValidationError

import qa_review
import qa_runner

USAGE = "expected CHECK.json BASE_LABEL BASE_EXE CHANGED_LABEL CHANGED_EXE -- [ARG ...]"
REFUSED = (
    "the runner refused the plan; check that case IDs are unique, that the labels are valid "
    "and different, that neither program is a batch file, and that SIGCHLD has its default handling"
)


class CheckError(Exception):
    """A check that cannot start, with a fixed message that quotes no input."""


def _encode(value: Any) -> bytes:
    if type(value) is not str:
        raise ValueError("a stream is a JSON string")
    return value.encode("utf-8")


def _check_encodable(value: str) -> str:
    value.encode("utf-8")
    return value


Argument = Annotated[str, AfterValidator(_check_encodable)]
Stream = Annotated[bytes, Field(max_length=qa_runner.MAX_STREAM_BYTES), BeforeValidator(_encode)]


class CheckCase(qa_review.Record):
    """One case: its text streams become the exact UTF-8 bytes to send and require."""

    id: qa_review.FindingId
    description: qa_runner.Description
    source: qa_review.Text
    stdin: Stream
    expected_stdout: Stream


class Check(qa_review.Record):
    """A whole check file. It names no program, label or path to open."""

    synthetic: bool
    arguments: list[Argument]
    cases: Annotated[list[CheckCase], Field(min_length=1, max_length=20)]


KNOWN_FIELDS = Check.model_fields.keys() | CheckCase.model_fields.keys()


@dataclass(frozen=True)
class Comparison:
    """A checked request, ready for the runner."""

    cases: tuple[qa_runner.Case, ...]
    base: qa_runner.Target
    changed: qa_runner.Target
    synthetic: bool


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise CheckError("the check file repeats a key in one object")
    return record


def _locate(exc: ValidationError) -> str:
    """Name the first problem by field and index, never by an unknown key or a value."""
    error = exc.errors(include_url=False, include_context=False, include_input=False)[0]
    problem = {"missing": "missing field", "extra_forbidden": "unknown field"}.get(
        error["type"], "invalid value"
    )
    parts = error["loc"][:-1] if error["type"] == "extra_forbidden" else error["loc"]
    known = [str(part) for part in parts if isinstance(part, int) or part in KNOWN_FIELDS]
    return f"{problem} at {'.'.join(known) or 'the top level'}"


def load_check(path: str) -> Check:
    """Read and validate a whole check file, or raise ``CheckError``."""
    try:
        data = qa_review.read_bounded(path)
    except (qa_review.ReportError, ValueError):
        raise CheckError(
            f"the check file must be a readable regular file of at most {qa_review.MAX_BYTES} bytes"
        ) from None
    try:
        document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError):
        raise CheckError("the check file is not UTF-8 JSON that can be read") from None
    try:
        return Check.model_validate(document)
    except ValidationError as exc:
        raise CheckError(f"the check file is invalid: {_locate(exc)}") from None


def _program(text: str) -> Path:
    """Accept only a path that already has the one spelling that will be launched."""
    path = Path(text)
    plain = str(path) == text and ".." not in path.parts and not text.startswith("//")
    if not (path.is_absolute() and plain):
        raise CheckError("each program must be a plain absolute path")
    return path


def _require_two_programs(base: Path, changed: Path) -> None:
    same = base == changed
    # A program that cannot be inspected is left for the runner to record as blocked.
    with contextlib.suppress(OSError, ValueError):
        same = same or os.path.samefile(base, changed)
    if same:
        raise CheckError("the two programs are the same file")


def prepare(argv: list[str]) -> Comparison:
    """Turn the command line and check file into one comparison without launching anything."""
    if "--" not in argv or argv.index("--") != 5:
        raise CheckError(USAGE)
    check_path, base_label, base_text, changed_label, changed_text, _, *rest = argv
    base, changed = _program(base_text), _program(changed_text)
    _require_two_programs(base, changed)
    check = load_check(check_path)
    if check.arguments != rest:
        raise CheckError("the arguments in the check file differ from those after --")
    arguments = tuple(rest)
    return Comparison(
        cases=tuple(
            qa_runner.Case(case.id, case.description, case.stdin, case.expected_stdout)
            for case in check.cases
        ),
        base=qa_runner.Target(base_label, base, arguments),
        changed=qa_runner.Target(changed_label, changed, arguments),
        synthetic=check.synthetic,
    )


def _discard(stream: TextIO) -> None:
    """Drop what a failed stream still holds, so that exit does not fail on it again."""
    with contextlib.suppress(OSError, ValueError):
        descriptor = stream.fileno()
        os.dup2(os.open(os.devnull, os.O_WRONLY), descriptor)


def _fail(status: int, message: str) -> int:
    if sys.stderr is not None:
        try:
            print(f"error: {message}", file=sys.stderr, flush=True)
        except (OSError, ValueError):
            _discard(sys.stderr)
    return status


def _refuse(message: str) -> int:
    return _fail(2, f"{message}. No program was launched.")


def _give_up(message: str) -> int:
    return _fail(3, f"{message}. Programs may have run. There is no usable report.")


def _write_report(report: bytes) -> bool:
    """Write the report once and say whether all of it was accepted."""
    try:
        # Unbuffered stdout can take only part of the report, or none of it, without an error.
        written = sys.stdout.buffer.write(report)
        sys.stdout.buffer.flush()
    except (OSError, ValueError):
        return False
    return written == len(report)


def _compare(comparison: Comparison) -> int:
    try:
        report = qa_runner.compare_targets(
            comparison.cases,
            comparison.base,
            comparison.changed,
            synthetic=comparison.synthetic,
        )
    except qa_runner.PlanError:
        return _refuse(REFUSED)
    except (qa_review.ReportError, OSError, RuntimeError, ValueError, MemoryError):
        return _give_up("the comparison did not finish")
    if not _write_report(report):
        _discard(sys.stdout)
        return _give_up("the report could not be written to stdout")
    return 0


def main(argv: list[str]) -> int:
    try:
        if sys.stdout is None:
            return _refuse("stdout is closed")
        return _compare(prepare(argv))
    except CheckError as exc:
        return _refuse(str(exc))
    except KeyboardInterrupt:
        _discard(sys.stdout)
        return _give_up("the comparison was interrupted")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
