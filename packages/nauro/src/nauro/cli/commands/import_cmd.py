"""nauro import — Import context from Cline/Roo Memory Bank or ADR directories.

v1 supports two import sources:
  --memory-bank <path>  Migrate a Cline/Roo Code Memory Bank (.context/ directory)
  --adr <path>          Migrate Architecture Decision Records (NNN-title.md files)
"""

import contextlib
import enum
import os
import re
import stat
import sys
import unicodedata
from datetime import date
from itertools import dropwhile, takewhile
from pathlib import Path
from typing import Any, NamedTuple

import typer
from nauro_core.constants import MAX_TITLE_LENGTH, STATE_CURRENT_FILENAME
from nauro_core.operations import update_state as _update_state_op
from nauro_core.operations.propose_decision import _load_hash_index, _write_decision_direct
from nauro_core.validation import compute_hash

from nauro.cli.generation_writes import legacy_write_guard
from nauro.cli.utils import cli_origin, echo_post_commit, resolve_target_project
from nauro.constants import DECISIONS_DIR, PROJECT_MD, STACK_MD
from nauro.setup.claude_bridge import _active_lines, _fence_marker
from nauro.store.decision_lock import decision_write_lock
from nauro.store.decision_titles import find_active_decision_by_title
from nauro.store.filesystem_store import FilesystemStore
from nauro.store.journal import record_event
from nauro.store.store_lock import store_write_lock

_INACTIVE_ADR_STATUS_PREFIXES = (
    ("superseded", "superseded"),
    ("superceded", "superseded"),
    ("deprecated", "deprecated"),
    ("rejected", "rejected"),
    ("abandoned", "abandoned"),
    ("reverted", "reverted"),
)


# File names, each with its device and file number, or None when there is no usable number.
_FileIds = dict[str, tuple[int, int] | None]


def _file_id(info: os.stat_result) -> tuple[int, int] | None:
    """Return the identity that every name of one file shares."""
    return (info.st_dev, info.st_ino) if info.st_ino else None


def _read(path: Path, seen: _FileIds) -> str:
    """Read an import source, replacing undecodable bytes and dropping a leading BOM.

    Legacy sources are often cp1252 or latin-1; a Windows editor may also prepend one.
    """
    with path.open(encoding="utf-8", errors="replace") as source:
        seen[path.name] = None
        with contextlib.suppress(OSError):
            seen[path.name] = _file_id(os.fstat(source.fileno()))
        return source.read().removeprefix("\ufeff")


def _read_checked(path: Path) -> tuple[str, bool]:
    """Read ``path`` like ``_read``; also return whether its bytes were valid UTF-8."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8").removeprefix("\ufeff"), True
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace").removeprefix("\ufeff"), False


def _decision_exists(store: FilesystemStore, title: str, rationale: str) -> bool:
    """Return True when the hash index points to an existing decision file."""
    target_hash = compute_hash(title, rationale)
    entry = _load_hash_index(store).get(target_hash)
    if not isinstance(entry, dict):
        return False
    decision_id = entry.get("decision_id")
    return isinstance(decision_id, str) and decision_id.removesuffix(".md") in set(
        store.list_decisions()
    )


class _ImportOutcome(str, enum.Enum):
    """What one decision import did, so each caller can phrase its own report."""

    written = "written"
    duplicate_content = "duplicate_content"
    duplicate_title = "duplicate_title"


class _ImportResult(NamedTuple):
    """The outcome of one import, plus the blocking decision's number on a title clash."""

    outcome: _ImportOutcome
    existing_number: int | None = None


def _import_append_decision(
    store_path: Path,
    title: str,
    rationale: str | None = None,
    rejected: list[dict] | None = None,
    confidence: str = "medium",
    decision_date: date | None = None,
) -> _ImportResult:
    """Adapter for the import paths: write a decision via the kernel if not already present."""
    proposal = {
        "title": title,
        "rationale": rationale,
        "rejected": rejected,
        "confidence": confidence,
    }
    # Hold the allocation lock across the duplicate checks, number allocation, and write.
    with decision_write_lock(store_path):
        store = FilesystemStore(store_path)
        if _decision_exists(store, title, rationale or title):
            return _ImportResult(_ImportOutcome.duplicate_content)
        clash = find_active_decision_by_title(store, title)
        if clash is not None:
            return _ImportResult(_ImportOutcome.duplicate_title, clash.decision.num)
        decision_id = _write_decision_direct(store, proposal, decision_date=decision_date)
    record_event(
        store_path,
        operation="propose_decision",
        target=DECISIONS_DIR,
        status="committed",
        payload=proposal,
        origin_factory=cli_origin,
        decision_id=decision_id,
    )
    return _ImportResult(_ImportOutcome.written)


