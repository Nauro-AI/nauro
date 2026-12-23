"""Run trusted local programs against stated requirements and return a QA report.

Import ``compare_targets`` from a checkout; there is no command line. Only pass
programs, arguments and files you already trust: they run with your permissions
and are not contained. ``docs/qa-runner.md`` gives the rules, limits and an example.
"""

from __future__ import annotations

import os
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    InstanceOf,
    ValidationError,
    model_validator,
)

from qa_review import (
    MAX_BYTES,
    Finding,
    FindingId,
    Observation,
    Recheck,
    Report,
    ReportError,
    Revision,
    parse_report,
)

TIMEOUT_SECONDS = 5.0
MAX_STREAM_BYTES = 64
# Windows programs need SYSTEMROOT to start; everywhere else the environment is empty.
CHILD_ENVIRONMENT = {k: v for k, v in os.environ.items() if os.name == "nt" and k == "SYSTEMROOT"}
STRICT = ConfigDict(
    strict=True, frozen=True, revalidate_instances="always", hide_input_in_errors=True
)


class PlanError(Exception):
    """A plan that cannot be run as given or from this process. Nothing was launched."""


class _BlockedError(Exception):
    """An observation that could not be completed, with a fixed reason safe to report."""


def _check_description(value: str) -> str:
    if not value.strip() or not value.isascii() or not value.isprintable():
        raise ValueError("a description is one line of printable ASCII and not blank")
    return value


def _check_stream(value: Any) -> bytes:
    if type(value) is not bytes:
        raise ValueError("a stream is plain bytes, not a subclass or another type")
    return value


def _check_argument(value: Any) -> str | Path:
    """Read a path's text once and keep it unchanged, so what is checked is what runs."""
    text = value.__fspath__() if isinstance(value, Path) else value
    if type(text) is not str:
        raise ValueError("an argument must be a plain str or a Path that gives one")
    try:
        encoded = os.fsencode(text)
    except UnicodeEncodeError:
        raise ValueError("an argument or path must be encodable") from None
    if b"\0" in encoded:
        raise ValueError("an argument or path must not contain NUL")
    argument = Path(text) if isinstance(value, Path) else text
    if isinstance(argument, Path) and not (argument.is_absolute() and str(argument) == text):
        raise ValueError("a path must be absolute and in the form pathlib writes")
    return argument


def _check_executable(value: Any) -> str | Path:
    executable = _check_argument(value)
    if os.path.basename(executable).rstrip(". ").lower().endswith((".bat", ".cmd")):
        raise ValueError("a batch file needs a shell and cannot be a target")
    return executable


Description = Annotated[str, Field(max_length=120), AfterValidator(_check_description)]
Stream = Annotated[bytes, Field(max_length=MAX_STREAM_BYTES), BeforeValidator(_check_stream)]
Argument = Annotated[str | InstanceOf[Path], BeforeValidator(_check_argument)]
Executable = Annotated[InstanceOf[Path], BeforeValidator(_check_executable)]


@dataclass(frozen=True)
class Case:
    """One requirement: fixed stdin bytes and the exact stdout bytes they must produce."""

    __pydantic_config__ = STRICT

    id: FindingId
    description: Description
    stdin: Stream
    expected_stdout: Stream


@dataclass(frozen=True)
class Target:
    """One trusted program. A ``Path`` argument names a file that must exist at launch."""

    __pydantic_config__ = STRICT

    label: Revision
    executable: Executable
    arguments: tuple[Argument, ...] = ()


class _Plan(BaseModel):
    """Everything one comparison will do, checked before the first launch."""

    model_config = STRICT

    cases: Annotated[tuple[Case, ...], Field(min_length=1, max_length=20)]
    base: Target
    changed: Target
    recheck: Target | None
    synthetic: bool
    show_stdout: bool

    @model_validator(mode="after")
    def _names_are_distinct(self) -> _Plan:
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("case IDs must be unique")
        labels = [item.label for item in (self.base, self.changed, self.recheck) if item]
        if len(set(labels)) != len(labels):
            raise ValueError("target labels must differ")
        return self


@dataclass(frozen=True)
class _Completed:
    """What a finished program did: its stdout is kept only up to the supported size."""

    exit_code: int
    stdout_start: bytes
    stdout_size: int
    stderr_size: int


def _check_exit_codes_collectable() -> None:
    """Refuse a caller whose SIGCHLD setting can discard an exit code, which Python reads as 0."""
    if hasattr(signal, "SIGCHLD") and signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise PlanError("cannot run: SIGCHLD must have its default handling in this process")


def _check_available(target: Target) -> None:
    if not (os.path.isfile(target.executable) and os.access(target.executable, os.X_OK)):
        raise _BlockedError("executable unavailable")
    for path in (item for item in target.arguments if isinstance(item, Path)):
        if not (os.path.isfile(path) and os.access(path, os.R_OK)):
            raise _BlockedError("declared input unavailable")


