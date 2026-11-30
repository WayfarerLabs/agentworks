"""Single-target batching, declaration retention and native refusal contracts."""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import closing
from uuid import uuid4

import pytest

from agentworks.db import PID_STOPPED, Database, DesiredRuntimeState, SessionRuntimeSnapshot, SessionStatus
from agentworks.errors import AgentworksError, StateError, ValidationError
from agentworks.native_locks import native_locks
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions import manager
from agentworks.sessions.manager import _teardown
from agentworks.sessions.manager._intent import session_request
from tests.runtime_state.runtime_support import REFUSE, running_session, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


@pytest.mark.parametrize("verb", [manager.start_sessions, manager.restart_sessions])
def test_one_target_jobs_spec_has_one_consent_and_accepts_declaration(db, make_config, runtime, monkeypatch, verb):
    _, statuses, _ = runtime
    seed_vm(db, "box")
    if verb is manager.restart_sessions:
        running_session(db, statuses, "one", "box")
    else:
        seed_session(db, "one", "box", target=DesiredRuntimeState.STOPPED)
    confirmed = []
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: confirmed.append(True) or True)

    def teardown(session, *, db, **kwargs):
        db.compare_and_set_session_stopped(SessionRuntimeSnapshot.from_session(session))
        statuses[session.name] = SessionStatus.STOPPED

    monkeypatch.setattr(manager, "_teardown_session", teardown)
    selected = db.get_session("one").session_uuid
    verb(
        db,
        make_config(),
        names=["one"],
        jobs=1,
        spec='{"env":{"BATCH_VALUE":"set"}}',
        interaction=TtyInteractionPolicy.ALLOW,
    )
    assert confirmed == [True]
    overlay = db.instance_state.get_desired_overlay("session", "one")
    assert overlay is not None and overlay.payload.value["env"] == {"BATCH_VALUE": {"value": "set"}}
    assert db.get_session("one").session_uuid == selected
    assert db.get_session("one").desired_runtime_state is DesiredRuntimeState.RUNNING
    assert statuses["one"] is SessionStatus.RUNNING


@pytest.mark.parametrize("scenario", ["decline", "refuse", "invalid"])
def test_one_target_jobs_spec_refusal_does_not_accept_state(db, make_config, runtime, monkeypatch, scenario):
    seed_vm(db, "box")
    seed_session(db, "one", "box", target=DesiredRuntimeState.STOPPED)
    confirmed = []
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: confirmed.append(False) or False)
    spec = '{"not_a_field":true}' if scenario == "invalid" else '{"env":{"BATCH_VALUE":"set"}}'
    with pytest.raises(AgentworksError):
        manager.start_sessions(
            db,
            make_config(),
            names=["one"],
            jobs=1,
            spec=spec,
            interaction=REFUSE if scenario == "refuse" else TtyInteractionPolicy.ALLOW,
        )
    assert confirmed == ([False] if scenario == "decline" else [])
    assert db.instance_state.get_desired_overlay("session", "one") is None
    assert db.get_session("one").desired_runtime_state is DesiredRuntimeState.STOPPED
    assert not runtime[2]


def test_one_target_jobs_spec_acceptance_survives_later_common_failure(db, make_config, runtime, monkeypatch):
    seed_vm(db, "box")
    seed_session(db, "one", "box", target=DesiredRuntimeState.STOPPED)
    confirmed = []
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: confirmed.append(True) or True)
    monkeypatch.setattr(
        "agentworks.vms.manager.activate_vm_runtime", lambda *a: (_ for _ in ()).throw(StateError("later failure"))
    )
    with pytest.raises(StateError):
        manager.start_sessions(
            db,
            make_config(),
            names=["one"],
            jobs=1,
            spec='{"env":{"BATCH_VALUE":"set"}}',
            interaction=TtyInteractionPolicy.ALLOW,
        )
    assert confirmed == [True]
    overlay = db.instance_state.get_desired_overlay("session", "one")
    assert overlay is not None and overlay.payload.value["env"] == {"BATCH_VALUE": {"value": "set"}}
    assert db.get_session("one").desired_runtime_state is DesiredRuntimeState.RUNNING
    assert db.get_session("one").pid == PID_STOPPED
    assert not runtime[2]


@pytest.mark.parametrize("verb", [manager.start_sessions, manager.restart_sessions])
@pytest.mark.parametrize("selection", [{"names": ["one", "two"]}, {"all_sessions": True}])
def test_spec_rejects_multi_or_bulk_before_confirmation(db, make_config, monkeypatch, verb, selection):
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: pytest.fail("invalid selection prompted"))
    with pytest.raises(ValidationError):
        verb(db, make_config(), jobs=1, spec="{}", interaction=REFUSE, **selection)


