"""Help output renders as plain Click text, not Rich panels.

``rich_markup_mode=None`` on the root app makes every ``--help`` surface —
the root, hand-written sub-apps, and the auto-generated tool mirrors —
render the classic ``Usage:``-prefixed layout without box-drawing
characters. Agent consumers parse that layout far more cheaply than the
Rich panel output.
"""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from nauro.cli.main import app

runner = CliRunner()

# The Rich help layout's frame and rule characters. None of them may
# appear in plain help output.
_BOX_DRAWING_CHARS = "╭╮╰╯│─━┏┓┗┛┃═"


@pytest.mark.parametrize(
    "argv",
    [
        ["--help"],
        ["projects", "--help"],
        ["get-context", "--help"],
    ],
    ids=["root", "sub-app", "autogen"],
)
def test_help_is_plain_text(argv: list[str]) -> None:
    result = runner.invoke(app, argv)
    assert result.exit_code == 0, result.output
    assert result.output.startswith("Usage:")
    present = [ch for ch in _BOX_DRAWING_CHARS if ch in result.output]
    assert not present, f"Rich box-drawing characters in help output: {present}"


@pytest.mark.parametrize(
    ("group", "commands"),
    [
        ("setup", {"all", "claude-code", "codex", "cursor"}),
        ("auth", {"login", "logout", "refresh", "status"}),
        ("config", {"get", "list", "unset"}),
        ("validate", {"status"}),
        ("questions", {"migrate"}),
        ("hook", {"codex-bootstrap", "user-prompt-submit"}),
    ],
)
def test_bare_command_group_shows_plain_help(group: str, commands: set[str]) -> None:
    result = runner.invoke(app, [group])

    assert result.exit_code == 2, result.output
    assert result.output.startswith("Usage:")
    assert "Error: Missing command." not in result.output
    assert not any(char in result.output for char in _BOX_DRAWING_CHARS)
    _, heading, command_list = result.output.partition("\nCommands:\n")
    assert heading, result.output
    assert commands <= {line.split()[0] for line in command_list.splitlines() if line.strip()}

    explicit_help = runner.invoke(app, [group, "--help"])
    assert explicit_help.exit_code == 0, explicit_help.output
    assert explicit_help.output == result.output
