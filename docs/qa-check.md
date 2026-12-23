# Choose a CLI check and compare two builds

Two parts that work in any project:

- The [`qa-check` skill](../skills/qa-check/SKILL.md) asks Codex or Claude Code to pick one justified command-line check for a change, or to say what prevents one. It needs only the copied folder.
- `scripts/qa_check.py` runs an approved check, saved as a JSON file, on two programs you already trust. It uses [the runner](qa-runner.md) and returns a report for [the report reader](qa.md). It needs a checkout of this repository.

Neither needs a Nauro project, account or installed `nauro` command. The script and the check format are experiments and may change without notice.

## Get a proposal

Copy the whole folder from a checkout, including `agents/`. `mkdir` stops if a skill with that name is already there, so nothing is overwritten.

For Claude Code:

```bash
NAURO=/absolute/path/to/nauro
mkdir -p ~/.claude/skills
mkdir ~/.claude/skills/qa-check && cp -R "$NAURO/skills/qa-check/." ~/.claude/skills/qa-check/
```

For Codex, use `~/.agents/skills` in place of `~/.claude/skills`. To add the skill to one project, use that project's `.claude/skills` or `.agents/skills`.

The skill runs only when you name it. In Claude Code:

```
/qa-check Check the change on this branch against main
```

In Codex:

```
$qa-check Check the change on this branch against main
```

The result is a proposal. You can stop there and test it however you like. The agent reads your code with its usual permissions and model access.

## Before you run a check

To let the agent run the check, name this guide by its absolute path, say that you trust it, and approve the two programs, the check, the arguments, the inputs, the effects and the report destination. Or run the command below yourself.

The script cannot check any of these, so they are up to you:

- **Trusted, prebuilt programs.** Both must already be built, executable and trusted. They run with your permissions. This is not a sandbox.
- **An empty environment.** Each run gets a new empty working directory and no environment variables, so no `PATH` or `HOME`. A program that needs files, configuration or a network is not a fit.
- **Interpreters.** A script must be directly executable, and its first line must name a trusted interpreter by absolute path. Do not use `#!/usr/bin/env`: with no `PATH`, it can pick an interpreter you did not intend.
- **No shells or inline code.** Do not use a shell as a program or pass code as an argument.
- **Literal arguments.** Both programs get the same arguments. The script cannot tell that an argument names a file, so do not use arguments that do.
- **Real builds.** Confirm which build each path is. Labels are not verified, and two copies of one build look like two builds.
- **Stable files.** Keep the check file and both programs unchanged until the run ends.
- **No secrets.** The report keeps labels, IDs, descriptions, stdin and expected stdout. The check file also keeps the arguments and sources. Arguments are visible to other processes while a program runs.

