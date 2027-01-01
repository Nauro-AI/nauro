"""Ask every CLI command for its help and fail if one of them crashes.

Run it with the interpreter of an environment that has nauro installed.
"""

import sys
from typing import Any

import typer
from typer.testing import CliRunner

from nauro.cli.main import app


def command_paths(command: Any, path: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    """Return the path of ``command`` and of every command below it."""
    paths = [path]
    for name, child in getattr(command, "commands", {}).items():
        paths.extend(command_paths(child, (*path, name)))
    return paths


def main() -> int:
    paths = command_paths(typer.main.get_command(app))
    if len(paths) == 1:
        print("no subcommands found", file=sys.stderr)
        return 1
    failures = 0
    for path in paths:
        result = CliRunner().invoke(app, [*path, "--help"])
        if result.exit_code != 0:
            failures += 1
            print(f"{' '.join(('nauro', *path))} --help: {result.exception!r}", file=sys.stderr)
    print(f"{len(paths) - failures} of {len(paths)} help pages work")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
