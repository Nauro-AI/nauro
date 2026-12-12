"""Private durable question identities with recoverable no-write observations."""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from filelock import BaseFileLock, FileLock, UnixFileLock, WindowsFileLock
from nauro_core.identifiers import IdentifierKind, validate_identifier
from nauro_core.provenance import validate_utc_timestamp
from pydantic import (
    Field,
    SerializerFunctionWrapHandler,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)

from nauro.store import _platform_durability as durability
from nauro.store.home import nauro_home
from nauro.store.question_contract import (
    ClosedModel,
    QuestionResult,
    QuestionScope,
    read_question_payload,
    verify_question_response,
)
from nauro.store.submission_records import (
    SUBMISSION_RECORDS_DIR,
    Digest,
    SubmissionRecordCorruptError,
    SubmissionRecordError,
    _directory_sync,
    _ensure_directory,
    require_submission_actor,
)

_MAX_BYTES = 2 * 1024 * 1024


class QuestionSubmission(ClosedModel):
    connection: StrictStr | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        value: dict[str, Any] = handler(self)
        if self.connection is None:
            value.pop("connection", None)
        return value

    schema_version: StrictInt = Field(default=1, ge=1, le=1)
    scope: QuestionScope
    created_at: StrictStr
    payload_json: StrictStr
    payload_digest: Digest
    phase: Literal["prepared", "uncertain", "resolved"]
    result: QuestionResult | None = None

    @field_validator("created_at")
    @classmethod
    def _timestamp(cls, value: str) -> str:
        return validate_utc_timestamp(value, field="created_at")

    @model_validator(mode="after")
    def _bindings(self) -> QuestionSubmission:
        read_question_payload(self.payload_json)
        if hashlib.sha256(self.payload_json.encode("utf-8")).hexdigest() != self.payload_digest:
            raise ValueError("question payload digest differs")
        if self.result is not None:
            verify_question_response(
                self.result.model_dump_json().encode(), self.scope, self.payload_json, local=True
            )
        terminal = self.result is not None and not self.result.unresolved
        if (self.phase == "resolved") != terminal:
            raise ValueError("question phase and result disagree")
        if self.phase == "prepared" and self.result is not None:
            raise ValueError("prepared question cannot contain a response")
        return self


class _Stored(ClosedModel):
    record: QuestionSubmission
    digest: Digest

    @model_validator(mode="after")
    def _integrity(self) -> _Stored:
        if hashlib.sha256(self.record.model_dump_json().encode()).hexdigest() != self.digest:
            raise ValueError("question record checksum differs")
        return self


def _directory(project_id: str, user_id: str) -> Path:
    validate_identifier(IdentifierKind.ulid, project_id, field="project_id")
    validate_identifier(IdentifierKind.ulid, user_id, field="user_id")
    return nauro_home() / SUBMISSION_RECORDS_DIR / "question" / project_id / user_id


def _record_path(scope: QuestionScope) -> Path:
    scope = QuestionScope.model_validate(scope)
    key = hashlib.sha256(scope.model_dump_json().encode()).hexdigest()
    return _directory(scope.project_id, scope.user_id) / f"{key}.json"


def _read(path: Path) -> QuestionSubmission | None:
    try:
        fd = os.open(
            path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )
    except FileNotFoundError:
        return None
    try:
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise SubmissionRecordCorruptError("The question record is not a regular file.")
            raw = handle.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise SubmissionRecordCorruptError("The question record exceeds its size limit.")
        stored = _Stored.model_validate_json(raw, strict=True)
        if stored.model_dump_json().encode() != raw:
            raise SubmissionRecordCorruptError("The question record encoding differs.")
        return stored.record
    except (ValidationError, UnicodeError, SubmissionRecordError) as exc:
        raise SubmissionRecordCorruptError("The question record did not verify.") from exc


def read_question_submission(
    scope: QuestionScope, *, require_actor: Callable[[str], None] | None = None
) -> QuestionSubmission | None:
    require_actor = require_actor or require_submission_actor
    require_actor(scope.user_id)
    record = _read(_record_path(scope))
    if record is not None and record.scope != scope:
        raise SubmissionRecordCorruptError("The question record belongs to another scope.")
    require_actor(scope.user_id)
    return record


