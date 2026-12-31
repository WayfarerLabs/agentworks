"""Late reporting and cleanup preserve actual drained session evidence."""

from __future__ import annotations

import errno
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from threading import Thread
from typing import TYPE_CHECKING

import pytest

from agentworks import output
from agentworks.db import Database
from agentworks.errors import ConnectivityError, StateError, UserAbort
from agentworks.execution.oplog import OperationLogFile
from agentworks.native_locks import probe_locks
from agentworks.orchestration import progress
from agentworks.orchestration.batch import CoordinatorError
from agentworks.orchestration.batch import dispatch as real_dispatch
from agentworks.runtime_state import _session_batch as batch
from agentworks.runtime_state import _session_batch_start as starting
from agentworks.runtime_state import _session_batch_stop as stopping
from agentworks.runtime_state._session_batch_models import render as render_session_results
from agentworks.secrets.resolver import Resolver
from agentworks.sessions import manager
from agentworks.sessions.manager import _status, _teardown, _tmux_server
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
    reporters: list[Thread] = []
    rendered, attempted, closed = [], [], []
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

    phase_progress = output.phase_progress
    phases = []
    handler = output.get_handler()
    fragment = handler.phase_fragment
    injected = False

    def track_phase(label):
        phase = phase_progress(label)
        phases.append(phase)
        return phase

    def finish_fragment(text):
        nonlocal injected
        if returned and text == "\n" and not injected:
            injected = True
            assert all(not thread.is_alive() for thread in reporters) and len(returned[0].outcomes) == 2
            raise _fault(case)
        fragment(text)

    def reporter(*, target, name):
        thread = Thread(target=target, name=name)
        reporters.append(thread)
        return thread

    def dispatch(*args, **kwargs):
        result = original_dispatch(*args, **kwargs)
        returned.append(result)
        # Make a final dot run pending at disposal without waiting for a tick.
        assert phases[-1].tick()
        return result

    def dispose(resolver):
        assert returned and all(not thread.is_alive() for thread in reporters)
        original_close(resolver)
        closed.append(True)

    monkeypatch.setattr(progress, "Thread", reporter)
    monkeypatch.setattr(output, "phase_progress", track_phase)
    monkeypatch.setattr(handler, "phase_fragment", finish_fragment)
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
    assert injected and sorted(attempted) == ["one", "two"] and closed == [True]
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


def test_forced_stdout_close_failure_does_not_change_a_worker_outcome_or_lose_receipts(
    db, make_config, runtime, monkeypatch, captured_output
):
    seed_vm(db, "box")
    for name in ("two", "long-first"):
        seed_session(db, name, "box")
    handler = output.get_handler()
    fragment = handler.phase_fragment
    dispatch_started = False
    returned = []
    closures: list[str] = []
    actual_worker = starting.execute_start
    final_lines = []

    def failing_termination(text):
        if dispatch_started and text == "\n" and not closures:
            closures.append(text)
            raise OSError(errno.ENOSPC, "forced-close-sentinel")
        fragment(text)

    def dispatch(*args, **kwargs):
        nonlocal dispatch_started
        dispatch_started = True
        result = real_dispatch(*args, **kwargs)
        returned.append(result)
        return result

    def execute_start(target, **kwargs):
        output.warn("healthy-stderr-sentinel")
        return actual_worker(target, **kwargs)

    def render(results):
        first = len(captured_output.emissions)
        render_session_results(results)
        final_lines.extend(captured_output.emissions[first:])

    monkeypatch.setattr(handler, "phase_fragment", failing_termination)
    monkeypatch.setattr(batch, "dispatch", dispatch)
    monkeypatch.setattr(batch, "render", render)
    monkeypatch.setattr(starting, "execute_start", execute_start)
    with pytest.raises(StateError):
        manager.start_sessions(db, make_config(), names=["long-first", "two"], jobs=1, yes=True, interaction=REFUSE)

    [batch_result] = returned
    assert not batch_result.coordinator_errors
    assert [item.value.status for item in batch_result.outcomes if item.value is not None] == ["success", "success"]
    targets = [output.Target(1, 2, "session:long-first"), output.Target(2, 2, "session:two")]
    # Each target warned, so its summary line is a warning.
    assert [(line.target, line.role) for line in final_lines] == [(target, output.Role.WARNING) for target in targets]
    assert [line.target for line in captured_output.emissions if line.message == "healthy-stderr-sentinel"] == targets
    [reporter] = [line for line in captured_output.emissions if "forced-close-sentinel" in line.message]
    assert reporter.target is None and reporter.batch and reporter.role is output.Role.WARNING
    assert len(closures) == 1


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
            raise OSError("callback-sentinel pve-token")

    def release(state):
        original_release(state)
        cleanup.append(state.work.target.name)
        probe_locks(db.path, state.work.target.request)
        if phase == "release" and state.work.target.name == "one":
            raise OSError("callback-sentinel pve-token")

    monkeypatch.setattr(stopping, "notify", notify)
    monkeypatch.setattr(stopping, "release", release)
    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", teardown)

    def render(results):
        rendered.extend(results)
        render_session_results(results)

    monkeypatch.setattr(batch, "render", render)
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
    [diagnostic] = [line for line in captured_output.emissions if "callback-sentinel" in line.message]
    assert diagnostic.target == output.Target(1, 2, "session:one") and diagnostic.batch
    summary = [line for line in captured_output.emissions if line.target == diagnostic.target][-1]
    assert summary.role is (output.Role.ERROR if failure else output.Role.WARNING)
    assert summary is not diagnostic


