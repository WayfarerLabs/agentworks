"""Caller interruption preserves native completion evidence in the stop adapter."""

from __future__ import annotations

import signal
import threading
from collections import Counter
from concurrent.futures import Future

import pytest

from agentworks.db import PID_STOPPED
from agentworks.errors import UserAbort
from agentworks.native_locks import NativeLockBusyError, probe_locks, prompt_notice
from agentworks.runtime_state._session_batch_stop import dispatch_stops
from agentworks.sessions.manager import _teardown
from tests.sessions.teardown_support import seeded_stop_states


@pytest.mark.windows
def test_real_sigint_during_completed_outcome_retrieval_still_reconciles(db, monkeypatch):
    states = seeded_stop_states(db, ["one"])
    remote = []
    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", lambda plan: remote.append(plan.session_name))
    original_exception = Future.exception
    injected = False

    def exception(future, *args, **kwargs):
        nonlocal injected
        if not injected and future.done() and original_exception(future) is None:
            injected = True
            with pytest.raises(NativeLockBusyError):
                probe_locks(db.path, states[0].work.target.request)
            signal.raise_signal(signal.SIGINT)
        return original_exception(future, *args, **kwargs)

    monkeypatch.setattr(Future, "exception", exception)
    result = dispatch_stops(db, states, jobs=1, contexts={})

    assert injected and result.interrupted and not result.coordinator_errors
    assert remote == ["one"] and db.get_session("one").pid == PID_STOPPED
    assert states[0].receipt is not None and states[0].receipt.status == "success"
    assert states[0].held is None
    prompt_notice()


@pytest.mark.parametrize("signal_type", [KeyboardInterrupt, SystemExit, UserAbort])
def test_genuine_worker_abort_preserves_successful_sibling_and_does_not_cancel_admission(db, monkeypatch, signal_type):
    states = seeded_stop_states(db, ["bad", "good", "later"])
    executed = []
    owner = threading.get_ident()
    cas = db.compare_and_set_session_stopped
    persisted = []

    def persist(snapshot):
        persisted.append((threading.get_ident(), snapshot.name))
        cas(snapshot)

    def execute(plan):
        assert threading.get_ident() != owner
        executed.append(plan.session_name)
        if plan.session_name == "bad":
            raise signal_type("worker aborted")

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    monkeypatch.setattr(db, "compare_and_set_session_stopped", persist)
    result = dispatch_stops(db, states, jobs=1, contexts={})

    assert not result.interrupted and not result.coordinator_errors
    assert Counter(executed) == {"bad": 1, "good": 1, "later": 1}
    expected = "failed" if signal_type is SystemExit else "canceled"
    assert [state.receipt.status for state in states if state.receipt is not None] == [expected, "success", "success"]
    assert db.get_session("bad").pid != PID_STOPPED
    assert db.get_session("good").pid == db.get_session("later").pid == PID_STOPPED
    assert persisted == [(owner, "good"), (owner, "later")]
    assert all(state.held is None for state in states)
    prompt_notice()
