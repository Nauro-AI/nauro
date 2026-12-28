"""Tests for the check-file adapter in ``scripts/`` and the metadata of the ``qa-check`` skill.

The programs under comparison are real executables that record every launch, so a test can
prove what reached them and that a refused check reached neither.
"""

from __future__ import annotations

import contextlib
import copy
import importlib
import io
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = REPO_ROOT / "scripts"
SKILL = REPO_ROOT / "skills" / "qa-check"
PRIVATE = "PRIVATE"

sys.path.insert(0, str(SCRIPTS))
checker, runner, reader = map(importlib.import_module, ("qa_check", "qa_runner", "qa_review"))

needs_posix = pytest.mark.skipif(os.name != "posix", reason="launches scripts by shebang line")

PROGRAM = """#!{python} -ISB
import json, sys, time
data = sys.stdin.buffer.read()
with open({log!r}, "a", encoding="utf-8") as log:
    print(json.dumps([{name!r}, sys.argv[1:], data.hex()]), file=log)
def split(separator):
    fields = data.decode().removesuffix("\\n").split(separator)
    sys.stdout.write("".join(field + "\\n" for field in fields))
{body}
"""
ECHO = "sys.stdout.buffer.write(data)"
SPLIT = "split(sys.argv[2])"
SPLIT_TRIMMED = "split(sys.argv[2].strip())"