@pytest.mark.parametrize("late,change", [(False, None), (True, None), (True, "row"), (True, "intent")])
@pytest.mark.parametrize("stop", [False, True])
def test_external_busy_target_is_blocked_without_stopping_a_peer(
    db, make_config, runtime, monkeypatch, stop, late, change
):
    seed_vm(db, "box")
    for name in ["held", "free"]:
        if stop:
            running_session(db, runtime[1], name, "box")
        else:
            seed_session(db, name, "box", target=DesiredRuntimeState.STOPPED)
    ready = threading.Event()
    release = threading.Event()
    holder_errors = []

    def holder():
        try:
            with (
                closing(Database(db.path)) as other,
                native_locks(other.path, session_request(other, other.get_session("held"))),
            ):
                ready.set()
                assert release.wait(timeout=30)
        except BaseException as error:
            holder_errors.append(error)

    thread = threading.Thread(target=holder)
    if late:
        from agentworks.orchestration.batch import dispatch as original

        def dispatch(*args, **kwargs):
            thread.start()
            assert ready.wait(timeout=30)
            result = original(*args, **kwargs)
            if change is not None:
                release.set()
                thread.join(timeout=30)
                assert not thread.is_alive()
                if change == "row":
                    db.delete_session("held")
                    seed_session(
                        db, "held", "box", target=DesiredRuntimeState.STOPPED if stop else DesiredRuntimeState.RUNNING
                    )
                else:
                    manager.set_session_desired_runtime_state(
                        db,
                        name="held",
                        state=DesiredRuntimeState.RUNNING if stop else DesiredRuntimeState.STOPPED,
                    )
            return result

        monkeypatch.setattr(
            "agentworks.runtime_state._session_batch_stop.dispatch"
            if stop
            else "agentworks.runtime_state._session_batch.dispatch",
            dispatch,
        )
    else:
        thread.start()
        assert ready.wait(timeout=30)
    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", lambda *a: None)
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._session_batch.render", lambda results: rendered.extend(results))
    try:
        with pytest.raises(StateError):
            (manager.stop_sessions if stop else manager.start_sessions)(
                db,
                make_config(),
                names=["held", "free"],
                jobs=2,
                yes=True,
                interaction=REFUSE,
            )
    finally:
        release.set()
        thread.join(timeout=30)
    assert not thread.is_alive() and not holder_errors
    assert {result.name: result.status for result in rendered} == {"held": "blocked", "free": "success"}
    held = next(result for result in rendered if result.name == "held")
    expected = ("agw", "session", "set-desired-state", "held", "running" if stop else "stopped")
    assert held.restore_intent == (expected if late and change is None else None)


def test_missing_ticks_are_completed_by_fenced_repair_before_dispatch(db, make_config, runtime, monkeypatch):
    from tests.sessions.test_pid_repair_reconciliation import _observations

    seed_vm(db, "box")
    running_session(db, runtime[1], "one", "box")
    db.set_session_run_id("one", str(uuid4()))
    db._conn.execute("UPDATE sessions SET tmux_server_start_ticks = NULL WHERE name = 'one'")
    db._conn.commit()
    _observations(monkeypatch, "recovered", lambda: None)
    executed = []

    def execute(plan):
        assert plan.stored_start_ticks == 201
        executed.append(plan.session_name)

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    manager.stop_sessions(db, make_config(), all_sessions=True, jobs=1, yes=True, interaction=REFUSE)
    assert executed == ["one"]
    assert db.get_session("one").pid == PID_STOPPED


@pytest.mark.parametrize("initial", [SessionStatus.RUNNING, SessionStatus.STOPPED])
def test_spec_restart_reobserves_status_after_consent_before_acceptance(db, make_config, runtime, monkeypatch, initial):
    seed_vm(db, "box")
    running_session(db, runtime[1], "one", "box")
    runtime[1]["one"] = initial
    manager.set_session_desired_runtime_state(db, name="one", state=DesiredRuntimeState.STOPPED)
    before = db.get_session("one")
    confirmed = []

    def confirm(*args, **kwargs):
        confirmed.append(True)
        runtime[1]["one"] = SessionStatus.STOPPED if initial is SessionStatus.RUNNING else SessionStatus.RUNNING
        return True

    monkeypatch.setattr("agentworks.output.confirm", confirm)
    with pytest.raises(StateError):
        manager.restart_sessions(
            db,
            make_config(),
            names=["one"],
            jobs=1,
            spec='{"env":{"BATCH_VALUE":"set"}}',
            interaction=TtyInteractionPolicy.ALLOW,
        )
    assert confirmed == [True]
    assert db.instance_state.get_desired_overlay("session", "one") is None
    assert db.get_session("one") == before


