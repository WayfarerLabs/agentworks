"""Batch session reconciliation shares the stored-target runtime invocation."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from agentworks.cli import app
from agentworks.db import PID_STOPPED, DesiredRuntimeState, SessionRuntimeSnapshot, SessionStatus, VMStatus
from agentworks.errors import NotFoundError, StateError, ValidationError
from agentworks.runtime_state import reconcile_session
from agentworks.runtime_state._models import Outcome
from agentworks.sessions import manager
from tests.runtime_state.runtime_support import REFUSE, running_session, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


@pytest.fixture
def reconcile_cli(db, make_config, monkeypatch):
    config = make_config()
    monkeypatch.setattr("agentworks.cli.commands.session.get_db", lambda: db)
    monkeypatch.setattr("agentworks.config.load_config", lambda: config)

    def invoke(*args):
        return CliRunner().invoke(app, ["--non-interactive", "session", "reconcile", *args])

    return invoke


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["work", "--all"],
        ["work", "--vm", "box"],
        ["work", "--workspace", "ws-box"],
        ["work", "--agent", "builder"],
        ["work", "--harness-integration", "shell"],
        ["work", "--console", "view"],
        ["work", "--admin"],
        ["--all", "--admin", "--agent", "builder"],
    ],
)
def test_invalid_reconcile_selectors_do_not_open_state_or_load_config(monkeypatch, arguments):
    def forbidden(*args, **kwargs):
        pytest.fail("rejected selectors accessed state, config, or interaction policy")

    monkeypatch.setattr("agentworks.cli.commands.session.get_db", forbidden)
    monkeypatch.setattr("agentworks.config.load_config", forbidden)
    monkeypatch.setattr("agentworks.cli.commands.session.ordinary_tty_interaction_policy", forbidden)

    result = CliRunner().invoke(app, ["session", "reconcile", *arguments])
    assert result.exit_code == 2


@pytest.mark.parametrize(
    "selectors",
    [
        {},
        {"name": "work", "all_sessions": True},
        {"name": "work", "workspace_name": "ws-box"},
        {"all_sessions": True, "admin_only": True, "agent_name": "builder"},
    ],
)
def test_reconcile_service_also_validates_selectors(selectors):
    with pytest.raises(ValidationError) as caught:
        reconcile_session(object(), object(), interaction=REFUSE, **selectors)
    assert caught.value.entity_kind == "session"


def test_invalid_interaction_is_rejected_before_filtering_empty_batch(db, make_config, monkeypatch):
    monkeypatch.setattr(manager, "filter_sessions", lambda *a, **k: pytest.fail("selected sessions"))

    with pytest.raises(StateError):
        reconcile_session(db, make_config(), all_sessions=True, interaction="refuse")


@pytest.mark.parametrize(
    ("arguments", "entity_kind"),
    [
        (["missing"], "session"),
        (["--all", "--vm", "box,missing"], "vm"),
        (["--all", "--workspace", "ws-box,missing"], "workspace"),
        (["--all", "--agent", "missing"], "agent"),
        (["--all", "--harness-integration", "shell,missing"], "harness-integration"),
        (["--all", "--console", "missing"], "console"),
    ],
)
def test_reconcile_unknown_name_is_a_domain_error(db, reconcile_cli, arguments, entity_kind):
    seed_vm(db, "box")
    seed_session(db, "work", "box")

    result = reconcile_cli(*arguments)

    assert result.exit_code != 0
    assert isinstance(result.exception, NotFoundError)
    assert result.exception.entity_kind == entity_kind
    assert result.exception.entity_name == "missing"


@pytest.mark.parametrize("dry_run", [False, True], ids=["apply", "preview"])
def test_reconcile_empty_selection_succeeds_without_runtime_work(db, reconcile_cli, monkeypatch, dry_run):
    seed_vm(db, "empty")
    seed_vm(db, "other")
    seed_session(db, "outside", "other")
    before = db.list_sessions()
    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", lambda *a, **k: pytest.fail("loaded registry"))

    result = reconcile_cli("--all", "--vm", "empty", *(["--dry-run"] if dry_run else []))

    assert result.exit_code == 0, result.output
    assert db.list_sessions() == before


@pytest.mark.parametrize("dry_run", [False, True], ids=["apply", "preview"])
def test_reconcile_batch_applies_each_selected_target(db, reconcile_cli, runtime, monkeypatch, dry_run):
    powers, statuses, events = runtime
    seed_vm(db, "box", target=DesiredRuntimeState.ON_DEMAND)
    powers["box"] = VMStatus.STOPPED
    seed_vm(db, "peer")
    seed_vm(db, "outside")
    seed_session(db, "restore", "box")
    running_session(db, statuses, "retire", "peer")
    running_session(db, statuses, "healthy", "peer")
    running_session(db, statuses, "agent-work", "peer", agent=True)
    retired = db.get_session("retire")
    assert retired is not None
    db.set_session_desired_runtime_state(
        "retire", DesiredRuntimeState.STOPPED, expected_session_uuid=retired.session_uuid
    )
    seed_session(db, "outside-console", "box")
    seed_session(db, "outside-vm", "outside")
    for vm, names in [
        ("box", ["restore"]),
        ("peer", ["retire", "healthy", "agent-work"]),
        ("outside", ["outside-vm"]),
    ]:
        db.insert_console(f"view-{vm}", vm)
        for name in names:
            db.add_console_session(f"view-{vm}", name, [])
    before = {row.name: row for row in db.list_sessions()}
    consoles = db.list_consoles()
    vms = {row.name: row for row in db.list_vms()}

    def teardown(session, **kwargs):
        events.append(("session-stop", session.name))
        db.compare_and_set_session_stopped(SessionRuntimeSnapshot.from_session(session))
        statuses[session.name] = SessionStatus.STOPPED

    monkeypatch.setattr(manager, "_verified_session_access", lambda *a, **k: k["admin"])
    monkeypatch.setattr(manager, "_teardown_session", teardown)
    rendered: list[dict[tuple[str, str], Outcome]] = []

    def collect(rows, **kwargs):
        rendered.append({(row.kind, row.name): row.outcome for row in rows if row.kind == "session"})

    monkeypatch.setattr("agentworks.runtime_state._preview.render_results", collect)
    monkeypatch.setattr("agentworks.runtime_state._service.render_results", collect)
    if dry_run:
        monkeypatch.setattr(
            "agentworks.native_locks._sets._acquire", lambda *a, **k: pytest.fail("preview took a native lock")
        )

    result = reconcile_cli(
        "--all",
        "--vm",
        "box, peer",
        "--console",
        "view-box, view-peer, view-outside",
        "--harness-integration",
        "shell",
        "--admin",
        *(["--dry-run"] if dry_run else []),
    )

    assert result.exit_code == 0, result.exception
    assert rendered == [
        {
            ("session", "restore"): Outcome.CHANGED,
            ("session", "retire"): Outcome.CHANGED,
            ("session", "healthy"): Outcome.UNCHANGED,
        }
    ]
    after = {row.name: row for row in db.list_sessions()}
    after_vms = {row.name: row for row in db.list_vms()}
    assert db.list_consoles() == consoles
    assert after_vms["box"].desired_runtime_state is DesiredRuntimeState.ON_DEMAND
    assert after_vms["peer"] == vms["peer"]
    assert after_vms["outside"] == vms["outside"]
    assert {name: row.desired_runtime_state for name, row in after.items()} == {
        name: row.desired_runtime_state for name, row in before.items()
    }
    if dry_run:
        assert events == []
        assert after == before
        assert after_vms == vms
    else:
        assert [event for event in events if event[0] != "hold"] == [
            ("vm-start", "box"),
            ("session-start", "restore"),
            ("session-stop", "retire"),
        ]
        assert after["restore"].pid is not None and after["restore"].pid > 0
        assert after["retire"].pid == PID_STOPPED
        for name in ("healthy", "agent-work", "outside-console", "outside-vm"):
            assert after[name] == before[name]


def test_reconcile_batch_reports_blocks_and_converges_independent_session(db, reconcile_cli, runtime, monkeypatch):
    powers, _, events = runtime
    seed_vm(db, "off", target=DesiredRuntimeState.STOPPED)
    powers["off"] = VMStatus.STOPPED
    seed_session(db, "parent-blocked", "off")
    seed_vm(db, "on")
    seed_session(db, "needs-adoption", "on")
    db._conn.execute("UPDATE sessions SET desired_runtime_state = NULL WHERE name = 'needs-adoption'")
    db._conn.commit()
    seed_session(db, "restore", "on")
    before = {row.name: row for row in db.list_sessions()}
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._service.render_results", lambda rows: rendered.extend(rows))

    result = reconcile_cli("--all")

    assert result.exit_code != 0
    assert isinstance(result.exception, StateError)
    assert result.exception.entity_name is None
    assert {(row.kind, row.name): row.outcome for row in rendered} == {
        ("session", "parent-blocked"): Outcome.BLOCKED,
        ("session", "needs-adoption"): Outcome.BLOCKED,
        ("session", "restore"): Outcome.CHANGED,
    }
    assert ("session-start", "restore") in events
    assert all(vm != "off" for _, vm in events)
    for name in ("parent-blocked", "needs-adoption"):
        assert db.get_session(name) == before[name]


@pytest.mark.parametrize("dry_run", [False, True], ids=["apply", "preview"])
def test_batch_reconcile_blocks_missing_parents_and_converges_peer(db, reconcile_cli, runtime, monkeypatch, dry_run):
    _, _, events = runtime
    seed_vm(db, "good")
    seed_vm(db, "gone")
    seed_vm(db, "workspace-parent")
    seed_session(db, "restore", "good")
    seed_session(db, "lost-vm", "gone")
    seed_session(db, "lost-workspace", "workspace-parent", target=DesiredRuntimeState.STOPPED)
    db._conn.execute("PRAGMA foreign_keys = OFF")
    db._conn.execute("DELETE FROM vms WHERE name = 'gone'")
    db._conn.execute("DELETE FROM workspaces WHERE name = 'ws-workspace-parent'")
    db._conn.commit()
    db._conn.execute("PRAGMA foreign_keys = ON")
    before = {row.name: row for row in db.list_sessions()}
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._service.render_results", lambda rows: rendered.append(rows))
    monkeypatch.setattr(
        "agentworks.runtime_state._preview.render_results", lambda rows, **kwargs: rendered.append(rows)
    )

    result = reconcile_cli("--all", *(["--dry-run"] if dry_run else []))

    assert result.exit_code != 0
    assert isinstance(result.exception, StateError)
    assert len(rendered) == 1
    assert {(row.kind, row.name): row.outcome for row in rendered[0]} == {
        ("session", "lost-vm"): Outcome.BLOCKED,
        ("session", "lost-workspace"): Outcome.BLOCKED,
        ("session", "restore"): Outcome.CHANGED,
    }
    for session, parent_kind, parent_name in (
        ("lost-vm", "vm", "gone"),
        ("lost-workspace", "workspace", "ws-workspace-parent"),
    ):
        assert db.get_session(session) == before[session]
        named = reconcile_cli(session, *(["--dry-run"] if dry_run else []))
        assert named.exit_code != 0
        assert isinstance(named.exception, NotFoundError)
        assert named.exception.entity_kind == parent_kind
        assert named.exception.entity_name == parent_name
    if dry_run:
        assert events == []
        assert db.get_session("restore") == before["restore"]
    else:
        assert ("session-start", "restore") in events
        assert all(name == "good" for action, name in events if action == "hold")
        after = db.get_session("restore")
        assert after is not None
        assert after.desired_runtime_state is DesiredRuntimeState.RUNNING
