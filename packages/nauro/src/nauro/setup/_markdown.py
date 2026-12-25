"""Markdown code fences shared by AGENTS.md and the Claude Code bridge."""

from collections.abc import Iterator


class UnclosedFenceError(ValueError):
    """A code fence extends to the end of the document."""


def _fence_marker(line: str) -> tuple[str, int, bool] | None:
    """Classify a code-fence line as ``(char, run_length, closes_only)``, else None.
    A fence is a run of 3+ backticks or tildes indented at most 3 spaces; ``closes_only`` is True
    when only whitespace follows the run; a backtick in the info string voids backtick fences only.
    """
    indent = len(line) - len(line.lstrip(" "))
    if indent > 3:
        return None
    rest = line[indent:]
    for char in ("`", "~"):
        if rest.startswith(char * 3):
            run = len(rest) - len(rest.lstrip(char))
            info = rest[run:]
            if char == "`" and "`" in info:
                return None
            return char, run, info.strip() == ""
    return None


def unfenced_lines(lines: list[str], *, require_closed: bool = False) -> Iterator[tuple[int, str]]:
    """Yield ``(index, line)`` for the lines that sit outside fenced code blocks.
    A fence is closed only by the same delimiter character with a run at least as long
    as the opener.
    """
    in_fence = False
    fence_char = ""
    fence_len = 0
    for index, line in enumerate(lines):
        marker = _fence_marker(line)
        if in_fence:
            if (
                marker is not None
                and marker[0] == fence_char
                and marker[1] >= fence_len
                and marker[2]
            ):
                in_fence = False
            continue
        if marker is not None:
            in_fence = True
            fence_char, fence_len = marker[0], marker[1]
            continue
        yield index, line
    if in_fence and require_closed:
        raise UnclosedFenceError
