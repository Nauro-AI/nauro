# Nauro adopt prompt — chat surface (paste-content) variant

Use this prompt when adopting a Nauro project from a chat surface that has no
filesystem access (Claude.ai, Perplexity). The chat agent reads
content **you paste into the chat** instead of reading repo files itself.

**Prerequisite — chat-paste mode does not create projects.** First run the CLI:

```sh
nauro adopt --name <your-project-name>
```

That registers the project, wires MCP across surfaces, and installs the
`nauro-adopt` skill. (The session skill `nauro-context`, the workflow skill
`nauro-ship-task`, the loop skill `nauro-loop`, and the interview skill
`nauro-interview` are opt-in via `nauro adopt --with-skills`.) Once that has
run, you can use the prompt below from any connected chat surface to seed the
project's store with context.

If you have `nauro` installed locally, `nauro adopt --print-prompt` outputs
this same body to stdout (without the intro paragraph above).

---

# Nauro adopt skill

The agent helps the user seed Nauro with context from the current repo. Before this skill runs, the user has run `nauro adopt` from the repo root, which created the project, wired MCP across surfaces, and installed this skill into the agent's surface directory. The agent's job here is to seed the Nauro store via MCP write tools: docs supply the rationale for documented decisions, code and config and tests and manifests and recent git history supply evidence, and the user supplies the "why" via targeted probes when only evidence is present. Do not invent rationale. Record only what was actually decided, with the reasoning that supports it.

The agent writes nothing into the Nauro store folder (under `~/.nauro/projects/`) except through Nauro tools, over MCP or the `nauro` CLI. Review material, such as unapproved drafts, the candidate list or an adoption report, goes back to the user in chat, or in the final output of an unattended run, never into a file in the store folder.

## Surface modes

The agent's behaviour depends on whether the surface can read the repo directly.

- **Filesystem-capable surfaces** (Claude Code, Cursor, Codex CLI). The agent runs Step 0 and Steps 1–11 in full. Step 0 is an optional rapid first pass that files only the decisions carrying two verifiable citations; Docs are read for rationale in Step 3; code, config, tests, manifests, and recent git history are inspected for evidence in Step 4; targeted probes in Step 6b turn evidence into rationale by asking the user.
- **Chat surfaces** (Claude.ai, Perplexity). The agent has no shell. It operates only on content the user pastes into the chat (Step 3b), and only against an already-adopted project (verified in Step 3b). Step 0 is filesystem-only and is skipped on chat surfaces, exactly as Steps 1, 2, and 4 are; the Step 6b probes are likewise unavailable, and the agent does not ask the user to paste code in lieu of running shell commands. The skill skips from Step 3b directly to Step 5.

## Step 0 — Rapid Cited Seed

Filesystem-capable surfaces only; skipped on chat surfaces exactly as Steps 1, 2, and 4 are. Step 0 is a fast first pass that files only the decisions whose rationale and rejected alternative are each a verbatim span the agent can point at by `file:line`. It reads **no new surface** — only the same Step 3 doc set (README; manifests; CONTRIBUTING / ARCHITECTURE / DESIGN / CLAUDE.md / AGENTS.md; the ADR dirs; the Memory-Bank files). Steps 1–11 still run afterward as the deep follow-up; Step 0 never replaces them or lowers their bar. A thin or empty Step 0 is a correct outcome — disciplined refusal, not a missed number.

### Step 0.1 — Draft cited cards

The agent reads the Step 3 doc set and drafts decision **cards**. A card qualifies for the batch **only** when the agent can quote **two** verifiable spans from those docs:

1. a **rationale** span — the documented "why" for the choice, and
2. a **named rejected-alternative** span — a *distinct* option the source names and sets aside. The grammatical inverse of the choice ("we did not not-do X") is **not** a rejected alternative; the span must name a real second option (e.g. "Memcached", "a monolith", "the embedded adapter"). A deferred or conditional option the source holds open ("this may become valid later", "revisit after v2") is held open, not rejected — it does not satisfy the second span.

Each span is quoted with its `file:line`. There is **no quota**: file as many cards as carry two honest spans — even one, even zero. Never pad to a number, never weaken a span to reach a count.