def _run(target: Target, stdin: bytes) -> _Completed:
    """Launch one program without a shell in an empty directory and wait for it."""
    command = [os.fspath(part) for part in (target.executable, *target.arguments)]
    with (
        tempfile.TemporaryFile() as stdout,
        tempfile.TemporaryFile() as stderr,
        tempfile.TemporaryDirectory(prefix="qa-runner-") as directory,
    ):
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=stdout,
                stderr=stderr,
                cwd=directory,
                env=CHILD_ENVIRONMENT,
                shell=False,
            )
        except OSError as exc:
            raise _BlockedError("could not start") from exc
        with process:
            try:
                process.communicate(stdin, timeout=TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired as exc:
                raise _BlockedError("timed out") from exc
            finally:
                process.kill()
        stdout.seek(0)
        return _Completed(
            exit_code=process.returncode,
            stdout_start=stdout.read(MAX_STREAM_BYTES),
            stdout_size=os.fstat(stdout.fileno()).st_size,
            stderr_size=os.fstat(stderr.fileno()).st_size,
        )


def _describe_stdout(expected: bytes, result: _Completed) -> str:
    """Say how stdout compares with the expected bytes without quoting any of it."""
    size, same = result.stdout_size, len(os.path.commonprefix([expected, result.stdout_start]))
    if same == size == len(expected):
        return f"{size} bytes, equal to expected"
    if same == len(expected):
        return f"{size} bytes, not equal to expected, extra output from byte {same}"
    if same == size:
        return f"{size} bytes, not equal to expected, ended early at byte {same}"
    return f"{size} bytes, not equal to expected, first difference at byte {same}"


def _judge(expected: bytes, result: _Completed, *, show_stdout: bool) -> Observation:
    equal = result.stdout_size == len(expected) and result.stdout_start == expected
    met = result.exit_code == 0 and equal and result.stderr_size == 0
    evidence = (
        f"Exit {result.exit_code}. Stdout: {_describe_stdout(expected, result)}. "
        f"Stderr: {result.stderr_size} bytes."
    )
    if show_stdout:
        shown, size = result.stdout_start, result.stdout_size
        part = f" (first {len(shown)} of {size} bytes, rest omitted)" if size > len(shown) else ""
        evidence += f" Observed stdout{part}: {shown!r}"
    return Observation(outcome="met" if met else "missed", evidence=evidence)


def _observe(target: Target, case: Case, *, show_stdout: bool) -> Observation:
    try:
        _check_available(target)
        result = _run(target, case.stdin)
    except _BlockedError as exc:
        return Observation(outcome="blocked", reason=str(exc))
    return _judge(case.expected_stdout, result, show_stdout=show_stdout)


def _find(plan: _Plan, case: Case) -> Finding:
    targets = [item for item in (plan.base, plan.changed, plan.recheck) if item]
    base, changed, *again = [
        _observe(target, case, show_stdout=plan.show_stdout) for target in targets
    ]
    return Finding(
        id=case.id,
        expectation=(
            f"{case.description} Given stdin {case.stdin!r}, "
            f"require exit 0, stdout {case.expected_stdout!r} and empty stderr."
        ),
        base=base,
        changed=changed,
        recheck=Recheck(revision=targets[2].label, **again[0].model_dump()) if again else None,
    )


def _serialize(report: Report) -> bytes:
    data = report.model_dump_json(indent=2, exclude_none=True).encode("utf-8") + b"\n"
    if len(data) > MAX_BYTES:
        raise ReportError(f"the report is larger than {MAX_BYTES} bytes")
    parse_report(data)
    return data


def compare_targets(
    cases: tuple[Case, ...],
    base: Target,
    changed: Target,
    *,
    synthetic: bool,
    recheck: Target | None = None,
    show_stdout: bool = False,
) -> bytes:
    """Run every case once on each target and return the finished report bytes.

    Raises ``PlanError`` before any launch, or ``ReportError`` for an unusable report.
    """
    try:
        plan = _Plan(
            cases=cases,
            base=base,
            changed=changed,
            recheck=recheck,
            synthetic=synthetic,
            show_stdout=show_stdout,
        )
    except ValidationError as exc:
        error = exc.errors(include_url=False, include_context=False, include_input=False)[0]
        where = ".".join(str(part) for part in error["loc"]) or "plan"
        message = error["msg"].removeprefix("Value error, ")
        raise PlanError(f"invalid plan at {where}: {message}") from exc
    _check_exit_codes_collectable()
    report = Report(
        format="experimental-qa-report/1",
        synthetic=plan.synthetic,
        title="Trusted local CLI comparison",
        base_revision=plan.base.label,
        changed_revision=plan.changed.label,
        findings=[_find(plan, case) for case in plan.cases],
    )
    return _serialize(report)
