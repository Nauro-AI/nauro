# Nauro

Help coding agents build what you decided

Keep your project's direction in human hands as agents do more of the work.

Nauro gives Claude Code, Codex, Cursor and other MCP clients a shared record of your project's decisions. Before changing code, an agent can look up what you chose, why and which alternatives you ruled out. After you commit, ask Claude Code or Codex to [test one command-line task](#test-a-branch-with-qa-check) with the experimental `qa-check` skill.

The 1.x stability policy covers the CLI, local stdio MCP contract, store format and curated `nauro-core` API. Cloud sync and hosted MCP are versioned separately.

## How decisions carry over

1. Your agent looks up relevant decisions, the project's current state and open questions.
2. You discuss what to change. If you need a new or revised decision, Nauro instructs the agent to show you the draft and wait for your approval.
3. The agent can save the approved decision as local Markdown. Other agents connected to the same project can read it in later sessions.

`check_decision` ranks related decisions by keyword relevance (BM25). You and your agent judge whether they apply. A match never blocks a change. Nauro tells agents to get approval before calling `propose_decision`. The tool can write immediately, without asking you itself. You can also ask the agent to draft a project update so the next session knows where you stopped.

If a small repo plus a reliable AGENTS.md or CLAUDE.md keeps agents oriented, Nauro may be more than you need.

## Install

```bash
uv tool install nauro
```

