"""Parent shutdown cannot erase authoritative teardown or persistence failures."""

from __future__ import annotations

from contextlib import closing
from uuid import uuid4

import pytest

from agentworks.db import (
    PID_STOPPED,
    Database,
    DatabaseDriverError,
    DesiredRuntimeState,
    SessionRuntimeSnapshot,
    SessionStatus,
    VMStatus,
)
from agentworks.errors import ExternalError, StateError
from agentworks.runtime_state import reconcile_session
from agentworks.sessions import manager
from agentworks.sessions.manager import _teardown
from tests.runtime_state.runtime_support import REFUSE, running_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


@pytest.mark.parametrize("failure_stage", ["native", "cas", "observer"])
def test_parent_shutdown_preserves_bulk_failure_and_successful_sibling(
    db, make_config, runtime, monkeypatch, failure_stage
):
    powers, statuses, _ = runtime
    seed_vm(db, "box")
    for name in ["bad", "good"]:
        running_session(db, statuses, name, "box")
    before = db.get_session("bad")

    def execute(plan):
        powers["box"] = VMStatus.STOPPED
        if plan.session_name == "bad" and failure_stage == "native":
            raise ExternalError("uncertain native teardown")

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    original_cas = db.compare_and_set_session_stopped

    def cas(expected):
        if expected.name == "bad" and failure_stage == "cas":
            raise DatabaseDriverError("stopped persistence refused")
        original_cas(expected)

    monkeypatch.setattr(db, "compare_and_set_session_stopped", cas)
    import agentworks.runtime_state._session_batch_stop as stop

    original_notify = stop.notify

    def notify(state):
        if state.work.target.name == "bad" and failure_stage == "observer":
            raise RuntimeError("completion recording refused")
        original_notify(state)

    monkeypatch.setattr(stop, "notify", notify)
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._session_batch.render", lambda rows: rendered.extend(rows))
    with pytest.raises(StateError):
        manager.stop_all_sessions(db, make_config(), interaction=REFUSE, yes=True)

    outcomes = {row.name: row.status for row in rendered}
    assert outcomes == {"bad": "success" if failure_stage == "observer" else "failed", "good": "success"}
    current = db.get_session("bad")
    assert current.pid == (PID_STOPPED if failure_stage == "observer" else before.pid)
    assert current.session_uuid == before.session_uuid
    assert db.get_session("good").pid == PID_STOPPED
    assert all(row.desired_runtime_state is DesiredRuntimeState.STOPPED for row in db.list_sessions())


@pytest.mark.parametrize("operation", ["named", "serial-bulk"])
@pytest.mark.parametrize("failure_stage", ["native", "cas", "observer"])
def test_parent_shutdown_does_not_hide_named_or_serial_execution_failure(
    db, make_config, runtime, monkeypatch, operation, failure_stage
):
    powers, statuses, _ = runtime
    seed_vm(db, "box")
    running_session(db, statuses, "bad", "box")
    if operation == "serial-bulk":
        seed_vm(db, "other")
        running_session(db, statuses, "good", "other")
        # Exact legacy shared-server work uses the serial compatibility lane.
        db._conn.execute("UPDATE sessions SET socket_path = NULL")
        db._conn.commit()
    before = db.get_session("bad")
    original_cas = db.compare_and_set_session_stopped

    def cas(expected):
        if expected.name == "bad" and failure_stage == "cas":
            raise DatabaseDriverError("stopped persistence refused")
        original_cas(expected)

    monkeypatch.setattr(db, "compare_and_set_session_stopped", cas)

    def execute(session, **kwargs):
        if session.name == "bad":
            powers["box"] = VMStatus.STOPPED
            if failure_stage == "native":
                raise ExternalError("uncertain native teardown")
        db.compare_and_set_session_stopped(SessionRuntimeSnapshot.from_session(session))
        statuses[session.name] = SessionStatus.STOPPED

    monkeypatch.setattr(manager, "_teardown_session", execute)
    monkeypatch.setattr(manager, "_verified_session_access", lambda *a, **k: k["admin"])
    import agentworks.runtime_state._session_stop as stop

    original_completed = stop._completed

    def completed(invocation, name, *, changed):
        if name == "bad" and failure_stage == "observer":
            raise RuntimeError("completion recording refused")
        original_completed(invocation, name, changed=changed)

    monkeypatch.setattr(stop, "_completed", completed)
    if operation == "serial-bulk":
        import agentworks.runtime_state._session_batch_stop as batch_stop
        from agentworks.sessions import tmux

        original_notify = batch_stop.notify

        def native_legacy(name, **kwargs):
            if name == "bad":
                powers["box"] = VMStatus.STOPPED
                if failure_stage == "native":
                    raise ExternalError("uncertain native teardown")

        def notify(state):
            if state.work.target.name == "bad" and failure_stage == "observer":
                raise RuntimeError("completion recording refused")
            original_notify(state)

        monkeypatch.setattr(tmux, "probe_tmux_session", lambda *a, **k: tmux.ProbeStatus.PRESENT)
        monkeypatch.setattr("agentworks.sessions.manager._lifecycle.execute_legacy_teardown", native_legacy)
        monkeypatch.setattr(batch_stop, "notify", notify)
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._service.render_results", lambda rows: rendered.extend(rows))
    monkeypatch.setattr("agentworks.runtime_state._session_batch.render", lambda rows: rendered.extend(rows))
    with pytest.raises(StateError):
        if operation == "named":
            manager.stop_session(db, make_config(), name="bad", interaction=REFUSE)
        else:
            manager.stop_all_sessions(db, make_config(), interaction=REFUSE, yes=True)
    if operation == "serial-bulk":
        outcomes = {row.name: row.status for row in rendered}
    else:
        outcomes = {row.name: row.outcome.value for row in rendered if row.kind == "session"}
    assert outcomes["bad"] == ("success" if operation == "serial-bulk" and failure_stage == "observer" else "failed")
    assert db.get_session("bad").pid == (PID_STOPPED if failure_stage == "observer" else before.pid)
    if operation == "serial-bulk":
        assert outcomes["good"] == "success"
        assert db.get_session("good").pid == PID_STOPPED