def list_question_submissions(
    project_id: str, user_id: str, *, require_actor: Callable[[str], None] | None = None
) -> tuple[QuestionSubmission, ...]:
    require_actor = require_actor or require_submission_actor
    require_actor(user_id)
    try:
        entries = os.scandir(_directory(project_id, user_id))
    except FileNotFoundError:
        return ()
    records = []
    with entries:
        for entry in entries:
            if entry.name.endswith(".json"):
                record = _read(Path(entry.path))
                if (
                    record is None
                    or record.scope.project_id != project_id
                    or record.scope.user_id != user_id
                    or _record_path(record.scope) != Path(entry.path)
                ):
                    raise SubmissionRecordCorruptError(
                        "The question record path differs from its scope."
                    )
                records.append(record)
    require_actor(user_id)
    return tuple(sorted(records, key=lambda record: (record.created_at, record.scope.operation_id)))


@contextmanager
def question_submission_lock(
    scope: QuestionScope, *, require_actor: Callable[[str], None] | None = None
) -> Iterator[None]:
    require_actor = require_actor or require_submission_actor
    require_actor(scope.user_id)
    path = _record_path(scope)
    _ensure_directory(path.parent)
    lock: BaseFileLock = FileLock(str(path.with_suffix(".lock")), timeout=0, mode=0o600)
    if type(lock) not in (UnixFileLock, WindowsFileLock):
        raise SubmissionRecordError("Native question submission locking is unavailable.")
    with lock:
        if type(lock) not in (UnixFileLock, WindowsFileLock):
            raise SubmissionRecordError("Native question submission locking is unavailable.")
        _directory_sync(path.parent)
        require_actor(scope.user_id)
        yield


def _write(record: QuestionSubmission) -> None:
    path = _record_path(record.scope)
    stored = _Stored(
        record=record, digest=hashlib.sha256(record.model_dump_json().encode()).hexdigest()
    )
    encoded = stored.model_dump_json().encode()
    if len(encoded) > _MAX_BYTES:
        raise SubmissionRecordError("The question record exceeds its size limit.")
    fd, name = tempfile.mkstemp(prefix=".question-submission-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        durability.durable_rename(temporary, path)
        _directory_sync(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_question_submission(
    project_id: str,
    user_id: str,
    payload: bytes,
    *,
    require_actor: Callable[[str], None] | None = None,
    connection: str | None = None,
) -> QuestionSubmission:
    require_actor = require_actor or require_submission_actor
    require_actor(user_id)
    record = QuestionSubmission(
        scope=QuestionScope(project_id=project_id, user_id=user_id, operation_id=uuid.uuid4().hex),
        created_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        payload_json=payload.decode("utf-8"),
        payload_digest=hashlib.sha256(payload).hexdigest(),
        phase="prepared",
        connection=connection,
    )
    with question_submission_lock(record.scope, require_actor=require_actor):
        if read_question_submission(record.scope, require_actor=require_actor) is not None:
            raise SubmissionRecordError("The generated question identity already exists.")
        _write(record)
        require_actor(user_id)
    return record


def mark_question_uncertain(
    record: QuestionSubmission, *, require_actor: Callable[[str], None] | None = None
) -> QuestionSubmission:
    require_actor = require_actor or require_submission_actor
    if (
        record.phase == "resolved"
        or read_question_submission(record.scope, require_actor=require_actor) != record
    ):
        raise SubmissionRecordError("The saved question submission cannot make this transition.")
    updated = QuestionSubmission.model_validate({**record.model_dump(), "phase": "uncertain"})
    _write(updated)
    return updated


def record_question_result(
    record: QuestionSubmission,
    result: QuestionResult,
    *,
    require_actor: Callable[[str], None] | None = None,
) -> QuestionSubmission:
    require_actor = require_actor or require_submission_actor
    if (
        record.phase == "resolved"
        or read_question_submission(record.scope, require_actor=require_actor) != record
    ):
        raise SubmissionRecordError("The saved question submission cannot make this transition.")
    updated = QuestionSubmission.model_validate(
        {
            **record.model_dump(),
            "phase": "uncertain" if result.unresolved else "resolved",
            "result": result,
        }
    )
    _write(updated)
    return updated
