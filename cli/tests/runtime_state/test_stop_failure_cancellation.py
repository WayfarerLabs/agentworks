"""Cancellation and failed acknowledgement preserve immutable native receipts."""

from __future__ import annotations

import threading
from collections import Counter

import pytest

from agentworks.db import PID_STOPPED, DatabaseDriverError, DesiredRuntimeState
from agentworks.errors import ExternalError, StateError, UserAbort
from agentworks.runtime_state import _session_batch_stop as stop
from agentworks.sessions import manager
from agentworks.sessions.manager import _teardown
from tests.runtime_state.runtime_support import HANG_GUARD_SECONDS, REFUSE, running_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


@pytest.mark.parametrize("failure_stage", ["native", "cas"])
@pytest.mark.parametrize("signal_type,interruptions", [(UserAbort, 1), (KeyboardInterrupt, 1), (KeyboardInterrupt, 2)])
@pytest.mark.parametrize("cancel_on", ["success", "failure"])
def test_bulk_failure_receipt_survives_notification_cancellation_and_queued_work(
    db, make_config, runtime, monkeypatch, failure_stage, signal_type, interruptions, cancel_on
):
    _, statuses, _ = runtime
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
            cancel_target = "good" if cancel_on == "success" else "bad"
            if plan.session_name != cancel_target:
                assert acknowledgement.wait(timeout=HANG_GUARD_SECONDS)
        if plan.session_name == "bad" and failure_stage == "native":
            raise ExternalError("native stop failed")

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    original_cas = db.compare_and_set_session_stopped
    writes: Counter[str] = Counter()

    def cas(expected):
        assert threading.get_ident() == caller
        writes[expected.name] += 1
        if expected.name == "bad" and failure_stage == "cas":
            raise DatabaseDriverError("stopped CAS failed")
        original_cas(expected)

    monkeypatch.setattr(db, "compare_and_set_session_stopped", cas)
    original_notify = stop.notify
    errors = [signal_type(f"notification cancelled {index}") for index in range(interruptions)]
    injected = 0
    failed_receipts = []

    def notify(state):
        nonlocal injected
        assert threading.get_ident() == caller
        receipt = state.receipt
        assert receipt is not None
        if receipt.name == "bad":
            failed_receipts.append(receipt.reason)
        cancel_target = receipt.name == ("good" if cancel_on == "success" else "bad")
        if cancel_target:
            acknowledgement.set()
        if cancel_target and injected < len(errors):
            error = errors[injected]
            injected += 1
            raise error
        original_notify(state)

    monkeypatch.setattr(stop, "notify", notify)
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._session_batch.render", lambda rows: rendered.extend(rows))
    with pytest.raises(KeyboardInterrupt if signal_type is KeyboardInterrupt else StateError):
        manager.stop_all_sessions(db, make_config(), jobs=2, yes=True, interaction=REFUSE)

    assert injected == interruptions
    outcomes = {row.name: row for row in rendered}
    assert outcomes["bad"].status == "failed"
    reason = "native stop failed" if failure_stage == "native" else "stopped CAS failed"
    assert outcomes["bad"].reason is not None and reason in outcomes["bad"].reason
    assert set(failed_receipts) == {reason}
    assert native["bad"] == native["good"] == 1
    assert writes["good"] == 1
    assert writes["bad"] == (0 if failure_stage == "native" else 1)
    if signal_type is KeyboardInterrupt:
        assert outcomes["good"].status == "success"
        assert outcomes["queued"].status == "skipped"
        assert native["queued"] == writes["queued"] == 0
        assert db.get_session("queued").pid == before["queued"].pid
    else:
        # A callback cannot ask for consent here. UserAbort from it is failed
        # reporting, not evidence that the operator canceled the invocation.
        assert outcomes["queued"].status == "success"
        assert outcomes["good"].status == ("failed" if cancel_on == "success" else "success")
        assert native["queued"] == writes["queued"] == 1
    assert db.get_session("good").pid == PID_STOPPED
    assert db.get_session("bad").pid == before["bad"].pid
    assert all(row.desired_runtime_state is DesiredRuntimeState.STOPPED for row in db.list_sessions())
