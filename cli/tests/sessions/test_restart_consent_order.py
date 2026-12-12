"""Ordinary restart refuses busy targets before consent; batch consent covers its fixed set."""

from __future__ import annotations

import threading

import pytest

from agentworks.db import Database, SessionStatus
from agentworks.errors import StateError
from agentworks.native_locks import LockRequest, NativeLockBusyError, native_locks
from agentworks.native_locks.rows import session_entity_for, vm_exclusive
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions import manager
from agentworks.sessions.manager import _batch
from tests.runtime_state.runtime_support import HANG_GUARD_SECONDS, running_session, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime

type Runtime = tuple[dict, dict[str, SessionStatus], list[tuple[str, str]]]


def _session_lock(db: Database, name: str) -> LockRequest:
    session = db.get_session(name)
    assert session is not None
    return LockRequest(exclusive=(session_entity_for(db, session),))


def _never_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: pytest.fail("asked the operator"))
    monkeypatch.setattr(manager, "observe_session_statuses", lambda *a, **k: pytest.fail("observed for consent"))


@pytest.mark.parametrize("spec", [None, '{"env":{"NEW":"after"}}'], ids=["plain", "spec"])
def test_a_held_session_refuses_its_restart_before_the_operator_is_asked(
    db: Database, make_config, runtime: Runtime, monkeypatch: pytest.MonkeyPatch, spec: str | None
) -> None:
    seed_vm(db, "box")
    seed_session(db, "work", "box")
    runtime[1]["work"] = SessionStatus.RUNNING
    _never_asked(monkeypatch)
    with native_locks(db.path, _session_lock(db, "work")), pytest.raises(NativeLockBusyError) as refused:
        manager.restart_session(db, make_config(), name="work", spec=spec, interaction=TtyInteractionPolicy.ALLOW)
    assert refused.value.entity_kind == "session"
    assert refused.value.entity_name == "work"
    assert runtime[2] == []


def test_a_busy_vm_refuses_a_restart_before_the_operator_is_asked(
    db: Database, make_config, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_vm(db, "box")
    seed_session(db, "work", "box")
    _never_asked(monkeypatch)
    with native_locks(db.path, vm_exclusive("box")), pytest.raises(NativeLockBusyError) as refused:
        manager.restart_session(db, make_config(), name="work", interaction=TtyInteractionPolicy.ALLOW)
    assert refused.value.entity_kind == "vm"


def test_a_batch_restart_confirms_its_fixed_set_and_attempts_the_free_target(
    db: Database, make_config, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_vm(db, "box")
    running_session(db, runtime[1], "held", "box")
    running_session(db, runtime[1], "free", "box")
    monkeypatch.setattr(
        "agentworks.sessions.manager._runtime.observe_session_runtime",
        lambda session, **kwargs: runtime[1].get(session.name, SessionStatus.STOPPED),
    )

    def teardown(session, *, db, **kwargs):
        from agentworks.db import SessionRuntimeSnapshot

        db.compare_and_set_session_stopped(SessionRuntimeSnapshot.from_session(session))
        runtime[1][session.name] = SessionStatus.STOPPED

    monkeypatch.setattr(manager, "_teardown_session", teardown)
    asked: list[list[str]] = []
    original_confirm = _batch._confirm

    def confirm(names, *args, **kwargs):
        asked.append(list(names))
        return original_confirm(names, *args, **kwargs)

    monkeypatch.setattr(_batch, "_confirm", confirm)
    monkeypatch.setattr("agentworks.output.confirm", lambda *args, **kwargs: True)
    acquired, release = threading.Event(), threading.Event()
    path, request = db.path, _session_lock(db, "held")

    def hold() -> None:
        with native_locks(path, request):
            acquired.set()
            assert release.wait(HANG_GUARD_SECONDS)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        assert acquired.wait(HANG_GUARD_SECONDS)
        with pytest.raises(StateError):
            manager.restart_all_sessions(db, make_config(), vm_name="box", interaction=TtyInteractionPolicy.ALLOW)
    finally:
        release.set()
        holder.join(HANG_GUARD_SECONDS)
    assert not holder.is_alive()
    assert asked == [["free", "held"]]
    assert ("session-start", "free") in runtime[2]
    assert ("session-start", "held") not in runtime[2]
    assert runtime[1] == {"held": SessionStatus.RUNNING, "free": SessionStatus.RUNNING}
