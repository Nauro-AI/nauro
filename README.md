<p align="center">
  <img src="docs/images/nauro-wordmark-dark.svg" alt="Nauro" width="180">
</p>

<p align="center"><strong>Decision system for software built with AI</strong></p>

<p align="center">
  <a href="https://pypi.org/project/nauro/"><img alt="PyPI" src="https://img.shields.io/pypi/v/nauro.svg"></a>
  <a href="https://github.com/Nauro-AI/nauro/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Nauro-AI/nauro/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache%202.0-blue.svg"></a>
</p>

Keep your project's direction in human hands as agents do more of the work.

Nauro brings your approved decisions, reasoning and rejected alternatives into later agent sessions.

**Status:** Stable (1.x).

## See it in practice

https://github.com/user-attachments/assets/f75ede99-db11-4460-bc09-801c86df1e19

*A Codex session, then a Claude session in Pareto, Nauro's development mock project.*

## Is Nauro a fit?

Nauro supports longer-lived work across sessions, tools, and handoffs. If a small repo plus a reliable AGENTS.md or CLAUDE.md keeps agents oriented, Nauro may be more than you need.

Retrieval is advisory. New or revised decisions require your explicit approval. Records stay in local Markdown. No account required. Cloud sync is optional. Nauro sends no product analytics.

## Get started

### Desktop app (macOS)

The free app installs the CLI, connects agents, and sets up a project. Its read-only viewer shows the project record.

[Download for macOS (Apple silicon)](https://github.com/Nauro-AI/nauro-app-releases/releases/latest/download/Nauro-macOS-arm64.dmg), signed and notarized. [Setup guide](https://nauro.ai/docs/desktop-app).

<details>
<summary>Watch the desktop app tour</summary>

https://github.com/user-attachments/assets/e23d3d7f-2d5b-4ce4-be18-fcaff74e7973

</details>

### CLI

```bash
uv tool install nauro
```

[Get uv](https://docs.astral.sh/uv/getting-started/installation/) or `pipx install nauro` (Python 3.11+). If uv installs 1.23.5 (Python 3.10), upgrade with `uv tool install --python 3.11 nauro`.

## Try the demo (optional)

Try Pennykeep, a fictional budgeting app, on macOS or Linux. No Nauro account required.

```bash
cd "$(mktemp -d)"
nauro init --demo
```

Open that directory in Codex or Claude Code and try this question.

> Can we simplify reporting by having everyone's budget reset on the first of each month?

<details>
<summary>Try it without an agent and check the reasoning</summary>

```bash
nauro check-decision "Can we simplify reporting by having everyone's budget reset on the first of each month?" --format text
nauro get-decision 12 --mode full --format text
nauro get-decision 11 --mode full --format text
```

**Pay-cycle budget periods** replaced calendar resets because rent could clear before payday. An agent might suggest monthly reports while keeping budgets aligned to payday.

</details>

[PowerShell](https://nauro.ai/docs/quickstart#demo) · [Envelope budgeting tutorial](packages/nauro/src/nauro/guide/AGENTS.md#check-a-change-before-recommending-it)

## Use it on your repo

```bash
cd /path/to/your-repo
nauro adopt --with-skills --with-subagents
```

Skip this if the desktop wizard adopted your repository. Restart your agent, then run `/nauro-adopt` in Claude Code, `$nauro-adopt` in Codex, or `@nauro-adopt` in Cursor.

Approve one decision. Ask about it in a fresh session and check the reasoning.

Adopt wires Cursor only when `~/.cursor` or a repository `.cursor/` exists; otherwise run `nauro setup cursor`. Cursor requires a working durable absolute Nauro executable for global MCP wiring. Claude/Codex retain their existing fallback behavior. Follow [Cursor migration](packages/nauro/README.md#cursor-migration) before changing legacy wiring.

Check setup with `nauro status`. See [agent workflows](https://nauro.ai/docs/agents-and-skills) and [setup details](https://nauro.ai/docs/quickstart).

[Investigate agent sessions](docs/investigator.md) with `nauro-investigator`.

### Already maintain your own instructions?

With the CLI installed and decisions recorded, point Codex (`AGENTS.md`) or Claude Code (`CLAUDE.md`) to the [bundled guide](packages/nauro/src/nauro/guide/AGENTS.md).

> Before recommending a technical change, check the proposal in Nauro and read the relevant decisions in full. For instructions, open the agent guide listed by `nauro --help`.

`nauro sync` preserves hand-written `AGENTS.md` files. For generated guidance, move yours aside, sync, then copy rules under `# Manual`.

## Documentation

[Documentation](https://nauro.ai/docs) covers commands, storage, and cloud access. Semantic versioning covers the CLI, local stdio MCP contract, store format, and curated `nauro-core` API. Cloud sync and hosted MCP are versioned separately.

Website: [nauro.ai](https://nauro.ai).

## Development

```bash
uv sync --all-packages --all-extras
uv run pytest packages/nauro-core/tests/ -x -q
uv run pytest packages/nauro/tests/ -x -q
```

Bugs and feature requests: [GitHub Issues](https://github.com/Nauro-AI/nauro/issues). Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).

Apache 2.0. Named for Peter Naur's *Programming as Theory Building* (1985).