def _journal_import_merge(store_path: Path, target: str, content: str) -> None:
    """Record a committed ``import_merge`` write-path event for one Memory Bank file merge.
    ``target`` names the store file touched.
    """
    record_event(
        store_path,
        operation="import_merge",
        target=target,
        status="committed",
        payload={"content": content},
        origin_factory=cli_origin,
    )


def _merge_memory_bank_file(
    source_path: Path, store_path: Path, target_rel: str, seen: _FileIds
) -> int:
    """Append a Memory Bank file into the store unless already present; return 1 or 0."""
    if not source_path.exists():
        return 0
    content = _read(source_path, seen)
    if not content.strip():
        return 1
    if _append_to_store_file(store_path / target_rel, content):
        _journal_import_merge(store_path, target_rel, content)
        return 1
    return 0


def _memory_bank_brief(memory_bank: Path) -> Path | None:
    """Resolve the supported brief names, preserving camel-case precedence."""
    for name in ("projectBrief.md", "projectbrief.md"):
        candidate = memory_bank / name
        if candidate.exists():
            return candidate
    return None


def _is_memory_bank(memory_bank: Path) -> bool:
    """Return whether the folder has at least one of the files that the import reads."""
    return _memory_bank_brief(memory_bank) is not None or any(
        (memory_bank / name).is_file()
        for name in ("activeContext.md", "techContext.md", "decisionLog.md", "progress.md")
    )


def _memory_bank_files(memory_bank: Path) -> _FileIds:
    """Return the ``*.md`` files in the folder, passing over what cannot be looked at."""
    files: _FileIds = {}
    with contextlib.suppress(OSError):
        for path in memory_bank.glob("*.md"):
            with contextlib.suppress(OSError):
                info = path.stat()
                if stat.S_ISREG(info.st_mode):
                    files[path.name] = _file_id(info)
    return files


def _left_out(files: _FileIds, seen: _FileIds, ignores_case: bool) -> list[str]:
    """Return the sorted names in *files* that no read in *seen* covers, by name or identity."""
    spelling = str.lower if ignores_case else str
    names = {spelling(name) for name in seen}
    ids = set(seen.values()) - {None}
    return sorted(n for n, i in files.items() if spelling(n) not in names and i not in ids)


def _import_memory_bank(memory_bank: Path, store_path: Path) -> dict[str, Any]:
    """Import a Cline/Roo Code Memory Bank directory into the store; returns per-type counts.
    projectBrief and techContext append to project.md and stack.md, decisionLog becomes one
    file per decision, and activeContext plus progress compose into a single ``update_state``.
    """
    counts: dict[str, Any] = {
        "files_merged": 0,
        "decisions": 0,
        # Set when decisionLog.md had content but no block matched the expected
        # heading, so the caller can warn instead of reporting a silent success.
        "decisionlog_unparsed": 0,
    }

    brief = _memory_bank_brief(memory_bank)
    files = _memory_bank_files(memory_bank)
    seen: _FileIds = {}
    ignores_case = False
    if brief is not None:
        with contextlib.suppress(OSError):
            ignores_case = brief.samefile(brief.with_name(brief.name.swapcase()))
        counts["files_merged"] += _merge_memory_bank_file(brief, store_path, PROJECT_MD, seen)
    counts["files_merged"] += _merge_memory_bank_file(
        memory_bank / "techContext.md", store_path, STACK_MD, seen
    )

    decision_log = memory_bank / "decisionLog.md"
    if decision_log.exists():
        log_text = _read(decision_log, seen)
        parsed_blocks = _parse_decision_blocks(log_text)
        for title, rationale in parsed_blocks:
            if _import_append_decision(store_path, title, rationale=rationale).outcome is (
                _ImportOutcome.written
            ):
                counts["decisions"] += 1
        if not parsed_blocks and log_text.strip():
            counts["decisionlog_unparsed"] = 1

    # activeContext.md + progress.md -> state_current.md (one composed update_state)
    active_body: str | None = None
    active_path = memory_bank / "activeContext.md"
    if active_path.exists():
        active_body = _strip_h1_prefix(_read(active_path, seen))
        if active_body:
            counts["files_merged"] += 1

    progress_body: str | None = None
    progress_path = memory_bank / "progress.md"
    if progress_path.exists():
        progress_body = _strip_h1_prefix(_read(progress_path, seen).lstrip())
        if progress_body:
            counts["files_merged"] += 1

    delta = _compose_state_delta(active_body, progress_body)
    if delta is not None:
        # update_state rewrites state_current.md and read-appends
        # state_history.md; hold one lock across the whole kernel call so a
        # concurrent local writer cannot drop an update on either file.
        with store_write_lock(store_path, STATE_CURRENT_FILENAME):
            state_result = _update_state_op(FilesystemStore(store_path), delta)
        if state_result.status != "noop":
            record_event(
                store_path,
                operation="update_state",
                target=STATE_CURRENT_FILENAME,
                status="committed",
                payload={"delta": delta},
                origin_factory=cli_origin,
            )

    counts["_left_out"] = _left_out(files, seen, ignores_case)
    return counts


