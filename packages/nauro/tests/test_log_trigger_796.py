"""Regression tests for Nauro-AI/nauro#796: normalize multiline triggers in nauro log."""

from __future__ import annotations

from pathlib import Path

from nauro.cli.commands import log as log_cmd


def test_normalize_trigger_collapses_whitespace_and_newlines():
    assert log_cmd._normalize_trigger("Subject line\n\nBody text") == "Subject line Body text"
    assert log_cmd._normalize_trigger("state: Done.\nNext: ship the importer") == "state: Done. Next: ship the importer"
    assert log_cmd._normalize_trigger("  \n\t  ") == "-"
    assert log_cmd._normalize_trigger("") == "-"
    assert log_cmd._normalize_trigger(None) == "-"


def test_show_summary_keeps_multiline_trigger_on_one_line(tmp_path: Path, capsys):
    snapshots = [
        {"version": 2, "timestamp": "2026-11-30T16:46:44+00:00", "trigger": "Subject line\n\nBody text"},
        {"version": 1, "timestamp": "2026-11-30T16:46:43+00:00", "trigger": "state: Done.\nNext: ship the importer"},
    ]
    log_cmd._show_summary(tmp_path, snapshots)
    lines = capsys.readouterr().out.splitlines()
    # Header + separator + 2 single-line rows = 4 lines total
    assert len(lines) == 4
    assert "Subject line Body text" in lines[2]
    assert "state: Done. Next: ship the..." in lines[3]


def test_show_full_keeps_multiline_trigger_on_single_header_line(tmp_path: Path, monkeypatch, capsys):
    full_snap = {
        "version": 2,
        "timestamp": "2026-11-30T16:46:44+00:00",
        "trigger": "Subject line\n\nBody text"},
        "files": {},
    }
    monkeypatch.setattr(log_cmd, "load_snapshot", lambda store_path, version: full_snap)
    log_cmd._show_full(tmp_path, [{"version": 2}])
    header_line = capsys.readouterr().out.splitlines()[0]
    assert "Snapshot v002" in header_line
    assert "Subject line Body text" in header_line
