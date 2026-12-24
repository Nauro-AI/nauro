# Nauro

Decision system for software built with AI

Keep your project's direction in human hands as agents do more of the work.

Nauro keeps a living project record. It combines project scope, current state, and open questions with human-approved project judgment: intent, goals, decisions, rationale, tradeoffs, and rejected paths. Project judgment is the human-ratified part of the record; context is the relevant slice of the record an agent receives for the work in front of it. Works with Claude, Cursor, Codex, and any MCP client.

## How the loop works

1. Nauro orients the agent with project scope, current state, open questions, and relevant prior judgment.
2. You and the agent clarify missing intent, constraints, or tradeoffs.
3. If the work needs new or revised judgment, the agent drafts it and waits for your explicit approval.
4. The agent plans, recommends, or implements with that context in view.
5. The agent explains how the context shaped the result, and you accept, correct, except, reopen, or supersede it in conversation.
6. The agent proposes current-state updates as exact text and records them only after you approve, so later connected agents inherit the updated state and approved judgment.

The markdown store, context summaries, BM25 retrieval, advisory checks, and optional sync support this loop. They do not replace your judgment or silently change project truth.

## Install

```bash
uv tool install nauro
```

No `uv`? Install it with `curl -LsSf https://astral.sh/uv/install.sh | sh` (macOS/Linux) or the [PowerShell line](https://docs.astral.sh/uv/getting-started/installation/) on Windows. Already on Python 3.11+? `pipx install nauro` (or `pip install nauro`) works too.

nauro 1.23.5 is the last release that supports Python 3.10. If uv picks Python 3.10, the install output shows `nauro==1.23.5`. Run `uv tool install --python 3.11 nauro` to get the current version. To stay on 3.10, run `python -m pip install "nauro==1.23.5"` in a Python 3.10 virtual environment.

Run `nauro --help` to find the bundled `AGENTS.md` guide to using the CLI and MCP tools. It works offline and is separate from each repository's project instructions.

## Try the demo (optional)

Try Pennykeep, a fictional budgeting app, on macOS or Linux. No Nauro account required.

```bash
cd "$(mktemp -d)"
nauro init --demo
```

Start Codex or Claude Code in that directory. Ask this in a fresh session.

> Can we simplify reporting by having everyone's budget reset on the first of each month?

To follow the reasoning yourself, run these read-only commands in the same directory. No agent setup is needed.

```bash
nauro check-decision "Can we simplify reporting by having everyone's budget reset on the first of each month?" --format text
nauro get-decision 12 --mode full --format text
nauro get-decision 11 --mode full --format text
```

The first command finds **Pay-cycle budget periods**. The next two show why it replaced **Calendar-month budget periods**. Pennykeep's testers saw money available at month-end that they needed for rent before the next paycheck. An agent might suggest grouping reports by calendar month while leaving budgets aligned to payday. That suggestion is separate from the team's recorded decision.

For a separate tutorial on envelope budgeting, open the agent guide listed by `nauro --help`. See the [demo guide](https://nauro.ai/docs/quickstart#demo) for PowerShell commands.

If a small repo plus a reliable AGENTS.md or CLAUDE.md keeps agents oriented, Nauro may be more than you need. Nauro is designed for context that must persist across longer histories, sessions, tools, repos, machines, or repeated handoffs.

`nauro graph` renders the store to one self-contained HTML file and opens it: a node-link map of every decision as the default view, plus drawn supersession lineage, a timeline, and a category browser. The demo store's consolidation, three retired decisions converging on the one that replaced them, draws as a fan. By default the file carries the full decision store, including each decision's body rendered as structured detail in the side panel, and lands in the store directory under `~/.nauro/` (in the Nauro home itself for a generation replica) rather than your repo; `--no-include-bodies` produces a redacted titles-and-metadata artifact for wider sharing.

`nauro doctor` checks the store for structural defects: unparseable decision files, dangling or cyclic supersession refs, status contradictions, duplicate decision numbers, and duplicate active titles. It is deterministic and report-only: it never edits the store, and it exits 0 when the check completes, even if it finds defects. It exits 1 if it cannot resolve the target project or read a replica's installed generation. It also names one repairable defect separately: a supersession recorded on the newer decision but never written back to the older one.

`nauro repair` is the only command that acts on what doctor names, and it acts on that one shape. When a single decision in the store claims to supersede another that is still active with no reference back, it shows you both decisions with their versions and dates, states the exact field change, and asks. Anything less clear-cut, such as two decisions claiming the same predecessor, a cycle, or a file that will not parse, is reported with guidance and left alone. Nothing is written without your answer, and there is no flag to skip the question.

## Use it on your repo

Return to your repository before running `nauro setup` so you don't connect your MCP client to the demo. For real-project setup (`nauro init` / `nauro adopt`) and cross-surface access, see the [quickstart](https://nauro.ai/docs/quickstart). The [MCP tool reference](https://nauro.ai/docs/mcp) covers every tool.

For cross-surface onboarding, run `nauro adopt --with-skills --with-subagents`. Plain adopt installs `nauro-adopt`. `--with-skills` adds `nauro-ship-task`, `nauro-context`, `nauro-loop`, and `nauro-interview`, plus `qa-check` for Claude Code and Codex. `--with-subagents` adds Nauro's planner, executor, reviewer, tech-lead, and investigator agents for Claude Code, Cursor, and Codex; the investigator is read-only and studies Claude Code and Codex session logs for supported defects, repeated friction, and drift. Cursor stores its native project agents under `.cursor/agents/`.

Cursor runs `nauro-ship-task` natively. `nauro-loop` Program Delivery stays on hold. `nauro adopt` and `nauro setup all` wire Cursor only when a `~/.cursor` directory or a repository `.cursor/` directory exists; otherwise they skip it, and `nauro setup cursor` wires it later.

Restart, then seed the store with `/nauro-adopt` in Claude Code, `$nauro-adopt` in Codex, or `@nauro-adopt` in Cursor Agent chat. Cursor requires a working durable absolute Nauro executable for user-global `~/.cursor/mcp.json`; otherwise installation fails. Claude/Codex retain their existing fallback behavior. Follow the migration steps below before changing legacy wiring. Commit `.nauro/config.json`, `.cursor/rules/nauro-*.mdc`, and `.cursor/agents/nauro-*.md`. Keep the global MCP configuration machine-local.

Cursor Cloud Agents need separate MCP configuration at `cursor.com/agents`. If you use Nauro's hosted connector there, link and sync the project first.

### Already maintain your own instructions?

When the agent can run the CLI and the repository has a Nauro project with relevant decisions, you can add this line to the file your agent reads at startup.

> Before recommending a technical change, check the proposal in Nauro and read the relevant decisions in full. For instructions, open the agent guide listed by `nauro --help`.

Use `AGENTS.md` for Codex. For Claude Code, put the line in `CLAUDE.md` unless that file already imports `@AGENTS.md`. Start a fresh session and ask about a change that touches a recorded decision. Check whether the answer uses the reasoning behind it.

The guide works without syncing. In a generated `AGENTS.md`, put custom rules under `# Manual`. Before running `nauro sync`, check `nauro sync --help` for your installed version. If it warns that custom instructions can be overwritten, protect those files in every associated repository first.

### Cursor migration

First, from the affected repository root, run `nauro setup cursor`. Do not change legacy `.cursor/mcp.json` or its tracking unless setup reports global configuration was written or already correct. If setup fails or is uncertain, keep the legacy file and entry unchanged. This verifies configuration, not a live Cursor connection.

Before either remedy below, confirm the legacy entry has the installer's owned stdio shape: only `type`, `command`, and `args` fields; `type` absent or `stdio`; `args` exactly `["serve", "--stdio"]`; and `command` either bare `nauro`/`nauro.exe` or an absolute path whose filename is `nauro`/`nauro.exe` (case-insensitive). A key named `nauro` alone does not prove ownership. Preserve custom, hosted/HTTP, additional-field, and uncertain entries. Do not adapt an unrecognized entry to make it pass this check.

Only after global configuration succeeds and ownership is confirmed:

- **Entire file intentionally machine-local:** from the affected repository root, run `git rm --cached .cursor/mcp.json`. This removes the file from Git's index and keeps the working copy. Commit that tracking change, then rerun `nauro setup cursor` for guarded migration. Do not use this path for shared configuration or unrelated content that should remain tracked.
- **Shared tracked file:** Keep the file tracked. Manually remove only the confirmed installer-owned `mcpServers.nauro` entry. Preserve all other entries and configuration. Commit that targeted edit, then rerun `nauro setup cursor`. Do not remove the entire `mcpServers` object or shared file.
- **Untracked owned entry:** let setup perform the guarded migration. No manual untracking is needed.

Restart Cursor and verify its MCP connection after setup succeeds.


Re-running onboarding refreshes Nauro-owned workflow files and saves differing copies as backups. It leaves third-party skills and agents untouched. Pass `--force-overwrite` only when you do not want backups. An edited `qa-check` is always left as it is, with no refresh or backup.

## Why Nauro?

Nauro supports a human-ratified project-judgment loop. It captures what you decided and what you ruled out, with the reasoning, then brings related judgment into agent work. Keyword search over the decision store is one mechanism for putting prior reasoning in front of an agent at proposal time.

No model judges your decisions. The check uses deterministic keyword retrieval (BM25), is advisory, and never blocks a change. Agents draft additions, updates, and supersessions; you explicitly approve each one before `propose_decision` commits it in one call.

`check_decision` returns the related prior decisions (the `related_decisions` list in the response) so the agent can weigh them before proposing; Nauro ranks by keyword relevance and does not judge the proposal. On the approved `propose_decision` call, near-matches surface as advisory `similar_decisions`, and a clean proposal commits in one call. What you approve in one tool, every connected agent inherits; for example, a decision recorded in Claude Code is available later in Codex. The store is plain markdown in a folder you own. Run it fully locally with no account; cloud sync is opt-in.

## Hosted allowance

Nauro includes unlimited local usage, unlimited projects, and 5,000 remote MCP calls per month. For higher hosted limits, contact [thomas@nauro.ai](mailto:thomas@nauro.ai). See [nauro.ai/pricing](https://nauro.ai/pricing) for current details.

---

Apache 2.0 license. Part of the [nauro-ai/nauro](https://github.com/nauro-ai/nauro) monorepo. Website: [nauro.ai](https://nauro.ai).

Named for Peter Naur, whose 1985 paper *Programming as Theory Building* argued the real program is the theory in the programmer's mind, not the code. Every fresh agent session is the equivalent of losing that programmer.

<!-- mcp-name: ai.nauro/nauro -->
