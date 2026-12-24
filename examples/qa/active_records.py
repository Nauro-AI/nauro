#!/usr/bin/env python3
"""Count active records four ways and compare them with ``scripts/qa_runner.py``.

Usage::

    python examples/qa/active_records.py report > plain.json
    python examples/qa/active_records.py report --recheck genuine > genuine.json

``report`` runs this same file as the program under test, through ``count``. Exit 0
means a whole report was written, not that every requirement was met.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

VARIANTS = ("base", "changed", "superficial", "genuine")
RECORDS = b"r1 on\nr2 on\nr3 on\nr4 on\nr5 on\nr6 on\nr7 on\nr8 off\n"


def count_active(variant: str, states: list[str]) -> int:
    """Count the records that are on, the way one version of the program would."""
    if variant == "base":
        return sum(state == "on" for state in states)
    if variant == "genuine":
        return sum({"on": 1, "off": 0}[state] for state in states)
    try:
        return sum(int(state) for state in states)
    except ValueError:
        if variant == "superficial":
            return 0
        raise


def count(variant: str) -> bytes:
    """Count the records on stdin with one variant."""
    lines = sys.stdin.buffer.read().decode("ascii").splitlines()
    return b"%d\n" % count_active(variant, [line.split()[1] for line in lines])


def report(recheck: str | None) -> bytes:
    """Compare the changed variant with the base, and optionally recheck a repair."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    from qa_runner import Case, Target, compare_targets

    def target(variant: str) -> Target:
        arguments = ("-I", "-S", "-B", Path(__file__).resolve(), "count", variant)
        return Target(f"count-{variant}", Path(sys.executable), arguments)

    cases = (
        Case("no-records", "Empty input counts as zero.", b"", b"0\n"),
        Case("eight-records", "Seven of eight records are on.", RECORDS, b"7\n"),
    )
    return compare_targets(
        cases,
        target("base"),
        target("changed"),
        recheck=target(recheck) if recheck else None,
        synthetic=True,
        show_stdout=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare four ways to count active records.")
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("count").add_argument("variant", choices=VARIANTS)
    modes.add_parser("report").add_argument("--recheck", choices=("superficial", "genuine"))
    args = parser.parse_args()
    output = count(args.variant) if args.mode == "count" else report(args.recheck)
    sys.stdout.buffer.write(output)


if __name__ == "__main__":
    main()
