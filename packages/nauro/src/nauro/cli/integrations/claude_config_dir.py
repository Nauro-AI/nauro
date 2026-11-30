"""Resolve Claude Code's user-global configuration directory."""

import os
from pathlib import Path


def claude_config_dir_override() -> Path | None:
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(value) if value else None


def claude_config_dir() -> Path:
    return claude_config_dir_override() or Path.home() / ".claude"
