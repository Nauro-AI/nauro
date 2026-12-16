"""Shared helpers for skill-surface drift tests.

Centralises the surface registry and docs-prompt loader used by both
``test_skills_drift.py`` (phrase-level checks) and
``test_skill_tool_signatures.py`` (structural tool-call checks). Tests
iterate ``SKILL_SURFACES.items()`` directly when they want all surfaces,
or look up a single entry by key.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from nauro_core import MCP_INSTRUCTIONS_STATIC

from nauro.cli.main import AGENT_GUIDE
from nauro.skills import (
    load_adopt_body,
    load_context_body,
    load_interview_body,
    load_loop_body,
    load_ship_task_body,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def load_docs_adopt_prompt() -> str:
    return (REPO_ROOT / "docs" / "adopt-prompt.md").read_text(encoding="utf-8")


SKILL_SURFACES: dict[str, Callable[[], str]] = {
    "guide/AGENTS.md": lambda: AGENT_GUIDE.read_text(encoding="utf-8"),
    "adopt_body.md": load_adopt_body,
    "ship_task_body.md": load_ship_task_body,
    "context_body.md": load_context_body,
    "interview_body.md": load_interview_body,
    "loop_body.md": load_loop_body,
    "MCP_INSTRUCTIONS_STATIC": lambda: MCP_INSTRUCTIONS_STATIC,
    "docs/adopt-prompt.md": load_docs_adopt_prompt,
}
