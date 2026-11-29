"""Surface-level parity for the local ``update_state`` adapters.

After the kernel cutover, every local surface that exposes
``update_state`` must produce the same envelope for the same arguments
against the same store. Three wirings participate here:

* ``tool_update_state`` — the direct adapter call. Returns the canonical
  dict envelope every other surface is derived from.
* ``nauro update-state`` — the CLI auto-gen command. Reaches the adapter
  through the Typer entry point and prints the envelope as JSON.
* The stdio MCP ``update_state`` tool — for FastMCP compatibility this
  surface returns a human-readable string instead of the dict envelope.
  We assert it matches the canonical string rendered from the tool
  envelope; it does not participate in dict equality.

The HTTP FastAPI server does not expose an ``/update_state`` endpoint;
equality across the three surfaces above is the parity guarantee at
this layer.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from nauro.cli.main import app as cli_app
from nauro.constants import REPO_CONFIG_MODE_LOCAL
from nauro.mcp import stdio_server as stdio_module
from nauro.mcp.stdio_server import update_state as stdio_update_state
from nauro.mcp.tools import tool_update_state
from nauro.store.registry import register_project_v2
from nauro.store.repo_config import save_repo_config
from nauro.templates.scaffolds import scaffold_project_store
from tests.conftest import register_v2_repo

pytestmark = pytest.mark.usefixtures("no_cloud_push")


@pytest.fixture
def seeded_repo(tmp_path, monkeypatch):
    """Register a project, scaffold the store, and chdir into the repo."""
    result = register_v2_repo(tmp_path, "parity-update-state", monkeypatch=monkeypatch)
    return result.pid, result.store_path


@pytest.fixture
def overlap_repo(tmp_path, monkeypatch):
    """Repo whose state_current.md carries a bullet primed for keyword overlap."""
    repo = tmp_path / "repo"
    repo.mkdir()
    pid, store_path = register_project_v2(
        "parity-update-state-overlap",
        [repo],
        mode=REPO_CONFIG_MODE_LOCAL,
    )
    save_repo_config(
        repo,
        {
            "mode": REPO_CONFIG_MODE_LOCAL,
            "id": pid,
            "name": "parity-update-state-overlap",
        },
    )
    scaffold_project_store("parity-update-state-overlap", store_path)
    (store_path / "state_current.md").write_text("- Implemented OAuth login flow with PKCE\n")
    monkeypatch.chdir(repo)
    return pid, store_path


def _cli_envelope(args: list[str]) -> tuple[int, dict | None, str]:
    """Invoke the auto-gen CLI command and parse the JSON envelope."""
    runner = CliRunner()
    result = runner.invoke(cli_app, ["update-state", *args])
    envelope: dict | None
    if result.stdout.strip():
        try:
            envelope = json.loads(result.stdout)
        except json.JSONDecodeError:
            envelope = None
    else:
        envelope = None
    return result.exit_code, envelope, result.output


def test_ok_envelope_matches_across_tool_and_cli(seeded_repo):
    pid, store_path = seeded_repo

    tool_envelope = tool_update_state(store_path, "Shipped the parity test")
    # Each surface mutates the same store, so seed a fresh delta per surface
    # to keep the envelope shape the same (no warning) and exercise the rotation.
    exit_code, cli_envelope, output = _cli_envelope(["Shipped the CLI surface"])
    assert exit_code == 0, output
    # Every local surface now carries project identity alongside store.
    assert tool_envelope.pop("project")["id"] == pid
    assert cli_envelope.pop("project")["id"] == pid
    assert tool_envelope == {"store": "local", "status": "ok"}
    assert cli_envelope == {"store": "local", "status": "ok"}

    stdio_string = stdio_update_state(delta="Shipped the stdio surface", project_id=pid)
    assert stdio_string == "State updated."


def test_warning_envelope_matches_across_tool_and_cli(overlap_repo):
    pid, store_path = overlap_repo

    tool_envelope = tool_update_state(store_path, "Implemented OAuth refresh logic with PKCE")
    assert tool_envelope["store"] == "local"
    assert tool_envelope["status"] == "ok"
    assert "warning" in tool_envelope
    assert "keywords" in tool_envelope["warning"].lower()

    # Re-seed the overlap line because the previous tool call rotated it
    # into state_history.md.
    (store_path / "state_current.md").write_text("- Implemented OAuth login flow with PKCE\n")
    exit_code, cli_envelope, output = _cli_envelope(["Implemented OAuth refresh logic with PKCE"])
    assert exit_code == 0, output
    assert cli_envelope == tool_envelope

    (store_path / "state_current.md").write_text("- Implemented OAuth login flow with PKCE\n")
    stdio_string = stdio_update_state(
        delta="Implemented OAuth refresh logic with PKCE",
        project_id=pid,
    )
    # The warning branch, clean: the kernel's advisory and nothing else.
    assert stdio_string == f"State updated. {tool_envelope['warning']}"


def test_missing_store_guidance_matches_across_surfaces(missing_store):
    tool_envelope = tool_update_state(missing_store, "anything")
    assert tool_envelope["store"] == "local"
    assert tool_envelope["status"] == "error"
    assert "nauro init" in tool_envelope["guidance"]

    # CLI auto-gen prints the envelope to stdout, then exits 1 with the
    # guidance routed to stderr.
    exit_code, cli_envelope, output = _cli_envelope(["anything"])
    assert exit_code == 1
    assert "nauro init" in output


def test_length_rejection_matches_across_tool_and_cli(seeded_repo):
    pid, store_path = seeded_repo
    overlong = "x" * 10_000

    tool_envelope = tool_update_state(store_path, overlong)
    assert tool_envelope["store"] == "local"
    assert tool_envelope["status"] == "rejected"
    assert tool_envelope["error"]["kind"] == "rejected"
    assert "exceeds" in tool_envelope["error"]["reason"].lower()

    exit_code, cli_envelope, output = _cli_envelope([overlong])
    # The auto-gen exit-code branch fires on the ``error`` / ``status: "error"``
    # paths; a length rejection surfaces as ``status: "rejected"`` which exits 0
    # but still carries the rejection reason in the printed envelope.
    assert exit_code == 0, output
    assert cli_envelope == tool_envelope


def test_blank_rejection_matches_across_tool_and_cli(seeded_repo):
    pid, store_path = seeded_repo
    blank = "   "
    reason = (
        "Delta is blank. Pass the new current state as text. The current state was not changed."
    )

    tool_envelope = tool_update_state(store_path, blank)
    assert tool_envelope["store"] == "local"
    assert tool_envelope["status"] == "rejected"
    assert tool_envelope["error"]["kind"] == "rejected"
    assert tool_envelope["error"]["reason"] == reason

    exit_code, cli_envelope, output = _cli_envelope([blank])
    # A blank rejection is ``status: "rejected"``, which exits 0 with the
    # reason in the printed envelope, the same as a length rejection.
    assert exit_code == 0, output
    assert cli_envelope == tool_envelope

    assert stdio_update_state(delta=blank, project_id=pid) == reason


def _raise_oserror(*_args: object, **_kwargs: object) -> int:
    raise OSError("disk full")


class TestStdioCarriesTheAssessment:
    """The flat stdio string must say what the envelope says."""

    def test_a_degraded_run_names_the_step(self, seeded_repo, monkeypatch):
        pid, _store_path = seeded_repo
        monkeypatch.setattr("nauro.store.post_commit.capture_snapshot", _raise_oserror)

        stdio_string = stdio_update_state(delta="Shipped the caching layer.", project_id=pid)

        assert stdio_string.startswith("State updated.")
        assert "snapshot capture failed" in stdio_string
        assert "disk full" in stdio_string

    def test_the_kernel_warning_and_the_degraded_step_both_survive(self, overlap_repo, monkeypatch):
        pid, _store_path = overlap_repo
        monkeypatch.setattr("nauro.store.post_commit.capture_snapshot", _raise_oserror)

        stdio_string = stdio_update_state(
            delta="Implemented OAuth refresh logic with PKCE", project_id=pid
        )

        assert stdio_string.startswith("State updated. ")
        assert "keywords" in stdio_string.lower()
        assert "snapshot capture failed" in stdio_string

    def test_a_clean_run_is_byte_identical(self, seeded_repo):
        pid, _store_path = seeded_repo

        assert stdio_update_state(delta="Shipped the stdio surface", project_id=pid) == (
            "State updated."
        )


class TestStdioNamesEveryStatus:
    """A status that wrote nothing must never read as a completed write.

    The stdio surface answers with one line, so a status it does not read is
    a status the agent never learns about. Each cell below wrote nothing to
    the store, and each one used to answer "State updated."
    """

    def test_an_over_length_delta_reports_the_rejection(self, seeded_repo):
        pid, store_path = seeded_repo
        before = (store_path / "state_current.md").read_text()

        stdio_string = stdio_update_state(delta="x" * 10_000, project_id=pid)

        assert "State updated." not in stdio_string
        assert "exceeds" in stdio_string.lower()
        # The kernel's own reason, and nothing bolted on.
        rejection = tool_update_state(store_path, "x" * 10_000)
        assert stdio_string == rejection["error"]["reason"]
        assert (store_path / "state_current.md").read_text() == before

    def test_a_noop_reports_that_nothing_was_written(self, seeded_repo):
        pid, store_path = seeded_repo
        # No state_current.md and no legacy state.md: the kernel early-returns
        # without writing.
        (store_path / "state_current.md").unlink()

        stdio_string = stdio_update_state(delta="Shipped the stdio surface", project_id=pid)

        assert tool_update_state(store_path, "probe")["status"] == "noop"
        assert "State updated." not in stdio_string
        assert stdio_string == (
            "No write was made. The store has no state file to update. "
            "Run 'nauro status' for the store path, then restore state_current.md there."
        )
        assert not (store_path / "state_current.md").exists()

    def test_a_store_lost_after_resolution_reports_the_guidance(
        self, seeded_repo, tmp_path, monkeypatch
    ):
        """The store-missing race: resolution succeeded, then the store went."""
        pid, _store_path = seeded_repo
        vanished = tmp_path / "vanished-store"
        monkeypatch.setattr(stdio_module, "resolve_store", lambda *_a, **_kw: vanished)

        stdio_string = stdio_update_state(delta="Shipped the stdio surface", project_id=pid)

        assert "State updated." not in stdio_string
        assert stdio_string == tool_update_state(vanished, "probe")["guidance"]