@pytest.mark.parametrize("phase", ["admit", "submit", "complete", "release"])
def test_late_success_exit_cannot_mask_coordinator_fault(db, make_config, runtime, monkeypatch, captured_output, phase):
    seed_vm(db, "box")
    seed_session(db, "one", "box")
    original_dispatch = real_dispatch
    rendered = []
    phase_value: Literal["admit", "submit", "complete", "release"] = phase

    def dispatch(*args, **kwargs) -> BatchResult[SessionBatchResult]:
        result = original_dispatch(*args, **kwargs)
        return replace(
            result, coordinator_errors=(CoordinatorError(0, phase_value, OSError("late-sentinel pve-token")),)
        )

    original_preparing = progress.preparing

    @contextmanager
    def preparing(label, **kwargs):
        with original_preparing(label, **kwargs):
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
    [diagnostic] = [line for line in captured_output.emissions if "late-sentinel" in line.message]
    assert diagnostic.target == output.Target(1, 1, "session:one") and diagnostic.batch
    assert "pve-token" not in diagnostic.message


def test_pooled_status_keeps_row_and_vm_warning_ownership_distinct(db, make_config, monkeypatch, captured_output):
    seed_vm(db, "box")
    for name in ("row", "other"):
        seed_session(db, name, "box")
    rows = [db.get_session(name) for name in ("row", "other")]

    def server(db, row):
        if row.name == "row":
            raise StateError("row-sentinel")
        return None

    def unavailable(*args):
        raise ConnectivityError("vm-sentinel")

    monkeypatch.setattr(_tmux_server, "resolve_session_tmux_server", server)
    monkeypatch.setattr(vms, "require_vm_ssh_boundary", unavailable)
    with output.batch_selection(["session:other", "session:row"]), output.target_output("session:other"):
        _status.observe_session_statuses(rows, db=db, config=make_config(), include_legacy=True)

    [row_line, vm_line] = captured_output.emissions
    assert "row-sentinel" in row_line.message and row_line.target == output.Target(2, 2, "session:row")
    assert "vm-sentinel" in vm_line.message and vm_line.target is None
    assert all(line.batch and line.role is output.Role.WARNING for line in (row_line, vm_line))


def test_only_the_sessions_that_failed_or_warned_are_summarized_as_such(
    db, make_config, runtime, monkeypatch, captured_output
):
    seed_vm(db, "box")
    for name in ("fails", "fine", "warns"):
        seed_session(db, name, "box")
    original_execute = manager.execute_session_start

    def execute(prepared, **kwargs):
        name = prepared.definition.session.name
        if name == "fails":
            raise StateError("no start")
        if name == "warns":
            output.warn("startup file failed")
        return original_execute(prepared, **kwargs)

    monkeypatch.setattr(manager, "execute_session_start", execute)
    with pytest.raises(StateError):
        manager.start_sessions(
            db, make_config(), names=["fails", "fine", "warns"], jobs=3, yes=True, interaction=REFUSE
        )

    summaries = [line for line in captured_output.emissions if line.target is not None][-3:]
    assert [(line.target and line.target.label, line.role) for line in summaries] == [
        ("session:fails", output.Role.ERROR),
        ("session:fine", output.Role.RESULT),
        ("session:warns", output.Role.WARNING),
    ]


@pytest.mark.parametrize("error", [KeyError("missing"), TimeoutError()], ids=("bare", "empty"))
@pytest.mark.parametrize("pooled", [False, True], ids=("one", "pooled"))
def test_an_unexpected_start_failure_names_its_type(
    db, make_config, runtime, monkeypatch, captured_output, error, pooled
):
    seed_vm(db, "box")
    for name in ("one", "two"):
        seed_session(db, name, "box")

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(manager, "execute_session_start", fail)
    with pytest.raises(StateError):
        if pooled:
            manager.start_sessions(db, make_config(), names=["one", "two"], jobs=2, yes=True, interaction=REFUSE)
        else:
            manager.start_session(db, make_config(), name="one", interaction=REFUSE)

    assert type(error).__name__ in repr(captured_output.lines)
