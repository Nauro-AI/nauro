# Compare two trusted local programs

`scripts/qa_runner.py` runs two local command-line programs, or two configurations of one program, on the same inputs. It checks each against a requirement you state and returns a report for [the QA report reader](qa.md). It works with any language that produces a program you can launch.

It is a Python module you import from a checkout. It is an experiment: it is not part of the installed `nauro` command and may change without notice.

## Before you run anything

- **Trust.** Only compare programs, arguments, files and inputs you already trust. The programs run with your permissions. This is not a sandbox: it does not contain files, network use, child processes or disk use.
- **Success rule.** A program meets a requirement only if it exits 0, writes exactly the expected bytes to stdout and writes nothing to stderr. Any other completed run is a miss, including a crash or a warning on stderr.
- **Limits.** 1 to 20 cases. Stdin and expected stdout are at most 64 bytes each. Each program gets five seconds, then it is stopped and recorded as blocked.
- **Environment.** Each run gets a new empty working directory and an empty environment (only `SYSTEMROOT` on Windows), so `PATH`, `HOME` and your variables are not passed on. This suits deterministic programs that run as a single process and print little.
- **What the report keeps.** Target labels, case IDs, descriptions, stdin, expected stdout, exit codes, output lengths and the position of the first difference. Paths, arguments and stderr text are left out. With `show_stdout=True` it also keeps the first 64 bytes of observed stdout, including anything the program echoes when it fails. Nothing detects secrets, so use values you can share.

The tests run on Linux in CI and have been run on macOS. Windows has not been tested.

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
- Write the expected bytes from the requirement. Do not copy them from what the base prints.
- Arguments are a tuple. Each one is passed as is, with no shell. Use a `Path` for a file the program needs: if it is missing, the outcome is blocked instead of missed.
- Programs that need an interpreter take the interpreter as the executable and the script as a `Path` argument, for example `Target("build-a", Path(sys.executable), ("-I", "-S", "-B", Path("/abs/tool.py")))`.
- `recheck` is optional. Set `synthetic=False` only when the programs and requirements are real.
- An invalid plan raises `PlanError` before anything is launched.

A blocked outcome gives one of four reasons: `executable unavailable`, `declared input unavailable`, `could not start` or `timed out`. None of them says why it happened.

## The bundled example

[`active_records.py`](../examples/qa/active_records.py) counts active records in four ways. From the checkout:

```bash
.venv/bin/python examples/qa/active_records.py report --recheck superficial > superficial.json
.venv/bin/python examples/qa/active_records.py report --recheck genuine > genuine.json
.venv/bin/python scripts/qa_review.py superficial.json eight-records
```

The change crashes on real records, a regression from the base's 7. The superficial repair exits 0 but prints 0, so its recheck misses. The genuine repair prints 7. The example exits 0 when it has written a whole report, whatever the outcomes are.