@pytest.mark.parametrize("operation", ["named", "bulk", "reconcile"])
@pytest.mark.parametrize("change", ["run", "fingerprint"])
def test_off_parent_execution_revalidates_original_identity_without_writing_runtime(
    db, make_config, runtime, monkeypatch, operation, change
):
    powers, statuses, _ = runtime
    seed_vm(db, "box", target=DesiredRuntimeState.STOPPED)
    running_session(db, statuses, "bad", "box")
    if operation == "bulk":
        running_session(db, statuses, "good", "box")
    if operation == "reconcile":
        manager.set_session_desired_runtime_state(db, name="bad", state=DesiredRuntimeState.STOPPED)
    powers["box"] = VMStatus.STOPPED
    before = db.get_session("bad")
    replacement_run = str(uuid4())
    good_before = SessionRuntimeSnapshot.from_session(db.get_session("good")) if operation == "bulk" else None
    original_execute = manager.execute_session_stop

    def execute(prepared):
        if prepared.session.name == "bad":
            with closing(Database(db.path)) as other:
                if change == "run":
                    other.set_session_run_id("bad", replacement_run)
                else:
                    other.update_session_runtime(
                        "bad",
                        socket_path=before.socket_path,
                        pid=before.pid + 1,
                        boot_id=before.boot_id,
                        tmux_server_start_ticks=before.tmux_server_start_ticks + 1,
                    )
        return original_execute(prepared)

    monkeypatch.setattr(manager, "execute_session_stop", execute)
    if operation == "bulk":
        import agentworks.runtime_state._session_batch_stop as batch_stop

        original_admit = batch_stop.admit

        def admit(database, state):
            if state.work.target.name == "bad":
                with closing(Database(database.path)) as other:
                    if change == "run":
                        other.set_session_run_id("bad", replacement_run)
                    else:
                        other.update_session_runtime(
                            "bad",
                            socket_path=before.socket_path,
                            pid=before.pid + 1,
                            boot_id=before.boot_id,
                            tmux_server_start_ticks=before.tmux_server_start_ticks + 1,
                        )
            return original_admit(database, state)

        monkeypatch.setattr(batch_stop, "admit", admit)
    monkeypatch.setattr(
        db, "compare_and_set_session_stopped", lambda *args: pytest.fail("OFF observation wrote runtime")
    )
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._service.render_results", lambda rows: rendered.extend(rows))
    monkeypatch.setattr("agentworks.runtime_state._session_batch.render", lambda rows: rendered.extend(rows))
    with pytest.raises(StateError):
        if operation == "bulk":
            manager.stop_all_sessions(db, make_config(), interaction=REFUSE, yes=True)
        elif operation == "named":
            manager.stop_session(db, make_config(), name="bad", interaction=REFUSE)
        else:
            reconcile_session(db, make_config(), name="bad", interaction=REFUSE)

    if operation == "bulk":
        outcomes = {row.name: row.status for row in rendered}
    else:
        outcomes = {row.name: row.outcome.value for row in rendered if row.kind == "session"}
    assert outcomes["bad"] == "failed"
    current = db.get_session("bad")
    assert current.session_uuid == before.session_uuid
    if change == "run":
        assert current.run_id == replacement_run and current.pid == before.pid
    else:
        assert current.pid == before.pid + 1
        assert current.tmux_server_start_ticks == before.tmux_server_start_ticks + 1
    assert current.desired_runtime_state is DesiredRuntimeState.STOPPED
    if operation == "bulk":
        assert outcomes["good"] == "success"
        assert SessionRuntimeSnapshot.from_session(db.get_session("good")) == good_before