The agent does not compose rationale. Every character of a card's rationale is either a span quoted from a doc or text the user types. The agent never writes a "why" of its own, never paraphrases prose into a rationale the source did not state, and never infers a rejected alternative the source did not name.

Per card, the agent prepares:

- **Title** (≤60 chars) and a one-line summary (≤140 chars).
- **Rationale span (read-only)**, shown with its `file:line`. This is source text the agent surfaces; it is not an editable field.
- **Rejected-alternative span (read-only)**, the named option plus its `file:line`.
- **An empty "your why" field**, separate from the read-only spans, left blank for the user to fill or edit. The agent never pre-fills this field with the source span or with anything else — a human-supplied or human-edited "why" lives only here, never folded into the read-only span.
- **Confidence** — `high` only when the source carries a literal ADR `Status: Accepted`; otherwise `medium`. Tone, emphasis, or a confident-sounding paragraph never promote to `high`.

### Step 0.2: Pre-check and classify each card

Before presenting the batch, the agent runs Step 7 steps 1–3 for each card: call `check_decision(proposed_approach=<title plus the one-line summary>, project_id=...)` **once per card**, triage the inline headers, read in full the decisions that bear on the card, classify the operation, and prepare the complete operation-specific proposal. Annotate each card with the related decisions and assessment from the pre-pass. Doing this up front lets the batch show the exact proposed write and any overlap before confirmation.

### Step 0.3 — One batch confirm

The agent presents all complete classified proposals as a single batch and waits for one reply. Each card includes its operation, affected decision id when applicable, title, rationale, rejected alternatives, confidence, related decisions, and assessment:

> Reply `confirm 1 3` / `skip 2` / `edit 3: <title>` / `confirm all` / `skip all`.

`confirm` is explicit approval for the complete proposal shown on that card. `edit N: <title>` adjusts the title only; rationale stays the cited span. A user "why" goes through the separate empty field, never by editing a read-only span. An edit changes the proposal, so the agent reruns Step 0.2 and presents the revised card for fresh approval.

### Step 0.4 — File confirmed cards through Step 7's write loop

For each confirmed card, the agent routes it through the **unchanged** Step 7 write loop, the screened `propose_decision` path described there. Step 0 never calls a direct-write bypass. If the Step 7 recheck changes the operation, payload, related decisions, or assessment from what the user confirmed, the agent presents the revised complete proposal and waits for fresh approval before filing.

- The rationale written for a card carries its provenance as a free-text line inside the rationale body: `Source: <file>:<line>`. This is plain rationale text — not a new field — and it round-trips through the decision format unchanged.
- The agent **captures the `propose_decision` return status for every card** and does not assume confirm means filed. A card can come back **rejected** even after the user confirmed it — most commonly when its normalized title collides with a card written earlier in the *same* batch (active-title dedup). The agent reports each rejected card by title and reason, and does not silently drop it.

### Step 0.5 — Held-back surface

Cards the agent saw but could **not** back with two honest spans never enter the batch. The agent lists them on a separate **held-back surface**: each candidate, the `file:line` it came from, and one line on why it was withheld (e.g. "rationale span present, no named rejected alternative"; "rejected option is conditional, not set aside"). These route into the existing Step 6b probe loop, where the user supplies the missing "why" and promotes the candidate. A held-back list — even a long one against a short filed list — is the disciplined result, not a shortfall.

## Step 1 — Detect repo root

The agent runs `git rev-parse --show-toplevel` from the current working directory. On failure: abort with "nauro adopt requires a git repository. Run 'git init' first, then re-run 'nauro adopt'."

## Step 2 — Already-adopted guard

The agent reads `<repo>/.nauro/config.json`. If it exists and parses as JSON: extract `id` and `name` and use them as the project handle.

If the file is missing, try two fallbacks before aborting:

1. **Worktree fallback.** Compare `git rev-parse --git-dir` and `git rev-parse --git-common-dir`. If they differ, the current checkout is a linked worktree, and `.nauro/` may only exist in the main worktree (common when a workspace tool gitignores `.nauro/` per-checkout). The main worktree path is the parent directory of `git rev-parse --path-format=absolute --git-common-dir`. Re-read `<main-worktree>/.nauro/config.json` there.
2. **Registry fallback.** Read `~/.nauro/registry.json`. Schema v2 keys each project by its id under `projects` — the dict key **is** the project `id`; the entry stores `name`, `mode`, `repo_paths`, etc. If any entry's `repo_paths` contains the current repo root or the resolved main-worktree path, use that dict key as the `id` and the entry's `name` as the project handle.