def _strip_h1_prefix(content: str) -> str:
    """Strip a leading H1 header and the surrounding whitespace from ``text``.
    ``prepare_state_update`` already wraps a delta in ``# Current State``, so the source's own
    H1 would be redundant.
    """
    lines = content.split("\n")
    first = lines[0].strip() if lines else ""
    if first.startswith("# ") and first[2:].strip():
        i = 1
        while i < len(lines) and lines[i].strip() == "":
            i += 1
        return "\n".join(lines[i:]).strip()
    return content.strip()


def _compose_state_delta(active_body: str | None, progress_body: str | None) -> str | None:
    """Compose activeContext body + progress body into a single state delta.

    Returns None when both inputs are empty (caller skips update_state entirely).
    """
    progress_block = f"## Progress\n\n{progress_body}" if progress_body else None
    return "\n\n".join(part for part in (active_body, progress_block) if part) or None


def _has_imported_block(existing: str, stripped: str) -> bool:
    """Return True when *existing* already contains an exact imported Memory Bank block."""
    block = "## Imported from Memory Bank\n\n" + stripped
    pos = 0
    while True:
        idx = existing.find(block, pos)
        if idx == -1:
            return False
        at_start = idx == 0 or existing[idx - 1] == "\n"
        rest = existing[idx + len(block) :]
        at_end = not rest.strip("\n") or rest.startswith("\n\n## Imported from Memory Bank\n")
        if at_start and at_end:
            return True
        pos = idx + 1


def _append_to_store_file(target: Path, content: str) -> bool:
    """Append imported content under a ``## Imported from Memory Bank`` header.
    Creates the file when absent. Returns True when a write occurred, False when skipped.
    """
    header = "\n\n## Imported from Memory Bank\n\n"
    stripped = content.strip()
    if not stripped:
        return False

    if target.exists():
        # No BOM stripping here: an existing store file keeps its bytes as written.
        existing = target.read_text(encoding="utf-8", errors="replace")
        if _has_imported_block(existing, stripped):
            return False
        target.write_text(existing.rstrip() + header + stripped + "\n", encoding="utf-8")
    else:
        target.write_text(header.lstrip() + stripped + "\n", encoding="utf-8")
    return True


def _parse_decision_blocks(content: str) -> list[tuple[str, str | None]]:
    """Extract ``(title, rationale)`` pairs from ``## Decision: <title>`` sections."""
    # Split on ## Decision: headers. The title must begin with a non-whitespace
    # char (\S): this stops an empty heading ("## Decision:" with no title, with
    # or without trailing spaces) from either swallowing the newline to promote
    # the next body line to the title or capturing a lone space as a 1-char
    # title. Such a malformed heading is simply not treated as a decision
    # boundary.
    pattern = r"^## Decision:[ \t]*(\S.*)$"
    blocks = re.split(pattern, content, flags=re.MULTILINE)

    # blocks[0] is preamble (before first ## Decision:), then alternating title/body
    parsed: list[tuple[str, str | None]] = []
    for i in range(1, len(blocks), 2):
        title = blocks[i].strip()
        body = blocks[i + 1].strip() if i + 1 < len(blocks) else ""
        parsed.append((title, body if body else None))
    return parsed


def _parse_and_import_decisions(content: str, store_path: Path) -> int:
    """Parse decision blocks from decisionLog.md and create decision files."""
    count = 0
    for title, rationale in _parse_decision_blocks(content):
        if _import_append_decision(store_path, title, rationale=rationale).outcome is (
            _ImportOutcome.written
        ):
            count += 1
    return count


def _adr_title_skip_reason(title: str) -> str | None:
    if not title:
        return "no title heading found"
    length = len(title)
    if length > MAX_TITLE_LENGTH:
        return f"title exceeds {MAX_TITLE_LENGTH} characters (got {length})"
    return None


