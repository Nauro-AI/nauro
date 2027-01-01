"""Regression tests for AGENTS.md ``## Skills`` + ``# Manual`` preservation across regen.

Both sections are preserved verbatim across ``nauro sync`` regeneration; the
order in which they appear in the source AGENTS.md is preserved too.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from nauro.templates.agents_md import (
    generate_agents_md,
    parse_preserved_sections,
    remove_generated_agents_md,
)

PROJECT = "testproj"
PAYLOAD = "L0 PAYLOAD"


def _full_agents_md(
    *, skills: str | None = None, manual: str | None = None, skills_first: bool = True
) -> str:
    """Build a synthetic AGENTS.md covering the four parse cases."""
    order = None
    if skills is not None and manual is not None:
        order = ["skills", "manual"] if skills_first else ["manual", "skills"]
    return generate_agents_md(
        PROJECT,
        PAYLOAD,
        manual_section=manual,
        skills_section=skills,
        section_order=order,
    )


def test_regen_preserves_only_manual_section_existing_case(tmp_path: Path):
    """AGENTS.md with only `# Manual` content keeps preserving as before."""
    agents_md = tmp_path / "AGENTS.md"
    initial = generate_agents_md(PROJECT, "v1 payload", manual_section="Use Conventional Commits.")
    agents_md.write_text(initial)

    parsed = parse_preserved_sections(agents_md)
    assert parsed.skills is None
    assert parsed.manual == "Use Conventional Commits."
    assert parsed.order == ["manual"]

    regenerated = generate_agents_md(
        PROJECT,
        "v2 payload",
        manual_section=parsed.manual,
        skills_section=parsed.skills,
        section_order=parsed.order,
    )
    assert "v2 payload" in regenerated
    assert "Use Conventional Commits." in regenerated
    # No `## Skills` block emitted when skills_section is None.
    assert "## Skills" not in regenerated


def test_regen_preserves_only_skills_section_new_case(tmp_path: Path):
    agents_md = tmp_path / "AGENTS.md"
    initial = _full_agents_md(skills="Use `/nauro-adopt` to seed context.", manual=None)
    agents_md.write_text(initial)

    parsed = parse_preserved_sections(agents_md)
    assert parsed.skills == "Use `/nauro-adopt` to seed context."
    assert parsed.manual is None
    assert parsed.order == ["skills"]


def test_regen_preserves_both_sections_skills_first(tmp_path: Path):
    agents_md = tmp_path / "AGENTS.md"
    initial = _full_agents_md(
        skills="The /nauro-adopt skill seeds context.",
        manual="Use Conventional Commits.",
        skills_first=True,
    )
    agents_md.write_text(initial)

    parsed = parse_preserved_sections(agents_md)
    assert parsed.skills == "The /nauro-adopt skill seeds context."
    assert parsed.manual == "Use Conventional Commits."
    assert parsed.order == ["skills", "manual"]

    regenerated = generate_agents_md(
        PROJECT,
        "fresh payload",
        manual_section=parsed.manual,
        skills_section=parsed.skills,
        section_order=parsed.order,
    )
    skills_pos = regenerated.find("## Skills")
    manual_pos = regenerated.find("# Manual")
    assert skills_pos != -1
    assert manual_pos != -1
    assert skills_pos < manual_pos


def test_regen_preserves_both_sections_manual_first(tmp_path: Path):
    """If the user had `# Manual` before `## Skills`, regen keeps that order."""
    agents_md = tmp_path / "AGENTS.md"
    initial = _full_agents_md(
        skills="Skill block.",
        manual="Manual block.",
        skills_first=False,
    )
    agents_md.write_text(initial)

    parsed = parse_preserved_sections(agents_md)
    assert parsed.order == ["manual", "skills"]

    regenerated = generate_agents_md(
        PROJECT,
        "fresh payload",
        manual_section=parsed.manual,
        skills_section=parsed.skills,
        section_order=parsed.order,
    )
    skills_pos = regenerated.find("## Skills")
    manual_pos = regenerated.find("# Manual")
    assert manual_pos < skills_pos


def test_regen_with_neither_section_writes_fresh(tmp_path: Path):
    agents_md = tmp_path / "AGENTS.md"
    agents_md.write_text("# AGENTS.md\n\nSome other content with no Manual or Skills marker.\n")

    parsed = parse_preserved_sections(agents_md)
    assert parsed.skills is None
    assert parsed.manual is None
    assert parsed.order == []

    regenerated = generate_agents_md(PROJECT, "payload")
    # Default order emits `# Manual` (empty) but no `## Skills`.
    assert "# Manual" in regenerated
    assert "## Skills" not in regenerated


def test_regen_strips_stale_attribution_footer_from_manual_section(tmp_path: Path):
    """Regression: a legacy ``nauro.dev`` attribution footer that ended up
    embedded under ``# Manual`` (because the parser's footer marker was tied
    to the current canonical URL) must not survive regen.

    Before the fix, the parser preserved the stale ``nauro.dev`` footer as
    user content and the regenerator appended a fresh ``nauro.ai`` footer
    below it, producing a duplicate attribution at every sync.
    """
    stale = "*Generated by [Nauro](https://nauro.dev) — project context every connected AI agent inherits.*"  # noqa: E501
    current = (
        "*Generated by [Nauro](https://nauro.ai) from human-ratified project "
        "judgment shared with every connected AI agent.*"
    )
    agents_md = tmp_path / "AGENTS.md"
    agents_md.write_text(
        f"# AGENTS.md\n\n## Project: testproj\n\nL0\n\n# Manual\n\n---\n{stale}\n\n---\n{current}\n"
    )

    parsed = parse_preserved_sections(agents_md)
    assert parsed.manual is None
    assert parsed.skills is None

    regenerated = generate_agents_md(
        PROJECT,
        PAYLOAD,
        manual_section=parsed.manual,
        skills_section=parsed.skills,
        section_order=parsed.order or None,
    )
    assert regenerated.count("*Generated by [Nauro](") == 1
    assert "nauro.dev" not in regenerated


def test_regen_preserves_user_manual_above_stale_footer(tmp_path: Path):
    """User-authored manual content above a stale attribution footer must
    survive; only the auto-generated footer line is dropped."""
    stale = "*Generated by [Nauro](https://nauro.dev) — project context every connected AI agent inherits.*"  # noqa: E501
    agents_md = tmp_path / "AGENTS.md"
    agents_md.write_text(
        "# AGENTS.md\n\n"
        "## Project: testproj\n\nL0\n\n"
        "# Manual\n\n"
        f"Use Conventional Commits.\n\n---\n{stale}\n"
    )

    parsed = parse_preserved_sections(agents_md)
    assert parsed.manual == "Use Conventional Commits."

    regenerated = generate_agents_md(
        PROJECT,
        PAYLOAD,
        manual_section=parsed.manual,
        skills_section=parsed.skills,
        section_order=parsed.order or None,
    )
    assert regenerated.count("*Generated by [Nauro](") == 1
    assert "Use Conventional Commits." in regenerated


def test_regen_round_trip_preserves_user_edits_in_skills(tmp_path: Path):
    """User-edited `## Skills` content survives a regen cycle byte-for-byte."""
    agents_md = tmp_path / "AGENTS.md"
    skills_text = "Custom skill notes.\n\n- Bullet one\n- Bullet two"

    initial = generate_agents_md(
        PROJECT,
        "v1",
        skills_section=skills_text,
        manual_section="Manual.",
    )
    agents_md.write_text(initial)

    parsed_v1 = parse_preserved_sections(agents_md)
    regenerated = generate_agents_md(
        PROJECT,
        "v2",
        skills_section=parsed_v1.skills,
        manual_section=parsed_v1.manual,
        section_order=parsed_v1.order,
    )
    agents_md.write_text(regenerated)

    parsed_v2 = parse_preserved_sections(agents_md)
    assert parsed_v2.skills == parsed_v1.skills == skills_text
    assert parsed_v2.manual == parsed_v1.manual == "Manual."


@pytest.mark.parametrize("ending", [" ---", " -----", "\n---", "\n-----"])
def test_regen_preserves_trailing_hyphens_in_both_sections(tmp_path: Path, ending: str):
    agents_md = tmp_path / "AGENTS.md"
    manual = f"Manual notes{ending}"
    skills = f"Skill notes{ending}"
    agents_md.write_text(_full_agents_md(manual=manual, skills=skills))

    parsed = parse_preserved_sections(agents_md)
    regenerated = generate_agents_md(
        PROJECT,
        "fresh payload",
        manual_section=parsed.manual,
        skills_section=parsed.skills,
        section_order=parsed.order,
    )
    agents_md.write_text(regenerated)

    reparsed = parse_preserved_sections(agents_md)
    assert reparsed.manual == parsed.manual == manual
    assert reparsed.skills == parsed.skills == skills


def test_manual_excludes_separator_when_attribution_is_missing(tmp_path: Path):
    agents_md = tmp_path / "AGENTS.md"
    agents_md.write_text("# Manual\n\nNotes\n\n---\n")

    assert parse_preserved_sections(agents_md).manual == "Notes"


def test_manual_excludes_indented_footer_separator(tmp_path: Path):
    agents_md = tmp_path / "AGENTS.md"
    initial = _full_agents_md(manual="Notes")
    agents_md.write_text(initial.replace("\n---\n", "\n  ---  \n"))

    assert parse_preserved_sections(agents_md).manual == "Notes"


STORE_HEADERS = [
    "## Skills",
    "# Manual",
    "## Skills\n\nmore\n\n# Manual",
    "## Nauro MCP Tools\n\nmore\n\n## Skills",
]


def _regenerate(agents_md: Path, payload: str) -> str:
    """Rewrite ``agents_md`` from ``payload`` and the sections parsed out of it."""
    parsed = parse_preserved_sections(agents_md)
    content = generate_agents_md(
        PROJECT,
        payload,
        manual_section=parsed.manual,
        skills_section=parsed.skills,
        section_order=parsed.order or None,
    )
    agents_md.write_text(content, encoding="utf-8")
    return content


@pytest.mark.parametrize("header", STORE_HEADERS)
@pytest.mark.parametrize("manual", [None, "Use Conventional Commits."])
@pytest.mark.parametrize("skills", [None, "Skill notes."])
def test_store_text_with_a_section_header_is_not_preserved(
    tmp_path: Path, header: str, manual: str | None, skills: str | None
):
    agents_md = tmp_path / "AGENTS.md"
    payload = f"Before.\n\n{header}\n\nSTORE TEXT"
    agents_md.write_text(
        generate_agents_md(PROJECT, payload, manual_section=manual, skills_section=skills),
        encoding="utf-8",
    )

    for version in range(3):
        content = _regenerate(agents_md, f"{payload} {version}")
        parsed = parse_preserved_sections(agents_md)
        assert (parsed.manual, parsed.skills) == (manual, skills)
        assert content.count("STORE TEXT") == 1
        assert content.count("## Nauro store for this repo") == 1


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_project_text_headers_change_only_by_their_closing_marks(newline: str):
    payload = newline.join(["Before.", "## Skills", "x", "# Manual", "## Skills notes", "# Manual"])

    content = generate_agents_md(PROJECT, payload)

    expected = ["Before.", "## Skills ##", "x", "# Manual #", "## Skills notes", "# Manual #"]
    assert newline.join(expected) in content


@pytest.mark.parametrize("separator", ["\u2028", "\x0b", "\x0c", "\x85"])
def test_header_after_a_character_that_ends_no_line_is_unchanged(separator: str):
    payload = f"Before.{separator}## Skills\nAfter."

    assert payload in generate_agents_md(PROJECT, payload)


def test_project_text_without_a_section_header_is_embedded_unchanged():
    payload = (
        "## Skills matrix\n\n### Skills\n\n ## Skills\n\n# Manual: setup\n\n## Nauro MCP Tools\n"
    )

    assert f"## Project: {PROJECT}\n\n{payload}\n" in generate_agents_md(PROJECT, payload)


@pytest.mark.parametrize("header", ["## Skills", "# Manual"])
@pytest.mark.parametrize(
    "anchor", ["## Project: testproj", "## Nauro store for this repo", "## Nauro MCP Tools"]
)
def test_user_section_above_the_generated_end_survives(tmp_path: Path, header: str, anchor: str):
    agents_md = tmp_path / "AGENTS.md"
    content = generate_agents_md(PROJECT, PAYLOAD)
    agents_md.write_text(
        content.replace(f"{anchor}\n", f"{header}\n\nUSER RULE\n\n{anchor}\n"), encoding="utf-8"
    )

    sizes = {len(_regenerate(agents_md, PAYLOAD)) for _ in range(3)}

    assert agents_md.read_text(encoding="utf-8").count("USER RULE") == 1
    assert len(sizes) == 1


def test_notes_quoting_the_tools_heading_survive_without_the_tools_section(tmp_path: Path):
    agents_md = tmp_path / "AGENTS.md"
    notes = "First note.\n\n## Nauro MCP Tools\n\nLast note."
    content = _full_agents_md(manual=notes)
    tools, manual = content.index("## Nauro MCP Tools"), content.index("# Manual")
    agents_md.write_text(content[:tools] + content[manual:], encoding="utf-8")

    _regenerate(agents_md, "fresh payload")

    assert parse_preserved_sections(agents_md).manual == notes


def test_file_written_with_an_open_header_stops_growing(tmp_path: Path):
    agents_md = tmp_path / "AGENTS.md"
    payload = "Before.\n\n## Skills\n\nSTORE TEXT"
    agents_md.write_text(
        generate_agents_md(PROJECT, payload).replace("## Skills ##", "## Skills"), encoding="utf-8"
    )

    sizes = {len(_regenerate(agents_md, payload)) for _ in range(3)}

    assert len(sizes) == 1


@pytest.mark.parametrize("header", STORE_HEADERS)
def test_removal_drops_store_text_with_a_section_header(tmp_path: Path, header: str):
    agents_md = tmp_path / "AGENTS.md"
    payload = f"Before.\n\n{header}\n\nSTORE TEXT"
    agents_md.write_text(generate_agents_md(PROJECT, payload), encoding="utf-8")

    remove_generated_agents_md(tmp_path)

    assert not agents_md.exists()


@pytest.mark.parametrize("header", STORE_HEADERS)
def test_removal_keeps_only_user_notes(tmp_path: Path, header: str):
    agents_md = tmp_path / "AGENTS.md"
    payload = f"Before.\n\n{header}\n\nSTORE TEXT"
    agents_md.write_text(
        generate_agents_md(PROJECT, payload, manual_section="My notes."), encoding="utf-8"
    )

    remove_generated_agents_md(tmp_path)

    assert agents_md.read_text(encoding="utf-8") == "# Manual\n\nMy notes.\n"