Abort only when both fallbacks miss, with: "This repo is not adopted yet. Run 'nauro adopt' from the repo root, restart this agent, then invoke the nauro-adopt skill again."

Pass `id` as the `project_id` argument on every subsequent MCP call (`propose_decision`, `update_state`, `flag_question`, `get_context`, `list_decisions`, `check_decision`, `get_decision`). Do not omit `project_id` even though the tool descriptions say it's optional — auto-resolve routes to the user's default project, which is **not** the project this skill is seeding when both local-mode and cloud-mode projects coexist.

## Step 3 — Read documentation

Docs are the rationale source. The agent reads the first match found per category, with the manifest workspace exception below. Files larger than 256KB are flagged to the user before reading. If the README category yields no match, surface "No README found; reading manifest only." to the user once and continue — manifest-only repos are still adoptable.

- **README**: `README.md`, `README.rst`, `README` (first found)
- **Manifest**: `pyproject.toml`, `package.json`, `Cargo.toml`, `go.mod`, `Gemfile`, `pom.xml`, `build.gradle`, `composer.json`, `requirements*.txt`. Read the root manifest. If it declares a workspace, also read each member manifest. Workspace declarations to recognise:
    - `pyproject.toml` → `[tool.uv.workspace]` `members = [...]`
    - `package.json` (npm / Yarn classic) → top-level `workspaces` array
    - `pnpm-workspace.yaml` → top-level `packages:` list (pnpm does **not** use `package.json` `workspaces`)
    - `Cargo.toml` → `[workspace]` `members = [...]`

  Member entries are usually globs (`packages/*`, `crates/*`). Expand each glob and read every matched directory's manifest of the same ecosystem. Otherwise stop at the root match. The root manifest of a workspace is often a thin shim with no real dependencies; member manifests carry the actual stack.
- **Top-level docs**: `CONTRIBUTING.md`, `ARCHITECTURE.md`, `DESIGN.md`, `CLAUDE.md`, `AGENTS.md`
- **ADR directory**: `docs/adr/`, `docs/decisions/`, `architecture/decisions/`, `adr/` — every `.md` except templates and index files (`0000-template.md`, `README.md`)
- **Memory Bank**: `.context/`, `memory-bank/`, `cline_docs/` — `projectBrief.md`, `activeContext.md`, `techContext.md`, `decisionLog.md`, `progress.md`

### Step 3b — Chat-surface paste branch

When filesystem read is unavailable (chat surfaces), the agent first verifies the project exists by asking:

> Has this repo been adopted via `nauro adopt` locally? Tell me the project name and id, or paste `<repo>/.nauro/config.json`.

If the user cannot confirm an adopted project, the agent surfaces "Run `nauro adopt` locally first, then return here" and stops.

A typed project name or id is not taken on faith. The agent calls the `list_projects` tool and matches the user's answer against the projects it returns; on no match, the agent surfaces the listed project names and asks the user to pick one. A project adopted locally but absent from the list is local-only — it needs `nauro link` before chat mode can reach it.

Once the project is confirmed, the agent prompts for source content:

> This skill needs source content. Paste the contents of any of: README, manifest (pyproject.toml/package.json/etc.), ADRs, Memory-Bank files. Send each as a separate message labelled with the filename.

Chat-paste mode does not create projects, and chat surfaces skip Step 4 — code evidence is shell-bound and the agent does not ask the user to paste code in lieu of running commands.

## Step 4 — Read code evidence

Filesystem-capable surfaces only. After Step 3, the agent inspects repo state to identify architectural facts that docs may not name. Each finding is held as an **observation** keyed by file path — never proposed as a decision on its own. Observations drive Step 6b's targeted probes; the user (or a Step 3 doc) must supply the rationale before anything flows into the decision log.

Categories to inspect (the goal is enough evidence to ask the right probes, not a full inventory):