def _list_adr_files(adr_dir: Path) -> tuple[list[tuple[int, Path]], list[str]]:
    """Split ``*.md`` into ADR files (``NNN-``/``NNNN-``, sorted by number) and other names."""
    adr_pattern = re.compile(r"^(\d{3,4})-.+\.md$")
    adr_files: list[tuple[int, Path]] = []
    ignored_files: list[str] = []
    for md_file in adr_dir.glob("*.md"):
        m = adr_pattern.match(md_file.name)
        if m:
            adr_files.append((int(m.group(1)), md_file))
        else:
            # Not imported and not counted as skipped; the CLI lists them by name
            ignored_files.append(md_file.name)
    adr_files.sort(key=lambda x: x[0])
    return adr_files, ignored_files


def _skip_reason(result: _ImportResult) -> str:
    """Name why an ADR import was skipped, after the file name in the report."""
    if result.outcome is _ImportOutcome.duplicate_title:
        return f"an active decision already has this title: D{result.existing_number}"
    return "already in store"


def _import_adrs(
    adr_dir: Path,
    store_path: Path,
    *,
    strict_alternatives: bool = False,
) -> dict[str, Any]:
    """Import ADR files, ascending by number; ``strict_alternatives`` picks the strict extractor.
    Returns ``imported``, ``skipped``, ``_skipped_reasons``, ``_ignored_files`` and
    ``_replaced_files`` (non-UTF-8 imports)."""
    counts: dict[str, Any] = {"imported": 0, "skipped": 0}
    skipped_reasons: list[str] = []
    replaced_files: list[str] = []
    unclosed_fence_files: list[str] = []

    adr_files, ignored_files = _list_adr_files(adr_dir)

    for _num, adr_path in adr_files:
        content, is_utf8 = _read_checked(adr_path)
        not_utf8 = not is_utf8
        title = _extract_adr_title(_strip_adr_front_matter(content)) or ""
        title_skip_reason = _adr_title_skip_reason(title)
        if title_skip_reason is not None:
            counts["skipped"] += 1
            if not_utf8 and not title:
                title_skip_reason = f"not valid UTF-8, {title_skip_reason}"
            skipped_reasons.append(f"{adr_path.name}: {title_skip_reason}")
            continue

        status = _drop_leading_emoji(_extract_adr_status(content))
        inactive_status = next(
            (
                canonical
                for prefix, canonical in _INACTIVE_ADR_STATUS_PREFIXES
                if status.startswith(prefix)
            ),
            None,
        )
        if inactive_status is not None:
            counts["skipped"] += 1
            skipped_reasons.append(f"{adr_path.name}: status is {inactive_status}")
            continue

        rationale_parts = _extract_adr_rationale_parts(content)
        rationale = "\n\n".join(rationale_parts) if rationale_parts else None
        has_unclosed_fence = any(_has_unclosed_fence(part) for part in rationale_parts)
        confidence = _extract_adr_confidence(content)

        if strict_alternatives:
            structured_rejected = _extract_adr_alternatives_strict(content)
        else:
            structured_rejected = _legacy_structured_rejected(content)

        result = _import_append_decision(
            store_path,
            title=title,
            rationale=rationale,
            rejected=structured_rejected,
            confidence=confidence,
            decision_date=_extract_adr_date(content),
        )
        if result.outcome is _ImportOutcome.written:
            counts["imported"] += 1
            if not_utf8:
                replaced_files.append(adr_path.name)
            if has_unclosed_fence:
                unclosed_fence_files.append(adr_path.name)
        else:
            counts["skipped"] += 1
            skipped_reasons.append(f"{adr_path.name}: {_skip_reason(result)}")

    counts["_skipped_reasons"] = skipped_reasons
    optional = {
        "_ignored_files": sorted(ignored_files),
        "_replaced_files": replaced_files,
        "_unclosed_fence_files": unclosed_fence_files,
    }
    counts.update({key: value for key, value in optional.items() if value})
    return counts


def _legacy_structured_rejected(content: str) -> list[dict] | None:
    """Wrap ``_extract_adr_rejected`` items in the structured shape, attaching the
    fixed placeholder reason to each; returns None when the source names none."""
    rejected = _extract_adr_rejected(content)
    if not rejected:
        return None
    return [
        {
            "alternative": alt,
            "reason": "Rejected reason not available in source ADR.",
        }
        for alt in rejected
    ]


