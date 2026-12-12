"""Stop receipt persistence, acknowledgement and authority release stay caller-owned."""

from __future__ import annotations

import threading
from collections import Counter

import pytest

from agentworks import output
from agentworks.db import PID_STOPPED
from agentworks.errors import UserAbort
from agentworks.native_locks import NativeLockBusyError, probe_locks, prompt_notice
from agentworks.runtime_state import _session_batch_stop as stop
from agentworks.runtime_state._session_batch_stop import StopState
from agentworks.sessions.manager import _teardown
from tests.sessions.teardown_support import seeded_stop_states


@pytest.mark.parametrize("interruptions", [1, 2])
def test_post_commit_notification_retries_same_receipt_without_repeating_cas(db, monkeypatch, interruptions):
    states = seeded_stop_states(db, ["one", "two"])
    ready = threading.Barrier(2)
    owner = threading.get_ident()
    remote, persisted, notified = [], [], set()
    attempts: Counter[str] = Counter()
    current: list[StopState] = []
    cas, complete = db.compare_and_set_session_stopped, stop.complete

    def execute(plan):
        remote.append(plan.session_name)
        ready.wait(timeout=10)

    def persist(snapshot):
        assert threading.get_ident() == owner
        cas(snapshot)
        persisted.append(snapshot.name)

    def completing(db, state, outcome, *, context=None):
        current[:] = [state]
        complete(db, state, outcome, context=context)

    def notify(_message):
        state = current[0]
        name = state.work.target.name
        assert threading.get_ident() == owner and db.get_session(name).pid == PID_STOPPED
        with pytest.raises(NativeLockBusyError):
            probe_locks(db.path, state.work.target.request)
        attempts[name] += 1
        if sum(attempts.values()) <= interruptions:
            raise KeyboardInterrupt
        notified.add(name)

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    monkeypatch.setattr(db, "compare_and_set_session_stopped", persist)
    monkeypatch.setattr(stop, "complete", completing)
    monkeypatch.setattr(output, "info", notify)
    result = stop.dispatch_stops(db, states, jobs=2, contexts={})

    assert result.interrupted and not result.coordinator_errors
    assert Counter(remote) == Counter(persisted) == {"one": 1, "two": 1}
    assert notified == {"one", "two"} and sum(attempts.values()) == 2 + interruptions
    for state in states:
        assert state.held is None and state.receipt is not None and state.receipt.status == "success"
    prompt_notice()


@pytest.mark.parametrize("failure", [RuntimeError, UserAbort])
def test_notification_failure_does_not_erase_native_receipt_or_abandon_peers(db, monkeypatch, failure):
    states = seeded_stop_states(db, ["one", "two", "later"])
    remote, notified = [], []
    current: list[StopState] = []
    complete = stop.complete

    def completing(db, state, outcome, *, context=None):
        current[:] = [state]
        complete(db, state, outcome, context=context)

    def notify(_message):
        name = current[0].work.target.name
        if name == "one":
            raise failure("notification unavailable")
        notified.append(name)

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", lambda plan: remote.append(plan.session_name))
    monkeypatch.setattr(stop, "complete", completing)
    monkeypatch.setattr(output, "info", notify)
    result = stop.dispatch_stops(db, states, jobs=1, contexts={})

    assert not result.interrupted
    assert remote == ["one", "two", "later"] and notified == ["two", "later"]
    assert [(error.index, error.phase) for error in result.coordinator_errors] == [(0, "complete")]
    for state in states:
        assert state.receipt is not None and state.receipt.status == "success" and state.held is None
    assert all(db.get_session(name).pid == PID_STOPPED for name in remote)
    prompt_notice()


def test_failed_cas_receipt_survives_notification_interrupt_without_retrying_native_work(db, monkeypatch):
    states = seeded_stop_states(db, ["one", "two"])
    ready = threading.Barrier(2)
    remote, persisted = [], []
    current: list[StopState] = []
    attempts: Counter[str] = Counter()
    cas, complete = db.compare_and_set_session_stopped, stop.complete

    def persist(snapshot):
        persisted.append(snapshot.name)
        if snapshot.name == "one":
            row = db.get_session("one")
            db.update_session_runtime(
                "one", socket_path=row.socket_path, pid=999, boot_id=row.boot_id, tmux_server_start_ticks=999
            )
        cas(snapshot)

    def execute(plan):
        remote.append(plan.session_name)
        ready.wait(timeout=10)

    def completing(db, state, outcome, *, context=None):
        current[:] = [state]
        complete(db, state, outcome, context=context)

    def notify(_message):
        state = current[0]
        name = state.work.target.name
        attempts[name] += 1
        if name == "one":
            assert state.receipt is not None and state.receipt.status == "failed"
            if attempts[name] == 1:
                raise KeyboardInterrupt

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    monkeypatch.setattr(db, "compare_and_set_session_stopped", persist)
    monkeypatch.setattr(stop, "complete", completing)
    monkeypatch.setattr(output, "info", notify)
    result = stop.dispatch_stops(db, states, jobs=2, contexts={})

    assert result.interrupted and not result.coordinator_errors
    assert Counter(remote) == Counter(persisted) == {"one": 1, "two": 1}
    assert attempts == {"one": 2, "two": 1}
    assert db.get_session("one").pid == 999 and db.get_session("two").pid == PID_STOPPED
    assert all(state.held is None for state in states)
    prompt_notice()


@pytest.mark.windows
@pytest.mark.parametrize("first_finished", ["one", "two"])
def test_stop_adapter_releases_acknowledged_native_authority_in_either_completion_order(
    db, monkeypatch, first_finished
):
    states = seeded_stop_states(db, ["one", "two"])
    owner = threading.get_ident()
    ready, released_first = threading.Barrier(2), threading.Event()
    released, acknowledged = [], []
    current: list[StopState] = []
    complete, release = stop.complete, stop.release

    def execute(plan):
        ready.wait(timeout=10)
        if plan.session_name != first_finished:
            assert released_first.wait(10)

    def completing(db, state, outcome, *, context=None):
        current[:] = [state]
        complete(db, state, outcome, context=context)

    def notify(_message):
        state = current[0]
        assert threading.get_ident() == owner
        assert db.get_session(state.work.target.name).pid == PID_STOPPED
        with pytest.raises(NativeLockBusyError):
            probe_locks(db.path, state.work.target.request)
        acknowledged.append(state.work.target.name)

    def releasing(state):
        name = state.work.target.name
        assert threading.get_ident() == owner and name in acknowledged
        release(state)
        probe_locks(db.path, state.work.target.request)
        if name == first_finished:
            other = next(candidate for candidate in states if candidate is not state)
            with pytest.raises(NativeLockBusyError):
                probe_locks(db.path, other.work.target.request)
            released_first.set()
        released.append(name)

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    monkeypatch.setattr(stop, "complete", completing)
    monkeypatch.setattr(output, "info", notify)
    monkeypatch.setattr(stop, "release", releasing)
    result = stop.dispatch_stops(db, states, jobs=2, contexts={})

    assert not result.interrupted and not result.coordinator_errors
    assert released[0] == first_finished and set(released) == {"one", "two"}
    for state in states:
        assert state.receipt is not None and state.receipt.status == "success" and state.held is None
    prompt_notice()
