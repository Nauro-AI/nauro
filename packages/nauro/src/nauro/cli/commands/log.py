"""nauro log — List recent snapshots with metadata."""

import json
from pathlib import Path

import typer
from nauro_core.decision_model import Decision
from nauro_core.operations.decision_lookup import scan_decision_records, scan_decisions
from nauro_core.operations.store import Store

from nauro.cli.generation_reads import (
    generation_line,
    render_installed,
    require_legacy_snapshots,
)
from nauro.cli.utils import resolve_target_project, warn_unreadable_decisions
from nauro.store.filesystem_store import FilesystemStore
from nauro.store.snapshot import list_snapshots, load_snapshot


def log(
    ctx: typer.Context,
    limit: int = typer.Option(10, "--limit", "-n", help="Number of snapshots to show."),
    full: bool = typer.Option(
        False,
        "--full",
        help="Show complete snapshot content instead of metadata.",
    ),
    all_decisions: bool = typer.Option(
        False,
        "--all",
        help="Show all decisions including superseded ones (only with --decisions).",
    ),
    decisions: bool = typer.Option(
        False,
        "--decisions",
        help="Show decision list instead of snapshots.",
    ),
    project: str | None = typer.Option(
        None,
        "--project",
        help="Target project name. Overrides cwd resolution.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Emit the listing as machine-readable JSON.",
    ),
) -> None:
    """List recent snapshots with version, timestamp, and trigger.

    --decisions lists the decision history instead; --all includes superseded.
    """
    if not decisions and limit < 1:
        raise typer.BadParameter("must be 1 or greater", param_hint="--limit")

    _project_name, store_path = resolve_target_project(project)

    _warn_ignored_options(ctx, decisions=decisions, full=full, all_decisions=all_decisions)

    if decisions:
        captured = render_installed(store_path, _generation_decisions)
        if captured is None:
            all_decs, decision_failures = scan_decisions(FilesystemStore(store_path))
            warn_unreadable_decisions(decision_failures)
        else:
            all_decs, identity = captured
            if not json_output:
                typer.echo(generation_line(identity))
        if json_output:
            _emit_decisions_json(all_decs, show_all=all_decisions)
        else:
            _show_decisions(all_decs, show_all=all_decisions)
        return

    require_legacy_snapshots(store_path)
    snapshots = list_snapshots(store_path)

    if json_output:
        shown = snapshots[:limit]
        if full:
            shown = [load_snapshot(store_path, snap["version"]) for snap in shown]
        typer.echo(json.dumps(shown, indent=2))
        return

    if not snapshots:
        typer.echo("No snapshots yet. Run 'nauro sync' to create the first one.")
        return

    shown = snapshots[:limit]

    if full:
        _show_full(store_path, shown)
    else:
        _show_summary(store_path, shown)


def _warn_ignored_options(
    ctx: typer.Context, *, decisions: bool, full: bool, all_decisions: bool
) -> None:
    """Warn on stderr about an option that does not apply to the listing asked for."""
    if decisions:
        if full:
            typer.echo("Warning: --full does not apply with --decisions; ignored.", err=True)
        if _passed_on_command_line(ctx, "limit"):
            typer.echo("Warning: --limit does not apply with --decisions; ignored.", err=True)
    elif all_decisions:
        typer.echo("Warning: --all applies only with --decisions; ignored.", err=True)


def _passed_on_command_line(ctx: typer.Context, name: str) -> bool:
    """Whether ``name`` was given on the command line rather than defaulted.

    Compared by name: typer vendors click, so its ParameterSource is not click's.
    """
    source = ctx.get_parameter_source(name)
    return source is not None and source.name == "COMMANDLINE"


def _generation_decisions(store: Store) -> list[Decision]:
    """Every parseable decision of the installed generation, sorted by number."""
    records, _failures, _stems = scan_decision_records(store)
    return [record.decision for record in records]


def _decision_rows(all_decs: list[Decision], *, show_all: bool) -> list[dict]:
    """Decision listing rows, superseded entries filtered unless ``show_all``."""
    return [
        {
            "num": d.num,
            "status": str(d.status.value),
            "version": d.version,
            "title": d.title,
            "superseded_by": d.superseded_by,
        }
        for d in all_decs
        if show_all or str(d.status.value) != "superseded"
    ]


def _emit_decisions_json(all_decs: list[Decision], *, show_all: bool) -> None:
    typer.echo(json.dumps(_decision_rows(all_decs, show_all=show_all), indent=2))


def _show_decisions(all_decs: list[Decision], show_all: bool = False) -> None:
    """Display decision list with status."""
    if not all_decs:
        typer.echo("No decisions yet.")
        return

    typer.echo(f"{'ID':<8} {'Status':<14} {'V':<4} {'Title'}")
    typer.echo("-" * 70)

    for d in all_decs:
        status = str(d.status.value)
        if not show_all and status == "superseded":
            continue

        if status == "superseded":
            superseded_by = d.superseded_by or "?"
            typer.echo(f"{d.num:03d}      [SUPERSEDED] v{d.version:<3} {d.title} → {superseded_by}")
        else:
            typer.echo(f"{d.num:03d}      active       v{d.version:<3} {d.title}")


def _one_line(trigger: str | None) -> str:
    """Collapse every run of whitespace in a trigger to one space, or "-" if empty."""
    return " ".join((trigger or "").split()) or "-"


def _show_summary(store_path: Path, snapshots: list[dict]) -> None:
    """Display snapshot metadata table."""
    typer.echo(f"{'Version':<10} {'Timestamp':<22} {'Trigger'}")
    typer.echo("-" * 60)

    for snap in snapshots:
        version = f"v{snap['version']:03d}"
        ts = snap["timestamp"][:19].replace("T", " ")
        trigger = _one_line(snap.get("trigger"))

        if len(trigger) > 30:
            trigger = trigger[:27] + "..."

        typer.echo(f"{version:<10} {ts:<22} {trigger}")


def _show_full(store_path: Path, snapshots: list[dict]) -> None:
    """Display full snapshot content."""
    for i, snap_meta in enumerate(snapshots):
        if i > 0:
            typer.echo("\n" + "=" * 60 + "\n")

        snap = load_snapshot(store_path, snap_meta["version"])
        version = f"v{snap['version']:03d}"
        ts = snap["timestamp"][:19].replace("T", " ")
        trigger = _one_line(snap.get("trigger"))

        typer.echo(f"Snapshot {version}  |  {ts}  |  {trigger}")
        typer.echo("-" * 60)

        files = snap.get("files", {})
        for filename in sorted(files):
            typer.echo(f"\n--- {filename} ---")
            typer.echo(files[filename].rstrip())
