"""Semantic guards for repository and package distribution copy."""

from __future__ import annotations

import json
import shlex
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

TAGLINE = "Help coding agents build what you decided"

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

PACKAGE_GUIDE = "packages/nauro/README.md"

QA_GUIDE = "docs/qa-check.md"

QA_TASKS = ("optional-look-up-a-decision", "verify-a-fix", "add-a-regression-test")

QA_REQUEST = (
    "QA this branch against main. Find what could have broken, test it, and show me the evidence."
)

REPOSITORY_URL = "https://github.com/Nauro-AI/nauro/blob/main/"

PUBLIC_COPY_PATHS = (
    *README_PATHS,
    "packages/nauro/pyproject.toml",
    "server.json",
    "packages/nauro/src/nauro/cli/main.py",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _lines_outside_code(markdown: str) -> list[str]:
    """Return the lines that are not in a fenced or indented code block."""
    lines: list[str] = []
    fenced = False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and not line.startswith("    "):
            lines.append(line)
    return lines


def _headings(relative: str) -> list[tuple[int, str]]:
    headings: list[tuple[int, str]] = []
    for line in _lines_outside_code(_read(relative)):
        if line.startswith("#"):
            marks, _, text = line.partition(" ")
            headings.append((len(marks), text))
    return headings


def _anchor(heading: str) -> str:
    kept = "".join(char for char in heading.lower() if char.isalnum() or char in " -_")
    return kept.replace(" ", "-")


def _section(relative: str, anchor: str) -> str:
    """Return the body a link to ``anchor`` opens, up to the next heading of its level or above."""
    headings = _headings(relative)
    start = [_anchor(text) for _, text in headings].index(anchor)
    level, title = headings[start]
    body = _read(relative).split(f"\n{'#' * level} {title}\n", 1)[1]
    for next_level, next_title in headings[start + 1 :]:
        if next_level <= level:
            return body.split(f"\n{'#' * next_level} {next_title}\n", 1)[0]
    return body


def _links(markdown: str) -> list[tuple[str, str]]:
    """Return each inline link's label and target, and fail on a link that would not render."""
    links: list[tuple[str, str]] = []
    for line in _lines_outside_code(markdown):
        parts = "`".join(line.split("`")[::2]).split("](")
        for before, after in zip(parts, parts[1:], strict=False):
            lead, opening, label = before.rpartition("[")
            target, closing, _ = after.partition(")")
            assert opening and not lead.endswith(("!", "\\")), line
            assert label.strip() and "]" not in label, line
            assert closing and target and " " not in target, line
            links.append((label, target))
    return links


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


def test_readmes_warn_what_the_demo_reuses_before_it_runs() -> None:
    for relative in README_PATHS:
        warning, command, _ = _section(relative, "try-the-demo-optional").partition(
            "nauro init --demo"
        )
        assert command, relative
        for required in (
            "Even in a new directory, Nauro reuses the first project it finds named "
            "`demo-project`.",
            "overwrites sample files and the first snapshot",
            "Added decisions remain and can change search results",
        ):
            assert required in warning, (relative, required)
    package = _section(PACKAGE_GUIDE, "try-the-demo-optional")
    assert "In a fresh demo, the first command finds **Pay-cycle budget periods**" in package


def test_readme_links_resolve_to_files_and_headings() -> None:
    for relative in README_PATHS:
        for _, target in _links(_read(relative)):
            if target.startswith(REPOSITORY_URL):
                path, _, anchor = target.removeprefix(REPOSITORY_URL).partition("#")
            elif "://" in target:
                continue
            else:
                path, _, anchor = target.partition("#")
                # PyPI renders the package guide without the rest of the repository.
                assert relative == "README.md" or not path, (relative, target)
                path = path or relative
            assert (ROOT / path).is_file(), (relative, target)
            if anchor:
                assert anchor in [_anchor(text) for _, text in _headings(path)], (relative, target)


def test_root_links_reach_the_package_guidance() -> None:
    links = _links(_read("README.md"))
    for label, anchor, required in (
        (
            "PowerShell instructions",
            "demo-in-powershell",
            ("```powershell", "New-Item", "nauro init --demo"),
        ),
        (
            "Setup details",
            "use-it-on-your-repo",
            ("nauro adopt", "nauro setup all", "nauro setup cursor"),
        ),
        (
            "Custom instructions",
            "already-maintain-your-own-instructions",
            ("`AGENTS.md`", "`CLAUDE.md`"),
        ),
        ("Cursor migration", "cursor-migration", ("nauro setup cursor", "~/.cursor/mcp.json")),
        (
            "Upgrade Nauro",
            "test-a-branch-with-qa-check",
            ("nauro setup all --with-skills", "nauro status"),
        ),
    ):
        assert (label, f"{PACKAGE_GUIDE}#{anchor}") in links, anchor
        section = _section(PACKAGE_GUIDE, anchor)
        for text in required:
            assert text in section, (anchor, text)


def test_package_guide_offers_the_bundled_guides_optional_instruction():
    from nauro.cli.main import AGENT_GUIDE

    guide = AGENT_GUIDE.read_text(encoding="utf-8")
    snippet = next(line for line in guide.splitlines() if line.startswith("> Before recommending"))
    assert "read the relevant decisions in full" in snippet
    assert "nauro --help" in snippet
    instructions = _section(PACKAGE_GUIDE, "already-maintain-your-own-instructions")
    assert snippet in instructions.splitlines()
    for required in (
        "Use `AGENTS.md` for Codex",
        "put the line in `CLAUDE.md` unless that file already imports `@AGENTS.md`",
        "put custom rules under `# Manual`",
        "`nauro sync` leaves hand-written `AGENTS.md` files alone",
        "Earlier versions can overwrite them",
    ):
        assert required in instructions, required


def test_root_readme_says_how_sync_treats_custom_instructions() -> None:
    adoption = _section("README.md", "use-it-on-your-repo")
    assert "`nauro sync` preserves hand-written `AGENTS.md` files" in adoption
    assert "custom rules under `# Manual` in generated files" in adoption


def test_readmes_explain_how_to_get_and_ask_for_the_qa_check() -> None:
    package_anchor = "test-a-branch-with-qa-check"
    root = _section("README.md", "test-a-branch-experimental")
    package = _section(PACKAGE_GUIDE, package_anchor)
    for label in ("Upgrade Nauro", "Troubleshoot partial installs"):
        assert (label, f"{PACKAGE_GUIDE}#{package_anchor}") in _links(root), label
    assert "check `nauro status` for `Claude 6/6`" in root
    assert "nauro setup all --with-skills\nnauro status\n" in package
    for relative, section, base, ask, install in (
        ("README.md", root, "", "QA guide", "Install without a Nauro project"),
        (
            PACKAGE_GUIDE,
            package,
            REPOSITORY_URL,
            "Read the guide",
            "install the skill without a Nauro project",
        ),
    ):
        links = _links(section)
        assert (ask, f"{base}docs/qa-check.md#ask") in links, relative
        assert (install, f"{base}docs/qa-check.md#install-the-skill") in links, relative
        for required in (
            "nauro setup all --with-skills",
            "`Claude 6/6` or `Codex 6/6`",
            f"/qa-check {QA_REQUEST}",
            "`$qa-check`",
            "explicitly approve the plan",
            "Commands run with your permissions",
        ):
            assert required in section, (relative, required)
    assert "older than 1.24.0" in package
    for marker, fragments in {
        "`nauro --version`": (
            "shipped with 1.24.0 can compare two commits",
            "If you use 1.24.0",
            "look up a decision",
            "verify a fix",
            "draft a regression test",
            "upgrade to 1.25.0 or newer",
        ),
        "skip to `nauro status`": (
            "install the optional skills",
            "refresh them after an upgrade",
            "Upgrading `nauro` alone does not update installed skills",
        ),
        "From 1.24.0, look for": ("full count does not tell you which version of the skill",),
    }.items():
        (paragraph,) = [line for line in package.splitlines() if marker in line]
        for fragment in fragments:
            assert fragment in paragraph, (marker, fragment)
    assert "uv tool upgrade nauro" in package
    assert "uv tool upgrade --python 3.11 nauro" in package
    assert "Nauro leaves manual and edited copies of `qa-check` alone" in package
    assert "outside every skills directory" in package


def test_readmes_keep_the_qa_check_within_what_it_does() -> None:
    root = _section("README.md", "test-a-branch-experimental")
    package = _section(PACKAGE_GUIDE, "test-a-branch-with-qa-check")
    assert "`qa-check` doesn't retrieve decisions automatically" in root
    assert "The skill doesn't retrieve decisions automatically" in package
    assert "Include the rule you care about" in root
    assert "include it in your request" in package
    assert "excluding uncommitted changes" in root
    assert "Uncommitted changes are excluded" in package
    assert "experimental `qa-check` skill" in _read(PACKAGE_GUIDE)
    assert "A passing result covers only the task it tried" in package
    checkout_only = next(line for line in package.splitlines() if "docs/qa-runner.md" in line)
    assert ("runner", f"{REPOSITORY_URL}docs/qa-runner.md") in _links(checkout_only)
    assert ("report reader", f"{REPOSITORY_URL}docs/qa.md") in _links(checkout_only)
    assert "require a repository checkout" in checkout_only


def _targets(markdown: str) -> list[str]:
    return [target for _, target in _links(markdown)]


def _bash_blocks(markdown: str) -> list[str]:
    return [block.split("\n```", 1)[0] for block in markdown.split("```bash\n")[1:]]


def _introduction(anchor: str) -> str:
    """Return what a guide section says before its first code fence or subsection."""
    lead, fence, _ = _section(QA_GUIDE, anchor).partition("```")
    assert fence, anchor
    return lead.partition("\n### ")[0]


def test_qa_guide_links_every_task_and_the_install_before_any_request() -> None:
    targets = _targets(_introduction("ask"))
    assert {f"#{anchor}" for anchor in (*QA_TASKS, "install-the-skill")} <= set(targets)


def test_qa_guide_has_one_route_that_clones_the_release_tag() -> None:
    install = _section(QA_GUIDE, "install-the-skill")
    steps = [line for line in _lines_outside_code(install) if line.startswith("### ")]
    assert steps == ["### Nauro 1.26.0", "### Check and install the files"]
    route = _section(QA_GUIDE, "nauro-1260")
    (block,) = _bash_blocks(route)
    clear, source, clone = block.splitlines()
    assert clear == "unset NAURO"
    assert source == 'SOURCE="$PWD/nauro-qa-1.26.0"'
    assert shlex.split(clone) == [
        *("git", "clone", "--branch", "nauro-v1.26.0", "https://github.com/Nauro-AI/nauro.git"),
        *("$SOURCE", "&&", "NAURO=$SOURCE"),
    ]
    assert '"$SOURCE" && NAURO="$SOURCE"' in clone
    assert "#check-and-install-the-files" in _targets(route)
    assert [line for line in _read(QA_GUIDE).splitlines() if "git clone" in line] == [clone]


def test_qa_guide_says_how_to_replace_a_copy_without_the_newer_tasks() -> None:
    lead = _introduction("install-the-skill")
    (older,) = [line for line in lead.splitlines() if "Nauro 1.24.0 does not have" in line]
    assert _targets(older) == [f"#{anchor}" for anchor in QA_TASKS]
    assert "These tasks need 1.25.0 or newer." in older
    assert "For the plan summary shown in this guide, use the skill from 1.26.0." in older
    (managed,) = [line for line in lead.splitlines() if "If Nauro installed it" in line]
    assert "`nauro setup all --with-skills` from the repository of a Nauro project" in managed
    upgrade = managed.partition("`nauro setup all")[0]
    assert "upgrade `nauro`" in upgrade and "to 1.26.0 or newer for the summary" in upgrade
    assert "The command fails outside one" in managed
    assert _targets(upgrade) == [f"../{PACKAGE_GUIDE}#test-a-branch-with-qa-check"]
    assert "uv tool upgrade nauro" in _section(PACKAGE_GUIDE, "test-a-branch-with-qa-check")
    (manual,) = [line for line in lead.splitlines() if "edited it or copied it by hand" in line]
    assert "move the old folder away and copy" in manual
    for anchor in QA_TASKS:
        assert "#install-the-skill" in _targets(_introduction(anchor)), anchor


def test_qa_guide_compares_and_installs_only_from_a_selected_source() -> None:
    blocks = _bash_blocks(_section(QA_GUIDE, "check-and-install-the-files"))
    (compare,) = [block for block in blocks if "cmp " in block]
    (install,) = [block for block in blocks if "mkdir " in block]
    assert blocks.index(compare) < blocks.index(install)
    for name in ("SKILL.md", "agents/openai.yaml"):
        source = f'"$NAURO/skills/qa-check/{name}"'
        assert f'cmp {source} "$QA_SKILL/{name}" &&' in compare, name
        assert f"test -f {source} &&" in install.partition("mkdir ")[0], name
    for block in (compare, install):
        assert block.startswith('test -n "$NAURO" && test -n "$QA_SKILL" &&'), block
        assert ";" not in block and "||" not in block, block
        lines = block.splitlines()
        assert all(line.endswith("&&") for line in lines[:-1]), block
        assert lines[-1].lstrip().startswith("echo "), block
    assert 'mkdir "$QA_SKILL" &&' in install


def test_qa_guide_follows_the_active_profiles_the_installer_uses() -> None:
    section = _section(QA_GUIDE, "check-and-install-the-files")
    claude, codex = "${CLAUDE_CONFIG_DIR:-$HOME/.claude}", "${CODEX_HOME:-$HOME/.codex}"
    (search,) = [block for block in _bash_blocks(section) if block.startswith("ls -d ")]
    roots = (claude, "$HOME/.claude", "$HOME/.agents", codex, "$HOME/.codex", ".claude", ".agents")
    assert shlex.split(search.replace("\\\n", ""))[2:] == [
        f"{root}/skills/qa-check" for root in roots
    ]

    rows = [line.split("|")[1:4] for line in section.splitlines() if "`QA_SKILL=" in line]
    assert {client.strip(): (user.strip(), project.strip()) for client, user, project in rows} == {
        client: tuple(f'`QA_SKILL="{root}/skills/qa-check"`' for root in places)
        for client, places in (
            ("Claude Code", (claude, "$PWD/.claude")),
            ("Codex", ("$HOME/.agents", "$PWD/.agents")),
        )
    }
    assert section.index("ls -d ") < section.index("`QA_SKILL=") < section.index("cmp ")


def test_qa_guide_links_resolve_to_its_own_headings() -> None:
    anchors = [_anchor(text) for _, text in _headings(QA_GUIDE)]
    for target in _targets(_read(QA_GUIDE)):
        if target.startswith("#"):
            assert target.removeprefix("#") in anchors, target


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
            continue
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
    assert ("Cursor migration", f"{PACKAGE_GUIDE}#cursor-migration") in _links(_read("README.md"))
    guidance = _section(PACKAGE_GUIDE, "cursor-migration")
    assert "working durable absolute Nauro executable" in guidance
    assert "Installation fails without it" in guidance
    assert "Claude/Codex retain their existing fallback behavior" in guidance
    assert guidance.index("global configuration was written or already correct") < guidance.index(
        "Before either remedy"
    )
    assert guidance.index("Before either remedy") < guidance.index("git rm --cached")
    for required in (
        "only `type`, `command`, and `args` fields",
        "`type` absent or `stdio`",
        'exactly `["serve", "--stdio"]`',
        "either `nauro` or `nauro.exe`, or an absolute path ending in either filename",
        "A key named `nauro` alone does not prove ownership",
        "Preserve custom, hosted/HTTP, additional-field, and uncertain entries",
        "from the affected repository root",
        "keeps the working copy",
        "Keep the file tracked",
        "only the confirmed installer-owned `mcpServers.nauro` entry",
        "Commit that tracking change",
        "Commit that targeted edit",
    ):
        assert required in guidance
