"""Semantic guards for repository and package distribution copy."""

from __future__ import annotations

import json
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


ROOT = Path(__file__).resolve().parents[3]

TAGLINE = "Decision system for software built with AI"

SUPPORT_LINE = "Keep your project's direction in human hands as agents do more of the work."

FIT_BOUNDARY = (
    "If a small repo plus a reliable AGENTS.md or CLAUDE.md keeps agents oriented, "
    "Nauro may be more than you need."
)

COMPACT_DESCRIPTION = f"{TAGLINE}. {SUPPORT_LINE}"

README_PATHS = ("README.md", "packages/nauro/README.md")

BUNDLED_SKILL_NAMES = (
    "nauro-adopt",
    "nauro-ship-task",
    "nauro-context",
    "nauro-loop",
    "nauro-interview",
)

PUBLIC_COPY_PATHS = (
    *README_PATHS,
    "packages/nauro/pyproject.toml",
    "server.json",
    "packages/nauro/src/nauro/cli/main.py",
)


def test_root_readme_stays_within_first_use_scope() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert 400 <= len(readme.split()) <= 600
    assert "uv tool install nauro" in readme
    assert "nauro init --demo" in readme
    assert readme.index("## See it in practice") < readme.index("## Try the demo (optional)")
    assert readme.index("## Try the demo (optional)") < readme.index("Pennykeep")
    assert "nauro adopt" in readme
    assert "/nauro-adopt" in readme


def test_calendar_demo_is_separate_from_the_agent_guide():
    from nauro.cli.main import AGENT_GUIDE

    question = (
        "Can we simplify reporting by having everyone's budget reset on the first of each month?"
    )
    for relative in README_PATHS:
        readme = (ROOT / relative).read_text(encoding="utf-8")
        assert f"> {question}" in readme, relative
        assert f'nauro check-decision "{question}" --format text' in readme, relative
    guide = AGENT_GUIDE.read_text(encoding="utf-8")
    assert question not in guide
    for answer in ("payday", "pay-cycle", "calendar-month budget periods", "rent cleared"):
        assert answer not in guide.lower()
    assert "Envelope budgeting method" in guide


def test_readmes_offer_the_bundled_guides_optional_instruction():
    from nauro.cli.main import AGENT_GUIDE

    guide = AGENT_GUIDE.read_text(encoding="utf-8")
    snippet = next(line for line in guide.splitlines() if line.startswith("> Before recommending"))
    assert "read the relevant decisions in full" in snippet
    assert "nauro --help" in snippet
    for relative in README_PATHS:
        instructions = (
            (ROOT / relative)
            .read_text(encoding="utf-8")
            .split("### Already maintain your own instructions?", 1)[1]
        )
        for required in (snippet, "`AGENTS.md`", "`CLAUDE.md`", "`nauro sync`", "`# Manual`"):
            assert required in instructions, relative


def test_readmes_carry_tagline_support_line_and_fit_boundary() -> None:
    for relative in README_PATHS:
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert TAGLINE in text, relative
        assert "[nauro.ai](https://nauro.ai)" in text, relative
        assert SUPPORT_LINE in text, relative
        assert FIT_BOUNDARY in text, relative


def test_readmes_carry_cursor_and_skill_onboarding_contract() -> None:
    for relative in README_PATHS:
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "@nauro-adopt" in text, relative
        assert "nauro adopt --with-skills --with-subagents" in text, relative
        assert "/nauro-adopt" in text, relative
        assert "$nauro-adopt" in text, relative
        if relative == "README.md":
            assert "https://nauro.ai/docs/agents-and-skills" in text
            assert "https://nauro.ai/docs/quickstart" in text
            continue
        assert "https://nauro.ai/docs/mcp" in text, relative
        assert "https://nauro.ai/docs/quickstart" in text, relative
        assert "#readme" not in text, relative
        assert "nauro setup cursor" in text, relative
        assert ".cursor/mcp.json" in text, relative
        assert "cursor.com/agents" in text, relative
        assert ".cursor/agents/nauro-*.md" in text, relative
        assert "`nauro-loop` Program Delivery stays on hold" in text, relative
        for skill_name in BUNDLED_SKILL_NAMES:
            assert skill_name in text, (relative, skill_name)


def test_compact_description_contract_across_distribution_surfaces() -> None:
    pyproject = tomllib.loads((ROOT / "packages/nauro/pyproject.toml").read_text(encoding="utf-8"))
    server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    assert pyproject["project"]["description"] == COMPACT_DESCRIPTION
    assert pyproject["project"]["urls"]["Homepage"] == "https://nauro.ai"
    assert pyproject["project"]["urls"]["Documentation"] == "https://nauro.ai/docs"
    assert pyproject["project"]["urls"]["Repository"] == "https://github.com/nauro-ai/nauro"

    from nauro.cli.main import app

    assert app.info.help is not None
    assert app.info.help.startswith(COMPACT_DESCRIPTION)
    assert server["title"] == "Nauro"
    assert server["description"] == TAGLINE
    assert len(server["description"]) <= 100
    assert {
        surface
        for surface, description in {
            "pypi": pyproject["project"]["description"],
            "cli": app.info.help,
            "mcp_registry": server["description"],
        }.items()
        if description != COMPACT_DESCRIPTION
    } == {"mcp_registry"}


def test_public_copy_uses_us_judgment_spelling() -> None:
    for relative in PUBLIC_COPY_PATHS:
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "judgement" not in text.lower(), relative


def test_contributor_catalogs_describe_retrieval_without_judgment() -> None:
    for relative in ("CLAUDE.md", "packages/nauro/CLAUDE.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "surface related decisions without writing" in text
        assert "check for conflicts without writing" not in text


def test_cursor_migration_guidance_preserves_order_and_ownership() -> None:
    root = (ROOT / "README.md").read_text()
    text = (ROOT / "packages/nauro/README.md").read_text()
    for copy in (root, text):
        assert "working durable absolute Nauro executable" in copy
        assert "Claude/Codex retain their existing fallback behavior" in copy
    assert "packages/nauro/README.md#cursor-migration" in root
    guidance = text.split("### Cursor migration", 1)[1]
    assert guidance.index("global configuration was written or already correct") < guidance.index(
        "Before either remedy"
    )
    assert guidance.index("Before either remedy") < guidance.index("git rm --cached")
    for required in (
        "only `type`, `command`, and `args` fields",
        "`type` absent or `stdio`",
        'exactly `["serve", "--stdio"]`',
        "Preserve custom, hosted/HTTP, additional-field, and uncertain entries",
        "from the affected repository root",
        "keeps the working copy",
        "Keep the file tracked",
        "only the confirmed installer-owned `mcpServers.nauro` entry",
        "Commit that tracking change",
        "Commit that targeted edit",
    ):
        assert required in guidance