[The runner's guide](qa-runner.md#before-you-run-anything) has the full rules, including the five-second limit for each run.

## Write the check file

This example is invented. The requirement is that every input line is echoed, repeats included. It compares two different system tools, `cat` and `uniq`. It says nothing about a bug in either or about any real change. Save it as `CHECK.json` in a new directory outside your project:

```json
{
  "synthetic": true,
  "arguments": [],
  "cases": [
    {
      "id": "repeated-line",
      "description": "Every input line is echoed, including a repeated one.",
      "source": "Invented requirement in docs/qa-check.md",
      "stdin": "ada\nada\nzoe\n",
      "expected_stdout": "ada\nada\nzoe\n"
    },
    {
      "id": "no-repeats",
      "description": "Lines without repeats are echoed unchanged.",
      "source": "Invented requirement in docs/qa-check.md",
      "stdin": "ada\nzoe\n",
      "expected_stdout": "ada\nzoe\n"
    }
  ]
}
```

All fields are required, and unknown or repeated fields are refused. The file is strict UTF-8 JSON of at most 256 KiB.

| Field | Value |
|---|---|
| `synthetic` | `false` only for real software, a real requirement that applies to it and real data; otherwise `true`, even on real builds |
| `arguments` | the arguments both programs get; must equal the ones on the command line |
| `cases` | 1 to 20 cases, the primary one first |
| `id` | unique; up to 64 lowercase ASCII letters, digits and hyphens, starting with a letter or digit |
| `description` | one line of up to 120 printable ASCII characters |
| `source` | where the requirement comes from; one line of up to 1000 printable characters; never opened |
| `stdin`, `expected_stdout` | text of at most 64 bytes each as UTF-8; may be empty |

Text is sent and compared as its exact UTF-8 bytes, so spaces, `\r\n`, `\u0000` and a missing final newline all matter. Input that is not UTF-8 cannot be written here.

Write the reasons for each case in a file next to `CHECK.json`, keyed by ID. Add the mapping from each label to a build, how you confirmed it, and the exact command. The report holds none of this, nor the source or arguments.

## Run it

This needs macOS or Linux; Windows has not been tested. Prepare the checkout once as [the reader guide](qa.md#run-it) shows. Then, in the directory with `CHECK.json`:

```bash
NAURO=/absolute/path/to/nauro
set -o noclobber
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_check.py" CHECK.json \
    cat /bin/cat uniq /usr/bin/uniq -- > report.json
```

`noclobber` makes the shell refuse to overwrite an earlier report. Always use a new file outside the project.

The order is check file, base label, base program, changed label, changed program, `--`, then the arguments. `--` is required even without arguments, and everything after it is passed on literally. Quote each argument for your shell yourself, and do not build this command from text you have not read. Program paths must be absolute and plain: no `..`, `.`, doubled or trailing slashes. Two paths to the same file are refused, which also rules out this example where `cat` and `uniq` are links to one combined program, as on BusyBox systems.

Check the exit status before you read the report:

| Status | Meaning |
|---|---|
| 0 | The report is complete. This says nothing about the outcomes. |
| 2 | The request was refused and no program was launched. |
| 3 | Programs may have run, but there is no usable report. |
| any other | Assume that programs may have run and that there is no usable report. |

After any status but 0, treat `report.json` as invalid even if it has content. The script never retries. Find out what happened before you approve another run.

## Read the result

```bash
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_review.py" report.json
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_review.py" report.json repeated-line
```

Before the run, the prediction is that `uniq` will drop the repeated line and `cat` will not. The report then records `repeated-line` as a regression: `uniq` exited 0 and wrote 8 bytes, which first differ from the expected bytes at byte 4. It records `no-repeats` as preserved. That fits the prediction, but the report does not hold the actual output, and other output of 8 bytes would give the same evidence. On its own it shows a mismatch, not a dropped line.

Compare `CHECK.json` with the report, then keep both with your reasons, the label mapping and the command. The script cannot detect a check file that was edited after the run.

- A program meets a case only if it exits 0, prints exactly the expected bytes and prints nothing to stderr. The evidence says which of the three failed. A check that needs a nonzero exit, allows a warning or accepts several formats does not fit, and a miss may then be correct behavior.
- "Regression" is only the label for met on the base and missed on the change. Before you call it a regression in your change, confirm that:
  - each label is the build you say it is, and these arguments ask both builds for the same task
  - the source requires the property that failed, and the evidence shows that this property failed
  - the requirement was not changed on purpose
  - the miss does not come from setup, such as a file or variable the program needs and did not get
  - the supporting cases came out as you predicted; if a control failed, find out why first
- "Missed on both" does not show a shared cause.
- "Preserved" covers one input. It does not clear a branch.
- "Inconclusive" means at least one side was blocked, for example because a program was missing. The other side may still have run.
- Report what was recorded, and mark any cause or missing output you infer as an inference.

## Use your own programs

Replace the labels and paths with your two builds, and put the arguments in both places. For a check with `"arguments": ["--sep", ", "]`:

```bash
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_check.py" CHECK.json \
    base /abs/base/mytool changed /abs/changed/mytool -- --sep ', ' > report-2.json
```
