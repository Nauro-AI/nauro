"""Submission record directory flushes and renames on each platform."""

from __future__ import annotations

import json
import os

import pytest
from nauro_core.operations.commit_plan import canonical_judgment_payload_bytes

from nauro.store import (
    question_records,
    share_records,
    stack_records,
    state_records,
)
from nauro.store import (
    submission_records as records,
)
from tests.test_question_submission import question_payload
from tests.test_share_submission import share_payload
from tests.test_stack_submission import stack_payload
from tests.test_state_submission import state_payload

PROJECT = "01K00000000000000000000001"
USER = "01K00000000000000000000002"


def _payload():
    return canonical_judgment_payload_bytes(
        {
            "payload_schema": "nauro.judgment_commit.pre_team.v1",
            "approval_mode": "pre_team_session",
            "base_generation_id": "01K00000000000000000000000",
            "base_decision_counter": 4,
            "proposed_base_commit": None,
            "content": {
                "operation": "add",
                "affected_decision_id": None,
                "title": "Durable identity",
                "rationale": "Move each record into place with one durable rename.",
                "rejected": [],
                "confidence": "high",
                "decision_type": None,
                "reversibility": None,
                "files_affected": [],
                "resolves_questions": [],
            },
        }
    )


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "client"
    root.mkdir()
    monkeypatch.setenv("NAURO_HOME", str(root))
    (root / "config.json").write_text(
        json.dumps({"auth": {"user_id": USER, "access_token": "synthetic-test-token"}})
    )
    return root


def _refuse_open(*args, **kwargs):
    raise AssertionError("a directory must not be opened on Windows")


def test_windows_directory_sync_does_not_open_a_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(records.durability, "WINDOWS", True)
    monkeypatch.setattr(records.os, "open", _refuse_open)

    records._directory_sync(tmp_path)


def test_windows_directory_sync_rejects_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr(records.durability, "WINDOWS", True)
    monkeypatch.setattr(records.os, "open", _refuse_open)
    path = tmp_path / "record.json"
    path.write_bytes(b"{}")

    with pytest.raises(NotADirectoryError):
        records._directory_sync(path)


def test_directory_sync_still_flushes_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setattr(records.durability, "WINDOWS", False)
    calls = []
    monkeypatch.setattr(records.os, "open", lambda path, flags: calls.append(("open", path)) or 7)
    monkeypatch.setattr(records.os, "fsync", lambda fd: calls.append(("fsync", fd)))
    monkeypatch.setattr(records.os, "close", lambda fd: calls.append(("close", fd)))

    records._directory_sync(tmp_path)

    assert calls == [("open", tmp_path), ("fsync", 7), ("close", 7)]


def test_write_moves_the_record_through_durable_rename(home, monkeypatch):
    calls = []

    def rename(source, destination, *, replace=True):
        calls.append((source, destination, replace))
        os.replace(source, destination)

    monkeypatch.setattr(records.durability, "durable_rename", rename)

    record = records.prepare_submission(PROJECT, USER, _payload())

    path = records._record_path(record.scope)
    assert len(calls) == 1
    source, destination, replace = calls[0]
    assert source.parent == path.parent
    assert source.name.startswith(".submission-")
    assert (destination, replace) == (path, True)
    assert not source.exists()
    assert records.read_submission(record.scope) == record


@pytest.mark.parametrize(
    ("module", "prepare"),
    [
        (
            question_records,
            lambda: question_records.prepare_question_submission(
                PROJECT, USER, question_payload("Question?")
            ),
        ),
        (
            share_records,
            lambda: share_records.prepare_share_submission(
                PROJECT, USER, share_payload("brief", "Frozen share", "brief", "Exact context")
            ),
        ),
        (
            stack_records,
            lambda: stack_records.prepare_stack_submission(
                PROJECT, USER, stack_payload("Frozen stack", "a" * 64)
            ),
        ),
        (
            state_records,
            lambda: state_records.prepare_state_submission(
                PROJECT, USER, state_payload("Frozen state", None)
            ),
        ),
    ],
)
def test_other_record_types_move_through_durable_rename(home, monkeypatch, module, prepare):
    calls = []

    def rename(source, destination, *, replace=True):
        calls.append((source, destination, replace))
        os.replace(source, destination)

    monkeypatch.setattr(module.durability, "durable_rename", rename)

    record = prepare()

    path = module._record_path(record.scope)
    assert len(calls) == 1
    source, destination, replace = calls[0]
    assert source.parent == path.parent
    assert (destination, replace) == (path, True)
    assert not source.exists()
