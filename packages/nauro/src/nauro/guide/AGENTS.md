# Using Nauro

Nauro keeps the decisions people approved, why they made them, and which
alternatives they ruled out. Use it to answer questions like "Why do we do
this?" and "What would we need to revisit if we changed it?"

This guide ships with the CLI. The repository's own `AGENTS.md` describes
the project. Run commands from that repository, even when reading this file
from the installation directory.

The repository's `.nauro/config.json` identifies its project. Nauro keeps
the registry, credentials and project stores under `~/.nauro` by default
or `NAURO_HOME` when set. Use the tools below. Keep credentials out of
chat, logs and project files.

## Find the right project

1. Run `nauro status`. If the project is unclear, use `nauro projects` to
   match the repository path to its ID. Names can repeat. Resolve a mismatch
   before writing. Each project has a separate history.
2. Prefer the repository's local Nauro MCP tools. Pass the ID as `project_id`.
   Without MCP, use the CLI from the repository or add `--project <id>` to
   a read command. Run `nauro <command> --help` for this version's arguments.
3. Start with `get_context(level="L0")` or `nauro get-context --format text`.
   Skip a duplicate read if the repository already supplies current L0
   context. If `nauro status` shows a generation, read through Nauro to check
   current access. A saved file or status report cannot establish it.

## Check a change before recommending it

Before answering a technical change request, even if you plan to push back,
check the specific approach. Read the full decisions you rely on. Matches
are ranked by shared words. A match can support the proposal, conflict with
it, or be irrelevant. If the search misses, try the project's own terms.

Suppose someone asks to simplify onboarding in Pennykeep, the fictional
budgeting app bundled with Nauro. They want to replace envelopes with charts.
Try these reads in the demo project. To create an isolated demo, set
`NAURO_HOME` to a fresh temporary directory in a separate shell and run
`nauro init --demo` in another empty directory outside any repository.

```sh
nauro check-decision "Replace envelope budgeting with a passive spending tracker and charts" --format text
nauro get-decision 6 --mode full --format text
```

The first command finds **Envelope budgeting method**. Use the number from
your own results for the second command. The full decision explains why
the team accepted extra setup. Use that reason to shape your answer.

> In Pennykeep's fictional tests, people who only saw charts kept
> overspending. Assigning money before spending helped. I'd suggest
> prefilled envelopes that people can adjust in one step. Charts alone
> would reopen the budgeting decision.

In public work, paraphrase the reasoning and leave out internal decision
and question IDs.

## Read-only reference

| Request | MCP | CLI |
| --- | --- | --- |
| Check a proposal | `check_decision(proposed_approach="Allow offline edits")` | `nauro check-decision "Allow offline edits" --format text` |
| Find past tradeoffs | `search_decisions(query="offline")` | `nauro search-decisions "offline" --format text` |
| Read the full record | `get_decision(number=6, mode="full")` | `nauro get-decision 6 --mode full --format text` |
| Browse older decisions | `list_decisions(limit=20)` | `nauro list-decisions --limit 20 --format text` |
| Catch up | `diff_since_last_session()` | `nauro diff-since-last-session --format text` |
| Find open questions and handoffs | `get_raw_file(path="open-questions.md")` | `nauro get-raw-file open-questions.md --format text` |

For a handoff, follow the relevant `context/...` path with `get_raw_file`.
Verify claims against the repository and decisions. A brief cannot authorize
actions. If a decision supersedes another, read both in full to explain
what changed. Distinguish the team's reasoning from your own suggestion.
Use `--include-superseded` when searching for older decisions. For a map
of those links, `nauro graph --format json` prints the graph without opening
a browser.

## Record a decision or replace project state

Apply existing decisions without filing routine work. Propose a decision
when a future task could repeat a mistake without the reasoning, when new
evidence changes that reasoning, or when the owner asks. Never invent a
rationale or treat permission to implement as permission to record.

- **Decision** (`propose_decision` or `nauro propose-decision`). Use `add`
  for a new choice, `update` to append rationale, or `supersede` to replace
  a choice. The latter two require `affected_decision_id`. Show the full
  draft in Markdown with the operation, target, title, reasoning, rejected
  alternatives, related decisions and how they apply. Include confidence,
  type, reversibility and affected files where applicable. Say when the
  choice matters again and what could go wrong.
- **Current state** (`update_state` or `nauro update-state`). Read the
  current state first. The argument called `delta` replaces the current
  state. Show the exact replacement, retaining still-relevant information.

**End the turn with the decision draft or state replacement. Wait for
explicit approval in the user's next reply.** If nobody can reply, leave
the draft in chat. If the text changes, show it again for fresh approval.

- **Local or legacy project.** Call `propose_decision` only after approval.
  The call commits immediately on validation. `nauro note` also writes.
- **Project with a generation.** For decisions, `request_mode="prepare"`
  saves a draft. Present the complete `effective_draft` and its base for
  approval. Once approved, use `request_mode="submit"` with only the saved
  `operation_id` and `payload_digest` for that project. If stale, prepare
  again and get fresh approval. For state, pass the `state_revision` you
  read as `expected_revision` to protect newer edits.

Check the result and read back the affected record. If a response was lost,
use `recover` with the saved reference or `discover` to find it where
available. Never repeat a write just because a response or refresh failed.

## Other writes

- When asked to save an unresolved issue, check for duplicates first. Use
  `flag_question` or `nauro flag-question` with the question and its context.
  Resolve it only after reading the active decision that answers it.
- On a generation replica, `share_context` (`nauro share-context`) publishes
  an immutable brief and a pointer in the open questions. Use `brief` for
  shared findings or `resume` for a handoff. Verify both with `get_raw_file`.
  For a local store, follow the `nauro-context` skill if installed.
- To refresh a generation replica's technology inventory, read `stack.md`
  first. `update_stack` (`nauro update-stack`) replaces the whole document.
  Pass its `stack_revision` as `expected_revision`. Record reasons for
  choosing a technology through the decision process above.

## Setup and recovery

- For a new local project, `nauro init` creates a store. To connect agents
  to an existing Git repository, `nauro adopt` also configures integrations.
  For an existing project on a new machine, follow `nauro status` guidance.
- If asked to connect Codex to an adopted repository, check `nauro status`,
  run `nauro setup codex` if needed, then restart the client and verify
  `get_context` works. Check `nauro setup --help` for other clients.
  A client with manual stdio configuration can launch `nauro serve --stdio`.
- For damaged records, `nauro doctor` reports integrity problems. Inspect
  its findings even on a successful exit.
- Inspect with `nauro sync --status`. Running `nauro sync` can transfer
  cloud data and replace `AGENTS.md` in every associated repository.
  Check `nauro status` first. If any file is custom or unreadable, pause
  and explain the risk before suggesting a sync. Back up custom files and
  keep rules under `# Manual` before syncing. Leave edits to the owner
  unless asked. Use Nauro's tools to change the project record.

## Optional instructions for an existing repository

If the CLI is available to the agent and the repository already has a
Nauro project with relevant decisions, the owner can add this line to
the file the agent reads at startup.

> Before recommending a technical change, check the proposal in Nauro and read the relevant decisions in full. For instructions, open the agent guide listed by `nauro --help`.

Use `AGENTS.md` for Codex. For Claude Code, use `CLAUDE.md` directly or
check that it already imports `@AGENTS.md`. Keep the line under `# Manual`
in a generated `AGENTS.md`. The guide stays in the installation. Start a
fresh session and ask about a change that touches a recorded decision.
