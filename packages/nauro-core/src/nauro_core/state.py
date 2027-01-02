"""State file splitting: prepare updates for state_current.md + state_history.md.

Pure functions that transform state content without any I/O. Callers are
responsible for reading/writing files (local filesystem or S3).
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Final

# Single-sourced state-file markers. state_current.md is written with the
# header and the *Last updated* footer; _strip_current_header_footer must
# recognize the same pair to peel a prior body back off before archiving it.
# The write template and the strip helper therefore reference one constant each
# so the recognized markers can never drift from the written ones.
_CURRENT_STATE_HEADER: Final[str] = "# Current State"
_LAST_UPDATED_PREFIX: Final[str] = "*Last updated: "
_LAST_UPDATED_SUFFIX: Final[str] = "*"

# ISO 8601, minute precision: the on-disk timestamp byte format.
_TIMESTAMP_FORMAT: Final[str] = "%Y-%m-%dT%H:%MZ"

# L2 context assembly joins state_current.md and state_history.md under this
# heading separator.
_STATE_HISTORY_SEPARATOR: Final[str] = "\n\n# State History\n\n"


@dataclass
class StateUpdateResult:
    """Result of preparing a state update.

    ``current_content`` is the full body to write to state_current.md.
    ``history_entry`` is the block to append to state_history.md, or ``None`` when
    there was no prior state to archive.
    """

    current_content: str
    history_entry: str | None


def _utc_timestamp() -> str:
    """Return current UTC time as ISO 8601 with minute precision."""
    return _format_state_timestamp(datetime.now(timezone.utc))


def _format_state_timestamp(updated_at: datetime) -> str:
    """Format an explicit time for state files at UTC minute precision."""
    return updated_at.astimezone(timezone.utc).strftime(_TIMESTAMP_FORMAT)


def _strip_current_header_footer(content: str) -> str:
    """Strip the header line and the footer line that wrap the state text.

    Lines of the same form inside the text belong to the user and stay.
    """
    body = content.strip()
    first, _, rest = body.partition("\n")
    if first.strip() == _CURRENT_STATE_HEADER:
        body = rest
    rest, _, last = body.rpartition("\n")
    if last.strip().startswith(_LAST_UPDATED_PREFIX) and last.endswith(_LAST_UPDATED_SUFFIX):
        body = rest
    return body.strip()


def _prepare_state_update_with_timestamp(
    new_state: str,
    current_content: str | None,
    timestamp: str,
) -> StateUpdateResult:
    """Format one state update with an explicit minute timestamp."""
    new_current = (
        f"{_CURRENT_STATE_HEADER}\n\n{new_state}\n\n"
        f"{_LAST_UPDATED_PREFIX}{timestamp}{_LAST_UPDATED_SUFFIX}\n"
    )

    history_entry: str | None = None
    if current_content is not None:
        old_body = _strip_current_header_footer(current_content)
        if old_body:
            history_entry = f"## {timestamp}\n\n{old_body}\n\n---\n"

    return StateUpdateResult(current_content=new_current, history_entry=history_entry)


def _prepare_state_update_at(
    new_state: str,
    current_content: str | None,
    updated_at: datetime,
) -> StateUpdateResult:
    """Prepare a state update at an explicit time without reading the clock."""
    return _prepare_state_update_with_timestamp(
        new_state,
        current_content,
        _format_state_timestamp(updated_at),
    )


def prepare_state_update(new_state: str, current_content: str | None) -> StateUpdateResult:
    """Prepare a state update for the split state files with the current UTC time."""
    return _prepare_state_update_with_timestamp(new_state, current_content, _utc_timestamp())


def migrate_legacy_state(legacy_content: str) -> StateUpdateResult:
    """Convert a pre-upgrade state.md into the split-state format.

    ``current_content`` is the legacy content as-is and ``history_entry`` is ``None``.
    """
    return StateUpdateResult(current_content=legacy_content, history_entry=None)


def assemble_state_for_context(
    current_content: str | None,
    history_content: str | None,
    include_history: bool = False,
) -> str | None:
    """Assemble state content for context payloads: ``include_history`` False returns
    ``current_content`` alone (L0/L1), True appends ``history_content`` after a
    separator (L2). Returns ``None`` when both inputs are None.
    """
    if not include_history:
        return current_content

    if current_content is not None and history_content is not None:
        return current_content + _STATE_HISTORY_SEPARATOR + history_content
    if current_content is not None:
        return current_content
    if history_content is not None:
        return history_content
    return None