def _split_adr_front_matter(content: str) -> tuple[str, str]:
    """Split a complete front matter block starting on the first line from the body."""
    lines = content.splitlines(keepends=True)
    if lines and lines[0].rstrip("\r\n") == "---":
        for index, line in enumerate(lines[1:], 1):
            if line.rstrip("\r\n") == "---":
                return "".join(lines[1:index]), "".join(lines[index + 1 :])
    return "", content


def _strip_adr_front_matter(content: str) -> str:
    """Remove a complete front matter block starting on the first line only."""
    return _split_adr_front_matter(content)[1]


def _extract_front_matter_status(front_matter: str) -> str:
    """Read an unindented ``status:`` value from front matter without a YAML parser."""
    for line in front_matter.splitlines():
        if not line.startswith("status:"):
            continue
        raw = line[len("status:") :].strip()
        if not raw:
            continue
        if raw[0] in {'"', "'"}:
            quote = raw[0]
            end = raw.find(quote, 1)
            value = raw[1:end].strip() if end != -1 else ""
        else:
            if raw.startswith("#"):
                continue
            value = raw
        if value:
            return value
    return ""


def _lines_below_title(body: str) -> list[str]:
    """Return the lines after the first title heading, or none if a code fence comes first."""
    lines = body.splitlines()
    for index, line in enumerate(lines):
        stripped = line.lstrip(" ")
        if len(line) - len(stripped) <= 3 and stripped.startswith(("```", "~~~")):
            return []
        if line.startswith("#") and (len(line) == 1 or line[1].isspace()):
            return lines[index + 1 :]
    return []


def _extract_bullet_status(body: str) -> str:
    """Read a ``* Status:`` or ``- Status:`` bullet directly below the first title heading."""
    for line in _lines_below_title(body):
        if not line.strip():
            continue
        if line.startswith(("* ", "- ")):
            item = line[2:].strip()
            if item.lower().startswith("status:"):
                value = item[len("status:") :].strip()
                if value:
                    return value
            continue
        break
    return ""


def _has_bold_label(line: str) -> bool:
    """Return True for a line such as ``**Date:** 2024-01-10`` or ``**Date**: 2024-01-10``."""
    label, closing, rest = line.removeprefix("**").partition("**")
    return line.startswith("**") and closing != "" and (label.endswith(":") or rest.startswith(":"))


def _extract_status_line(body: str) -> str:
    """Read the ``Status:`` line in the first block of list items or bold labels below the title.
    Gives none if a list follows a first-line label or two status lines precede the next heading."""
    lines = _lines_below_title(body)
    intro = takewhile(lambda line: not line.expandtabs().startswith(("# ", "## ", "### ")), lines)
    labels = [" ".join(line.replace("**", "").split()).lstrip("*- ").lower() for line in intro]
    if sum(label.startswith("status:") and label != "status:" for label in labels) > 1:
        return ""
    block = list(takewhile(str.strip, dropwhile(lambda line: not line.strip(), lines)))
    bullets = ("* ", "- ")
    status = ""
    for index, line in enumerate(block):
        is_item = line.lstrip().startswith(bullets)
        if is_item and not block[0].lstrip().startswith(bullets):
            return ""
        if "|" in line or line.rfind("<!--") > line.rfind("-->"):
            break
        text = (line[2:].lstrip() if line.startswith(bullets) else line).replace("**", "")
        is_marked = line.startswith((*bullets, "**"))
        if text.lower().startswith("status:") and (is_marked or index == 0):
            status = status or text[len("status:") :].strip()
        elif not (is_item or _has_bold_label(line)):
            break
    return status


def _extract_adr_status(content: str) -> str:
    """Return the first non-empty ADR status: section, front matter, title bullet, status line."""
    section_status = (_extract_section(content, "Status") or "").strip()
    if section_status:
        return section_status.lower()
    front_matter, body = _split_adr_front_matter(content)
    fm_status = _extract_front_matter_status(front_matter)
    if fm_status:
        return fm_status.lower()
    return (_extract_bullet_status(body) or _extract_status_line(body)).lower()


def _parse_adr_date(text: str) -> date | None:
    """Return the YYYY-MM-DD date that ``text`` starts with, after spaces and at most one quote."""
    value = text.lstrip()
    if value.startswith(('"', "'")):
        value = value[1:].lstrip()
    try:
        parsed = date.fromisoformat(value[:10])
    except ValueError:
        return None
    return parsed if value[:10] == parsed.isoformat() and not value[10:11].isdigit() else None


def _ends_title_block(line: str) -> bool:
    """Return True for a heading, a code fence or a comment left open on its line."""
    text = line.lstrip(" ")
    is_heading = text.startswith("#") and text.lstrip("#").startswith((" ", "\t"))
    return (
        (is_heading and len(line) - len(text) <= 3)
        or _fence_marker(line) is not None
        or line.rfind("<!--") > line.rfind("-->")
    )


