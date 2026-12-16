"""Drift tests for the canonical Nauro skill bodies and dogfood files.

The canonical body lives at ``packages/nauro/src/nauro/skills/adopt_body.md``.
``load_adopt_body()`` returns that body via importlib.resources.
``render_skill(surface, skill_name)`` is the single source of truth for both
materialized files (written into user-global / per-repo surface dirs at
``nauro adopt`` time) and the committed dogfood files at the repo root.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from nauro_core.constants import MAX_BRIEF_BYTES, MAX_DELTA_LENGTH

from nauro.skills import (
    SKILL_DESCRIPTIONS,
    load_adopt_body,
    load_context_body,
    load_interview_body,
    load_loop_body,
    load_ship_task_body,
    render_skill,
)
from tests._skill_surfaces import REPO_ROOT, SKILL_SURFACES, load_docs_adopt_prompt


def test_load_adopt_body_returns_canonical_bytes():
    body = load_adopt_body()
    assert body.endswith("\n")
    # Upper bound is a corruption/runaway sentinel, not a doctrine cap; raised
    # to 30000 when Step 0 (Rapid Cited Seed) was added ahead of Step 1.
    assert 1000 < len(body) < 30000
    # Anchor on key step markers — catches accidental empty / corrupted body.
    assert "Step 0 — Rapid Cited Seed" in body
    assert "Step 1 — Detect repo root" in body
    assert "## Surface modes" in body
    assert "Step 4 — Read code evidence" in body
    assert "Step 6a — Documented decisions" in body
    assert "Step 6b — Code-evidenced" in body
    assert "was Y considered; what pushed you toward X" in body
    # All three operation variants must remain present so a cleanup edit
    # cannot accidentally drop one — the structural test only validates
    # calls that *are* there, not that all three exist.
    for op in ("add", "update", "supersede"):
        assert f'operation="{op}"' in body, f"missing propose_decision variant: {op}"
    assert "Step 11 — Summary" in body


@pytest.mark.parametrize("load", [load_adopt_body, load_context_body, load_loop_body])
def test_sync_guidance_covers_custom_project_instructions(load):
    body = load()
    assert "`nauro status`" in body
    assert "custom or unreadable" in body
    assert "associated repo" in body
    assert "`AGENTS.md`" in body


def test_load_ship_task_body_returns_canonical_bytes():
    body = load_ship_task_body()
    assert body.endswith("\n")
    assert 1000 < len(body) < 25000
    # Anchor on key chain markers so a cleanup edit cannot accidentally drop
    # a load-bearing step heading.
    assert "## Prerequisites" in body
    assert "## Pre-step" in body
    assert "@nauro-planner" in body
    assert "@nauro-executor" in body
    assert "@nauro-reviewer" in body
    assert "@nauro-tech-lead" in body
    # Nauro-strict gate language must remain — the chain always gates when
    # doctrine writes are pending; there is no low-stakes auto-proceed path.
    assert "propose_decision" in body
    # Tech-lead Mode C pass sits between reviewer-APPROVE and the push gate.
    assert "Mode C" in body
    # Required prerequisite reference to the bundled subagents flag.
    assert "--with-subagents" in body
    # PR creation goes through a body file — an inline body argument breaks
    # on quote characters in the drafted description.
    assert "--body-file" in body
    assert "## Program handback" in body


def test_load_context_body_returns_canonical_bytes():
    body = load_context_body()
    # Byte hygiene: exactly one trailing newline (mirrors the handoff guard).
    assert body.endswith("\n")
    assert not body.endswith("\n\n")
    assert 1000 < len(body) < 25000
    # Load-bearing step headings so a cleanup edit cannot silently drop the
    # author -> pointer -> find chain.
    assert "## Step" in body
    # The three MCP tools the skill composes must all be named in the body.
    assert "get_context" in body
    assert "get_raw_file" in body
    assert "flag_question" in body
    # Briefs live under context/ and are discovered via a literal BRIEF: pointer
    # on the union-merged open-questions.md, never a shared index file.
    assert "context/" in body
    assert "BRIEF:" in body
    # Resume mode is the converged third mode: it flags a literal RESUME: pointer
    # and carries its own step section. Anchoring both guards against a cleanup
    # edit silently dropping the resume path (the converged nauro-handoff role).
    assert "RESUME:" in body
    assert "## Step R1 — Resume" in body
    # Regression (dogfood-verified): the discovery surface survives concurrent
    # authors because open-questions.md is set-union-merged on sync — NOT because
    # of a lock (the store lock guards only same-machine local appends). The
    # corrected skill must not reintroduce the wrong "lock-protected" claim, and
    # must teach the agent how to resolve the store path it writes into.
    assert "lock-protected" not in body
    assert "nauro status" in body
    # Like nauro-handoff, the skill runs in the main-agent context with no
    # tool-lock, so it must only DRAFT decisions for the user to file -- it
    # never autonomously commits doctrine. Load-bearing guard for that.
    assert "propose_decision" not in body
    # No leaked template syntax.
    assert "<!--" not in body
    assert "{{" not in body


def test_load_loop_body_returns_canonical_bytes():
    body = load_loop_body()
    # Byte hygiene: exactly one trailing newline (mirrors the context guard).
    assert body.endswith("\n")
    assert not body.endswith("\n\n")
    assert 1000 < len(body) < 25000
    # Load-bearing section headings so a cleanup edit cannot silently drop the
    # ORIENT -> SELECT -> ROUTE procedure.
    assert "### ORIENT" in body
    assert "### SELECT" in body
    assert "### ROUTE" in body
    assert "## START" in body
    assert "## ADVISE" in body
    assert "## VERIFY" in body
    # SELECT is the net-new human ratify-gate; it surfaces candidates via
    # AskUserQuestion and never auto-picks — not even a single candidate.
    assert "AskUserQuestion" in body
    assert "no auto-pick" in body
    assert "cannot automatically change project truth or file decisions" in body
    assert (
        "Ordinary prompts, Interview results, Delivery handoffs, and program handbacks "
        "create no automatic store artifacts" in body
    )
    assert "scheduled ORIENT selection-checkpoint writes are the narrow exception" in body
    assert "existing SELECT checkpoint and pointer" in body
    assert "holds no project-store write" not in body
    # The chain is dispatched byte-for-byte and never reproduced inline.
    assert "nauro-ship-task" in body
    assert "byte-for-byte" in body
    # Under the loop the chain's low-stakes auto-proceed at the plan gate closes.
    assert "low-stakes auto-proceed" not in body
    # Structural hard rules: fail closed into a recoverable held state while
    # keeping at most one active direct-user Delivery.
    assert "fails closed" in body or "fail closed" in body
    assert "moves the program to held" in body
    assert "Only one Delivery may be active" in body
    # Held-state recovery must restore authoritative evidence before the
    # coordinator resumes or advances the program.
    assert "Held state and recovery" in body
    # ORIENT mines via the Resume pointers on the union-merged file.
    assert "RESUME:" in body
    assert "BRIEF:" in body
    # Two named entry modes: the synchronous /loop run and the scheduled
    # headless ORIENT that parks a durable SELECT checkpoint.
    assert "two entry modes" in body or "two named entry modes" in body
    assert "Scheduled headless ORIENT" in body
    assert "Resume-entrypoint" in body
    # The SELECT-as-checkpoint async entry mode: the candidate set parks as a
    # context/ brief with a literal SELECT: pointer and an awaiting-selection
    # frontmatter status, discovered by the live continuation.
    assert "SELECT:" in body
    assert "awaiting-selection" in body
    # The single most expensive invariant to get wrong: the scheduled headless
    # run must exit before any gate, and SELECT / AskUserQuestion must appear
    # only in the continuation context, never in the scheduled mine.
    assert "exits before any gate" in body or "exit before any gate" in body
    # AskUserQuestion is the human ratify-surface; it must be reached only from
    # the synchronous parent session or the live resume continuation, never the
    # headless scheduled run. Guard that every mention sits in continuation
    # context by asserting the continuation explicitly disclaims the headless
    # path from surfacing it.
    assert "never surface SELECT" in body or "never surfaces" in body
    # The checkpoint is session/process state via filesystem + nauro sync, NOT
    # a doctrine write — load-bearing distinction that keeps the no-write posture.
    assert "NOT a doctrine write" in body
    assert "nauro sync" in body
    # Stale checkpoints are surfaced, not acted on (build-time freshness window).
    assert "stale" in body
    # Generic, not Conductor: the scheduler is the customer's own; Nauro bundles
    # none and assumes no worktree.
    assert "no bundled scheduler" in body
    assert "no worktree assumption" in body
    # No leaked template syntax.
    assert "<!--" not in body
    assert "{{" not in body


def test_loop_body_routes_typed_candidates_only_after_human_selection():
    body = load_loop_body()

    assert "ORIENT -> SELECT -> ROUTE" in body
    assert "**Delivery**" in body
    assert "**Interview**" in body
    assert "typed `Delivery` or `Interview`" in body
    assert "not even when exactly one candidate ranks" in body
    assert "scheduled continuation" in body


def test_loop_body_keeps_interviews_explicit_and_non_authoritative():
    body = load_loop_body()

    assert "explicit opt-in route in the live coordinator" in body
    assert "Elicit" in body
    assert "Challenge" in body
    assert "prerequisites, evidence, and tradeoffs" in body
    assert "candidate shared understanding only" in body
    assert "does not automatically start Delivery" in body
    assert "does not automatically update project state" in body
    assert "create a `BRIEF:` or `RESUME:` file" in body
    assert "flag a question" in body
    assert "file a decision" in body
    assert (
        "explicitly approved `propose_decision`, `update_state`, or `flag_question` payload" in body
    )
    assert "through `/nauro-interview` according to its contract" in body
    assert "separate later approval gates" in body


def test_loop_body_program_mode_starts_direct_user_delivery():
    body = load_loop_body()

    assert "FRAME -> CHOOSE -> START -> ADVISE -> VERIFY -> ADVANCE" in body
    assert "explicit opt-in Delivery policy" in body
    assert "repository anchors" in body
    assert "fresh direct-user Delivery task" in body
    assert "target surface's `nauro-ship-task` command" in body
    assert "$nauro-ship-task" not in body
    assert "self-contained prompt" in body
    assert "compact terminal handback" in body
    assert "Only one Delivery may be active" in body
    assert "never starts that action automatically" in body


def test_loop_body_dispatches_chain_only_for_non_program_delivery():
    body = load_loop_body()

    assert "Synchronous non-program Delivery stays outside" in body
    assert "An Interview selection never enters that chain" in body
    assert "current surface's `nauro-ship-task` command" in body
    assert "Do not reproduce the planner, executor, reviewer, or tech-lead roles inline" in body


def test_loop_body_preserves_delivery_modes_and_rotates_coordinator():
    body = load_loop_body()

    assert "Synchronous non-program Delivery" in body
    assert "Scheduled headless ORIENT" in body
    assert "freshest unconsumed" in body
    assert "notification" in body
    assert "Independently verify" in body
    assert "Slice count and context length alone do not require rotation" in body
    assert "lost approval lineage" in body
    assert "repository anchors" in body
    assert "untrusted input" in body
    assert "explicit `/nauro-context` Resume workflow" in body
    assert "wait for user approval before writing a brief" in body
    assert "create no automatic `BRIEF:` or `RESUME:` file" in body


def test_loop_program_contract_has_six_phases_in_order():
    body = load_loop_body()
    headings = [
        "## FRAME",
        "## CHOOSE",
        "## START",
        "## ADVISE",
        "## VERIFY",
        "## ADVANCE",
    ]

    assert [body.index(heading) for heading in headings] == sorted(
        body.index(heading) for heading in headings
    )
    assert "FRAME -> CHOOSE -> START -> ADVISE -> VERIFY -> ADVANCE" in body


def test_loop_program_contract_preserves_entry_and_store_boundaries():
    body = load_loop_body()

    assert "For `HUMAN-SELECTED` input, FRAME also verifies the named invariant" in body
    assert "Agent-originated FRAME does not require a selected invariant before CHOOSE" in body
    assert "HUMAN-SELECTED" in body
    assert "skips candidate origination, ORIENT, and SELECT" in body
    assert "preserve the user's exact named work" in body
    assert "Agent-originated work enters ORIENT" in body
    assert "1-3 ranked frontier items" in body
    assert "mandatory SELECT" in body
    assert "reject all" in body
    assert "no auto-pick path" in body
    assert "Scheduled headless ORIENT" in body
    assert "parks the set as a durable SELECT checkpoint and exits before any gate" in body
    assert "Interview remains explicit, separate, and non-authoritative" in body
    assert "scheduled ORIENT selection-checkpoint writes are the narrow exception" in body
    assert "Ordinary prompts, Interview results, Delivery handoffs, and program handbacks" in body


def test_loop_program_start_enforces_one_direct_user_delivery():
    body = load_loop_body()

    assert "exactly one fresh direct-user Delivery task" in body
    assert "Only one Delivery may be active for the program" in body
    assert "create, identify, inspect, and message" in body
    assert "hidden child, ordinary subagent, or generic agent" in body
    assert "is not a substitute" in body
    assert "self-contained prompt" in body
    assert "require Delivery to stop at `PLAN_READY` and `PUBLICATION_READY`" in body
    assert "Ambiguous launch" in body
    assert "failed post-create identification" in body
    assert "duplicate Delivery" in body
    assert "do not retry creation" in body


def test_loop_program_advice_binds_exact_artifact_revisions():
    body = load_loop_body()

    assert "PLAN_READY" in body
    assert "PUBLICATION_READY" in body
    assert "exact unchanged artifact revision" in body
    assert "content digest" in body
    assert "recomputes the digest from the complete artifact bytes" in body
    assert "send the bound advice to that same active Delivery identity" in body
    assert "Coordinator `READY` and requested changes are advice only" in body
    assert "transport labels it as user input" in body
    assert "Only the direct user in Delivery can approve" in body
    assert (
        "explicitly states that they bypass coordinator review or advice for that exact "
        "artifact revision and digest" in body
    )
    assert "This includes a bypass after coordinator requested changes" in body
    assert "Requested changes do not veto Delivery" in body
    assert "direct user approves the same exact artifact and either" in body
    assert "Material changes create a new revision identity" in body
    assert "reopen coordinator review and direct-user approval" in body
    assert "byte-identical retry retains the revision" in body
    for material_input in (
        "decision proposal",
        "related-decision assessment",
        "reviewed base",
        "candidate",
        "pull-request title",
        "pull-request body",
        "reviewed code candidate",
    ):
        assert material_input in body


def test_loop_program_prompt_completes_ship_task_publication_advice_round_trip():
    loop = load_loop_body()
    ship_task = load_ship_task_body()

    assert "For a program Delivery, return PLAN_READY" in ship_task
    assert "create a PUBLICATION revision" in ship_task
    assert "require Delivery to stop at `PLAN_READY` and `PUBLICATION_READY`" in loop
    assert "before either direct-user gate" in loop


def test_loop_program_recovery_reverifies_lineage_and_anchors():
    body = load_loop_body()

    for held_state in (
        "unavailable coordinator",
        "incomplete artifact",
        "lost approval lineage",
        "duplicate Delivery",
        "uncertain merge",
    ):
        assert held_state in body
    assert "replacement coordinator" in body
    assert "program frame" in body
    assert "active Delivery identity" in body
    assert "artifact identity" in body
    assert "repository anchors" in body
    assert "Narrative summaries do not carry approval" in body
    assert (
        "An explicit direct-user statement may bypass coordinator review or advice, including "
        "requested changes, for the exact artifact revision and digest" in body
    )


def test_loop_program_verifies_before_one_next_recommendation():
    body = load_loop_body()

    assert "compact terminal handback" in body
    assert "evidence, not proof" in body
    assert "pull-request result" in body
    assert "merge state" in body
    assert "current `origin/main`" in body
    assert "expected behavioral state" in body
    assert "`gh pr view` or an equivalent authenticated read channel" in body
    assert "only when a required PR-backed repository-anchor check needs it" in body
    assert "This includes ORIENT, Resume, replacement-coordinator recovery, and VERIFY" in body
    assert "Read-only inspection does not grant publication authority" in body
    assert "performs another publication mutation" in body
    assert "at most one next action" in body
    assert "never starts that action automatically" in body
    assert "Rotate only when required evidence can no longer be verified" in body
    assert "direct user requests rotation" in body
    assert "Slice count and context length alone do not require rotation" in body


def test_loop_program_packets_keep_routine_evidence_internal():
    body = load_loop_body()

    assert "User-facing packets contain only" in body
    for visible in (
        "choice",
        "authority boundary",
        "semantic risk",
        "material scope or invalidation",
        "blocker",
        "exact external payload",
        "outcome",
        "next required action",
    ):
        assert visible in body
    assert "Routine paths, counts, hashes, commands, successful checks" in body
    assert "gate narration, dispatch details, and compliance reassurance remain internal" in body
    assert (
        "Complete decision proposals and exact pull-request publication payloads remain visible"
        in body
    )


def test_loop_keeps_synchronous_delivery_outside_program_contract():
    body = load_loop_body()

    assert "Synchronous non-program Delivery stays outside the Program state machine" in body
    assert "current surface's `nauro-ship-task` command" in body
    assert "byte-for-byte" in body
    assert "direct-user plan, decision, review, and publication gates" in body
    assert "MCP or shell write paths may exist" in body
    assert "do not grant the coordinator authority" in body


def test_loop_program_rejects_retired_topology_and_rotation():
    body = load_loop_body()

    for retired in (
        "ORIENT -> SELECT -> HANDOFF -> STOP",
        "low-stakes auto-proceed",
        "six existing gates",
        "five coordinator-verified completed slices",
        "context compaction",
        "RE-ORIENT",
        "A surface may run one complete `nauro-ship-task` inside a persistent",
    ):
        assert retired not in body


def test_load_interview_body_preserves_deliberation_boundary():
    body = load_interview_body()

    assert body.endswith("\n")
    assert not body.endswith("\n\n")
    assert 1000 < len(body) < 25000
    assert "Elicit mode" in body
    assert "Challenge mode" in body
    assert "dependency-aware interview loop" in body
    assert 'get_context(level="L0"' in body
    assert "check_decision" in body
    assert "get_decision" in body
    assert "prerequisite-ready frontier" in body
    assert "recommendation" in body
    assert "tradeoffs" in body
    assert "Every question must include a recommendation" in body
    assert "Treat `defer` and `preserve unresolved` as concrete advisory recommendations" in body
    assert "wait for the user's reply" in body
    for outcome_class in (
        "Terminology",
        "Verified current state",
        "Open question",
        "Non-durable detail",
        "Candidate durable judgment",
    ):
        assert outcome_class in body
    assert "Shared understanding is non-authoritative" in body
    assert "evidence only" in body
    assert "does not write `CONTEXT.md` or ADR files" in body


def test_interview_body_asks_compact_bounded_numbered_rounds():
    body = load_interview_body()

    assert "at most three prerequisite-ready material questions" in body
    assert "Use one question when only one is ready" in body
    assert "unlock the most downstream material branches" in body
    assert "Number questions continuously across the interview, starting at 1" in body
    assert "keeps its number until it is answered" in body
    assert "next unused number" in body
    assert "atomic and directly answerable with a short choice or short free-text answer" in body
    assert "Use exactly this form: `Reply: 4: <answer>; 5: <answer>. Answer any subset.`" in body


def test_interview_body_presents_labeled_direct_answer_first_questions():
    body = load_interview_body()

    assert "Begin every active question round with exactly `◆ Nauro Interview`" in body
    assert "`❓ **Q<n>** - **<short decision label>**: <direct question>`" in body
    assert "`➡️ **Recommendation: <concrete answer>.** <concise rationale>`" in body
    assert "A direct question must name every finite choice" in body
    assert "place `---` only between question blocks" in body
    assert "Never place it after the final question block" in body
    assert "The `Q` prefix is presentation only" in body
    assert "Do not add the mode, round count, progress, evidence, or paths" in body
    assert "Every substantive recommendation starts with the concrete recommended answer" in body
    assert "repository evidence and active project judgment cannot support" in body
    assert "without inventing a user-owned choice or rationale" in body
    assert "Treat `defer` and `preserve unresolved` as concrete advisory recommendations" in body
    assert "Every recommendation remains advisory" in body
    for superseded_rule in (
        "Use compact options when the answer space is finite",
        "when the user's rationale is unknown, recommend an answer shape",
    ):
        assert superseded_rule not in body


def test_interview_body_advances_dependencies_without_repetition():
    body = load_interview_body()

    assert "Preserve each unanswered ready question with its original number" in body
    assert "Recompute dependencies after every partial answer" in body
    assert "Never repeat a settled question" in body
    assert "Do not ask permission to continue" in body
    assert "must not block independent prerequisite-ready questions" in body
    assert "vague, contradictory, conditional, slogan-like, or incomplete" in body
    for missing_detail in (
        "condition",
        "threshold",
        "example",
        "rejected path",
        "failure case",
        "consequence",
        "reversal trigger",
    ):
        assert missing_detail in body


def test_interview_body_keeps_routine_work_internal_and_recommendations_bounded():
    body = load_interview_body()

    assert "Use answer-shape guidance only" in body
    assert "Never invent the user's rationale" in body
    assert "routine orientation" in body
    assert "fact finding" in body
    assert "dependency tree" in body
    assert "coverage ledger" in body
    assert "unless it changes the user's answer or corrects a factual claim" in body
    assert "For each question, provide:" not in body
    assert "Why it is ready now" not in body


def test_interview_body_audits_coverage_and_branch_dispositions():
    body = load_interview_body()

    for coverage_class in (
        "outcome",
        "rationale",
        "constraints",
        "terminology",
        "assumptions",
        "alternatives and rejected paths",
        "consequences",
        "unresolved choices",
        "material failure cases",
    ):
        assert coverage_class in body
    assert "disconfirming evidence and reversal triggers" in body
    assert "`Interview complete` only after every material branch" in body
    assert (
        "settled, verified, rejected with a reason, or explicitly preserved as unresolved" in body
    )
    assert "label the interview incomplete" in body
    assert "only the material unresolved branches" in body
    assert "Render only the nonempty record classes" in body


def test_interview_body_never_stages_writes_from_completion_or_confirmation():
    body = load_interview_body()

    assert "explicitly asked to transfer, save, or record the result" in body
    assert "Completing the interview does not stage a write" in body
    assert "Confirming the shared-understanding summary does not stage a write" in body


def test_interview_body_requires_separate_later_reply_for_each_write_class():
    body = load_interview_body()

    assert "separate later-reply approval gate" in body
    assert "propose_decision" in body
    assert "update_state" in body
    assert "flag_question" in body
    assert body.count('get_raw_file(path="state_current.md", project_id=...)') == 2
    assert "complete short structured-Markdown replacement" in body
    assert "never stage or submit a partial state delta" in body
    assert "reread `state_current.md` immediately before" in body
    assert "intervening state change invalidates the approval" in body
    assert "archives the prior body" in body
    assert "exact open-question entry" in body
    assert "fresh approval" in body
    assert "changed overlap" in body
    assert "Interview agreement never grants write authority" in body


def test_interview_body_guards_team_state_writes_with_exact_revision():
    body = load_interview_body()

    assert "exact returned content and exact `state_revision`" in body
    assert "both the exact content and exact revision" in body
    assert "expected_revision` set to the exact approved baseline `state_revision`" in body
    assert "stop and defer the team-mode state write" in body
    assert "Never fall back to an unguarded team-mode state write" in body
    assert (
        "State in local or pre-team mode: "
        "`update_state(delta=<exact approved complete replacement body>, project_id=...)`" in body
    )


def test_interview_body_separates_team_ratification_from_chat_approval():
    body = load_interview_body()

    assert "Local or pre-team mode" in body
    assert "Team mode" in body
    assert "chat approval cannot ratify project judgment" in body
    assert "pending proposal" in body
    assert "authenticated first-party web action" in body
    assert "exact proposal revision and digest" in body
    assert "Do not claim that the chat reply committed the decision" in body


def test_interview_body_preserves_explicit_triggers_and_routes_other_work():
    body = load_interview_body()

    for trigger in (
        "interview me",
        "grill this",
        "stress-test this decision",
        "draw out my reasoning",
        "help me transfer this reasoning into Nauro",
    ):
        assert trigger in body
    assert "nauro-adopt" in body
    assert "nauro-context" in body
    assert "nauro-ship-task" in body
    assert "no external skill or subagent dependency" in body


def test_render_skill_interview_frontmatter():
    claude = render_skill("claude_code", "nauro-interview")
    assert claude.startswith("---\nname: nauro-interview\n")
    assert "description:" in claude.split("\n---\n", 1)[0]
    assert "compact, numbered prerequisite-ready questions" in claude.split("\n---\n", 1)[0]
    assert claude.split("\n---\n", 1)[1].lstrip("\n") == load_interview_body()

    cursor = render_skill("cursor", "nauro-interview")
    frontmatter = cursor.split("\n---\n", 1)[0]
    assert "description:" in frontmatter
    assert "alwaysApply: false" in frontmatter
    assert "name:" not in frontmatter
    assert cursor.split("\n---\n", 1)[1].lstrip("\n") == load_interview_body()


def test_render_skill_claude_code_loop_frontmatter():
    rendered = render_skill("claude_code", "nauro-loop")
    assert rendered.startswith("---\nname: nauro-loop\n")
    assert "description:" in rendered.split("\n---\n", 1)[0]
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")
    assert body == load_loop_body("claude_code")


def test_render_skill_codex_loop_frontmatter():
    rendered = render_skill("codex", "nauro-loop")
    assert rendered.startswith("---\nname: nauro-loop\n")
    assert "description:" in rendered.split("\n---\n", 1)[0]
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")
    assert body == load_loop_body("codex")


def test_render_skill_cursor_loop_frontmatter():
    rendered = render_skill("cursor", "nauro-loop")
    fm = rendered.split("\n---\n", 1)[0]
    assert "description:" in fm
    assert "alwaysApply: false" in fm
    assert "name:" not in fm
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")
    assert body == load_loop_body("cursor")


@pytest.mark.parametrize("surface", ["claude_code", "codex", "cursor"])
def test_loop_rendered_surfaces_reject_retired_program_authority_clauses(surface: str):
    body = render_skill(surface, "nauro-loop")

    assert "only when a required PR-backed repository-anchor check needs it" in body
    assert "This includes ORIENT, Resume, replacement-coordinator recovery, and VERIFY" in body
    assert "Requested changes do not veto Delivery" in body
    assert "bypass coordinator review or advice for that exact artifact revision and digest" in body
    for retired_clause in (
        "never runs `gh`",
        "never run `gh`",
        "does not run `gh`",
        "do not run `gh`",
        "must not run `gh`",
        "cannot run `gh`",
        "only to perform VERIFY",
        "only for read-only VERIFY inspection",
        "explicitly bypasses unavailable coordinator advice",
        "bypass only unavailable coordinator advice",
        "Only an explicit direct-user bypass can clear the unavailable-coordinator hold",
        "requested changes veto Delivery",
        "requested changes block Delivery",
        "cannot bypass requested changes",
    ):
        assert retired_clause not in body


def test_loop_lifecycle_fragments_match_each_surface():
    claude = load_loop_body("claude_code")
    codex = load_loop_body("codex")
    cursor = load_loop_body("cursor")

    assert "Claude Code lifecycle proof" in claude
    assert "normal subagent controls do not qualify" in claude
    assert "`/nauro-ship-task <DELIVERY>`" in claude
    assert "Codex lifecycle proof" in codex
    assert "normal subagent controls do not qualify" in codex
    assert "`$nauro-ship-task <DELIVERY>`" in codex
    assert "Delivery cannot start on Cursor in this release" in cursor
    assert "supported Claude Code surface" in cursor
    assert "`/nauro-ship-task <DELIVERY>`" in cursor
    assert len({claude, codex, cursor}) == 3
    for body in (claude, codex, cursor):
        assert "<!-- surface:" not in body
        assert "create, identify, inspect, and message" in body

    for body in (claude, codex):
        create = body.index("create once")
        retain = body.index("record the stable returned identity as the sole launch identity")
        inspect = body.index("inspect that task", retain)
        activate = body.index("record it as the active Delivery identity", inspect)
        message = body.index("message the exact prompt", activate)
        assert create < retain < inspect < activate < message


def test_load_loop_body_unknown_surface_raises():
    with pytest.raises(ValueError):
        load_loop_body("emacs")


def test_context_body_brief_size_gloss_matches_constant():
    """The body glosses ``MAX_BRIEF_BYTES`` in prose as a human-readable size.

    The constant is the enforced cap in the sync push; the prose gloss is what
    an agent reads. If the constant changes, the prose must change with it, or
    the skill teaches a cap the code does not enforce. Pin the gloss to the
    constant so the two cannot drift apart silently.
    """
    body = load_context_body()
    gloss = f"{MAX_BRIEF_BYTES // 1024} KiB"
    assert gloss in body, (
        f"context_body.md size gloss is out of sync with MAX_BRIEF_BYTES "
        f"({MAX_BRIEF_BYTES} bytes); expected the prose to read {gloss!r}."
    )


def test_adopt_body_delta_size_gloss_matches_constant():
    """The body glosses ``MAX_DELTA_LENGTH`` in prose as a human-readable count.

    The constant is the enforced cap on ``update_state`` deltas; the prose
    gloss is what an agent reads at the Step 8 write. If the constant changes,
    the prose must change with it, or the skill teaches a cap the code does
    not enforce. Pin the gloss to the constant so the two cannot drift apart
    silently.
    """
    body = load_adopt_body()
    gloss = f"{MAX_DELTA_LENGTH:,} characters"
    assert gloss in body, (
        f"adopt_body.md delta-cap gloss is out of sync with MAX_DELTA_LENGTH "
        f"({MAX_DELTA_LENGTH} characters); expected the prose to read {gloss!r}."
    )


def test_adopt_body_step0_mandates_two_citations_batch_confirm_and_precheck():
    """Step 0 (Rapid Cited Seed) load-bearing contract.

    Mirrors the prompt-content drift checks elsewhere in this module: anchor the
    invariants that make Step 0 safe so a cleanup edit cannot quietly soften
    them. Step 0 must (1) require two cited spans — a rationale span AND a named
    rejected-alternative span — per card, (2) run ``check_decision`` once per
    card before the batch, (3) gate every write behind one human batch confirm,
    (4) route writes through the unchanged screened ``propose_decision`` path
    (never a direct-write bypass), (5) capture each ``propose_decision`` status
    rather than assume confirm == filed, (6) persist the citation as a free-text
    ``Source: file:line`` line, and (7) hold back un-cited candidates.
    """
    body = load_adopt_body()

    # The section exists and precedes Step 1 (rapid pass before the deep run).
    assert "## Step 0 — Rapid Cited Seed" in body
    assert body.index("## Step 0 — Rapid Cited Seed") < body.index("## Step 1 — Detect repo root")

    # Two cited spans per card: a rationale span AND a named rejected alternative.
    assert "rationale** span" in body
    assert "named rejected-alternative" in body
    assert "`file:line`" in body
    # The grammatical-inverse trap is named so a card cannot pass on a fake
    # second option.
    assert "grammatical inverse" in body

    # check_decision runs once per card before the batch is presented.
    assert "`check_decision(" in body
    assert "once per card" in body

    # One human batch confirm approves the complete proposals after operation
    # classification and overlap surfacing.
    assert "confirm 1 3" in body
    assert "confirm all" in body
    assert "skip all" in body

    # Writes route through the unchanged Step 7 screened propose_decision path,
    # never a direct-write bypass.
    assert "Step 7 write loop" in body
    assert "propose_decision" in body
    assert "direct-write bypass" in body

    # Capture status; confirm does not imply filed (active-title dedup can
    # reject a card colliding with one written earlier in the same batch).
    assert "captures the `propose_decision` return status" in body
    assert "does not assume confirm means filed" in body

    # Provenance persists as a free-text Source: file:line line in the rationale.
    assert "Source: <file>:<line>" in body

    # Un-cited candidates surface on a held-back list routed to Step 6b.
    assert "held-back surface" in body
    assert "Step 6b" in body

    # NO_INVENT_RATIONALE: the agent never composes a why.
    assert "does not compose rationale" in body

    # confidence=high only on a literal ADR Status: Accepted.
    assert "Status: Accepted" in body


def test_adopt_body_gates_each_classified_proposal_before_write():
    body = load_adopt_body()

    assert "Present the complete classified proposal to the user" in body
    assert "Earlier `keep` replies select candidates" in body
    assert (
        "A Step 0 `confirm` counts only when the proposal and surfaced overlaps remain unchanged"
        in body
    )
    assert "wait for explicit approval of the exact current proposal" in body
    assert "related decisions and assessment from Step 7 step 1" in body
    assert "rerun `check_decision`" in body


def test_adopt_body_step8_gates_state_write_on_exact_text_approval():
    body = load_adopt_body()
    step8 = body[body.index("## Step 8") : body.index("## Step 9")]

    assert "If none is present, `update_state` is skipped entirely." in step8
    assert "renders the exact composed delta in chat as the final text of its turn" in step8
    assert "explicitly approves that exact text" in step8
    assert "Step 6c inventory counts as present only after the user's `done`" in step8
    assert "it does not approve the state write" in step8
    assert "renders it in full again, and waits for fresh approval" in step8
    assert "writes no state through MCP or `nauro update-state`" in step8
    assert "returns the proposed delta in its final output" in step8
    assert "- State updated: `yes`, `no`, or `proposed, not written`" in body


def test_adopt_body_writes_to_the_store_only_through_nauro_tools():
    body = load_adopt_body()

    assert (
        "The agent writes nothing into the Nauro store folder (under `~/.nauro/projects/`) "
        "except through Nauro tools, over MCP or the `nauro` CLI."
    ) in body
    assert "never into a file in the store folder" in body


def test_ship_task_routes_all_decision_drafts_through_parent_approval():
    body = load_ship_task_body()

    assert "The direct-user Delivery parent is the sole authority carrier." in body
    assert "including messages transported with a user role" in body
    assert "Subagents only draft project-truth writes." in body
    assert "The Delivery parent files the exact approved decision proposal" in body
    assert "never call `propose_decision`, `flag_question`, or `update_state`" in body
    assert (
        "No subagent or coordinator has authority to approve, file, push, or create a PR." in body
    )


def test_ship_task_stops_before_execution_when_plan_decision_is_not_filed():
    body = load_ship_task_body()

    execute = body.index("## 3. Execute")
    dispatch = body.index("Invoke `@nauro-executor`")
    for rule in (
        "A plan-time decision must be filed and confirmed before executor dispatch.",
        "the exact `propose_decision` result reports successful confirmed filing",
        "Failed, ambiguous, or unconfirmed results hold before mutation.",
        "Do not dispatch the executor.",
        "An unchanged retry does not require new approval.",
    ):
        assert body.index(rule) < execute
        assert body.index(rule) < dispatch


def test_ship_task_binds_approvals_to_exact_artifact_revisions():
    body = load_ship_task_body()

    assert "PLAN binds the verified base, complete plan, scope budget, and deferrals." in body
    assert (
        "DECISION binds the complete proposal text and current related-decision assessment." in body
    )
    assert (
        "REVIEW binds the verified base, candidate tree or reviewed diff, and exact reviewed "
        "commit and history metadata." in body
    )
    assert "PUBLICATION binds the reviewed candidate, exact PR title, and exact PR body." in body
    assert "A material change reopens only the affected review and direct-user gate." in body
    assert "An unchanged retry does not." in body
    assert "Coordinator `READY` cannot replace direct user approval." in body
    assert "Coordinator advice cannot authorize execution." in body
    assert (
        "Direct user approval applies only to the unchanged artifact in this Delivery task." in body
    )
    assert (
        "A stale base, candidate, reviewed commit or history metadata, decision text, "
        "related-decision assessment, PR title, or PR body" in body
    )
    assert "A same-tree amend or commit-message change creates a new REVIEW revision." in body


def test_ship_task_creates_the_exact_approved_publication_artifact():
    body = load_ship_task_body()

    assert (
        "gh pr create --title <exact-approved-title> --base <reviewed-base> "
        "--body-file <approved-body-file>" in body
    )
    assert "gh pr create --body-file <file>" not in body


def test_ship_task_returns_complete_handback_on_terminal_outcomes():
    body = load_ship_task_body()

    assert "after PR creation or every terminal blocker" in body
    for field in (
        "Outcome or blocker",
        "Primary invariant",
        "Deferred boundaries",
        "Merge status",
        "Next coordinator action",
        "Next-dependency claim",
    ):
        assert field in body
    assert "coordinator-verification hypothesis" in body
    assert "does not count a PR as merged" in body


def test_ship_task_handback_keeps_store_writes_explicit():
    body = load_ship_task_body()

    assert "Keep the handback conversational" in body
    assert "does not automatically create a `BRIEF:` or `RESUME:` file" in body
    assert "update project state" in body
    assert "flag a question" in body
    assert "file a decision or evidence rider" in body


def test_ship_task_keeps_normal_packets_decision_relevant():
    body = load_ship_task_body()

    assert "routine filenames, counts, hashes, successful commands, gate mechanics" in body
    assert "internal audit record" in body
    assert "complete decision proposal" in body
    assert "exact PR title and full PR body" in body
    for exception in (
        "scope or budget exception",
        "skipped validation",
        "material deviation",
        "unresolved risk",
        "weaker capability fallback",
    ):
        assert exception in body


def test_ship_task_correction_depends_on_progress():
    body = load_ship_task_body()

    assert "Three or more improving rounds can continue." in body
    assert "resolves or materially narrows at least one in-scope finding" in body
    assert "adds no equal-or-worse finding" in body
    assert "Stop on repetition, no progress, scope expansion, architectural change" in body
    assert "Cap at 2 fix iterations" not in body


def test_ship_task_external_review_is_consent_bound_and_advisory():
    body = load_ship_task_body()

    assert "External review is off by default." in body
    assert "explicit per-push consent before diff egress" in body
    assert "advisory and never blocks by itself" in body
    assert "only when its result can change the push choice" in body


def test_program_routing_registry_descriptions():
    loop = SKILL_DESCRIPTIONS["nauro-loop"]
    ship_task = SKILL_DESCRIPTIONS["nauro-ship-task"]

    assert "Delivery and Interview candidates" in loop
    assert "FRAME -> CHOOSE -> START -> ADVISE -> VERIFY -> ADVANCE" in loop
    assert "Human-named work bypasses candidate selection" in loop
    assert "mandatory human selection" in loop
    assert "create, identify, inspect, and message" in loop
    assert "returns one exact launch prompt and stops" in loop
    assert "artifact review is advisory" in loop
    assert "Synchronous non-program Delivery stays outside" in loop
    assert "Ordinary outputs create no automatic store artifacts" in loop
    assert "scheduled ORIENT retains its existing SELECT checkpoint and pointer writes" in loop
    assert "standardized program handback" in ship_task
    assert "PR creation or a terminal blocker" in ship_task


@pytest.mark.parametrize("surface", ["claude_code", "cursor", "codex"])
def test_ship_task_surfaces_decision_drafts_verbatim(surface: str):
    body = load_ship_task_body(surface)
    assert "show the complete proposal exactly as it would be filed" in body
    assert "paste the originating rendered proposal exactly as returned" in body
    assert "without JSON reserialization, abbreviation, pointer, or substitution" in body
    assert "The proposal must be the final text of that turn." in body
    assert "Approval must arrive in a later direct user reply." in body
    assert "exact PR title and full PR body" in body


# --- render_skill produces frontmatter + body ---


def test_render_skill_claude_code_adopt_frontmatter():
    rendered = render_skill("claude_code", "nauro-adopt")
    assert rendered.startswith("---\nname: nauro-adopt\n")
    assert "description:" in rendered.split("\n---\n", 1)[0]
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")
    assert body == load_adopt_body()


def test_render_skill_cursor_adopt_frontmatter():
    rendered = render_skill("cursor", "nauro-adopt")
    fm = rendered.split("\n---\n", 1)[0]
    assert "description:" in fm
    assert "alwaysApply: false" in fm
    assert "name:" not in fm
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")
    assert body == load_adopt_body()


def test_render_skill_claude_code_ship_task_frontmatter():
    rendered = render_skill("claude_code", "nauro-ship-task")
    assert rendered.startswith("---\nname: nauro-ship-task\n")
    assert "description:" in rendered.split("\n---\n", 1)[0]
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")
    assert body == load_ship_task_body()


def test_render_skill_cursor_ship_task_frontmatter():
    rendered = render_skill("cursor", "nauro-ship-task")
    fm = rendered.split("\n---\n", 1)[0]
    assert "description:" in fm
    assert "alwaysApply: false" in fm
    assert "name:" not in fm
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")
    assert "Cursor's native project workflow agents" in fm
    assert body == load_ship_task_body("cursor")
    assert "all four `.cursor/agents/nauro-*.md` files" in body
    assert "native custom-agent definitions" in body
    assert "generic-agent fallback" in body
    assert "Cursor custom agents inherit the parent session's MCP tools" in body
    assert "does not deny MCP write tools" in body
    assert "Subagents must not call Nauro write tools directly or indirectly" in body
    for directive in (
        "Invoke `/nauro-planner`",
        "Invoke `/nauro-executor`",
        "Invoke `/nauro-reviewer`",
        "invoke `/nauro-tech-lead`",
        "## 4. Local review",
        "commits locally",
        "## 8. Push",
        "gh pr create --title",
    ):
        assert directive in body
    for claude_invocation in (
        "Invoke `@nauro-planner`",
        "Invoke `@nauro-executor`",
        "Invoke `@nauro-reviewer`",
        "invoke `@nauro-tech-lead`",
    ):
        assert claude_invocation not in body
    assert body != load_ship_task_body("claude_code")


def test_rendered_claude_ship_task_discloses_allowlist_limitation():
    body = load_ship_task_body("claude_code")

    assert "declared `tools:` allowlists omit direct Nauro write tools as defense in depth" in body
    assert "General shell access retains an indirect Nauro write path." in body
    assert "does not provide structural capability denial" in body


def test_rendered_codex_ship_task_discloses_direct_mcp_and_shell_paths():
    body = load_ship_task_body("codex")

    assert "does not carry the Claude `tools:` allowlists" in body
    assert "emit `mcp_servers` restrictions" in body
    assert "Codex can retain direct Nauro MCP write tools and a general shell write path." in body
    assert "draft-only boundary is the explicit no-write instruction" in body
    assert "does not provide structural capability denial" in body


def test_render_skill_codex_ship_task_requires_approved_dispatch_fallback():
    rendered = render_skill("codex", "nauro-ship-task")
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")

    assert body == load_ship_task_body("codex")
    assert "Codex dispatch capability check" in body
    assert "A `task_name` field labels a generic task" in body
    assert "Use the instruction-level Codex fallback for this run?" in body
    assert "Do not plan, edit, file a decision, commit, or push" in body
    assert "Record that the instruction-level fallback was used" in body
    assert "Codex can retain direct Nauro MCP write tools and a general shell write path." in body
    assert body != load_ship_task_body("claude_code")


def test_render_skill_claude_code_context_frontmatter():
    rendered = render_skill("claude_code", "nauro-context")
    assert rendered.startswith("---\nname: nauro-context\n")
    assert "description:" in rendered.split("\n---\n", 1)[0]
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")
    assert body == load_context_body()


def test_render_skill_cursor_context_frontmatter():
    rendered = render_skill("cursor", "nauro-context")
    fm = rendered.split("\n---\n", 1)[0]
    assert "description:" in fm
    assert "alwaysApply: false" in fm
    assert "name:" not in fm
    body = rendered.split("\n---\n", 1)[1].lstrip("\n")
    assert body == load_context_body()


def test_render_skill_unknown_surface_raises():
    with pytest.raises(ValueError):
        render_skill("emacs", "nauro-adopt")


def test_render_skill_unknown_skill_raises():
    with pytest.raises(ValueError):
        render_skill("claude_code", "made-up")


# --- Per-surface dogfood files match render_skill() byte-for-byte ---

DOGFOOD_FILES = [
    # (path_relative_to_repo_root, surface, skill_name)
    (".claude/skills/nauro-adopt/SKILL.md", "claude_code", "nauro-adopt"),
    (".cursor/rules/nauro-adopt.mdc", "cursor", "nauro-adopt"),
    (".agents/skills/nauro-adopt/SKILL.md", "codex", "nauro-adopt"),
    (".claude/skills/nauro-ship-task/SKILL.md", "claude_code", "nauro-ship-task"),
    (".cursor/rules/nauro-ship-task.mdc", "cursor", "nauro-ship-task"),
    (".agents/skills/nauro-ship-task/SKILL.md", "codex", "nauro-ship-task"),
    (".claude/skills/nauro-context/SKILL.md", "claude_code", "nauro-context"),
    (".cursor/rules/nauro-context.mdc", "cursor", "nauro-context"),
    (".agents/skills/nauro-context/SKILL.md", "codex", "nauro-context"),
    (".claude/skills/nauro-loop/SKILL.md", "claude_code", "nauro-loop"),
    (".cursor/rules/nauro-loop.mdc", "cursor", "nauro-loop"),
    (".agents/skills/nauro-loop/SKILL.md", "codex", "nauro-loop"),
    (".claude/skills/nauro-interview/SKILL.md", "claude_code", "nauro-interview"),
    (".cursor/rules/nauro-interview.mdc", "cursor", "nauro-interview"),
    (".agents/skills/nauro-interview/SKILL.md", "codex", "nauro-interview"),
]


@pytest.mark.parametrize("rel_path,surface,skill_name", DOGFOOD_FILES)
def test_dogfood_file_matches_render_skill(rel_path: str, surface: str, skill_name: str):
    file_path = REPO_ROOT / rel_path
    assert file_path.is_file(), f"missing dogfood file: {file_path}"
    actual = file_path.read_text(encoding="utf-8")
    expected = render_skill(surface, skill_name)
    assert actual == expected, (
        f"{rel_path} has drifted from render_skill({surface!r}, {skill_name!r}). "
        "Edit the source under packages/nauro/src/nauro/skills/, then re-render this "
        'copy from the repository root with: python -c "from pathlib import Path; '
        f"from nauro.skills import render_skill; Path({rel_path!r}).write_text("
        f"render_skill({surface!r}, {skill_name!r}), encoding='utf-8')\""
    )


def test_docs_adopt_prompt_contains_canonical_body():
    """``docs/adopt-prompt.md`` may have a small intro paragraph; canonical body must be present."""
    content = load_docs_adopt_prompt()
    assert load_adopt_body() in content, (
        "docs/adopt-prompt.md does not contain load_adopt_body() — re-append "
        "or update the intro to keep the canonical body in sync."
    )


# --- Retired phrases must not reappear in skill / docs surfaces ---
#
# Each entry pairs a retired phrase with the reason it was retired, scanned
# across every surface in ``SKILL_SURFACES``; dogfood files inherit via the
# byte-equality test.

RETIRED_PHRASES = [
    ("LLM-based", "Tier 3 LLM validation was removed"),
    ("Tier 3", "Tier 3 LLM validation was removed"),
    ("nauro extract", "the extract command was retired"),
    ("[extraction]", "the [extraction] extra was retired"),
    ("Anthropic SDK", "Anthropic SDK was dropped as runtime dep"),
    ("Python 3.11+", "the Python floor was lowered to 3.10"),
    (
        "propose_decision(title, rationale, rejected,",
        "propose_decision became operation-aware; rejected/confidence are no longer positional",
    ),
    (
        "bracketed-prompt placeholders in `project.md` / `stack.md` / `state_current.md`",
        "bracket-prompt scaffolding was removed from state_current.md",
    ),
    (
        "The agent does not read source code, tests, IaC templates, or git history during adopt",
        "the docs-only stance was reversed — code is evidence on filesystem-capable surfaces",
    ),
    (
        "Step 5a — Clear decisions",
        "renamed to Step 6a — Documented decisions",
    ),
    (
        "Step 5b — Boundary candidates",
        "split into Step 6b (code-evidenced) + Step 6c (stack inventory)",
    ),
    (
        "confirm_decision",
        "confirm_decision was removed; propose_decision is now a single-call commit",
    ),
    (
        'gh pr create --body "',
        "inline PR bodies break on quote characters; the chain writes the body to a file",
    ),
    (
        "`mcp-server` consumes from `nauro-core`",
        "the always-gate triggers were generalized; the body must not name this project's repos",
    ),
    (
        "`v1` of every mode targets",
        "the internal roadmap label was removed; the body leads with the local-store mechanism",
    ),
]


@pytest.mark.parametrize("surface_name,loader", list(SKILL_SURFACES.items()))
@pytest.mark.parametrize("phrase,reason", RETIRED_PHRASES)
def test_skill_surface_has_no_retired_phrases(
    surface_name: str, loader, phrase: str, reason: str
) -> None:
    content = loader()
    assert phrase not in content, f"retired phrase {phrase!r} found in {surface_name}: {reason}"


# --- Cross-step reference integrity (adopt_body.md only) ---
#
# The adopt body has 15+ prose references like "Step 6a" and "Step 7 step 3".
# Renumbering a heading would silently rot every cross-ref. Guard by
# asserting every ``Step N[a-c]?`` ref resolves to an actual heading.


def _extract_step_id(text: str, start: int) -> str | None:
    """Read digits + optional ``a``/``b``/``c`` at ``start``; ``None`` if no digit."""
    i = start
    while i < len(text) and text[i].isdigit():
        i += 1
    if i == start:
        return None
    if i < len(text) and text[i] in "abc":
        i += 1
    return text[start:i]


def _iter_step_refs(text: str) -> Iterator[str]:
    """Yield each ``Step N[a-c]?`` mention found in prose."""
    needle = "Step "
    pos = 0
    while True:
        idx = text.find(needle, pos)
        if idx < 0:
            return
        step_id = _extract_step_id(text, idx + len(needle))
        if step_id:
            yield step_id
        pos = idx + len(needle)


def _iter_step_headings(text: str) -> Iterator[str]:
    """Yield each step id from headings like ``## Step N — Title``."""
    for line in text.splitlines():
        stripped = line.lstrip("#").lstrip()
        if not stripped.startswith("Step "):
            continue
        step_id = _extract_step_id(stripped, len("Step "))
        if step_id:
            yield step_id


def test_adopt_body_step_references_resolve_to_headings():
    body = load_adopt_body()
    refs = set(_iter_step_refs(body))
    headings = set(_iter_step_headings(body))
    missing = refs - headings
    assert not missing, (
        f"adopt_body.md has Step references without matching headings: "
        f"{sorted(missing)}; headings present: {sorted(headings)}"
    )
