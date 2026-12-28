<p align="center">
  <img src="docs/images/nauro-wordmark-dark.svg" alt="Nauro" width="180">
</p>

<p align="center"><strong>Help coding agents build what you decided</strong></p>

<p align="center">
  <a href="https://pypi.org/project/nauro/"><img alt="PyPI" src="https://img.shields.io/pypi/v/nauro.svg"></a>
  <a href="https://github.com/Nauro-AI/nauro/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Nauro-AI/nauro/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache%202.0-blue.svg"></a>
</p>

Keep your project's direction in human hands as agents do more of the work.

Nauro stores project decisions in local Markdown. Before editing, agents can use the CLI or MCP server to see what you chose and why. After you commit, ask Claude Code or Codex to [test what could have broken](#test-a-branch-experimental).

Search results are advisory. Nauro tells agents to get your approval before saving decisions but can't enforce that rule.

## See it in practice

https://github.com/user-attachments/assets/f75ede99-db11-4460-bc09-801c86df1e19

*Codex, then Claude, on Pareto, Nauro's mock project.*

If a small repo plus a reliable AGENTS.md or CLAUDE.md keeps agents oriented, Nauro may be more than you need.

No account required. No product analytics. [Optional cloud sync is unavailable](https://nauro.ai/status).

## Get started

### CLI

```bash
uv tool install nauro
```

[Get uv](https://docs.astral.sh/uv/getting-started/installation/) or `pipx install nauro` (Python 3.11+). If uv installs 1.23.5 (Python 3.10), upgrade with `uv tool install --python 3.11 nauro`.

### Desktop app (macOS)

The [free app for Apple silicon](https://github.com/Nauro-AI/nauro-app-releases/releases/latest/download/Nauro-macOS-arm64.dmg) installs the CLI and connects agents.

<details>
<summary>Watch the desktop app tour</summary>

https://github.com/user-attachments/assets/e23d3d7f-2d5b-4ce4-be18-fcaff74e7973

</details>

## Try the demo (optional)

Explore Pennykeep, a fictional budgeting app. Even in a new directory, Nauro reuses the first project it finds named `demo-project`. It overwrites sample files and the first snapshot. Added decisions remain and can change search results.

```bash
cd "$(mktemp -d)"
nauro init --demo
nauro check-decision "Can we simplify reporting by having everyone's budget reset on the first of each month?" --format text
nauro get-decision 12 --mode full --format text
nauro get-decision 11 --mode full --format text
```

Look for **Pay-cycle budget periods**. Pennykeep dropped calendar resets because rent could clear before payday.

Ask Codex or Claude Code to use the CLI there.

> Can we simplify reporting by having everyone's budget reset on the first of each month?

[PowerShell instructions](packages/nauro/README.md#demo-in-powershell)

## Use it on your repo

`nauro adopt` connects your agents. `--with-skills` adds `qa-check` for Claude Code and Codex. Subagents are optional.

```bash
cd /path/to/your-repo
nauro adopt --with-skills --with-subagents
```

Restart your agent. Run `/nauro-adopt` in Claude Code, `$nauro-adopt` in Codex or `@nauro-adopt` in Cursor (if detected). Approve each decision you want saved. In a fresh session, ask why you chose it.

`nauro sync` preserves hand-written `AGENTS.md` files. Keep custom rules under `# Manual` in generated files.

[Setup details](packages/nauro/README.md#use-it-on-your-repo) | [Custom instructions](packages/nauro/README.md#already-maintain-your-own-instructions) | [Cursor migration](packages/nauro/README.md#cursor-migration)

## Test a branch (experimental)

Missing `qa-check`? [Upgrade Nauro](packages/nauro/README.md#test-a-branch-with-qa-check) and run `nauro setup all --with-skills` from your repo root.

From 1.24.0, check `nauro status` for `Claude 6/6` or `Codex 6/6` under Skills. [Troubleshoot partial installs](packages/nauro/README.md#test-a-branch-with-qa-check).

Restart Claude Code on your branch. For Codex, substitute `$qa-check`.

```text
/qa-check QA this branch against main. Find what could have broken, test it, and show me the evidence.
```

`qa-check` doesn't retrieve decisions automatically. Include the rule you care about, such as "Budgets still reset on payday, even when a new month starts."

Review the proposed command-line check. It compares your commit to its merge base with local `main`, excluding uncommitted changes. Commands run with your permissions. If you'd run both versions yourself, say you trust them, commands included, and explicitly approve the plan.

[QA guide](docs/qa-check.md#ask) | [Install without a Nauro project](docs/qa-check.md#install-the-skill)

## Documentation

[CLI and MCP guide (stable 1.x)](packages/nauro/README.md) | [Investigate agent sessions](docs/investigator.md) | [nauro.ai](https://nauro.ai)

## Development

```bash
uv sync --locked --all-packages --all-extras
uv run pytest packages/nauro-core/tests/ -x -q
uv run pytest packages/nauro/tests/ -x -q
```

[Issues](https://github.com/Nauro-AI/nauro/issues) | [Contributing](CONTRIBUTING.md)

Apache 2.0. Named for Peter Naur's *Programming as Theory Building* (1985).