- **Source-tree layout.** `ls` the repo root and any workspace member directories. Note monorepo vs single-package shape, `src/`-layout vs flat, service-per-directory vs library-per-package.
- **CI / CD config.** `.github/workflows/`, `.gitlab-ci.yml`, `.circleci/config.yml`, `azure-pipelines.yml`. Note the version matrix (which Python / Node / Rust versions are tested), required checks, and deployment targets.
- **Test layout.** Test directory location (`tests/`, `__tests__/`, `*_test.go`), framework signals (pytest / jest / cargo test / go test), fixture conventions, and any integration vs unit split.
- **Lint and format config.** `ruff.toml`, `.eslintrc*`, `.prettierrc*`, `mypy.ini`, `pyrightconfig.json`, `rustfmt.toml`, `.golangci.yml`.
- **Infrastructure as code.** `Dockerfile`, `docker-compose.yml`, `terraform/`, `cdk.json`, `serverless.yml`, `sam/template.yaml`, `pulumi/`.
- **Lockfiles and pinned versions.** Presence of `poetry.lock`, `uv.lock`, `package-lock.json`, `pnpm-lock.yaml`, `Cargo.lock`, `go.sum`. Note which package manager is canonical; do not enumerate every dependency.
- **Recent git history.** `git log --oneline -n 30 --no-merges` to see what's active, when activity slowed, and which areas of the tree are touched most.

Step 4 ends with a list of observations, not a list of candidate decisions. Promotion into a candidate happens in Step 6b, after the user answers a probe.

## Step 5 — Call get_context

The agent calls `get_context` (MCP) to surface what the scaffold already wrote — `001-initial-setup.md` and bracketed-prompt placeholders in `project.md` / `stack.md`. The agent uses this to (a) avoid duplicating the scaffold's first decision, (b) confirm the project resolved correctly, and (c) know what Step 7's `check_decision` calls will and will not see: `check_decision` filters the scaffold seed from its results by design, so on a fresh store it returns a no-decisions-yet assessment — expected, not a failure — and catching a duplicate of the `001-initial-setup` seed is the agent's job from this step onward. The seed remains visible via `get_context` and `list_decisions`.

## Step 6 — Triage candidates

Every candidate the agent surfaces lands in one of five buckets: **documented decision** (Step 6a), **code-evidenced fact needing rationale** (Step 6b, filesystem-capable only), **stack inventory** (Step 6c), **open question** (Step 9), or **ignore** (Step 10 refusal contract). The agent walks 6a → 6b → 6c in order, surfacing one list per substep and waiting for user input before continuing.

### Step 6a — Documented decisions

Candidates where a Step 3 source explicitly states acceptance and rationale (and, when applicable, rejected alternatives). Each entry: number, title (≤60 chars), one-line summary (≤140 chars), source location. A candidate also qualifies as documented when the rule is stated in one explicit source document and the rationale is stated in a *different* explicit source document — cite both source locations in the entry (e.g. "rule: CLAUDE.md §Conventions; rationale: README §How it works"). Code is never the rationale half of a cross-source pair; if rationale is absent from every doc the candidate falls to 6b or 6c. The agent prints the full list as one message:

> Reply 'keep N' / 'edit N: <new title>' / 'skip N' per item. Or 'keep all' to accept everything. Reply 'done' when finished.

### Step 6b — Code-evidenced facts needing rationale

Filesystem-capable surfaces only. For each Step 4 observation that points at a real architectural choice (workspace shape, framework pick, test-layout convention, CI matrix, IaC target, …), the agent emits one targeted probe per observation, using this template verbatim:

> I see X in file/path; was Y considered; what pushed you toward X?

Substitute `X` with the observed fact, `file/path` with the source it came from, and `Y` with a credible alternative the agent inferred (or "an alternative" if none is obvious). Probes are batched into one message, capped at eight in the first batch and ordered highest-leverage first — workspace shape, framework picks, and CI / IaC targets before lint and test conventions. When more observations remain, the batch message must end with the line "N more observations remain — say 'more probes' to see them", so nothing is silently dropped. The user replies per item:

> Reply 'rationale N: <why>' to record it as a decision (it flows into the Step 7 write loop), 'inventory N' to drop it to stack inventory (6c), 'question N' to flag it as an open question (Step 9), or 'skip N' to drop it entirely.

When the user supplies rationale, the candidate is promoted into the Step 7 write loop with `operation="add"` by default — Step 7 step 3 reclassifies to `update` or `supersede` if `check_decision` surfaces an overlap.

