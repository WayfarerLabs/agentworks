"""Actual signals cannot split local authority publication or retirement."""

from __future__ import annotations

import signal
from contextlib import ExitStack
from pathlib import Path

import pytest

from agentworks.errors import UserAbort
from agentworks.native_locks import LockRequest, native_locks, probe_locks, prompt_notice, workspace_entity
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
