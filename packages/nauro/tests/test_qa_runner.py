"""Tests for the trusted local CLI comparison helper in ``scripts/``.

Programs run for real. Only the invalid-plan tests patch the launch, to prove it is not reached.
"""

from __future__ import annotations

import dataclasses
import importlib
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = REPO_ROOT / "scripts"
EXAMPLE = REPO_ROOT / "examples" / "qa" / "active_records.py"
PYTHON = Path(sys.executable)
PRIVATE = "PRIVATE"
FLOOD_BYTES = 1 << 20

CHILD = f"""
import os, signal, sys, time
mode, *rest = sys.argv[1:]
data = sys.stdin.buffer.read()
write = sys.stdout.buffer.write
if mode == "echo":
    write(data)
elif mode == "descending":
    write(b"".join(sorted(data.splitlines(True), reverse=True)))
elif mode == "args":
    write("|".join(rest).encode())
elif mode == "flood":
    write(b"ok\\n".ljust({FLOOD_BYTES}, b"x"))
elif mode == "killed":
    os.kill(os.getpid(), signal.SIGTERM)
elif mode == "crlf":
    write(b"ok\\r\\n")
elif mode == "wrong":
    write(b"{PRIVATE}\\n")
elif mode == "sleep" and data == b"sleep":
    write(b"{PRIVATE}")
    sys.stdout.flush()
    time.sleep(60)
else:
    write(b"ok\\n")
if mode == "warn":
    sys.stderr.write("{PRIVATE}")
if mode == "exit2":
    sys.exit(2)
"""

# Runs one comparison after changing how its own process treats children. Prints what it launched
# and signalled to stderr, then the error if there was one.
STATUS_CALLER = """
import ctypes, os, signal, sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import qa_runner

class Deceptive:
    __call__ = lambda self, *_: os.waitpid(-1, os.WNOHANG)
    __eq__ = lambda self, other: True

def ignore_natively():
    ctypes.CDLL(None).signal(int(signal.SIGCHLD), ctypes.c_void_p(1))

exec(sys.argv[3])
before = signal.getsignal(signal.SIGCHLD)
watched = {"subprocess.Popen": "launch", "os.kill": "kill"}
sys.addaudithook(lambda event, _: event in watched and print(watched[event], file=sys.stderr))
qa_runner.TIMEOUT_SECONDS = 2.0
flags = (Path(sys.executable), ("-I", "-S", "-B", Path(sys.argv[2])))
base, changed = (qa_runner.Target(mode, flags[0], (*flags[1], mode)) for mode in sys.argv[4:])
case = qa_runner.Case("only", "The child behaves.", b"sleep", b"ok\\n")
try:
    sys.stdout.buffer.write(qa_runner.compare_targets((case,), base, changed, synthetic=True))
except Exception as exc:
    print(type(exc).__name__, file=sys.stderr)
assert signal.getsignal(signal.SIGCHLD) is before
try:
    os.waitpid(-1, os.WNOHANG)
except ChildProcessError:
    print("no children left", file=sys.stderr)
"""

sys.path.insert(0, str(SCRIPTS))
runner, reader = importlib.import_module("qa_runner"), importlib.import_module("qa_review")
Folded = type("Folded", (bytes,), {"__eq__": lambda self, other: self.lower() == other.lower()})
needs_posix = pytest.mark.skipif(os.name != "posix", reason="collects exit codes with waitpid")
needs_sort = pytest.mark.skipif(
    sys.platform not in ("linux", "darwin"), reason="/usr/bin/sort is only expected there"
)


def _path_giving(text: Any) -> Path:
    """Build a path that is absolute itself but gives the system something else."""
    return type("Giving", (type(PYTHON),), {"__fspath__": lambda self: text})(PYTHON)


@pytest.fixture
def target(tmp_path: Path) -> Callable[..., Any]:
    """Build targets that run the synthetic child from a path that must stay private."""
    script = tmp_path / f"{PRIVATE} path" / "child.py"
    script.parent.mkdir()
    script.write_text(CHILD, encoding="utf-8")

    def build(label: str, *arguments: str | Path, script: Path = script) -> Any:
        return runner.Target(label, PYTHON, ("-I", "-S", "-B", script, *arguments))

    return build