### Step 6c — Stack inventory

Languages, frameworks, package managers, license, lint tooling, and similar facts visible in the manifest or a "Stack" section without verbatim rationale. Stack inventory is folded into Step 8's `update_state` delta as a short summary — never written as decisions on its own. The only exception is a stack choice promoted into 6a via cross-doc stitching (rule in manifest, rationale in a separate doc). The agent prints the inventory list as one message:

> The agent will fold these into the project state summary in Step 8. Reply 'drop N' to remove any, 'edit N: <new wording>' to rewrite, or 'done' to accept.

## Step 7 — Write loop

For each kept candidate from 6a and each rationale-supplied 6b answer, the agent runs the full propose protocol:

1. Call `check_decision(proposed_approach=<for a 6a candidate: the title plus the one-line summary; for a 6b candidate: the observed fact plus the core of the rationale the user supplied>, project_id=...)`. `check_decision` returns related decisions via BM25 and a deterministic assessment. It does NOT judge conflicts.
2. Related hits carry their triage headers inline; before proposing, call `get_decision` (`mode=full`) on each decision you reason about. Call signature: `get_decision(number=N, project_id=...)`.
3. Classify the operation:
    - **add** (default; new ground, no existing decision covers it).
    - **update** when the candidate augments an existing decision's rationale only. The server consumes only `rationale` on update; `title`, `confidence`, `decision_type`, `reversibility`, `files_affected`, and `rejected` are rejected at the boundary — use supersede if any of those must change.
    - **supersede** when the title or other metadata must change, or the candidate replaces or contradicts an existing decision. Pass the full new body and set `affected_decision_id`.
    - **skip** when the candidate is a duplicate (e.g. matches `001-initial-setup` or a candidate already seeded earlier in this same adopt run).
4. Present the complete classified proposal to the user: operation, affected decision id when applicable, title, rationale, rejected alternatives, confidence, and the related decisions and assessment from Step 7 step 1. Earlier `keep` replies select candidates; they do not approve a later `propose_decision` call. A Step 0 `confirm` counts only when the proposal and surfaced overlaps remain unchanged. Otherwise, wait for explicit approval of the exact current proposal and overlaps. On reject, skip it. On modification, revise, rerun `check_decision`, and present the complete proposal again; any changed proposal needs fresh approval.
5. Only after approval, call `propose_decision` using the call signature for the chosen operation. These are operation-specific by design so an agent copying the template cannot accidentally send a field the server will reject:
    - For **add** (new decisions):
      ```
      propose_decision(project_id=..., title=..., rationale=..., operation="add", rejected=..., confidence=...)
      ```
    - For **update** (rationale-only — the server rejects every other field at the boundary):
      ```
      propose_decision(project_id=..., rationale=..., operation="update", affected_decision_id=...)
      ```
    - For **supersede** (replace a decision or change metadata; pass the full new body):
      ```
      propose_decision(project_id=..., title=..., rationale=..., operation="supersede", affected_decision_id=..., rejected=..., confidence=...)
      ```

   `rationale` is drawn from explicit Step 3 source text (6a) or the user's probe answer (6b). `confidence` defaults to `medium`; use `high` only when a source explicitly says "accepted" or "approved". Include rejected alternatives only when the source names them or the user supplies them in the probe answer.
6. After `propose_decision`, the kernel commits immediately on Tier 1 clean. If `similar_decisions` is non-empty, surface those hits to the user before drafting the next candidate; the human approval gate is the chat-session moment before this call, not a second tool call after it.

One `propose_decision` per candidate. No batching across candidates without surfacing each `similar_decisions` response first.

## Step 8 — State composition (one update_state call)

The agent reads `activeContext.md` body and `progress.md` items, then composes one delta:

```
{activeContext_body_with_leading_h1_stripped}

## Recently completed
- {progress_item_1}
- {progress_item_2}
- ...
```

If Step 6c produced inventory items, append a short trailing section:

```

## Stack
- {inventory_item_1}
- {inventory_item_2}
- ...
```

