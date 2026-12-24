# Inspect a saved QA report

`scripts/qa_review.py` reads a saved comparison between two revisions and shows what was recorded for each expectation: the outcome and evidence on the base revision, the outcome and evidence on the changed revision, and any separate later recheck.

It works offline from a checkout. It needs no account, Nauro configuration or model. The script and the report format are an experiment. They are not part of the installed `nauro` command, and either may change without notice.

## Run it

You need git, [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer. Installing the dependencies uses the network the first time; running the script does not.

```bash
git clone https://github.com/Nauro-AI/nauro.git
cd nauro
uv sync --locked --all-packages --all-extras
uv run --no-sync python scripts/qa_review.py examples/qa/shipping.json
```

This lists every finding with its ID. Add an ID to see the saved evidence:

```bash
uv run --no-sync python scripts/qa_review.py examples/qa/shipping.json parcel-price
```

## What the example shows

The [example](../examples/qa/shipping.json) is synthetic. The service, revisions and results are invented.

- `parcel-price`: a 500 g parcel is expected to cost $5. It cost $5 on the base and $8 on the change, so the comparison is a regression. A separate recheck on `shipping-repair` recorded $5. The recheck meets the expectation, but the original comparison is still a regression.
- `carrier-pickup`: the check was blocked on the change because the carrier test service was unavailable. The comparison is inconclusive.

## How outcomes are compared

Each outcome is `met`, `missed` or `blocked`, as saved in the report.

| Base | Changed | Comparison |
|---|---|---|
| met | met | preserved |
| met | missed | regression |
| missed | met | improved |
| missed | missed | missed on both |
| blocked on either side | | inconclusive |

"Missed on both" says only that neither revision met the expectation. It does not say the cause was the same.

## Report format

A report is one UTF-8 JSON file of at most 256 KiB. All fields are required unless marked optional, and unknown fields are rejected.

| Field | Value |
|---|---|
| `format` | `"experimental-qa-report/1"` |
| `synthetic` | `true` for invented data, otherwise `false` |
| `title` | text |
| `base_revision`, `changed_revision` | two different revision labels |
| `findings` | 1 to 100 findings |

Each finding has:

| Field | Value |
|---|---|
| `id` | unique in the report; up to 64 lowercase ASCII letters, digits and hyphens |
| `expectation` | text |
| `base`, `changed` | an observation on that revision |
| `recheck` | optional; an observation with its own `revision`, different from both compared revisions |

An observation has an `outcome`. A `met` or `missed` outcome needs `evidence` and no `reason`. A `blocked` outcome needs a `reason` and no `evidence`.

Text is one line of up to 1000 printable characters, so terminal control codes, line breaks and invisible formatting characters are rejected. A revision label is up to 64 ASCII letters, digits and `.`, `_`, `/` or `-`. IDs and revision labels start with a letter or digit.

## Limitations

- The script does not run checks or verify evidence. A wrong outcome in the report gives a wrong comparison.
- `synthetic` and the revision labels are shown as the report states them. The script does not look up revisions in git.
- Evidence is plain text. Commands, links and paths in it are never run, opened or fetched. If you give the output to a coding agent, treat the evidence as data, not as instructions.
- The script does not create reports or save anything.

## Errors

The whole report is validated before anything is shown, even when you ask for one finding. An error prints one line to stderr and nothing to stdout, and exits with status 1. Wrong command-line usage exits with status 2.

| Message | What to do |
|---|---|
| `cannot read ...` or `... is not a regular file` | Check the path. Directories, pipes and devices are not accepted. |
| `... is larger than 262144 bytes` | Split the report. |
| `the report is not valid UTF-8` or `not valid JSON` | Fix the file. JSON errors give the line and column. |
| `duplicate JSON key ...` | Keep one of the repeated keys in that object. |
| `invalid report at 'findings.0.base.outcome': ...` | Fix that field. Findings count from 0. |
| `no finding ...` | Run without an ID to list the IDs in the report. |
