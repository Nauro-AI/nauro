"""Look up an active decision by its title, the way the CLI write paths compare titles."""

from __future__ import annotations

from nauro_core.decision_model import DecisionStatus
from nauro_core.operations.decision_lookup import ScannedDecision, scan_decision_records
from nauro_core.validation import normalize_title

from nauro.store.filesystem_store import FilesystemStore


def find_active_decision_by_title(store: FilesystemStore, title: str) -> ScannedDecision | None:
    """Return the active decision titled *title*, or None.

    Titles compare through :func:`normalize_title`, the comparison ``doctor`` uses.
    """
    normalized = normalize_title(title)
    records, _, _ = scan_decision_records(store)
    for record in records:
        if record.decision.status is not DecisionStatus.active:
            continue
        if normalize_title(record.decision.title) == normalized:
            return record
    return None