@pytest.mark.parametrize("terminal_power", ["running", "unknown", "stopped"])
def test_off_parent_premise_is_reobserved_under_target_authority(db, make_config, runtime, monkeypatch, terminal_power):
    from agentworks.db import VMStatus
    from agentworks.runtime_state import _session_batch_stop as stop

    powers, statuses, events = runtime
    seed_vm(db, "box", target=DesiredRuntimeState.ON_DEMAND)
    running_session(db, statuses, "one", "box")
    powers["box"] = VMStatus.STOPPED
    before = SessionRuntimeSnapshot.from_session(db.get_session("one"))
    original_admit = stop.admit

    def admit(database, state):
        # A different target may activate the on-demand VM between common
        # preparation and acquisition without changing this target's row.
        powers["box"] = VMStatus(terminal_power)
        return original_admit(database, state)

    monkeypatch.setattr(stop, "admit", admit)
    monkeypatch.setattr(manager, "_identity_access", lambda *a, **k: pytest.fail("off premise opened guest transport"))
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._session_batch.render", lambda rows: rendered.extend(rows))
    if terminal_power == "stopped":
        manager.stop_sessions(db, make_config(), names=["one"], jobs=1, yes=True, interaction=REFUSE)
        assert rendered[0].status == "success" and rendered[0].parent_off
    else:
        with pytest.raises(StateError):
            manager.stop_sessions(db, make_config(), names=["one"], jobs=1, yes=True, interaction=REFUSE)
        assert rendered[0].status == "failed"
    assert SessionRuntimeSnapshot.from_session(db.get_session("one")) == before
    assert db.get_session("one").desired_runtime_state is DesiredRuntimeState.STOPPED
    assert not events


@pytest.mark.parametrize("terminal_status", [SessionStatus.RUNNING, SessionStatus.UNKNOWN])
def test_live_stopped_noop_revalidates_exact_guest_state_before_success(
    db, make_config, runtime, monkeypatch, terminal_status
):
    from agentworks.runtime_state import _session_batch_stop as stop

    seed_vm(db, "box")
    seed_session(db, "one", "box")
    before = SessionRuntimeSnapshot.from_session(db.get_session("one"))
    original_admit = stop.admit

    def admit(database, state):
        runtime[1]["one"] = terminal_status
        return original_admit(database, state)

    monkeypatch.setattr(stop, "admit", admit)
    monkeypatch.setattr(
        _teardown, "execute_dedicated_teardown", lambda *a: pytest.fail("stopped target dispatched teardown")
    )
    with pytest.raises(StateError):
        manager.stop_sessions(db, make_config(), all_sessions=True, jobs=1, yes=True, interaction=REFUSE)
    assert SessionRuntimeSnapshot.from_session(db.get_session("one")) == before


def test_common_phases_share_one_owned_reporter(db, make_config, runtime, monkeypatch):
    from agentworks.runtime_state import _session_batch_prepare as preparation
    from agentworks.secrets.resolver import Resolver
    from agentworks.vms.manager import prepare_vm_runtime

    for name in ["first", "second"]:
        seed_vm(db, name)
        seed_session(db, name, name)
    reporters: list[threading.Thread] = []
    common_counts = []
    caller = threading.get_ident()

    def create_thread(*, target: Callable[[], None], name: str) -> threading.Thread:
        thread = threading.Thread(target=target, name=name)
        reporters.append(thread)
        return thread

    def provider(*args, **kwargs):
        if threading.get_ident() == caller:
            common_counts.append(sum(thread.is_alive() for thread in reporters))
        return prepare_vm_runtime(*args, **kwargs)

    original_resolve = Resolver.resolve

    def resolve(resolver):
        common_counts.append(sum(thread.is_alive() for thread in reporters))
        return original_resolve(resolver)

    monkeypatch.setattr(preparation, "Thread", create_thread)
    monkeypatch.setattr("agentworks.vms.manager.prepare_vm_runtime", provider)
    monkeypatch.setattr(Resolver, "resolve", resolve)
    manager.start_sessions(db, make_config(), names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert common_counts == [1, 1, 1]
    assert len(reporters) == 2 and all(not thread.is_alive() for thread in reporters)
