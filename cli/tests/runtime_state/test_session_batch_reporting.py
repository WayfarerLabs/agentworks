"""Late reporting and cleanup preserve actual drained session evidence."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from threading import Thread
from typing import TYPE_CHECKING

import pytest

from agentworks.db import Database
from agentworks.errors import StateError, UserAbort
from agentworks.execution.oplog import OperationLogFile
from agentworks.native_locks import probe_locks
from agentworks.orchestration.batch import CoordinatorError
from agentworks.orchestration.batch import dispatch as real_dispatch
from agentworks.runtime_state import _session_batch as batch
from agentworks.runtime_state import _session_batch_prepare as preparation
from agentworks.runtime_state import _session_batch_start as starting
from agentworks.runtime_state import _session_batch_stop as stopping
from agentworks.secrets.resolver import Resolver
from agentworks.sessions import manager
from agentworks.sessions.manager import _teardown
from agentworks.sessions.manager._intent import session_request
from agentworks.vms import manager as vms
from tests.runtime_state.runtime_support import REFUSE, running_session, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime

if TYPE_CHECKING:
    from typing import Literal

    from agentworks.orchestration.batch import BatchResult
    from agentworks.runtime_state._session_batch_models import SessionBatchResult


def _fault(case: str) -> BaseException:
    if case == "interrupt":
        return KeyboardInterrupt("report pve-token")
    if case == "abort":
        return UserAbort("report pve-token")
    if case.startswith("exit"):
        return SystemExit(None if case.startswith("exit-none") else 0 if case.startswith("exit-zero") else 17)
    return RuntimeError("report pve-token")


@pytest.mark.parametrize("stop", [False, True])
@pytest.mark.parametrize(
    "case",
    ["error", "interrupt", "abort", "exit-none", "exit-int", "exit-zero", "exit-zero-failed", "exit-zero-cleanup"],
)
def test_joined_reporter_exit_preserves_drained_results_and_controls(
    db, make_config, runtime, monkeypatch, captured_output, case, stop
):
    seed_vm(db, "box")
    for name in ("one", "two"):
        if stop:
            running_session(db, runtime[1], name, "box")
        else:
            seed_session(db, name, "box")
    reporters, rendered, attempted, closed = [], [], [], []
    returned: list[BatchResult[SessionBatchResult]] = []
    original_dispatch = stopping.dispatch_stops if stop else real_dispatch
    original_close = Resolver.close
    original_execute = manager.execute_session_start
    original_notify = stopping.notify
    receipts: list[SessionBatchResult] = []
    owner: ContextVar[str | None] = ContextVar("session-report-owner", default=None)
    original_worker, original_close_db = starting.execute_start, Database.close
    original_log = vms.operation_log
    paths = {}

    @contextmanager
    def operation_log(*args, **kwargs):
        with original_log(*args, **kwargs) as log:
            assert isinstance(log, OperationLogFile)
            paths[log.display_path] = log.path
            yield log

    def worker(target, **kwargs):
        token = owner.set(target.name)
        try:
            return original_worker(target, **kwargs)
        finally:
            owner.reset(token)

    def close_db(database):
        original_close_db(database)
        if not stop and case.endswith("cleanup") and owner.get() == "one":
            raise OSError("closed pve-token")

    def execute(prepared, **kwargs):
        name = prepared.definition.session.name
        attempted.append(name)
        if case.endswith("failed") and name == "one":
            raise StateError("primary pve-token")
        return original_execute(prepared, **kwargs)

    def teardown(plan):
        attempted.append(plan.session_name)
        if case.endswith("failed") and plan.session_name == "one":
            raise StateError("primary pve-token")

    def notify(state):
        assert state.receipt is not None
        receipts.append(state.receipt)
        return original_notify(state)

    original_release = stopping.release

    def release(state):
        original_release(state)
        if stop and case.endswith("cleanup") and state.work.target.name == "one":
            raise OSError("released pve-token")

    class Reporter(Thread):
        injected = False

        def join(self, timeout=None):
            super().join(timeout)
            if returned and not self.injected:
                self.injected = True
                assert not self.is_alive() and len(returned[0].outcomes) == 2
                raise _fault(case)

    def reporter(*, target, name):
        thread = Reporter(target=target, name=name)
        reporters.append(thread)
        return thread

    def dispatch(*args, **kwargs):
        result = original_dispatch(*args, **kwargs)
        returned.append(result)
        return result

    def dispose(resolver):
        assert returned and all(not thread.is_alive() for thread in reporters)
        original_close(resolver)
        closed.append(True)

    monkeypatch.setattr(preparation, "Thread", reporter)
    monkeypatch.setattr(stopping if stop else batch, "dispatch_stops" if stop else "dispatch", dispatch)
    monkeypatch.setattr(manager, "execute_session_start", execute)
    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", teardown)
    monkeypatch.setattr(stopping, "notify", notify)
    monkeypatch.setattr(stopping, "release", release)
    monkeypatch.setattr(starting, "execute_start", worker)
    monkeypatch.setattr(Database, "close", close_db)
    monkeypatch.setattr(vms, "operation_log", operation_log)
    monkeypatch.setattr(batch, "render", lambda results: rendered.extend(results))
    monkeypatch.setattr(Resolver, "close", dispose)
    expected = (
        KeyboardInterrupt
        if case == "interrupt"
        else UserAbort
        if case == "abort"
        else SystemExit
        if case.startswith("exit")
        else StateError
    )
    with pytest.raises(expected) as caught:
        (manager.stop_sessions if stop else manager.start_sessions)(
            db, make_config(), names=["one", "two"], jobs=2, yes=True, interaction=REFUSE
        )
    assert sorted(attempted) == ["one", "two"] and closed == [True]
    assert [result.status for result in rendered] == (
        ["failed", "success"] if case.endswith("failed") else ["success", "success"]
    )
    originals = receipts if stop else [outcome.value for outcome in returned[0].outcomes if outcome.value is not None]
    assert all(
        any(replace(result, restore_intent=None) == replace(original, restore_intent=None) for original in originals)
        for result in rendered
    )
    assert all(result.log_path and result.missing_log is None for result in rendered)
    assert all(result.log_path in paths and paths[result.log_path].is_file() for result in rendered)
    assert "pve-token" not in str(caught.value) and "pve-token" not in repr(rendered)
    assert all("pve-token" not in message for _, _, message in captured_output.lines)
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    for result in rendered:
        probe_locks(db.path, session_request(db, db.get_session(result.name)))
    if isinstance(caught.value, SystemExit):
        assert caught.value.code == (
            1
            if case.endswith(("failed", "cleanup"))
            else None
            if case == "exit-none"
            else 0
            if case == "exit-zero"
            else 17
        )


def test_unreturned_dispatch_failure_does_not_invent_target_results(db, make_config, runtime, monkeypatch):
    seed_vm(db, "box")
    seed_session(db, "one", "box")
    returned: list[BatchResult[SessionBatchResult]] = []
    rendered = []
    failure = RuntimeError("unpublished batch result")

    def dispatch(*args, **kwargs):
        returned.append(real_dispatch(*args, **kwargs))
        raise failure

    monkeypatch.setattr(batch, "dispatch", dispatch)
    monkeypatch.setattr(batch, "render", lambda rows: rendered.extend(rows))
    with pytest.raises(RuntimeError) as caught:
        manager.start_sessions(db, make_config(), names=["one"], jobs=1, yes=True, interaction=REFUSE)
    assert caught.value is failure and not rendered
    assert returned and returned[0].outcomes[0].value is not None
    assert returned[0].outcomes[0].value.status == "success"
    assert ("session-start", "one") in runtime[2]


@pytest.mark.parametrize("phase", ["complete", "release"])
@pytest.mark.parametrize("failure", [False, True])
def test_coordinator_fault_preserves_frozen_stop_receipt_and_attempts_peers(
    db, make_config, runtime, monkeypatch, captured_output, phase, failure
):
    seed_vm(db, "box")
    for name in ("one", "two"):
        running_session(db, runtime[1], name, "box")
    attempted, receipts, rendered, cleanup = [], [], [], []
    original_notify, original_release = stopping.notify, stopping.release

    def teardown(plan):
        attempted.append(plan.session_name)
        if failure and plan.session_name == "one":
            raise StateError("primary pve-token")

    def notify(state):
        receipts.append(state.receipt)
        original_notify(state)
        if phase == "complete" and state.work.target.name == "one":
            raise OSError("notify pve-token")

    def release(state):
        original_release(state)
        cleanup.append(state.work.target.name)
        probe_locks(db.path, state.work.target.request)
        if phase == "release" and state.work.target.name == "one":
            raise OSError("released pve-token")

    monkeypatch.setattr(stopping, "notify", notify)
    monkeypatch.setattr(stopping, "release", release)
    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", teardown)
    monkeypatch.setattr(batch, "render", lambda results: rendered.extend(results))
    with pytest.raises(StateError):
        manager.stop_sessions(db, make_config(), names=["one", "two"], jobs=1, yes=True, interaction=REFUSE)
    assert attempted == ["one", "two"] and cleanup == ["one", "two"]
    assert all(
        any(replace(result, restore_intent=None) == replace(receipt, restore_intent=None) for receipt in receipts)
        for result in rendered
    )
    assert [result.status for result in rendered] == (["failed", "success"] if failure else ["success", "success"])
    assert "pve-token" not in repr(rendered)
    assert all("pve-token" not in message for _, _, message in captured_output.lines)


@pytest.mark.parametrize("phase", ["complete", "release"])
def test_late_success_exit_cannot_mask_coordinator_fault(db, make_config, runtime, monkeypatch, phase):
    seed_vm(db, "box")
    seed_session(db, "one", "box")
    original_dispatch = real_dispatch
    rendered = []
    phase_value: Literal["complete", "release"] = "complete" if phase == "complete" else "release"

    def dispatch(*args, **kwargs) -> BatchResult[SessionBatchResult]:
        result = original_dispatch(*args, **kwargs)
        return replace(result, coordinator_errors=(CoordinatorError(0, phase_value, OSError("late pve-token")),))

    original_preparing = preparation.preparing

    @contextmanager
    def preparing(label):
        with original_preparing(label):
            yield
        if rendered_dispatch:
            raise SystemExit(0)

    rendered_dispatch = []

    def retained(*args, **kwargs):
        result = dispatch(*args, **kwargs)
        rendered_dispatch.append(result)
        return result

    monkeypatch.setattr(batch, "dispatch", retained)
    monkeypatch.setattr(batch, "preparing", preparing)
    monkeypatch.setattr(batch, "render", lambda results: rendered.extend(results))
    with pytest.raises(SystemExit) as caught:
        manager.start_sessions(db, make_config(), names=["one"], jobs=1, yes=True, interaction=REFUSE)
    assert caught.value.code != 0 and caught.value.code is not None
    assert rendered_dispatch[0].outcomes[0].value is not None
    assert rendered[0] is rendered_dispatch[0].outcomes[0].value
    assert rendered[0].status == "success"
