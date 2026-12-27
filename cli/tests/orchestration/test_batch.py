"""Real-future admission, native authority, owner-thread completion and drain."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait as real_wait
from contextlib import ExitStack
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from threading import Barrier, Event, Lock, get_ident
from typing import TYPE_CHECKING, Any

import pytest

from agentworks import output
from agentworks.errors import UserAbort
from agentworks.execution import cancellation
from agentworks.native_locks import (
    LockMode,
    LockRequest,
    NativeLockBusyError,
    account_entity,
    native_locks,
    operation_label,
    probe_locks,
    prompt_notice,
    session_entity,
    workspace_entity,
)
from agentworks.orchestration import batch
from agentworks.orchestration.batch import BatchResult, WorkerOutcome
from tests.native_locks._lock_support import holder_process

if TYPE_CHECKING:
    from tests.conftest import CapturedOutput

pytestmark = pytest.mark.windows


@dataclass(frozen=True)
class Target:
    name: str
    request: LockRequest


def target(name: str, *, workspace: str | None = None, vm: str = "dev") -> Target:
    return Target(name, LockRequest(exclusive=(workspace_entity(vm, workspace or name),)))


def dispatch(
    targets: Sequence[Target], execute: Callable[[Target], str], *, jobs: int = 2, **hooks: Any
) -> BatchResult[str]:
    return batch.dispatch(
        targets,
        jobs=jobs,
        request=lambda plan: plan.request,
        label=lambda plan: plan.name,
        execute=execute,
        on_admit=hooks.pop("on_admit", lambda plan: plan),
        **hooks,
    )


def test_ancestor_conflict_skips_pending_head_and_overlaps_unrelated_work(tmp_path: Path) -> None:
    a = target("a", workspace="shared")
    entity = session_entity("b", workspace=workspace_entity("dev", "shared"), account=account_entity("dev", "account"))
    b, c = Target("b", LockRequest(exclusive=(entity,))), target("c")
    overlap, released = Barrier(2), Event()

    def work(plan: Target) -> str:
        if plan.name == "b":
            assert released.is_set()
        with native_locks(tmp_path / "db", plan.request):
            if plan.name in ("a", "c"):
                overlap.wait(timeout=10)
        if plan.name == "a":
            released.set()
        return plan.name

    result = dispatch((a, b, c), work)
    assert [item.value for item in result.outcomes] == ["a", "b", "c"]
    assert not result.coordinator_errors and not result.interrupted


def test_workspace_name_conflict_serializes_creators_on_different_vms(tmp_path: Path) -> None:
    def creator(vm: str, name: str) -> Target:
        return Target(vm, LockRequest(exclusive=(workspace_entity(vm, name),), workspace_names=(name,)))

    plans = (creator("one", "new"), creator("two", "new"), creator("three", "other"))
    overlap, released = Barrier(2), Event()

    def work(plan: Target) -> str:
        if plan.name == "two":
            assert released.is_set()
        with native_locks(tmp_path / "db", plan.request):
            if plan.name in ("one", "three"):
                overlap.wait(timeout=10)
        if plan.name == "one":
            released.set()
        return plan.name

    result = dispatch(plans, work)
    assert [item.value for item in result.outcomes] == ["one", "two", "three"]
    assert not result.coordinator_errors and not result.interrupted


def test_one_invocation_budget_bounds_all_vms() -> None:
    entered, release, mutex = Event(), Event(), Lock()
    active = peak = started = 0

    def work(plan: Target) -> str:
        nonlocal active, peak, started
        with mutex:
            active += 1
            started += 1
            peak = max(peak, active)
            if started == 2:
                entered.set()
        assert release.wait(10)
        with mutex:
            active -= 1
        return plan.name

    plans = tuple(target(str(index), vm=f"vm{index % 3}") for index in range(7))
    with ThreadPoolExecutor(max_workers=1) as driver:
        future = driver.submit(dispatch, plans, work)
        try:
            assert entered.wait(10)
            with mutex:
                assert started == active == peak == 2
        finally:
            release.set()
        result = future.result(timeout=10)
    assert [item.value for item in result.outcomes] == [plan.name for plan in plans]
    assert peak == 2


@pytest.mark.parametrize("jobs", [1, 3])
@pytest.mark.parametrize("failure", [RuntimeError(), KeyboardInterrupt(), UserAbort("declined"), SystemExit(9)])
def test_worker_baseexceptions_are_data_and_never_cancel_peers(
    jobs: int, failure: BaseException, captured_output
) -> None:
    attempted: list[str] = []

    def work(plan: Target) -> str:
        attempted.append(plan.name)
        if plan.name == "a":
            raise failure
        cancellation.checkpoint()
        return plan.name

    result = dispatch(tuple(target(name) for name in ("a", "b", "c")), work, jobs=jobs)
    assert set(attempted) == {"a", "b", "c"}
    assert result.outcomes[0].error is failure
    assert [item.value for item in result.outcomes[1:]] == ["b", "c"]
    assert not result.interrupted and not result.coordinator_errors
    assert not captured_output.notices
    assert not cancellation.requested()


def test_external_native_holder_blocks_only_its_branch(tmp_path: Path) -> None:
    database = tmp_path / "state.db"

    def work(plan: Target) -> str:
        with native_locks(database, plan.request):
            return plan.name

    with holder_process(database, mode=LockMode.EXCLUSIVE, workspace_name="busy"):
        result = dispatch((target("busy"), target("free")), work)
    assert isinstance(result.outcomes[0].error, NativeLockBusyError)
    assert result.outcomes[1].value == "free"
    assert not result.interrupted


@pytest.mark.parametrize("first_finished", ["a", "b"])
def test_stop_holds_native_sets_through_ack_and_releases_in_completion_order(
    tmp_path: Path, first_finished: str, captured_output
) -> None:
    database, owner = tmp_path / "db", get_ident()
    plans = (target("a"), target("b"), target("c", workspace=first_finished))
    by_name = {plan.name: plan for plan in plans}
    stacks: dict[str, ExitStack] = {}
    started_c, both_active = Event(), Barrier(2)
    released: list[str] = []
    acknowledged: list[str] = []

    def admit(plan: Target) -> Target:
        assert get_ident() == owner
        stack = stacks[plan.name] = ExitStack()
        stack.enter_context(native_locks(database, plan.request))
        output.info("admit-sentinel")
        return plan

    def work(plan: Target) -> str:
        assert get_ident() != owner
        # No coordinator native authority is inherited by a remote worker.
        prompt_notice()
        if plan.name == "c":
            started_c.set()
        else:
            both_active.wait(timeout=10)
            if plan.name != first_finished:
                assert started_c.wait(10)
        return plan.name

    def complete(plan: Target, outcome: WorkerOutcome[str]) -> None:
        assert get_ident() == owner
        assert outcome.value == plan.name
        with pytest.raises(NativeLockBusyError):
            probe_locks(database, plan.request)
        if plan.name == first_finished:
            assert not started_c.is_set()
        acknowledged.append(plan.name)
        output.info("complete-sentinel")

    def release(plan: Target) -> None:
        assert get_ident() == owner and plan.name in acknowledged
        stacks[plan.name].close()
        probe_locks(database, plan.request)
        if plan.name == first_finished:
            other = by_name["b" if first_finished == "a" else "a"]
            with pytest.raises(NativeLockBusyError):
                probe_locks(database, other.request)
            probe_locks(database, target("unrelated").request)
        released.append(plan.name)
        output.info("release-sentinel")

    with output.batch_selection([plan.name for plan in plans]):
        result = dispatch(plans, work, on_admit=admit, on_complete=complete, on_release=release)
    assert not result.interrupted and not result.coordinator_errors
    assert released[0] == first_finished and set(released) == {"a", "b", "c"}
    assert [item.value for item in result.outcomes] == ["a", "b", "c"]
    identities = {name: output.Target(index, 3, name) for index, name in enumerate(by_name, start=1)}
    for message, order in (("complete-sentinel", acknowledged), ("release-sentinel", released)):
        assert [line.target for line in captured_output.emissions if line.message == message] == [
            identities[name] for name in order
        ]
    assert {line.target for line in captured_output.emissions if line.message == "admit-sentinel"} == set(
        identities.values()
    )
    prompt_notice()


def test_completion_interrupt_retries_same_receipt_and_defers_release(tmp_path: Path, captured_output) -> None:
    database, plan = tmp_path / "db", target("a")
    stack, received = ExitStack(), []
    remote_calls = 0

    def admit(plan: Target) -> Target:
        stack.enter_context(native_locks(database, plan.request))
        return plan

    def work(plan: Target) -> str:
        nonlocal remote_calls
        remote_calls += 1
        return plan.name

    def complete(plan: Target, outcome: WorkerOutcome[str]) -> None:
        with pytest.raises(NativeLockBusyError):
            probe_locks(database, plan.request)
        received.append(outcome)
        if len(received) == 1:
            raise KeyboardInterrupt
        assert received[0] is outcome
        cancellation.checkpoint()  # Receipt reconciliation is shielded.

    with output.batch_selection(["a"]):
        result = dispatch((plan,), work, on_admit=admit, on_complete=complete, on_release=lambda plan: stack.close())
    assert result.interrupted and not result.coordinator_errors
    assert remote_calls == 1 and len(received) == 2
    assert result.outcomes[0].value == "a"
    [notice] = [line for line in captured_output.emissions if line.role is output.Role.NOTICE]
    assert notice.target is None and notice.batch
    probe_locks(database, plan.request)
    prompt_notice()


def test_release_interrupt_retries_local_release_without_repeating_completion() -> None:
    completed, release_attempts = [], []

    def release(plan: Target) -> None:
        release_attempts.append(plan.name)
        if len(release_attempts) == 1:
            raise KeyboardInterrupt

    result = dispatch(
        (target("a"),),
        lambda plan: plan.name,
        on_complete=lambda plan, outcome: completed.append(outcome),
        on_release=release,
    )
    assert result.interrupted and len(completed) == 1 and release_attempts == ["a", "a"]


def test_reporting_failure_retains_remote_outcome_releases_and_attempts_peers() -> None:
    released, attempted = [], []
    failure = OSError("sink unavailable")

    def complete(plan: Target, outcome: WorkerOutcome[str]) -> None:
        if plan.name == "a":
            raise failure

    def work(plan: Target) -> str:
        attempted.append(plan.name)
        return plan.name

    result = dispatch(
        tuple(target(name) for name in ("a", "b", "c")),
        work,
        on_complete=complete,
        on_release=lambda plan: released.append(plan.name),
    )
    assert set(attempted) == set(released) == {"a", "b", "c"}
    assert [item.value for item in result.outcomes] == ["a", "b", "c"]
    assert len(result.coordinator_errors) == 1
    recorded = result.coordinator_errors[0]
    assert (recorded.index, recorded.phase, recorded.error) == (0, "complete", failure)
    assert not result.interrupted


@pytest.mark.parametrize("abort_interrupts", [0, 2])
def test_submit_escape_cannot_run_unmapped_native_work_and_drains_after_repeated_interrupts(
    monkeypatch: pytest.MonkeyPatch, abort_interrupts: int
) -> None:
    attempted, released = [], []
    failure = RuntimeError("submission escaped after creating its future")

    class EscapingExecutor(ThreadPoolExecutor):
        def submit(self, *args, **kwargs):
            future = super().submit(*args, **kwargs)
            if not hasattr(self, "escaped"):
                self.escaped = True
                raise failure
            return future

    monkeypatch.setattr(batch, "ThreadPoolExecutor", EscapingExecutor)
    original_abort = batch._SubmissionGate.abort

    def abort(self) -> None:
        nonlocal abort_interrupts
        if abort_interrupts:
            abort_interrupts -= 1
            raise KeyboardInterrupt
        original_abort(self)

    monkeypatch.setattr(batch._SubmissionGate, "abort", abort)

    def work(plan: Target) -> str:
        attempted.append(plan.name)
        return plan.name

    result = dispatch((target("a"), target("b")), work, jobs=1, on_release=lambda plan: released.append(plan.name))
    assert result.outcomes[0].error is failure and not result.outcomes[0].started
    if result.interrupted:
        assert not attempted and released == ["a"]
        assert isinstance(result.outcomes[1].error, UserAbort) and not result.outcomes[1].started
    else:
        assert attempted == ["b"] and released == ["a", "b"]
        assert result.outcomes[1].value == "b"
    assert [(error.index, error.phase) for error in result.coordinator_errors] == [(0, "submit")]


def test_coordinator_ctrl_c_cancels_active_io_and_skips_queued_work(monkeypatch: pytest.MonkeyPatch) -> None:
    both_started, barrier = Event(), Barrier(2)
    attempted, completed, released = [], [], []

    def wait(*args, **kwargs):
        assert both_started.wait(10)
        monkeypatch.setattr(batch, "wait", real_wait)
        raise KeyboardInterrupt

    def work(plan: Target) -> str:
        attempted.append(plan.name)
        barrier.wait(timeout=10)
        both_started.set()
        while not cancellation.requested():
            Event().wait(0.01)
        cancellation.checkpoint()
        raise AssertionError("canceled work cannot continue")

    monkeypatch.setattr(batch, "wait", wait)
    result = dispatch(
        tuple(target(name) for name in ("a", "b", "c")),
        work,
        on_complete=lambda plan, outcome: completed.append(plan.name),
        on_release=lambda plan: released.append(plan.name),
    )
    assert result.interrupted and not result.coordinator_errors
    assert set(attempted) == set(released) == {"a", "b"}
    assert set(completed) == {"a", "b", "c"}
    assert all(isinstance(item.error, UserAbort) for item in result.outcomes)
    assert [item.started for item in result.outcomes] == [True, True, False]
    assert not cancellation.requested()


def test_wait_failure_still_drains_reconciles_and_releases(monkeypatch: pytest.MonkeyPatch) -> None:
    released = []

    def broken_wait(*args, **kwargs):
        raise OSError("wait observer failed")

    monkeypatch.setattr(batch, "wait", broken_wait)
    result = dispatch(
        (target("a"), target("b")), lambda plan: plan.name, on_release=lambda plan: released.append(plan.name)
    )
    assert set(released) == {"a", "b"}
    assert [item.value for item in result.outcomes] == ["a", "b"]
    assert {(error.index, error.phase) for error in result.coordinator_errors} == {(0, "complete"), (1, "complete")}


def test_metadata_failure_aborts_before_admission() -> None:
    admitted = []

    def request(plan: Target) -> LockRequest:
        if plan.name == "b":
            raise ValueError
        return plan.request

    with pytest.raises(ValueError):
        batch.dispatch(
            (target("a"), target("b")),
            jobs=2,
            request=request,
            label=lambda plan: plan.name,
            on_admit=lambda plan: admitted.append(plan),
            execute=lambda plan: None,
        )
    assert not admitted


def test_fresh_worker_context_has_only_explicit_presentation(tmp_path: Path, captured_output) -> None:
    authority: ContextVar[str | None] = ContextVar("test_authority", default=None)
    token = authority.set("coordinator-only")
    command_token = operation_label.set(("agw", "session", "start"))

    def work(plan: Target) -> str:
        assert authority.get() is None
        assert operation_label.get() == ("agw", "session", "start")
        prompt_notice()
        output.info("suppressed")
        output.notice("line1\nline2")
        assert output._current_level() == 1
        return plan.name

    try:
        with (
            native_locks(tmp_path / "db", target("coordinator").request),
            output.section(),
            output.suppress_presentation(),
            output.batch_selection(["a"]),
        ):
            result = dispatch((target("a"),), work)
    finally:
        authority.reset(token)
        operation_label.reset(command_token)
    assert result.outcomes[0].value == "a"
    assert not captured_output.info
    assert captured_output.lines == [(output.Role.NOTICE, 1, "line1"), (output.Role.NOTICE, 1, "line2")]
    assert all(line.target == output.Target(1, 1, "a") and line.batch for line in captured_output.emissions)
    assert not output.presentation_suppressed() and not cancellation.requested()


@pytest.mark.parametrize(
    ("status", "cleanup_errors", "roles"),
    [
        ("success", (), [output.Role.RESULT]),
        ("success", ("left a file",), [output.Role.WARNING, output.Role.WARNING]),
        ("failed", (), [output.Role.ERROR]),
        ("blocked", (), [output.Role.ERROR]),
        ("skipped", (), [output.Role.WARNING]),
        ("canceled", (), [output.Role.WARNING]),
    ],
)
def test_a_batch_targets_summary_line_has_the_role_of_its_outcome(
    captured_output: CapturedOutput,
    status: batch.TargetStatus,
    cleanup_errors: tuple[str, ...],
    roles: list[output.Role],
) -> None:
    batch.summarize_target("agent", "a", status, "; no log", cleanup_errors=cleanup_errors)

    assert [line.role for line in captured_output.emissions] == roles
