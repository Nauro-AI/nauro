"""Regression tests for Nauro-AI/nauro#797: removing .mcp.json skips command lookup."""

from __future__ import annotations

import json
from pathlib import Path

from nauro.cli.integrations import json_mcp
from nauro.setup.outcomes import JsonMcpKind


def test_remove_json_mcp_does_not_lookup_nauro_command(tmp_path: Path, monkeypatch):
    """Removing the Nauro entry from .mcp.json must not call _find_nauro_command() (#797)."""
    config_path = tmp_path / ".mcp.json"
    config_path.write_text(
        json.dumps({"mcpServers": {"nauro": {"command": "/fake/.venv/bin/nauro", "args": ["serve", "--stdio"]}}}),
        encoding="utf-8",
    )

    def _fail_if_called() -> str:
        raise AssertionError("_find_nauro_command() must not be called when remove=True")

    monkeypatch.setattr(json_mcp, "_find_nauro_command", _fail_if_called)

    outcome = json_mcp.configure_json_mcp(tmp_path, remove=True)

    assert outcome.kind is JsonMcpKind.REMOVED
    assert not config_path.exists()


def test_setup_json_mcp_still_looks_up_nauro_command(tmp_path: Path, monkeypatch):
    """Adding the Nauro entry to .mcp.json still resolves the command via _find_nauro_command()."""
    calls: list[bool] = []

    def _fake_find() -> str:
        calls.append(True)
        return "/usr/local/bin/nauro"

    monkeypatch.setattr(json_mcp, "_find_nauro_command", _fake_find)

    outcome = json_mcp.configure_json_mcp(tmp_path, remove=False)

    assert outcome.kind is JsonMcpKind.WROTE
    assert calls == [True]
    data = json.loads((tmp_path / ".mcp.json").read_text(encoding="utf-8"))
    assert data["mcpServers"]["nauro"]["command"] == "/usr/local/bin/nauro"
