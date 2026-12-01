"""Actual signals cannot split local authority publication or retirement."""

from __future__ import annotations

import signal
import sys
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait as futures_wait
from contextlib import ExitStack
from io import StringIO
from pathlib import Path
from threading import Event, get_ident

import pytest

from agentworks import output
from agentworks.errors import UserAbort
from agentworks.execution import cancellation
from agentworks.execution.pump import PipeSession
from agentworks.native_locks import LockRequest, native_locks, probe_locks, prompt_notice, workspace_entity
from agentworks.orchestration import batch
from agentworks.orchestration.batch import WorkerOutcome, dispatch
from agentworks.orchestration.progress import preparing

pytestmark = pytest.mark.windows


def request(name: str) -> LockRequest:
    return LockRequest(exclusive=(workspace_entity("box", name),))


def test_actual_interrupt_during_local_admission_publishes_ownership_before_cleanup(
    tmp_path: Path, captured_output
) -> None:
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
    assert [role for role, _, _ in captured_output.lines] == [output.Role.NOTICE]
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


def test_actual_interrupt_at_forced_newline_keeps_cancellation_off_the_dot_line_and_preserves_the_receipt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream, handler = StringIO(), output._DefaultHandler()
    fragment = handler.phase_fragment
    attempts = 0
    completed: list[WorkerOutcome[str]] = []
    executed: list[str] = []

    def write(text: str) -> None:
        nonlocal attempts
        if text == "\n":
            attempts += 1
            if attempts == 1:
                signal.raise_signal(signal.SIGINT)
        fragment(text)

    def execute(name: str) -> str:
        executed.append(name)
        return name

    def complete(name: str, outcome: WorkerOutcome[str]) -> None:
        completed.append(outcome)
        output.info("receipt-sentinel")

    monkeypatch.setattr(handler, "phase_fragment", write)
    monkeypatch.setattr(output, "_handler", handler)
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stderr", stream)
    with output.batch_selection(["session:target"]), preparing("phase-sentinel"):
        result = dispatch(
            ("target",),
            jobs=1,
            request=request,
            label=lambda name: f"session:{name}",
            on_admit=str,
            execute=execute,
            on_complete=complete,
        )

    assert result.interrupted and not result.coordinator_errors
    assert executed == ["target"] and len(completed) == 2
    assert completed[0] is completed[1] is result.outcomes[0]
    assert result.outcomes[0].value == "target"
    assert attempts == 2
    phase, control, receipt = stream.getvalue().splitlines()
    assert phase == "phase-sentinel..."
    assert control and not control.startswith("[")
    assert receipt == "[1/1 session:target] receipt-sentinel"


def test_secondary_interrupt_during_cancel_publication_cannot_leave_escaped_wrapper_parked(
    monkeypatch: pytest.MonkeyPatch, captured_output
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
    assert [role for role, _, _ in captured_output.lines] == [output.Role.NOTICE]


@pytest.mark.parametrize("sink_failure", [OSError, KeyboardInterrupt])
def test_raising_mandatory_notice_sink_cannot_bypass_owned_client_drain(
    monkeypatch: pytest.MonkeyPatch, captured_output, sink_failure
) -> None:
    ready, drained = Event(), Event()
    sessions, notices, released = [], [], []
    owner = get_ident()
    handler = output.get_handler()
    emit, wait = handler.emit, futures_wait

    def failing_sink(role, message, level, *, target=None, batch=False):
        if role is output.Role.NOTICE:
            notices.append((role, get_ident(), target, batch))
            raise sink_failure("sink unavailable")
        emit(role, message, level, target=target, batch=batch)

    def interrupt_wait(*args, **kwargs):
        assert ready.wait(10)
        monkeypatch.setattr(batch, "wait", wait)
        signal.raise_signal(signal.SIGINT)
        return wait(*args, **kwargs)

    def consume(payload: bytes) -> None:
        if b"ready" in payload:
            ready.set()

    def execute(name: str) -> str:
        assert get_ident() != owner
        child = [
            getattr(sys, "_base_executable", sys.executable),
            "-c",
            "import sys,time; sys.stdout.write('ready'); sys.stdout.flush(); time.sleep(30)",
        ]
        with PipeSession(child, request=b"", nonce=None, on_stdout=consume, on_stderr=lambda payload: None) as session:
            sessions.append(session)
            session.pump(stop=cancellation.requested)
            session.end()
        drained.set()
        cancellation.checkpoint()
        return name

    monkeypatch.setattr(handler, "emit", failing_sink)
    monkeypatch.setattr(batch, "wait", interrupt_wait)
    monkeypatch.setattr("agentworks.execution.pump._REAP_SECONDS", 10)
    with output.batch_selection(("a", "b")), output.suppress_presentation():
        result = dispatch(
            ("a", "b"),
            jobs=1,
            request=request,
            label=str,
            on_admit=str,
            execute=execute,
            on_release=lambda name: released.append(name),
        )

    assert result.interrupted and not result.coordinator_errors
    assert notices == [(output.Role.NOTICE, owner, None, True)]
    assert drained.is_set() and released == ["a"] and len(sessions) == 1
    process = sessions[0]._proc
    assert process is not None and process.returncode is not None
    assert all(pipe is None or pipe.closed for pipe in (process.stdin, process.stdout, process.stderr))
    assert all(isinstance(outcome.error, UserAbort) for outcome in result.outcomes)
    assert [outcome.started for outcome in result.outcomes] == [True, False]


def test_previously_canceled_serial_lane_does_not_repeat_invocation_notice(captured_output) -> None:
    cancel = Event()

    def admit(name: str) -> str:
        signal.raise_signal(signal.SIGINT)
        return name

    first = dispatch(("a",), jobs=1, request=request, label=str, on_admit=admit, execute=str, cancel=cancel)
    with output.suppress_presentation():
        second = dispatch(
            ("b",),
            jobs=1,
            request=request,
            label=str,
            on_admit=lambda name: pytest.fail("canceled lane admitted a target"),
            execute=str,
            cancel=cancel,
        )

    assert first.interrupted and second.interrupted and cancel.is_set()
    assert not second.outcomes[0].started and isinstance(second.outcomes[0].error, UserAbort)
    assert [role for role, _, _ in captured_output.lines] == [output.Role.NOTICE]
