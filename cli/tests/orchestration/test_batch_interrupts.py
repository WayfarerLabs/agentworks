"""Actual signals cannot split local authority publication or retirement."""

from __future__ import annotations

import signal
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Event

import pytest

from agentworks.errors import UserAbort
from agentworks.native_locks import LockRequest, native_locks, probe_locks, prompt_notice, workspace_entity
from agentworks.orchestration import batch
from agentworks.orchestration.batch import WorkerOutcome, dispatch

pytestmark = pytest.mark.windows


def request(name: str) -> LockRequest:
    return LockRequest(exclusive=(workspace_entity("box", name),))


def test_actual_interrupt_during_local_admission_publishes_ownership_before_cleanup(tmp_path: Path) -> None:
    database, stack = tmp_path / "db", ExitStack()
    released, attempted = [], []

    def admit(name: str) -> str:
        stack.enter_context(native_locks(database, request(name)))
        signal.raise_signal(signal.SIGINT)
        return name

    def release(name: str) -> None:
        released.append(name)
        stack.close()

    result = dispatch(
        ("a", "b"),
        jobs=1,
        request=request,
        label=str,
        on_admit=admit,
        execute=lambda name: attempted.append(name),
        on_release=release,
    )
    assert result.interrupted and not result.coordinator_errors
    assert released == ["a"] and not attempted
    assert isinstance(result.outcomes[0].error, KeyboardInterrupt)
    assert isinstance(result.outcomes[1].error, UserAbort)
    assert all(not outcome.started for outcome in result.outcomes)
    probe_locks(database, request("a"))
    prompt_notice()


def test_actual_interrupt_after_local_release_does_not_repeat_completion_or_release(tmp_path: Path) -> None:
    database, stack = tmp_path / "db", ExitStack()
    completed, released = [], []

    def admit(name: str) -> str:
        stack.enter_context(native_locks(database, request(name)))
        return name

    def complete(name: str, outcome: WorkerOutcome[str]) -> None:
        completed.append(outcome)

    def release(name: str) -> None:
        released.append(name)
        stack.close()
        signal.raise_signal(signal.SIGINT)

    result = dispatch(
        ("a",),
        jobs=1,
        request=request,
        label=str,
        on_admit=admit,
        execute=str,
        on_complete=complete,
        on_release=release,
    )
    assert result.interrupted and not result.coordinator_errors
    assert released == ["a"] and len(completed) == 1
    assert result.outcomes[0] is completed[0] and result.outcomes[0].value == "a"
    probe_locks(database, request("a"))
    prompt_notice()


def test_secondary_interrupt_during_cancel_publication_cannot_leave_escaped_wrapper_parked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gates, attempted, released = [], [], []
    original_abort = batch._SubmissionGate.abort
    abort_calls = 0

    class InterruptedEvent(Event):
        calls = 0

        def set(self) -> None:
            self.calls += 1
            if self.calls == 1:
                raise KeyboardInterrupt
            super().set()
            if self.calls == 2:
                signal.raise_signal(signal.SIGINT)

    class EscapingExecutor(ThreadPoolExecutor):
        def submit(self, *args, **kwargs):
            gates.append(args[1])
            super().submit(*args, **kwargs)
            raise RuntimeError("submission escaped after scheduling its denied wrapper")

        def shutdown(self, *args, **kwargs):
            parked = any(not gate.ready.is_set() for gate in gates)
            # Keep regression failure bounded: even the unfixed dispatcher
            # must not leave the real executor's owned wrapper parked.
            for gate in gates:
                original_abort(gate)
            super().shutdown(*args, **kwargs)
            assert not parked

    def abort(gate) -> None:
        nonlocal abort_calls
        abort_calls += 1
        if abort_calls <= 2:
            raise KeyboardInterrupt
        original_abort(gate)

    monkeypatch.setattr(batch, "ThreadPoolExecutor", EscapingExecutor)
    monkeypatch.setattr(batch._SubmissionGate, "abort", abort)
    event = InterruptedEvent()
    result = dispatch(
        ("a", "b"),
        jobs=1,
        request=request,
        label=str,
        on_admit=str,
        execute=lambda name: attempted.append(name),
        on_release=lambda name: released.append(name),
        cancel=event,
    )
    assert result.interrupted and event.is_set() and event.calls >= 3
    assert abort_calls == 3 and gates[0].ready.is_set() and not gates[0].permitted
    assert not attempted and released == ["a"]
    assert isinstance(result.outcomes[0].error, RuntimeError)
    assert isinstance(result.outcomes[1].error, UserAbort)
    assert [(error.index, error.phase) for error in result.coordinator_errors] == [(0, "submit")]