class Bench:
    """A private directory with recording programs and the check file under test."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.log = root / "launches.jsonl"
        self.check = root / "CHECK.json"

    def program(self, name: str, body: str) -> Path:
        path = self.root / name
        source = PROGRAM.format(python=sys.executable, log=str(self.log), name=name, body=body)
        path.write_text(source, encoding="utf-8")
        path.chmod(0o700)
        return path

    def write(self, document: object) -> None:
        data = document if isinstance(document, bytes) else json.dumps(document).encode()
        self.check.write_bytes(data)

    def argv(self, base: object, changed: object, *arguments: str) -> list[str]:
        return [str(self.check), "base", str(base), "changed", str(changed), "--", *arguments]

    def launches(self) -> list[tuple[str, list[str], bytes]]:
        lines = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        return [(name, args, bytes.fromhex(data)) for name, args, data in map(json.loads, lines)]


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    root = tmp_path / f"{PRIVATE} bench"
    root.mkdir()
    return Bench(root)


def _case(name: str, stdin: str, expected: str) -> dict[str, Any]:
    return {
        "id": name,
        "description": f"Synthetic case {name}.",
        "source": f"{PRIVATE} spec.md:1",
        "stdin": stdin,
        "expected_stdout": expected,
    }


def _document(*cases: dict[str, Any], arguments: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"synthetic": True, "arguments": list(arguments), "cases": list(cases)}


def _script(name: str, *args: object, **kwargs: Any) -> Any:
    command = [sys.executable, "-B", SCRIPTS / name, *args]
    return subprocess.run(command, **{"capture_output": True, "timeout": 120, **kwargs})


def _read(report: bytes, directory: Path, *finding: str) -> str:
    path = directory / "report.json"
    path.write_bytes(report)
    result = _script("qa_review.py", path, *finding)
    assert (result.returncode, result.stderr) == (0, b"")
    return result.stdout.decode()


def _outcomes(report: bytes) -> list[tuple[str, str, str]]:
    findings = reader.parse_report(report).findings
    return [(item.id, item.base.outcome, item.changed.outcome) for item in findings]


@needs_posix
def test_one_approved_check_reaches_both_builds(bench: Bench, tmp_path: Path) -> None:
    """The separator with a space shows the regression; the same pair agrees without it."""
    base, changed = bench.program("one", SPLIT), bench.program("two", SPLIT_TRIMMED)
    spaced = ("--sep", ", ")
    bench.write(
        _document(
            _case("spaced", "a, b\n", "a\nb\n"), _case("single", "a\n", "a\n"), arguments=spaced
        )
    )
    result = _script("qa_check.py", *bench.argv(base, changed, *spaced), cwd=tmp_path)
    assert (result.returncode, result.stderr) == (0, b"")
    assert bench.launches() == [
        ("one", [*spaced], b"a, b\n"),
        ("two", [*spaced], b"a, b\n"),
        ("one", [*spaced], b"a\n"),
        ("two", [*spaced], b"a\n"),
    ]
    listing = _read(result.stdout, tmp_path)
    assert listing.index("\nspaced: regression\n") < listing.index("\nsingle: preserved\n")
    assert "Synthetic data: yes" in listing
    detail = _read(result.stdout, tmp_path, "spaced")
    assert "Changed (changed): missed\n  Evidence: Exit 0. Stdout: 5 bytes, not equal" in detail
    assert b"Observed stdout" not in result.stdout
    assert PRIVATE.encode() not in result.stdout

    direct = runner.compare_targets(
        (
            runner.Case("spaced", "Synthetic case spaced.", b"a, b\n", b"a\nb\n"),
            runner.Case("single", "Synthetic case single.", b"a\n", b"a\n"),
        ),
        runner.Target("base", base, spaced),
        runner.Target("changed", changed, spaced),
        synthetic=True,
    )
    assert result.stdout == direct

    plain = ("--sep", ",")
    bench.write(_document(_case("plain", "a,b\n", "a\nb\n"), arguments=plain))
    result = _script("qa_check.py", *bench.argv(base, changed, *plain), cwd=tmp_path)
    assert _outcomes(result.stdout) == [("plain", "met", "met")]


@needs_posix
def test_text_and_arguments_arrive_as_exact_bytes(bench: Bench) -> None:
    streams = (
        "",
        "no final newline",
        " \t\r\n\n ",
        "\"quoted\" 'single' \\n \\\\",
        "nul\0nul",
        "\ufeff\u00e9\u4e2d\U0001f642",
        "\u00e9" * 32,
        "x" * 64,
    )
    cases = [_case(f"case-{index}", text, text) for index, text in enumerate(streams)]
    arguments = ("--", "-h", "--synthetic=false", "", " a b ", "$(id)", "*", "\"'\\", "\u00e9\r\n")
    base, changed = bench.program("one", ECHO), bench.program("two", ECHO)
    document = _document(*cases, arguments=arguments) | {"synthetic": False}
    bench.write(json.dumps(document, ensure_ascii=False).encode())
    result = _script("qa_check.py", *bench.argv(base, changed, *arguments))
    assert (result.returncode, result.stderr) == (0, b"")
    assert _outcomes(result.stdout) == [(case["id"], "met", "met") for case in cases]
    assert reader.parse_report(result.stdout).synthetic is False
    assert bench.launches() == [
        (name, [*arguments], text.encode()) for text in streams for name in ("one", "two")
    ]


GOOD = _document(_case("first", "a\n", "a\n"), _case("last", "b\n", "b\n"), arguments=("list",))


def _with(change: Callable[[dict[str, Any]], object]) -> dict[str, Any]:
    document = copy.deepcopy(GOOD)
    change(document)
    return document


def _last(**fields: object) -> dict[str, Any]:
    return _with(lambda document: document["cases"][1].update(fields))


def _raw(old: str, new: str) -> bytes:
    text = json.dumps(GOOD)
    assert old in text
    return text.replace(old, new, 1).encode()


TOP_KEY, UNREADABLE = "the check file repeats a key", "is not UTF-8 JSON that can be read"
STDIN, EXPECTED = "invalid value at cases.1.stdin", "invalid value at cases.1.expected_stdout"


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (_last(stdin="x" * 65), STDIN),
        (_last(stdin="\u00e9" * 33), STDIN),
        (_last(stdin="\ud800"), STDIN),
        (_last(stdin=1), STDIN),
        (_last(expected_stdout=None), EXPECTED),
        (_last(expected_stdout=["b\n"]), EXPECTED),
        (_last(id="Last"), "invalid value at cases.1.id"),
        (_last(id="first"), "case IDs are unique"),
        (_last(description="two\nlines"), "invalid value at cases.1.description"),
        (_last(description="x" * 121), "invalid value at cases.1.description"),
        (_last(source=" "), "invalid value at cases.1.source"),
        (_last(source="two\nlines"), "invalid value at cases.1.source"),
        (_last(source="x" * 1001), "invalid value at cases.1.source"),
        (_last(**{PRIVATE: "/bin/sh"}), "unknown field at cases.1."),
        (_with(lambda item: item["cases"][1].pop("source")), "missing field at cases.1.source"),
        (_with(lambda item: item["cases"].append("x")), "invalid value at cases.2"),
        (_with(lambda item: item["cases"].clear()), "invalid value at cases"),
        (_with(lambda item: item.update(cases=item["cases"] * 11)), "invalid value at cases"),
        (_with(lambda item: item.update(synthetic=1)), "invalid value at synthetic"),
        (_with(lambda item: item.update(synthetic="true")), "invalid value at synthetic"),
        (_with(lambda item: item.pop("synthetic")), "missing field at synthetic"),
        (_with(lambda item: item.update(base=f"/{PRIVATE}")), "unknown field at the top level"),
        (_with(lambda item: item.update(arguments="list")), "invalid value at arguments"),
        (_with(lambda item: item.update(arguments=[1])), "invalid value at arguments.0"),
        (_with(lambda item: item.update(arguments=["\ud800"])), "invalid value at arguments.0"),
        (_with(lambda item: item.update(arguments=["delete"])), "differ from those after --"),
        (_with(lambda item: item.update(arguments=["list", ""])), "differ from those after --"),
        (_with(lambda item: item.update(arguments=[])), "differ from those after --"),
        (_raw('"synthetic": true', '"synthetic": false, "synthetic": true'), TOP_KEY),
        (_raw('"id": "last"', '"id": "last", "id": "last"'), TOP_KEY),
        ([GOOD], "invalid value at the top level"),
        (b"", UNREADABLE),
        (b"\xef\xbb\xbf" + json.dumps(GOOD).encode(), UNREADABLE),
        (json.dumps(GOOD).encode("utf-16"), UNREADABLE),
        (b"[" * 200_000, UNREADABLE),
        (b"9" * 5_000 + b"x", UNREADABLE),
        (json.dumps(GOOD).encode().ljust(256 * 1024 + 1), "of at most 262144 bytes"),
    ],
)
def test_invalid_files_launch_nothing(
    bench: Bench, capfdbinary: Any, document: object, message: str
) -> None:
    bench.write(document)
    base, changed = bench.program("one", ECHO), bench.program("two", ECHO)
    assert checker.main(bench.argv(base, changed, "list")) == 2
    _require_refusal(bench, capfdbinary, message)


def _require_refusal(bench: Bench, capture: Any, message: str) -> None:
    out, err = capture.readouterr()
    assert out == b""
    assert message in err.decode()
    assert err.endswith(b". No program was launched.\n")
    assert err.count(b"\n") == 1
    assert PRIVATE.encode() not in err
    assert bench.launches() == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda argv: argv[:5], "expected CHECK.json"),
        (lambda argv: argv[:5] + argv[6:], "expected CHECK.json"),
        (lambda argv: argv[:4] + argv[5:], "expected CHECK.json"),
        (lambda argv: [*argv[:5], "extra", *argv[5:]], "expected CHECK.json"),
        (lambda argv: [], "expected CHECK.json"),
        (lambda argv: ["--help"], "expected CHECK.json"),
        (lambda argv: [*argv, "extra"], "differ from those after --"),
        (lambda argv: argv[:6], "differ from those after --"),
        (lambda argv: [argv[0] + "x", *argv[1:]], "readable regular file"),
        (lambda argv: [str(Path(argv[0]).parent), *argv[1:]], "readable regular file"),
        (lambda argv: ["/dev/null", *argv[1:]], "readable regular file"),
        (lambda argv: _replace(argv, 3, "base"), "labels are valid and different"),
        (lambda argv: _replace(argv, 3, PRIVATE + " label"), "labels are valid and different"),
        (lambda argv: _replace(argv, 4, argv[4] + ".bat"), "neither program is a batch file"),
        (lambda argv: _replace(argv, 4, argv[2]), "are the same file"),
        pytest.param(
            lambda argv: _replace(argv, 4, _link(argv[2], os.symlink)),
            "are the same file",
            marks=needs_posix,
        ),
        (lambda argv: _replace(argv, 4, _link(argv[2], os.link)), "are the same file"),
        (lambda argv: _replace(argv, 4, "two"), "plain absolute path"),
        (lambda argv: _replace(argv, 4, ""), "plain absolute path"),
        (lambda argv: _replace(argv, 4, argv[4] + "/"), "plain absolute path"),
        (lambda argv: _replace(argv, 4, "/" + argv[4]), "plain absolute path"),
        (lambda argv: _replace(argv, 4, "/." + argv[4]), "plain absolute path"),
        (lambda argv: _replace(argv, 4, "/tmp/.." + argv[4]), "plain absolute path"),
    ],
)
def test_invalid_command_lines_launch_nothing(
    bench: Bench, capfdbinary: Any, change: Callable[[list[str]], list[str]], message: str
) -> None:
    bench.write(GOOD)
    base, changed = bench.program("one", ECHO), bench.program("two", ECHO)
    assert checker.main(change(bench.argv(base, changed, "list"))) == 2
    _require_refusal(bench, capfdbinary, message)


def _replace(argv: list[str], index: int, value: str) -> list[str]:
    return [*argv[:index], value, *argv[index + 1 :]]


def _link(target: str, make: Callable[[str, str], None]) -> str:
    make(target, target + "-alias")
    return target + "-alias"


@needs_posix
def test_misses_and_blocked_runs_are_complete_reports(bench: Bench) -> None:
    bench.write(_document(_case("only", "a\n", "a\n")))
    good = bench.program("good", ECHO)
    fails = bench.program("fails", f"{ECHO}\nsys.exit(3)")
    warns = bench.program("warns", f"{ECHO}\nsys.stderr.write('{PRIVATE}')")
    missing = bench.root / "missing"

    def run(base: Path, changed: Path) -> Any:
        bench.log.unlink(missing_ok=True)
        result = _script("qa_check.py", *bench.argv(base, changed))
        assert (result.returncode, result.stderr) == (0, b"")
        assert PRIVATE.encode() not in result.stdout
        return reader.parse_report(result.stdout).findings[0]

    item = run(fails, warns)
    assert (item.base.outcome, item.changed.outcome) == ("missed", "missed")
    assert item.base.evidence.startswith("Exit 3. Stdout: 2 bytes, equal to expected.")
    item = run(good, warns)
    assert (item.base.outcome, item.changed.outcome) == ("met", "missed")
    assert item.changed.evidence == "Exit 0. Stdout: 2 bytes, equal to expected. Stderr: 7 bytes."
    for base, changed in ((missing, good), (good, missing)):
        item = run(base, changed)
        outcomes = {base: item.base, changed: item.changed}
        assert (outcomes[good].outcome, outcomes[missing].outcome) == ("met", "blocked")
        assert outcomes[missing].reason == "executable unavailable"
        assert [name for name, _, _ in bench.launches()] == ["good"]


@pytest.mark.parametrize(
    "error", [reader.ReportError(PRIVATE), OSError(28, PRIVATE), KeyboardInterrupt(PRIVATE)]
)
def test_an_unfinished_comparison_is_uncertain(
    bench: Bench, monkeypatch: Any, capsysbinary: Any, error: BaseException
) -> None:
    def fail(*args: object, **kwargs: object) -> bytes:
        raise error

    monkeypatch.setattr(checker.qa_runner, "compare_targets", fail)
    bench.write(GOOD)
    assert checker.main(bench.argv(bench.root / "one", bench.root / "two", "list")) == 3
    _require_uncertainty(*capsysbinary.readouterr())


def _require_uncertainty(out: bytes, err: bytes) -> None:
    assert out == b""
    assert err.endswith(b". Programs may have run. There is no usable report.\n")
    assert err.count(b"\n") == 1
    assert PRIVATE.encode() not in err


def _full_disk(*args: object) -> None:
    raise OSError(28, PRIVATE)


@needs_posix
@pytest.mark.parametrize(
    "failure",
    [
        {"write": _full_disk},
        {"flush": _full_disk},
        {"write": lambda data: None},
        {"write": lambda data: 0},
        {"write": lambda data: len(data) - 1},
    ],
)
def test_a_failed_write_is_uncertain(
    bench: Bench, monkeypatch: Any, capsysbinary: Any, failure: dict[str, Any]
) -> None:
    buffer = SimpleNamespace(**{"write": len, "flush": lambda: None, **failure})
    closed = io.BytesIO()
    closed.close()
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=buffer, fileno=closed.fileno))
    bench.write(GOOD)
    base, changed = bench.program("one", ECHO), bench.program("two", ECHO)
    assert checker.main(bench.argv(base, changed, "list")) == 3
    assert len(bench.launches()) == 4
    _require_uncertainty(b"", capsysbinary.readouterr().err)


@contextlib.contextmanager
def _closed_pipe() -> Iterator[int]:
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        yield write_end
    finally:
        os.close(write_end)


@pytest.fixture(params=["", "1"], ids=["buffered", "unbuffered"])
def finish(request: Any, bench: Bench) -> Callable[..., Any]:
    """Run a good check in a real process, so that the status is the one a caller sees."""
    bench.write(GOOD)
    programs = bench.program("one", ECHO), bench.program("two", ECHO)
    environment = {**os.environ, "PYTHONUNBUFFERED": request.param}

    def run(*arguments: str, **streams: Any) -> Any:
        streams = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, **streams}
        argv = bench.argv(*programs, *arguments)
        return _script("qa_check.py", *argv, capture_output=False, env=environment, **streams)

    return run


@needs_posix
def test_a_reader_that_left_gives_one_message_and_status_3(finish: Any) -> None:
    with _closed_pipe() as pipe:
        result = finish("list", stdout=pipe)
    assert result.returncode == 3
    _require_uncertainty(b"", result.stderr)


@needs_posix
def test_a_full_pipe_is_not_a_complete_report(bench: Bench, finish: Any) -> None:
    """The reader is still there, so nothing but the missing bytes shows the failure."""
    read_end, write_end = os.pipe()
    with open(read_end, "rb") as reading, open(write_end, "wb", buffering=0) as writing:
        os.set_blocking(write_end, False)
        filled = 0
        for size in (4096, 1):
            while written := writing.write(b"x" * size):
                filled += written
        result = finish("list", stdout=writing)
        writing.close()
        assert reading.read() == b"x" * filled
    assert (result.returncode, len(bench.launches())) == (3, 4)
    _require_uncertainty(b"", result.stderr)


@needs_posix
def test_a_truncated_file_is_not_a_complete_report(bench: Bench, finish: Any) -> None:
    resource = importlib.import_module("resource")
    path = bench.root / "report.json"
    with path.open("wb") as stdout:
        result = finish(
            "list",
            stdout=stdout,
            preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (512, 512)),
        )
    assert (result.returncode, path.stat().st_size, len(bench.launches())) == (3, 512, 4)
    _require_uncertainty(b"", result.stderr)


@needs_posix
def test_a_lost_diagnostic_keeps_the_status(bench: Bench, finish: Any) -> None:
    with _closed_pipe() as pipe:
        refused = finish("list", "extra", stderr=pipe)
        assert (refused.returncode, refused.stdout, bench.launches()) == (2, b"", [])
        assert finish("list", stdout=pipe, stderr=pipe).returncode == 3
        complete = finish("list", stderr=pipe)
    assert complete.returncode == 0
    assert _outcomes(complete.stdout) == [("first", "met", "met"), ("last", "met", "met")]


@needs_posix
def test_closed_stdout_is_refused_before_launch(bench: Bench) -> None:
    bench.write(GOOD)
    base, changed = bench.program("one", ECHO), bench.program("two", ECHO)
    command = [sys.executable, "-B", SCRIPTS / "qa_check.py", *bench.argv(base, changed, "list")]
    result = subprocess.run(
        ["/bin/sh", "-c", '"$@" >&-', "sh", *command], capture_output=True, timeout=120
    )
    assert (result.returncode, bench.launches()) == (2, [])
    assert result.stderr == b"error: stdout is closed. No program was launched.\n"


@needs_posix
def test_an_interrupt_during_a_run_is_uncertain(bench: Bench) -> None:
    bench.write(GOOD)
    slow, other = bench.program("slow", "time.sleep(60)"), bench.program("other", ECHO)
    process = subprocess.Popen(
        [sys.executable, "-B", SCRIPTS / "qa_check.py", *bench.argv(slow, other, "list")],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        # A test run started in the background can inherit an ignored SIGINT.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    )
    deadline = time.monotonic() + 60
    while not bench.launches() and time.monotonic() < deadline:
        time.sleep(0.01)
    process.send_signal(signal.SIGINT)
    out, err = process.communicate(timeout=60)
    assert process.returncode == 3
    _require_uncertainty(out, err)
    assert [name for name, _, _ in bench.launches()] == ["slow"]


def test_guide_example_runs_as_written(bench: Bench, tmp_path: Path) -> None:
    programs = [Path("/bin/cat"), Path("/usr/bin/uniq")]
    if not all(map(Path.is_file, programs)) or os.path.samefile(*programs):
        pytest.skip("the guide's two system programs are not both here as separate files")
    guide = (REPO_ROOT / "docs" / "qa-check.md").read_text(encoding="utf-8")
    example = guide.split("```json\n")[1].split("```")[0]
    bench.write(example.encode())
    result = _script("qa_check.py", *bench.argv(*programs), cwd=tmp_path)
    assert (result.returncode, result.stderr) == (0, b"")
    assert _outcomes(result.stdout) == [
        ("repeated-line", "met", "missed"),
        ("no-repeats", "met", "met"),
    ]
    report = reader.parse_report(result.stdout)
    assert report.synthetic is True
    assert report.findings[0].changed.evidence.startswith("Exit 0. ")


def test_skill_runs_only_when_named() -> None:
    _, frontmatter, body = (SKILL / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)
    skill = yaml.safe_load(frontmatter)
    assert skill["name"] == SKILL.name
    assert skill["disable-model-invocation"] is True
    assert 0 < len(skill["description"]) <= 1024
    assert "allowed-tools" not in skill
    assert body.strip()
    codex = yaml.safe_load((SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8"))
    assert codex["policy"] == {"allow_implicit_invocation": False}
    assert "dependencies" not in codex


def test_the_plan_ends_with_one_approval_that_covers_trust() -> None:
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    section = skill.split("\n## 4. ", 1)[1].split("\n## 5. ", 1)[0]
    assert "trust both" not in section and "must say that they trust" not in section
    confirms, question, approval = (
        section.index("What approving confirms: that the user would run both versions themselves"),
        section.index("One question that asks them to approve the plan."),
        section.index("A plain approval of that question gives both the confirmation"),
    )
    assert confirms < question < approval