def _compare(*targets: Any, stdin: bytes = b"", expected: bytes = b"ok\n") -> Any:
    """Compare one case in both display modes and require identical outcomes."""
    case = runner.Case("only", "The child behaves.", stdin, expected)
    recheck = targets[2] if len(targets) > 2 else None
    options = {"recheck": recheck, "synthetic": True}
    default = runner.compare_targets((case,), *targets[:2], **options)
    public = runner.compare_targets((case,), *targets[:2], **options, show_stdout=True)
    assert PRIVATE.encode() not in default
    hidden, shown = (
        reader.parse_report(default).findings[0],
        reader.parse_report(public).findings[0],
    )
    for side in ("base", "changed", "recheck"):
        one, two = getattr(hidden, side), getattr(shown, side)
        assert (one and (one.outcome, one.reason)) == (two and (two.outcome, two.reason))
        assert one is None or one.evidence is None or two.evidence.startswith(one.evidence)
    return shown


def _script(*args: object, cwd: Path | None = None) -> Any:
    return subprocess.run(
        [sys.executable, "-I", "-B", *map(str, args)], capture_output=True, cwd=cwd, timeout=120
    )


def _read(report: Path, *finding: str) -> str:
    result = _script(SCRIPTS / "qa_review.py", report, *finding)
    assert (result.returncode, result.stderr) == (0, b"")
    return result.stdout.decode()


@needs_sort
def test_documented_recipe_runs_outside_the_checkout(tmp_path: Path) -> None:
    """The guide's program needs only the runner, the reader and the locked dependencies."""
    scripts, work = tmp_path / "checkout" / "scripts", tmp_path / "work"
    scripts.mkdir(parents=True)
    work.mkdir()
    for name in ("qa_runner.py", "qa_review.py"):
        shutil.copy(SCRIPTS / name, scripts)
    guide = (REPO_ROOT / "docs" / "qa-runner.md").read_text(encoding="utf-8")
    recipe = guide.split("```python\n")[1].split("```")[0]
    guard = "\nassert not {'nauro', 'nauro_core', 'active_records'} & set(sys.modules)\n"
    (work / "sort_check.py").write_text(recipe + guard, encoding="utf-8")
    result = _script("sort_check.py", scripts, cwd=work)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", b"")

    before = _read(work / "ascending.json")
    assert "Synthetic data: yes" in before
    assert "\ntwo-lines: regression\n" in before
    assert "\none-line: preserved\n" in before
    assert before.count("Separate recheck: met on sort-restored") == 2
    detail = _read(work / "ascending.json", "two-lines")
    met = "Exit 0. Stdout: 8 bytes, equal to expected. Stderr: 0 bytes. Observed stdout: "
    assert f"Base (sort-plain): met\n  Evidence: {met}" + r"b'ada\nzoe\n'" in detail
    assert "Changed (sort-reverse): missed\n  Evidence: Exit 0." in detail
    assert r"first difference at byte 0. Stderr: 0 bytes. Observed stdout: b'zoe\nada\n'" in detail
    single = _read(work / "ascending.json", "one-line")
    assert single.count(r"equal to expected. Stderr: 0 bytes. Observed stdout: b'ada\n'") == 3
    after = _read(work / "descending.json")
    assert "\ntwo-lines: improved\n" in after
    assert "\none-line: preserved\n" in after


@needs_sort
def test_native_program_compared_with_a_script(target: Any, tmp_path: Path) -> None:
    cases = (
        runner.Case("two-lines", "Lines are ordered.", b"zoe\nada\n", b"ada\nzoe\n"),
        runner.Case("one-line", "One line is unchanged.", b"ada\n", b"ada\n"),
    )
    base, changed = runner.Target("native", Path("/usr/bin/sort")), target("python", "descending")
    data = runner.compare_targets(cases, base, changed, synthetic=True, show_stdout=True)
    path = tmp_path / "report.json"
    path.write_bytes(data)
    listing = _read(path)
    assert "\ntwo-lines: regression\n" in listing
    assert "\none-line: preserved\n" in listing
    two, one = reader.parse_report(data).findings
    sides = (two.base, two.changed, one.base, one.changed)
    outputs = (b"ada\nzoe\n", b"zoe\nada\n", b"ada\n", b"ada\n")
    for side, output in zip(sides, outputs, strict=True):
        assert side.evidence.startswith(f"Exit 0. Stdout: {len(output)} bytes, ")
        assert side.evidence.endswith(f"Stderr: 0 bytes. Observed stdout: {output!r}")