def _title_block_dates(body: str) -> list[str]:
    """Return the text after each ``Date:`` label between the title and the end of its block."""
    lines = body.split("\n")
    titles = (i for i, line in _active_lines(lines) if line[:1] == "#" and not line[1:2].strip())
    below_title = lines[next(titles, len(lines)) + 1 :]
    values: list[str] = []
    for line in takewhile(lambda line: not _ends_title_block(line), below_title):
        text = line[2:].lstrip() if line.startswith(("* ", "- ")) else line
        labels = ("date:", "**date:**", "**date**:")
        values += [text[len(label) :] for label in labels if text.lower().startswith(label)]
    return values


def _extract_adr_date(content: str) -> date | None:
    """Return the first readable date an ADR gives itself: front matter, then title block."""
    front_matter, body = _split_adr_front_matter(content)
    values = [line[5:] for line in front_matter.splitlines() if line.startswith("date:")]
    values += _title_block_dates(body)
    return next(filter(None, map(_parse_adr_date, values)), None)


def _extract_adr_title(content: str) -> str | None:
    """Extract title from the first # heading, stripping any leading number prefix."""
    # The first # heading decides: an empty one has no title, and the
    # next line is not promoted to one.
    title = None
    for line in content.split("\n"):
        if line.startswith("#") and (len(line) == 1 or line[1].isspace()):
            title = line[1:].strip()
            break
    if not title:
        return None
    # Strip leading number prefix like "1. " or "0001 - " or "1: "
    title = re.sub(r"^\d+[\.\:\-\s]+\s*", "", title).strip()
    return title if title else None


def _extract_adr_rationale_parts(content: str) -> list[str]:
    """Extract non-empty Context and Decision bodies (or MADR template headings)."""
    rationale_parts: list[str] = []
    for section_name, madr_name in [
        ("Context", "Context and Problem Statement"),
        ("Decision", "Decision Outcome"),
    ]:
        text = _extract_section(content, section_name) or _extract_section(content, madr_name)
        if text:
            rationale_parts.append(text)
    return rationale_parts


def _extract_adr_rationale(content: str) -> str | None:
    """Extract rationale from Context and Decision, or their MADR template headings."""
    rationale_parts = _extract_adr_rationale_parts(content)
    return "\n\n".join(rationale_parts) if rationale_parts else None


def _has_unclosed_fence(text: str) -> bool:
    """Return True if a fenced code block opened in ``text`` is never closed."""
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in text.splitlines():
        marker = _fence_marker(line)
        if in_fence:
            if (
                marker is not None
                and marker[0] == fence_char
                and marker[1] >= fence_len
                and marker[2]
            ):
                in_fence = False
        elif marker is not None:
            in_fence = True
            fence_char, fence_len = marker[0], marker[1]
    return in_fence


def _extract_adr_rejected(content: str) -> list[str] | None:
    """Extract rejected alternatives from ## Rejected or ## Consequences sections."""
    # Try explicit ## Rejected section first
    for section_name in ["Rejected", "Rejected Alternatives", "Rejected Options"]:
        text = _extract_section(content, section_name)
        if text:
            return _extract_list_items(text)

    # Fall back to ## Consequences — look for rejected alternatives mentioned there
    consequences = _extract_section(content, "Consequences")
    if consequences:
        items = _extract_list_items(consequences)
        # Only return items that look like they mention rejected alternatives
        pat = r"reject|not\s+chos|instead\s+of|ruled\s+out|alternative"
        rejected = [item for item in items if re.search(pat, item, re.IGNORECASE)]
        if rejected:
            return rejected

    return None


# A subsection title under "## Alternatives Considered" that opens with one of
# these deferred/conditional phrasings names an option the source explicitly
# left open, not a rejected one. A "may become valid later" alternative is not a
# named rejected-alternative span, so the strict extractor drops it rather than
# recording it as rejected with no honest rejection rationale.
# Forward-looking, held-open dispositions only. Phrase-anchored on purpose: a
# bare "revisit"/"reconsider" would also match past-tense rejection narration
# ("we revisited X and rejected it"), dropping a genuine rejection as held-open.
_DEFERRED_OPTION_MARKERS: tuple[str, ...] = (
    "may become",
    "might become",
    "may later",
    "maybe later",
    "could become",
    "to be decided",
    "tbd",
    "deferred",
    "defer until",
    "revisit later",
    "revisit after",
    "revisit when",
    "revisit once",
    "reconsider later",
    "reconsider once",
    "postpone",
)