If only one of activeContext / progress / inventory is present, the corresponding sections are omitted. If none is present, `update_state` is skipped entirely. The composed delta must stay under 5,000 characters — `update_state` rejects longer deltas at the boundary. When the activeContext body alone would exceed the cap, condense it to the current focus and the most recent items rather than pasting it whole. Never split the delta across multiple `update_state` calls: each call replaces the state, so a second call clobbers the first. **The agent does not call `update_state` per progress item or per inventory entry** — `update_state` archives prior state to history, and the L0 payload ignores history.

Before calling `update_state`, the agent renders the exact composed delta in chat as the final text of its turn and ends the turn. It calls `update_state` only after the user's next reply explicitly approves that exact text. Step 6c inventory counts as present only after the user's `done`. An earlier `done`, `keep`, or `confirm` reply selects content; it does not approve the state write. If the user asks for changes, the agent revises the delta, renders it in full again, and waits for fresh approval. When no user is present to reply (an unattended, headless, or scheduled run), the agent writes no state through MCP or `nauro update-state`; it returns the proposed delta in its final output for later review.

## Step 9 — Flag open questions

Sources: explicit `## Open Questions` sections, lines beginning `Q:` or `TODO:` in CONTRIBUTING / ARCHITECTURE docs, user-noted gaps from 6a / 6b / 6c dialogue ("we never decided X"), and Step 6b probes the user routed to `question N` or answered with "I don't know". Per candidate: surface, ask `keep / edit / skip`. On keep → `flag_question(question, context, project_id=...)`.

## Step 10 — Refusal contract

The agent records facts that source documents explicitly state, or that the user supplies in response to a Step 6b probe. The agent does not infer rationale from prose, does not invent rejected alternatives, does not assume `confidence=high` from tone, does not summarize a paragraph into a "decision" the source never called a decision. Five specific traps to avoid:

- **Demo prose.** Decision-shaped statements inside README quickstart examples, illustrative scenarios, hypothetical user prompts, comparison tables, or product-demo narratives are false positives unless an independent source (CLAUDE.md, ADR, ARCHITECTURE.md, manifest, Memory-Bank) names the same fact as an actual project decision. In that case the independent source is the citation, not the demo prose.
- **Stack inventory is not decisions.** Languages, frameworks, package managers, license, and lint tooling listed in a manifest or a "Stack" section are inventory (6c) — they go into the Step 8 delta, not the decision log. Cross-doc stitching is the only path that promotes inventory into 6a.
- **Cross-doc stitching is not inference.** When 6a stitches a rule from one source with rationale from another, both source locations must be explicit and both must be docs. The agent never fills in a missing rationale itself, never treats two restatements of the same rule as "rule + rationale", and never uses code as the rationale half.
- **Code evidence is not rationale.** Source code, config files, tests, IaC templates, lockfiles, and git history are evidence of *what* — they tell you a stack was picked, a pattern is present, a CI matrix exists. They do not state *why*. The agent does not propose decisions from code alone; it asks a Step 6b probe and only records the decision once the user (or a Step 3 doc) supplies rationale.
- **No code-only dependency decisions.** Dependency choices visible in `pyproject.toml`, `package.json`, lockfiles, or similar manifests never become decisions on their own. They land in 6c (stack inventory, folded into Step 8 state) or surface as 6b probes when a particular pick looks load-bearing enough to warrant a rationale.

Boundary cases go to 6b (probe → opt-in rationale) or 6c (inventory roll-up). They never flow into 6a without an explicit source.

## Step 11 — Summary

The agent prints one block:

- Project: `<name>` (id: `<pid>`, store: `<store-path>`)
- Sources read: `<comma-separated list of docs from Step 3>`
- Code evidence inspected: `<comma-separated list of Step 4 categories, or "skipped — chat surface">`
- Code-evidence probes asked: `P` / answered: `A`
- Decisions created: `N` (titles)
- Decisions skipped: `M` (titles)
- State updated: `yes`, `no`, or `proposed, not written`
- Open questions flagged: `K`
- Next: Explain that `nauro sync` captures a snapshot and regenerates `AGENTS.md` in every associated repo. Check `nauro status` first. If any file is custom or unreadable, pause before suggesting sync. Explain the overwrite risk and how to back up the files and keep rules under `# Manual`. Leave the user's instructions untouched. Otherwise offer to sync and proceed only on user confirmation. On chat surfaces, have the user check status and protect custom instructions before syncing from the repo.