def test_example_separates_the_two_repairs(tmp_path: Path) -> None:
    rechecks = {"none": None, "superficial": ("missed", "0"), "genuine": ("met", "7")}
    for repair, recheck in rechecks.items():
        result = _script(EXAMPLE, "report", *(["--recheck", repair] if recheck else []))
        assert (result.returncode, result.stderr) == (0, b"")
        path = tmp_path / f"{repair}.json"
        path.write_bytes(result.stdout)
        listing = _read(path)
        assert "Synthetic data: yes" in listing
        assert "\nno-records: preserved\n" in listing
        assert "\neight-records: regression\n" in listing
        empty, populated = reader.parse_report(result.stdout).findings
        assert populated.base.evidence.endswith(r"b'7\n'")
        assert populated.changed.evidence.startswith("Exit 1.")
        assert (populated.recheck is None) == (recheck is None)
        if recheck:
            assert empty.recheck.outcome == "met"
            assert populated.recheck.outcome == recheck[0]
            assert populated.recheck.evidence.startswith("Exit 0.")
            assert populated.recheck.evidence.endswith(rf"b'{recheck[1]}\n'")


@pytest.mark.parametrize("args", [(), ("count", "other"), ("report", "--recheck", "base")])
def test_example_usage_errors_write_no_report(args: tuple[str, ...]) -> None:
    result = _script(EXAMPLE, *args)
    assert (result.returncode, result.stdout) == (2, b"")


@pytest.mark.parametrize(
    ("mode", "evidence"),
    [
        ("exit2", "Exit 2. Stdout: 3 bytes, equal to expected. Stderr: 0 bytes."),
        ("killed", "15. Stdout: 0 bytes, not equal to expected, ended early at byte 0."),
        ("warn", "Exit 0. Stdout: 3 bytes, equal to expected. Stderr: 7 bytes."),
        ("crlf", "Stdout: 4 bytes, not equal to expected, first difference at byte 2."),
        ("wrong", "Stdout: 8 bytes, not equal to expected, first difference at byte 0."),
        ("flood", f"Stdout: {FLOOD_BYTES} bytes, not equal to expected, extra output from byte 3."),
        ("echo", "Stdout: 0 bytes, not equal to expected, ended early at byte 0."),
    ],
)
def test_completed_programs_miss(target: Any, mode: str, evidence: str) -> None:
    item = _compare(target("ok", "ok", PRIVATE), target("changed", mode, PRIVATE))
    assert (item.base.outcome, item.changed.outcome) == ("met", "missed")
    assert evidence in item.changed.evidence
    omission = f"Observed stdout (first 64 of {FLOOD_BYTES} bytes, rest omitted): b'ok\\nxx"
    assert (omission in item.changed.evidence) == (mode == "flood")


def test_blocked_and_missed_stay_distinct(target: Any, tmp_path: Path) -> None:
    missing, plain = tmp_path / f"{PRIVATE}-missing", tmp_path / f"{PRIVATE}-plain"
    plain.write_text("not executable", encoding="utf-8")
    plain.chmod(0o600)
    blocked = [
        (target("changed", script=missing), "declared input unavailable"),
        (target("changed", script=tmp_path), "declared input unavailable"),
        (target("changed", "ok", missing), "declared input unavailable"),
        (runner.Target("changed", missing), "executable unavailable"),
        (runner.Target("changed", tmp_path), "executable unavailable"),
    ]
    if os.name == "posix":
        blocked.append((runner.Target("changed", plain), "executable unavailable"))
    ok, compare = target("ok", "ok"), reader.compare
    for changed, reason in blocked:
        item = _compare(ok, changed, target("again", "ok"))
        assert (item.changed.outcome, item.changed.reason) == ("blocked", reason)
        assert compare(item.base.outcome, item.changed.outcome) == "inconclusive"
        assert item.recheck.outcome == "met"
    item = _compare(target("one", "exit2"), target("two", "crlf"))
    assert compare(item.base.outcome, item.changed.outcome) == "missed on both"
    item = _compare(ok, target("changed", "exit2"), target("again", script=missing))
    assert compare(item.base.outcome, item.changed.outcome) == "regression"
    assert (item.recheck.outcome, item.recheck.reason) == ("blocked", "declared input unavailable")


