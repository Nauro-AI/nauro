# Compare two trusted local programs

`scripts/qa_runner.py` runs two local command-line programs, or two configurations of one program, on the same inputs. It checks each against a requirement you state and returns a report for [the QA report reader](qa.md). It works with any language that produces a program you can launch. The runner is a Python module you import from a checkout. It is an experiment: it is not part of the installed `nauro` command and may change without notice. Its tests run on Linux in CI and have been run on macOS. Windows has not been tested.

## Before you run anything

The first six points are up to you. The runner cannot check them.

- **Trust.** Only run a check when you already trust the check itself, the programs, their arguments, files and inputs. The programs run with your permissions. This is not a sandbox: it does not contain file access, network use, child processes or disk use.
- **No shells or inline code.** Do not use a shell as a target, pass code inline (such as `python -c`), or use an interpreter that runs its stdin as code. The runner adds no shell of its own, but it does not detect or stop any of these.
- **Stable files.** Keep every local file the check uses unchanged until it finishes.
- **Declared files.** Pass each script or other file a program needs as an absolute `Path`, not as text. The runner cannot tell which text arguments name files.
- **Expected bytes.** Write them from the requirement. Do not copy them from what the base prints.
- **Suitable programs.** Use deterministic programs that run as a single process, print little and work in the environment described below.
- **Child processes.** On macOS and Linux, leave `SIGCHLD` at its default in the process that calls the runner, and let nothing else in that process collect child processes until the call returns. The runner refuses to start if Python reports any other setting, including your own handler, because it cannot tell what a handler does. If a program's exit code is lost anyway, the call raises `ReportError` and returns no report. The runner never changes the setting.
- **Success rule.** A program meets a requirement only if it exits 0, writes exactly the expected bytes to stdout and writes nothing to stderr. Any other completed run is a miss, including a crash or a warning on stderr.
- **Limits.** 1 to 20 cases. Stdin and expected stdout are at most 64 bytes each and must be plain `bytes`. Each program gets five seconds, then it is stopped and recorded as blocked.
- **Environment.** Each run gets a new empty working directory and an empty environment (only `SYSTEMROOT` on Windows), so `PATH`, `HOME` and your variables are not passed on.
- **What the report keeps.** Target labels, case IDs, descriptions, stdin, expected stdout, exit codes, output lengths and the position of the first difference. Paths, arguments and stderr text are left out. With `show_stdout=True` it also keeps the first 64 bytes of observed stdout, including anything the program echoes when it fails. Nothing detects secrets, so use values you can share.

## A complete check

This needs macOS or Linux with a `/usr/bin/sort` you trust. The requirement and data are invented, so the report is marked synthetic. Install the dependencies as [the reader guide](qa.md#run-it) shows, then save this as `sort_check.py` in any directory:

```python
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from qa_runner import Case, Target, compare_targets

SORT = Path("/usr/bin/sort")
base = Target("sort-plain", SORT)
changed = Target("sort-reverse", SORT, ("-r",))
restored = Target("sort-restored", SORT)  # the original configuration again

for name, required in (("ascending", b"ada\nzoe\n"), ("descending", b"zoe\nada\n")):
    cases = (
        Case("two-lines", "Two lines come back in the required order.", b"zoe\nada\n", required),
        Case("one-line", "One line comes back unchanged.", b"ada\n", b"ada\n"),
    )
    report = compare_targets(
        cases, base, changed, recheck=restored, synthetic=True, show_stdout=True
    )
    Path(f"{name}.json").write_bytes(report)
```

Run it with the checkout's interpreter and give it the checkout's `scripts` directory:

```bash
NAURO=/absolute/path/to/nauro
"$NAURO/.venv/bin/python" sort_check.py "$NAURO/scripts"
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_review.py" ascending.json
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_review.py" ascending.json two-lines
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_review.py" descending.json
```

`ascending.json` records a regression for `two-lines`: `-r` returns the lines in the wrong order at exit 0. The recheck on `sort-restored` meets the requirement, and the comparison is still a regression. `one-line` is preserved.

`descending.json` asks what happens if the requirement itself changes to descending order. Only the expected bytes differ, and the same change is now an improvement. State such a change of requirement yourself, and keep both reports.

## Use your own programs

- Replace the executables with absolute paths to your two builds, and give each target its own label. Labels are not verified.
- Arguments are a tuple, and each one reaches the program unchanged. `pathlib` itself drops a trailing slash and `.` parts when you create a `Path`, so the program never sees them. A `Path` subclass that gives a relative path or another spelling is refused. For a script, the executable is the interpreter and the script is a `Path` argument, for example `Target("build-a", Path(sys.executable), ("-I", "-S", "-B", Path("/abs/tool.py")))`.
- `recheck` is optional. Set `synthetic=False` only when the programs and requirements are real.
- An invalid plan or an unsupported `SIGCHLD` setting raises `PlanError` before anything is launched. A lost exit code raises `ReportError`; programs may already have run, but there is no report.
- A blocked outcome gives one of four reasons: `executable unavailable`, `declared input unavailable`, `could not start` or `timed out`. None of them says why it happened.

## The bundled example

[`active_records.py`](../examples/qa/active_records.py) counts active records in four ways. From the checkout:

```bash
.venv/bin/python examples/qa/active_records.py report --recheck superficial > superficial.json
.venv/bin/python examples/qa/active_records.py report --recheck genuine > genuine.json
.venv/bin/python scripts/qa_review.py superficial.json eight-records
```

The change crashes on real records, a regression from the base's 7. The superficial repair exits 0 but prints 0, so its recheck misses. The genuine repair prints 7. The example exits 0 when it has written a whole report, whatever the outcomes are.
