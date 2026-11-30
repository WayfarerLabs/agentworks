"""Explicit SESSION batches use real SQLite facades and native target sets."""

from __future__ import annotations

import threading

import pytest

from agentworks.db import PID_STOPPED, Database, DesiredRuntimeState, SessionStatus, VMStatus
from agentworks.errors import NotFoundError, StateError, ValidationError
from agentworks.native_locks import NativeLockBusyError, probe_locks
from agentworks.sessions import manager
from agentworks.sessions.manager import _teardown
from agentworks.sessions.manager._intent import session_request
from tests.runtime_state.runtime_support import REFUSE, running_session, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


@pytest.mark.parametrize("verb", [manager.start_sessions, manager.restart_sessions, manager.stop_sessions])
@pytest.mark.parametrize(
    "kwargs",
    [
        {"names": ["one", "one"]},
        {"names": ["one"], "all_sessions": True},
        {"names": ["one"], "jobs": 0},
        {"names": ["one"], "jobs": True},
        {"names": ["one"], "vm_name": "box"},
        {"all_sessions": True, "agent_name": "agent", "admin_only": True},
    ],
)
def test_service_refuses_invalid_complete_request_before_interaction(db, make_config, monkeypatch, verb, kwargs):
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: pytest.fail("prompted invalid request"))
    with pytest.raises(ValidationError):
        verb(db, make_config(), interaction=REFUSE, **kwargs)


def test_unknown_operand_refuses_all_before_intent(db, make_config, runtime):
    seed_vm(db, "box")
    seed_session(db, "one", "box", target=DesiredRuntimeState.STOPPED)
    with pytest.raises(NotFoundError):
        manager.start_sessions(db, make_config(), names=["one", "missing"], yes=True, interaction=REFUSE)
    assert db.get_session("one").desired_runtime_state is DesiredRuntimeState.STOPPED


def test_independent_launches_overlap_with_own_facades_and_release_before_peer(db, make_config, runtime, monkeypatch):
    _, statuses, _ = runtime
    seed_vm(db, "box")
    for name in ["one", "two"]:
        seed_session(db, name, "box")
    entered = threading.Barrier(2)
    first_released = threading.Event()
    original = manager.execute_session_start
    facades = []
    main_thread = threading.get_ident()

    def execute(prepared, **kwargs):
        facade = prepared.definition.db
        assert facade is not db
        facades.append((id(facade), threading.get_ident()))
        entered.wait(timeout=30)
        if prepared.definition.session.name == "two":
            assert first_released.wait(timeout=30)
            with DatabaseHolder(db.path) as independent:
                probe_locks(independent.path, session_request(independent, independent.get_session("one")))
                with pytest.raises(NativeLockBusyError):
                    probe_locks(independent.path, session_request(independent, independent.get_session("two")))
        return original(prepared, **kwargs)

    monkeypatch.setattr(manager, "execute_session_start", execute)
    import agentworks.runtime_state._session_batch_start as start

    original_execute = start.execute_start

    def completed(target, **kwargs):
        result = original_execute(target, **kwargs)
        if target.name == "one":
            first_released.set()
        return result

    monkeypatch.setattr(start, "execute_start", completed)
    manager.start_sessions(db, make_config(), names=["one", "two"], yes=True, jobs=2, interaction=REFUSE)
    assert len({identifier for identifier, _ in facades}) == 2
    assert all(thread != main_thread for _, thread in facades)
    assert statuses == {"one": SessionStatus.RUNNING, "two": SessionStatus.RUNNING}


class DatabaseHolder:
    def __init__(self, path):
        self.db = Database(path)

    def __enter__(self):
        return self.db

    def __exit__(self, *args):
        self.db.close()


def test_jobs_one_attempts_after_peer_failure(db, make_config, runtime, monkeypatch):
    seed_vm(db, "box")
    for name in ["one", "two"]:
        seed_session(db, name, "box")
    original = manager.execute_session_start
    attempted = []

    def execute(prepared, **kwargs):
        name = prepared.definition.session.name
        attempted.append(name)
        if name == "one":
            raise StateError("target failure")
        return original(prepared, **kwargs)

    monkeypatch.setattr(manager, "execute_session_start", execute)
    with pytest.raises(StateError):
        manager.start_sessions(db, make_config(), names=["one", "two"], yes=True, jobs=1, interaction=REFUSE)
    assert attempted == ["one", "two"]
    assert db.get_session("two").pid != PID_STOPPED


def test_stop_overlaps_pure_remote_work_and_reconciles_on_caller(db, make_config, runtime, monkeypatch):
    _, statuses, _ = runtime
    seed_vm(db, "box")
    for name in ["one", "two"]:
        running_session(db, statuses, name, "box", agent=True)
    caller = threading.get_ident()
    entered = threading.Barrier(2)
    persisted = []
    original_cas = db.compare_and_set_session_stopped

    def execute(plan):
        assert threading.get_ident() != caller
        assert plan.switch_user
        entered.wait(timeout=30)
        statuses[plan.session_name] = SessionStatus.STOPPED

    def cas(snapshot):
        persisted.append(threading.get_ident())
        original_cas(snapshot)

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    monkeypatch.setattr(db, "compare_and_set_session_stopped", cas)
    monkeypatch.setattr(manager, "_verified_session_access", lambda *a, **k: pytest.fail("bulk owner route"))
    manager.stop_sessions(db, make_config(), all_sessions=True, yes=True, jobs=2, interaction=REFUSE)
    assert persisted == [caller, caller]
    assert all(row.pid == PID_STOPPED for row in db.list_sessions())


def test_common_infrastructure_failure_dispatches_nothing(db, make_config, runtime, monkeypatch):
    seed_vm(db, "box")
    for name in ["one", "two"]:
        seed_session(db, name, "box")
    monkeypatch.setattr(
        "agentworks.vms.manager.activate_vm_runtime", lambda *a: (_ for _ in ()).throw(StateError("common failure"))
    )
    monkeypatch.setattr(manager, "execute_session_start", lambda *a, **k: pytest.fail("dispatched"))
    with pytest.raises(StateError):
        manager.start_sessions(db, make_config(), names=["one", "two"], yes=True, interaction=REFUSE)


def test_stop_off_parent_preserves_runtime_without_activation(db, make_config, runtime, monkeypatch):
    powers, statuses, events = runtime
    seed_vm(db, "box", target=DesiredRuntimeState.STOPPED)
    running_session(db, statuses, "one", "box")
    powers["box"] = VMStatus.STOPPED
    before = db.get_session("one").pid
    monkeypatch.setattr(manager, "_identity_access", lambda *a, **k: pytest.fail("off parent transport"))
    manager.stop_sessions(db, make_config(), names=["one"], yes=True, jobs=1, interaction=REFUSE)
    assert db.get_session("one").pid == before
    assert db.get_session("one").desired_runtime_state is DesiredRuntimeState.STOPPED
    assert not events