Use Python 3.11 or newer. [Install uv](https://docs.astral.sh/uv/getting-started/installation/) or run `pipx install nauro`. If uv selects Python 3.10, the install output shows `nauro==1.23.5`. Use `uv tool install --python 3.11 nauro` for the current release.

Nauro 1.23.5 is the last release that supports Python 3.10. To stay on 3.10, run `python -m pip install "nauro==1.23.5"` in a Python 3.10 virtual environment.

Run `nauro --help` to find the bundled `AGENTS.md` guide to using the CLI and MCP tools. It works offline and is separate from each repository's project instructions.

## Try the demo (optional)

Try Pennykeep, a fictional budgeting app, on macOS or Linux. No account required. Even in a new directory, Nauro reuses the first project it finds named `demo-project`. It overwrites sample files and the first snapshot. Added decisions remain and can change search results.

```bash
cd "$(mktemp -d)"
nauro init --demo
```

Look up a proposed change and read the two decisions behind it.

```bash
nauro check-decision "Can we simplify reporting by having everyone's budget reset on the first of each month?" --format text
nauro get-decision 12 --mode full --format text
nauro get-decision 11 --mode full --format text
```

In a fresh demo, the first command finds **Pay-cycle budget periods**. The next two show why it replaced **Calendar-month budget periods**. Pennykeep's testers saw money available at month-end that they needed for rent before the next paycheck. An agent might suggest grouping reports by calendar month while leaving budgets aligned to payday. That suggestion is separate from the team's recorded decision.

To try the same question with an agent, start a fresh Codex or Claude Code session in that directory and ask it to use the Nauro CLI.

> Can we simplify reporting by having everyone's budget reset on the first of each month?

### Demo in PowerShell

```powershell
$demo = Join-Path $env:TEMP ([System.IO.Path]::GetRandomFileName())
New-Item -ItemType Directory -Path $demo | Out-Null
Set-Location $demo
nauro init --demo
```

Use the same `nauro check-decision` and `nauro get-decision` commands as above.

## Use it on your repo

Leave the demo directory first. In the root of your Git repository, run `nauro adopt` to create a local project and connect your agents. For separate steps, run `nauro init`, then `nauro setup all`.

For the optional skills and agents, use `nauro adopt --with-skills --with-subagents` instead. Plain `nauro adopt` installs `nauro-adopt`. `--with-skills` adds `nauro-ship-task`, `nauro-context`, `nauro-loop`, and `nauro-interview`, plus `qa-check` for Claude Code and Codex.

`--with-subagents` adds Nauro's planner, executor, reviewer, tech-lead and investigator agents for Claude Code, Cursor and Codex. The investigator is instructed to work read-only when reviewing Claude Code and Codex session logs for defects and repeated friction. Cursor stores its project agents under `.cursor/agents/`.

Cursor runs `nauro-ship-task` natively. `nauro-loop` Program Delivery stays on hold in Cursor. `nauro adopt` and `nauro setup all` configure Cursor only when `~/.cursor` or a repository `.cursor/` exists. To add Cursor later, run `nauro setup cursor` for MCP, then `nauro setup all --with-skills --with-subagents` for project rules and agents.

Restart your agent. Run `/nauro-adopt` in Claude Code, `$nauro-adopt` in Codex or `@nauro-adopt` in Cursor Agent chat. Review the proposals and explicitly approve each decision you want saved. In a new session, ask why you made one of those choices.

Review `.nauro/config.json` before sharing it. In Cursor, you can share project rules in `.cursor/rules/nauro-*.mdc` and agents in `.cursor/agents/nauro-*.md`. Keep the global MCP configuration on your machine. See [Cursor migration](#cursor-migration) before changing an existing setup.

Re-running onboarding refreshes Nauro-owned workflow files and saves differing copies as backups. It leaves third-party skills and agents untouched. Pass `--force-overwrite` only when you do not want backups. An edited `qa-check` is always left as it is, with no refresh or backup.

Cursor Cloud Agents need separate MCP configuration at `cursor.com/agents`. Nauro's hosted connector is currently unavailable.

### Test a branch with qa-check

Run `nauro --version`. If your version is older than 1.24.0, upgrade first. The skill shipped with 1.24.0 can compare two commits. If you use 1.24.0 and want the skill to look up a decision on request, verify a fix or draft a regression test, upgrade to 1.25.0 or newer.

If you need to upgrade a uv install, run `uv tool upgrade nauro` on Python 3.11 or newer. To switch from Python 3.10, run `uv tool upgrade --python 3.11 nauro`.

Run these commands from the root of an existing Nauro project to install the optional skills or refresh them after an upgrade. Upgrading `nauro` alone does not update installed skills. If you just ran `nauro adopt --with-skills` with your current version, skip to `nauro status`.

Before running setup or sync, back up your generated `AGENTS.md` if its project text contains a `## Skills` or `# Manual` heading. Regeneration can discard your own notes under those headings.

```bash
nauro setup all --with-skills
nauro status
```

From 1.24.0, look for `Claude 6/6` or `Codex 6/6` on the Skills line. A full count does not tell you which version of the skill your agent loaded. If the count is missing, lower or marked `partial`, read the setup messages. Setup can exit successfully while skipping `qa-check` because of linked or overlapping skills folders. Nauro leaves manual and edited copies of `qa-check` alone. To switch to the packaged skill, move your old copy outside every skills directory, keep it as a backup and rerun setup. Keep only one copy visible to each client.

Have both branches, the build tools and the dependencies available locally. Start a fresh session on your branch. Try this in Claude Code.

```text
/qa-check QA this branch against main. Find what could have broken, test it, and show me the evidence.
```

In Codex, replace `/qa-check` with `$qa-check`. If a decision defines the expected behavior, include it in your request. The skill doesn't retrieve decisions automatically. For example, if you changed a budgeting CLI's reports, you might add, "Budgets must still reset on payday. Check what happens when a new month starts between paychecks."

The agent should compare your last commit with the point where your branch left local `main`. Uncommitted changes are excluded. Your local `main` may be behind the remote.

Review the proposed command-line check, the expected result and the exact commands. Commands run with your permissions. If you would run both versions yourself, say that you trust them and everything the commands run, and explicitly approve the plan. The agent should show the results from both versions or explain what prevented the check. A passing result covers only the task it tried.

[Read the guide](https://github.com/Nauro-AI/nauro/blob/main/docs/qa-check.md#ask) or [install the skill without a Nauro project](https://github.com/Nauro-AI/nauro/blob/main/docs/qa-check.md#install-the-skill). The optional [runner](https://github.com/Nauro-AI/nauro/blob/main/docs/qa-runner.md) and [report reader](https://github.com/Nauro-AI/nauro/blob/main/docs/qa.md) require a repository checkout.

### Already maintain your own instructions?

When the agent can run the CLI and the repository has a Nauro project with relevant decisions, you can add this line to the file your agent reads at startup.

> Before recommending a technical change, check the proposal in Nauro and read the relevant decisions in full. For instructions, open the agent guide listed by `nauro --help`.

Use `AGENTS.md` for Codex. For Claude Code, put the line in `CLAUDE.md` unless that file already imports `@AGENTS.md`. Start a fresh session and ask about a change that touches a recorded decision. Check whether the answer uses the reasoning behind it.

The guide works without syncing. In a generated `AGENTS.md`, put custom rules under `# Manual`. From version 1.23.5, `nauro sync` leaves hand-written `AGENTS.md` files alone. Earlier versions can overwrite them, so upgrade first.

### Cursor migration

Cursor requires a working durable absolute Nauro executable for user-global `~/.cursor/mcp.json`. Installation fails without it. Claude/Codex retain their existing fallback behavior.

First, from the affected repository root, run `nauro setup cursor`. Do not change legacy `.cursor/mcp.json` or its tracking unless setup reports global configuration was written or already correct. If setup fails or is uncertain, keep the legacy file and entry unchanged. You still need to check the live connection after restarting Cursor.

Before either remedy for a tracked file, confirm the legacy entry matches the installer's stdio configuration.

- It has only `type`, `command`, and `args` fields, with `type` absent or `stdio`.
- The `args` value is exactly `["serve", "--stdio"]`.
- The `command` is either `nauro` or `nauro.exe`, or an absolute path ending in either filename (case-insensitive).

A key named `nauro` alone does not prove ownership. Preserve custom, hosted/HTTP, additional-field, and uncertain entries. Do not adapt an unrecognized entry to make it pass this check.

Choose the applicable step only after global setup succeeds and you confirm ownership.

- **Entire file intentionally machine-local.** From the affected repository root, run `git rm --cached .cursor/mcp.json`. This removes the file from Git's index and keeps the working copy. Commit that tracking change, then rerun `nauro setup cursor` for guarded migration. Do not use this path for shared configuration or unrelated content that should remain tracked.
- **Shared tracked file.** Keep the file tracked. Manually remove only the confirmed installer-owned `mcpServers.nauro` entry. Preserve all other entries and configuration. Commit that targeted edit, then rerun `nauro setup cursor`. Do not remove the entire `mcpServers` object or shared file.
- **Untracked owned entry.** Let setup perform the guarded migration. No manual untracking is needed.

Restart Cursor and verify its MCP connection after setup succeeds.

## Inspect your project

`nauro graph` opens an HTML map of the decision store. It includes full decision bodies by default. With `--no-include-bodies`, the file still contains titles, metadata and parts of open questions. Review it before sharing.

`nauro doctor` checks for malformed records, broken references, conflicting statuses and duplicates. It never edits the store. Exit code 0 means the check finished, even if it reported defects. It exits 1 if it can't resolve the project or read a replica's installed generation.

`nauro repair` can fix a missing reference when one decision replaces another but the older decision still appears active. It shows the proposed change and asks before writing. It leaves ambiguous cases alone.

## Local and hosted use

Local projects are free and unlimited. You don't need a Nauro account. [Sign-in, cloud sync and remote MCP are currently unavailable](https://nauro.ai/status).

---

Apache 2.0 license. Part of the [nauro-ai/nauro](https://github.com/nauro-ai/nauro) monorepo. Visit [nauro.ai](https://nauro.ai).

Named for Peter Naur's *Programming as Theory Building* (1985).

<!-- mcp-name: ai.nauro/nauro -->
