"""Failed receipt reporting cannot hide a native failure or abandon peers."""

from __future__ import annotations

import threading
from collections import Counter

import pytest

from agentworks.db import PID_STOPPED, DatabaseDriverError, DesiredRuntimeState, VMStatus
from agentworks.errors import ExternalError, StateError, UserAbort
from agentworks.runtime_state import _session_batch_stop as stop
from agentworks.sessions import manager
from agentworks.sessions.manager import _teardown
from tests.runtime_state.runtime_support import HANG_GUARD_SECONDS, REFUSE, running_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


@pytest.mark.parametrize("failure_stage", ["native", "cas"])
@pytest.mark.parametrize("prior_cancellation", [None, UserAbort, KeyboardInterrupt])
def test_failure_receiver_error_drains_and_propagates_without_replaying_known_failure(
    db, make_config, runtime, monkeypatch, failure_stage, prior_cancellation
):
    powers, statuses, _ = runtime
    seed_vm(db, "box")
    for name in ["bad", "good", "queued"]:
        running_session(db, statuses, name, "box")
    before = {row.name: row for row in db.list_sessions()}
    caller = threading.get_ident()
    ready = threading.Barrier(2)
    acknowledgement = threading.Event()
    native: Counter[str] = Counter()

    def execute(plan):
        native[plan.session_name] += 1
        if plan.session_name != "queued":
            ready.wait(timeout=HANG_GUARD_SECONDS)
            waiting_name = "bad" if prior_cancellation else "good"
            if plan.session_name == waiting_name:
                assert acknowledgement.wait(timeout=HANG_GUARD_SECONDS)
        powers["box"] = VMStatus.STOPPED
        if plan.session_name == "bad" and failure_stage == "native":
            raise ExternalError("native teardown failed")

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    original_cas = db.compare_and_set_session_stopped
    writes: Counter[str] = Counter()

    def cas(expected):
        assert threading.get_ident() == caller
        writes[expected.name] += 1
        if expected.name == "bad" and failure_stage == "cas":
            raise DatabaseDriverError("stopped persistence failed")
        original_cas(expected)

    monkeypatch.setattr(db, "compare_and_set_session_stopped", cas)
    original_notify = stop.notify
    failure_receipts = []
    cancellation_raised = False

    def notify(state):
        nonlocal cancellation_raised
        assert threading.get_ident() == caller
        assert state.receipt is not None
        name = state.work.target.name
        if name == "bad":
            failure_receipts.append(state.receipt.reason)
            acknowledgement.set()
            raise RuntimeError("failure receiver unavailable")
        if name == "good" and prior_cancellation and not cancellation_raised:
            cancellation_raised = True
            acknowledgement.set()
            raise prior_cancellation("earlier cancellation")
        original_notify(state)

    monkeypatch.setattr(stop, "notify", notify)
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._session_batch.render", lambda rows: rendered.extend(rows))
    with pytest.raises(KeyboardInterrupt if prior_cancellation is KeyboardInterrupt else StateError):
        manager.stop_all_sessions(db, make_config(), jobs=2, yes=True, interaction=REFUSE)

    outcomes = {row.name: row for row in rendered}
    reason = "native teardown failed" if failure_stage == "native" else "stopped persistence failed"
    assert failure_receipts == [reason]
    assert outcomes["bad"].status == "failed"
    assert outcomes["bad"].reason is not None and reason in outcomes["bad"].reason
    assert outcomes["good"].status == ("failed" if prior_cancellation is UserAbort else "success")
    assert native["bad"] == native["good"] == 1
    assert writes["good"] == 1
    assert writes["bad"] == (0 if failure_stage == "native" else 1)
    if prior_cancellation is KeyboardInterrupt:
        assert outcomes["queued"].status == "skipped"
        assert native["queued"] == writes["queued"] == 0
        assert db.get_session("queued").pid == before["queued"].pid
    else:
        assert outcomes["queued"].status == "success"
        assert native["queued"] == writes["queued"] == 1
    assert db.get_session("bad").pid == before["bad"].pid
    assert db.get_session("good").pid == PID_STOPPED
    assert all(row.desired_runtime_state is DesiredRuntimeState.STOPPED for row in db.list_sessions())