def _extract_adr_alternatives_strict(content: str) -> list[dict] | None:
    """Return one ``{"alternative", "reason", "offset"}`` per ``###`` subsection of an explicit
    Alternatives/Options Considered section; reason is the verbatim body, offset the heading's
    index in ``content``. Deferred-option and empty bodies are skipped; None when none survive."""
    section = _find_alternatives_section(content)
    if section is None:
        return None
    section_text, section_start = section

    entries: list[dict] = []
    for title, body, rel_offset in _iter_subsections(section_text):
        if _is_deferred_option(body):
            continue
        if not body:
            continue
        entries.append(
            {
                "alternative": title,
                "reason": body,
                "offset": section_start + rel_offset,
            }
        )
    return entries or None


def _find_alternatives_section(content: str) -> tuple[str, int] | None:
    """Return ``(body, body_start_offset)`` for a ``## Alternatives Considered`` or
    ``## Options Considered`` section (case-insensitive); the body runs to the next
    h2. None when neither heading is present."""
    pattern = re.compile(
        r"^##\s+(?:Alternatives|Options)\s+Considered\s*$",
        re.MULTILINE | re.IGNORECASE,
    )
    m = pattern.search(content)
    if not m:
        return None
    start = m.end()
    next_heading = re.search(r"^##\s+", content[start:], re.MULTILINE)
    body = content[start : start + next_heading.start()] if next_heading else content[start:]
    return body, start


def _iter_subsections(section_text: str):
    """Yield ``(title, body, offset)`` per ``### <title>`` subsection: the stripped
    verbatim body between headings, and the heading's offset within ``section_text``."""
    heading = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
    matches = list(heading.finditer(section_text))
    for i, m in enumerate(matches):
        title = m.group(1).strip()
        body_start = m.end()
        body_end = matches[i + 1].start() if i + 1 < len(matches) else len(section_text)
        body = section_text[body_start:body_end].strip()
        yield title, body, m.start()


def _is_deferred_option(body: str) -> bool:
    """True when a deferred/conditional marker appears within the opening 200
    lowercased chars of the subsection body."""
    lowered = body.lstrip().lower()
    opening = lowered[:200]
    return any(marker in opening for marker in _DEFERRED_OPTION_MARKERS)


def _drop_leading_emoji(status: str) -> str:
    """Drop leading spaces, tabs, symbols and the invisible characters that can follow an emoji."""
    ignored = ("So", "Mn", "Cf")
    return "".join(
        dropwhile(lambda char: char in " \t" or unicodedata.category(char) in ignored, status)
    )


def _extract_adr_confidence(content: str) -> str:
    """Determine confidence from ## Status section."""
    status_text = _extract_section(content, "Status")
    if status_text:
        status_lower = status_text.lower().strip()
        if re.search(r"\b(accepted|approved)\b", status_lower):
            return "high"
    return "medium"


def _extract_section(content: str, heading: str) -> str | None:
    """Extract the stripped body of a ``## <heading>`` section, trying ``###`` only
    when no h2 of that name exists anywhere; the body runs to the next heading at
    levels 2 up to the matched level. None when the section is missing or empty."""
    for level in (2, 3):
        hashes = "#" * level
        pattern = rf"^{hashes}\s+{re.escape(heading)}\s*$"
        m = re.search(pattern, content, re.MULTILINE | re.IGNORECASE)
        if not m:
            continue

        start = m.end()
        # Boundary is the next heading at the matched level or shallower.
        boundary = re.compile(rf"^#{{2,{level}}}\s+", re.MULTILINE)
        next_heading = boundary.search(content[start:])
        body = content[start : start + next_heading.start()] if next_heading else content[start:]

        body = body.strip()
        return body if body else None

    return None


def _extract_list_items(text: str) -> list[str]:
    """Extract markdown list items from text."""
    items = []
    for line in text.split("\n"):
        line = line.strip()
        m = re.match(r"^[-*]\s+(.+)$", line)
        if m:
            items.append(m.group(1).strip())
    return items


