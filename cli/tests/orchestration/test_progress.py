"""Joined phase ticks share the ordinary emission lock but never an input read."""

from __future__ import annotations

import errno
import signal
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from contextvars import ContextVar
from threading import Condition, Event, Thread
from typing import TYPE_CHECKING

import pytest

from agentworks import output
from agentworks.errors import UserAbort
from agentworks.orchestration import progress

if TYPE_CHECKING:
    from tests.conftest import CapturedOutput


class _Ticks:
    """Drive the real reporter by acknowledging waits, without using a timer."""

    def __init__(self) -> None:
        self._condition = Condition()
        self._waiting = 0
        self._ticks = 0
        self._stopped = False

    def wait(self, timeout: float) -> bool:
        assert timeout == 5
        with self._condition:
            self._waiting += 1
            self._condition.notify_all()
            assert self._condition.wait_for(lambda: self._stopped or self._ticks, timeout=10)
            if self._stopped:
                return True
            self._ticks -= 1
            return False

    def tick(self) -> None:
        with self._condition:
            assert self._condition.wait_for(lambda: self._waiting > 0, timeout=10)
            expected = self._waiting + 1
            self._ticks += 1
            self._condition.notify_all()
            assert self._condition.wait_for(lambda: self._waiting == expected, timeout=10)

    def set(self) -> None:
        with self._condition:
            self._stopped = True
            self._condition.notify_all()


@pytest.mark.parametrize("aborted", [False, True])
def test_dot_runs_interleave_without_repeating_the_label_and_pause_during_input(
    monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput, aborted: bool
) -> None:
    ticks = _Ticks()
    events = iter((ticks, Event()))
    monkeypatch.setattr(progress, "Event", lambda: next(events))
    handler = output.get_handler()
    fragment = handler.phase_fragment
    authority = ContextVar("authority", default=False)
    authority.set(True)

    def write(text: str) -> None:
        if text == ".":
            assert not authority.get()
        fragment(text)

    monkeypatch.setattr(handler, "phase_fragment", write)
    with ThreadPoolExecutor(max_workers=1) as pool:

        def input_read(label: str, level: int, hint: str | None) -> str:
            assert authority.get()
            assert captured_output.phase_fragments[-1] == "\n"
            before = list(captured_output.phase_fragments)
            ticks.tick()
            pool.submit(output.info, "input-concurrent").result(timeout=10)
            assert captured_output.phase_fragments == before
            if aborted:
                raise UserAbort("input-aborted")
            return "answer"

        monkeypatch.setattr(handler, "prompt_secret", input_read)
        with progress.preparing("phase"):
            ticks.tick()
            ticks.tick()
            output.warn("interrupt-err")
            ticks.tick()
            if aborted:
                with pytest.raises(UserAbort):
                    output.prompt_secret("question")
            else:
                assert output.prompt_secret("question") == "answer"
            ticks.tick()

    assert captured_output.phase_fragments == ["phase...", ".", ".", "\n", ".", "\n", ".", "\n"]
    assert captured_output.warnings == ["interrupt-err"]
    assert captured_output.info == ["input-concurrent"]


@pytest.mark.parametrize("suppressed", [False, True])
def test_body_cancellation_closes_the_phase_without_replacing_the_body_failure(
    monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput, suppressed: bool
) -> None:
    handler = output.get_handler()
    fragment = handler.phase_fragment
    failure = KeyboardInterrupt("canceled")

    def write(text: str) -> None:
        fragment(text)
        if text == "\n":
            raise OSError("closing")

    monkeypatch.setattr(handler, "phase_fragment", write)
    with (
        pytest.raises(KeyboardInterrupt) as caught,
        output.suppress_presentation() if suppressed else nullcontext(),
        progress.preparing("phase"),
    ):
        raise failure
    assert caught.value is failure
    assert captured_output.phase_fragments == ([] if suppressed else ["phase...", "\n"])
    output.info("after")
    assert captured_output.phase_fragments == ([] if suppressed else ["phase...", "\n"])


def test_a_forced_close_error_does_not_prevent_a_healthy_input_read(
    monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput
) -> None:
    handler = output.get_handler()
    fragment = handler.phase_fragment
    error = OSError(errno.ENOSPC, "close-sentinel")

    def write(text: str) -> None:
        if text == "\n":
            raise error
        fragment(text)

    monkeypatch.setattr(handler, "phase_fragment", write)
    with pytest.raises(OSError) as caught, progress.preparing("phase"):
        assert output.prompt_secret("question") == captured_output.secret_response
    assert caught.value is error


@pytest.mark.windows
def test_interrupted_disposal_retries_its_open_terminator_before_propagating(
    monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput
) -> None:
    handler = output.get_handler()
    fragment = handler.phase_fragment
    attempts = 0

    def write(text: str) -> None:
        nonlocal attempts
        if text == "\n":
            attempts += 1
            if attempts == 1:
                signal.raise_signal(signal.SIGINT)
        fragment(text)

    monkeypatch.setattr(handler, "phase_fragment", write)
    with pytest.raises(KeyboardInterrupt), progress.preparing("phase"):
        pass
    assert attempts == 2
    assert captured_output.phase_fragments == ["phase...", "\n"]


def test_thread_start_failure_closes_the_initial_progress_line(
    monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput
) -> None:
    error = RuntimeError("thread-start-sentinel")

    class FailingStart(Thread):
        def start(self) -> None:
            raise error

    monkeypatch.setattr(progress, "Thread", FailingStart)
    with pytest.raises(RuntimeError) as caught, progress.preparing("phase"):
        pytest.fail("body entered after its reporter failed to start")
    assert caught.value is error
    assert captured_output.phase_fragments == ["phase...", "\n"]