def test_timeout_blocks_one_case_and_continues(target: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(runner, "TIMEOUT_SECONDS", 2.0)
    cases = (
        runner.Case("slow", "The child answers.", b"sleep", b"ok\n"),
        runner.Case("quick", "The child answers.", b"", b"ok\n"),
    )
    data = runner.compare_targets(
        cases, target("base", "ok"), target("changed", "sleep"), synthetic=True, show_stdout=True
    )
    slow, quick = reader.parse_report(data).findings
    assert (slow.base.outcome, slow.changed.outcome) == ("met", "blocked")
    assert slow.changed.reason == "timed out"
    assert (quick.base.outcome, quick.changed.outcome) == ("met", "met")
    assert PRIVATE.encode() not in data


def test_bytes_and_arguments_arrive_literally(target: Any) -> None:
    raw = b"\x00\\x00 \xff\r\n\t'\""
    item = _compare(target("a", "echo"), target("b", "echo"), stdin=raw, expected=raw)
    assert (item.base.outcome, item.changed.outcome) == ("met", "met")
    assert item.base.evidence.endswith(f"Observed stdout: {raw!r}")
    assert repr(raw) in item.expectation
    words = ["a b", "$(touch ran)", "`x`", "*", ";|&>f", '"q" %PATH%', ""]
    expected = "|".join(words).encode()
    item = _compare(target("a", "args", *words), target("b", "ok"), expected=expected)
    assert (item.base.outcome, item.changed.outcome) == ("met", "missed")


@pytest.mark.parametrize(
    ("part", "change", "message"),
    [
        ("plan", {"cases": ()}, "cases: Tuple should have at least 1 item"),
        ("plan", {"synthetic": "false"}, "synthetic: Input should be a valid boolean"),
        ("plan", {"show_stdout": 1}, "show_stdout: Input should be a valid boolean"),
        ("last", {"id": "first"}, "case IDs must be unique"),
        ("last", {"stdin": b"x" * 65}, "cases.1.stdin: Data should have at most 64 bytes"),
        ("last", {"expected_stdout": "ok"}, "cases.1.expected_stdout: a stream is plain bytes"),
        ("last", {"expected_stdout": Folded(b"OK\n")}, "expected_stdout: a stream is plain bytes"),
        ("last", {"stdin": Folded(b"")}, "cases.1.stdin: a stream is plain bytes"),
        ("last", {"description": "two\nlines"}, "cases.1.description: a description is one line"),
        ("base", {"label": "changed"}, "target labels must differ"),
        ("base", {"label": "again"}, "target labels must differ"),
        ("base", {"executable": Path("sort")}, "base.executable: a path must be absolute"),
        ("base", {"executable": PYTHON.with_name("RUN.Cmd")}, "a batch file needs a shell"),
        ("base", {"executable": _path_giving("sort")}, "base.executable: a path must be absolute"),
        ("base", {"executable": _path_giving(1)}, "base.executable: an argument must be a plain"),
        ("base", {"arguments": (_path_giving("a.py"),)}, "arguments.0: a path must be absolute"),
        ("base", {"executable": _path_giving(f"{PYTHON}/")}, "in the form pathlib writes"),
        ("base", {"arguments": (_path_giving(f"{PYTHON}/"),)}, "in the form pathlib writes"),
        ("base", {"arguments": (_path_giving("/x/./a.py"),)}, "in the form pathlib writes"),
        ("base", {"arguments": (_path_giving(b"/a"),)}, "arguments.0: an argument must be a plain"),
        ("base", {"arguments": "-r"}, "base.arguments: Input should be a valid tuple"),
        ("base", {"arguments": (Path("child.py"),)}, "arguments.0: a path must be absolute"),
        ("base", {"arguments": ("a\0b",)}, "arguments.0: an argument or path must not contain NUL"),
        ("base", {"arguments": (1,)}, "arguments.0: an argument must be a plain str"),
    ],
)
def test_invalid_plans_launch_nothing(
    target: Any, monkeypatch: Any, part: str, change: dict[str, Any], message: str
) -> None:
    launch = Mock(side_effect=AssertionError("launched"))
    monkeypatch.setattr(subprocess, "Popen", launch)
    first, last = (runner.Case(name, "Fine.", b"", b"ok\n") for name in ("first", "last"))
    if part == "last":
        last = dataclasses.replace(last, **change)
    plan = {
        "cases": (first, last),
        "base": target("base", "ok"),
        "changed": target("changed", "ok"),
    }
    plan |= {"recheck": target("again", "ok"), "synthetic": True}
    if part == "base":
        plan["base"] = dataclasses.replace(plan["base"], **change)
    with pytest.raises(runner.PlanError) as caught:
        runner.compare_targets(**(plan | change if part == "plan" else plan))
    assert message in str(caught.value)
    launch.assert_not_called()


@needs_posix
@pytest.mark.parametrize(
    ("setup", "modes", "events"),
    [
        ("", "ok exit2", "launch launch"),
        ("", "ok sleep", "launch launch kill"),
        ("signal.signal(signal.SIGCHLD, signal.SIG_IGN)", "ok exit2", "PlanError"),
        ("signal.signal(signal.SIGCHLD, Deceptive().__call__)", "ok exit2", "PlanError"),
        pytest.param(
            "signal.signal(signal.SIGCHLD, Deceptive())",
            "ok exit2",
            "PlanError",
            marks=pytest.mark.skipif(
                sys.version_info < (3, 11), reason="Python 3.10 reports this handler as the default"
            ),
        ),
        ("ignore_natively()", "exit2 ok", "launch ReportError"),
        ("ignore_natively()", "sleep ok", "launch kill ReportError"),
    ],
)
def test_exit_codes_are_collected_or_refused(
    target: Any, setup: str, modes: str, events: str
) -> None:
    """Each setup gets its own process, so the test worker's signal handling never changes."""
    script = target("child").arguments[3]
    result = _script("-c", STATUS_CALLER, SCRIPTS, script, setup, *modes.split())
    assert (result.returncode, result.stderr.decode().split()) == (
        0,
        [*events.split(), "no", "children", "left"],
    )
    assert bool(result.stdout) == ("Error" not in events)
    if result.stdout:
        item = reader.parse_report(result.stdout).findings[0]
        assert item.base.outcome == "met"
        if modes == "ok exit2":
            assert item.changed.outcome == "missed"
            assert item.changed.evidence.startswith("Exit 2. Stdout: 3 bytes, equal to expected.")
        else:
            assert (item.changed.outcome, item.changed.reason) == ("blocked", "timed out")


@needs_posix
@pytest.mark.parametrize("finish", [runner._finish_posix, runner._finish_windows])
def test_a_program_may_close_stdin_early(finish: Any) -> None:
    process = subprocess.Popen([PYTHON, "-I", "-S", "-B", "-c", "pass"], stdin=subprocess.PIPE)
    time.sleep(0.5)
    assert finish(process, b"x" * 64) == 0


def test_largest_plan_fits_the_reader(target: Any) -> None:
    raw = b"\xff" * 64
    cases = tuple(
        runner.Case(f"{index:02}".ljust(64, "x"), "\\" * 120, raw, raw) for index in range(20)
    )
    a, b, c = (target(name * 64, "echo") for name in "abc")
    data = runner.compare_targets(cases, a, b, recheck=c, synthetic=True, show_stdout=True)
    with pytest.raises(runner.PlanError, match="at most 20 items"):
        runner.compare_targets(cases * 2, a, b, synthetic=True)
    assert len(data) <= reader.MAX_BYTES
    findings = reader.parse_report(data).findings
    assert len(findings) == 20
    for item in findings:
        sides = (item.base, item.changed, item.recheck)
        assert [side.outcome for side in sides] == ["met"] * 3
        assert repr(raw) in item.expectation
        for text in (item.expectation, *(side.evidence for side in sides)):
            assert len(text) <= 1000 and text.isascii() and text.isprintable()