def _printable(name: str) -> str:
    """Return *name*, or its quoted ASCII form when the output cannot show it exactly."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    with contextlib.suppress(UnicodeError):
        if name.isprintable() and name.encode(encoding).decode(encoding) == name:
            return name
    return ascii(name).encode(encoding, "backslashreplace").decode(encoding, "replace")


def _echo_adr_summary(project_name: str, store_path: Path, counts: dict[str, Any]) -> None:
    """Print the ADR import counts, with the notes under the count they belong to."""
    typer.echo(f"Imported ADRs into {project_name}:")
    typer.echo(f"  Store: {store_path}")
    typer.echo(f"  {counts['imported']} ADR(s) imported")
    for name in counts.get("_replaced_files", []):
        typer.echo(f"    - {name}: not valid UTF-8, some characters were replaced")
    for name in counts.get("_unclosed_fence_files", []):
        typer.echo(
            f"    - {name}: Context or Decision ends inside a code block, text may be missing"
        )
    typer.echo(f"  {counts['skipped']} ADR(s) skipped")
    for reason in counts.get("_skipped_reasons", []):
        typer.echo(f"    - {reason}")
    ignored_files = counts.get("_ignored_files", [])
    if ignored_files:
        typer.echo(
            f"  {len(ignored_files)} .md file(s) not imported: ADR files must be named "
            "'<NNN>-title.md' (e.g. 0001-use-postgres.md)"
        )
        for name in ignored_files:
            typer.echo(f"    - {name}")


_Opt_memory_bank = typer.Option(
    None,
    "--memory-bank",
    help=(
        "Path to a Cline/Roo Code Memory Bank (.context/ directory). "
        "decisionLog.md entries must use '## Decision: <title>' headings to import."
    ),
)
_Opt_adr = typer.Option(
    None,
    "--adr",
    help="Path to an Architecture Decision Records directory (files named '<NNN>-title.md').",
)


def import_cmd(
    memory_bank: Path | None = _Opt_memory_bank,
    adr: Path | None = _Opt_adr,
    project: str | None = typer.Option(
        None,
        "--project",
        help="Target project name. Overrides cwd resolution.",
    ),
) -> None:
    """Import context from an external source into the project store.

    Each import captures a snapshot. AGENTS.md is not refreshed here — run 'nauro sync'.
    """
    if memory_bank is None and adr is None:
        typer.echo(
            "Error: specify --memory-bank <path> or --adr <path>. See nauro import --help",
            err=True,
        )
        raise typer.Exit(code=1)

    project_name, store_path = resolve_target_project(project)
    with legacy_write_guard(store_path, "import"):
        if memory_bank is not None:
            mb = Path(memory_bank)
            if not mb.is_dir():
                typer.echo(f"Error: '{memory_bank}' is not a directory.", err=True)
                raise typer.Exit(code=1)
            if not _is_memory_bank(mb):
                typer.echo(
                    f"Error: '{memory_bank}' has no projectBrief.md (or projectbrief.md), "
                    "activeContext.md, techContext.md, decisionLog.md or progress.md. "
                    "Not a valid Memory Bank directory.",
                    err=True,
                )
                raise typer.Exit(code=1)

            counts = _import_memory_bank(mb, store_path)

            typer.echo(f"Imported Memory Bank into {project_name}:")
            typer.echo(f"  Store: {store_path}")
            typer.echo(f"  {counts['files_merged']} file(s) merged")
            typer.echo(f"  {counts['decisions']} decision(s) imported")
            if counts.get("decisionlog_unparsed"):
                typer.echo(
                    "  Warning: decisionLog.md had content but no entries matched the "
                    "expected '## Decision: <title>' heading - 0 decisions imported. "
                    "Re-check the heading format (see 'nauro import --help').",
                    err=True,
                )
            if counts["_left_out"]:
                typer.echo(f"  {len(counts['_left_out'])} .md file(s) not imported:")
            for name in counts["_left_out"]:
                typer.echo(f"    - {_printable(name)}")
            typer.echo("  Next: run 'nauro sync' to update AGENTS.md in associated repos")

            echo_post_commit(
                store_path, snapshot_trigger="import: memory-bank", regenerate_agents_md=False
            )

        if adr is not None:
            adr_path = Path(adr)
            if not adr_path.is_dir():
                typer.echo(f"Error: '{adr}' is not a directory.", err=True)
                raise typer.Exit(code=1)

            adr_counts = _import_adrs(adr_path, store_path)

            _echo_adr_summary(project_name, store_path, adr_counts)
            if adr_counts["imported"] == 0 and adr_counts["skipped"] == 0:
                typer.echo(
                    "  Warning: no ADRs imported. Files must be named '<NNN>-title.md' "
                    "(e.g. 0001-use-postgres.md); other .md files are ignored.",
                    err=True,
                )
            typer.echo("  Next: run 'nauro sync' to update AGENTS.md in associated repos")

            echo_post_commit(store_path, snapshot_trigger="import: adr", regenerate_agents_md=False)
