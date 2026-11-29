"""Resolve Codex's user-global configuration directory."""

import os
from pathlib import Path


def codex_home_override() -> Path | None:
    value = os.environ.get("CODEX_HOME")
    return Path(value) if value else None


def codex_home() -> Path:
    return codex_home_override() or Path.home() / ".codex"
