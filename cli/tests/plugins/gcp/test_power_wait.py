"""Caller-owned power waits finish before their consumers dispose resources."""

from __future__ import annotations

import threading
from contextlib import nullcontext

import pytest

from agentworks.plugins.gcp.errors import GCEIndeterminateOperationError, wait_for_power_operation


@pytest.mark.parametrize("failure", [None, TimeoutError(), KeyboardInterrupt(), SystemExit(7)])
def test_power_wait_finishes_on_caller_before_consumer_cleanup(failure: BaseException | None) -> None:
    caller = threading.current_thread()
    entered = threading.Barrier(2, timeout=5)
    released = threading.Event()
    cleanup = threading.Event()
    events: list[str] = []
    observer_failures: list[BaseException] = []

    class _Operation:
        status = "RUNNING"

        def result(self, *, timeout: float) -> None:
            try:
                assert threading.current_thread() is caller
                assert timeout == 300
                entered.wait()
                assert released.wait(timeout=5)
                if failure is not None:
                    raise failure
            finally:
                events.append("result-exited")

    def observe() -> None:
        try:
            entered.wait()
            assert not cleanup.is_set()
        except BaseException as exc:
            observer_failures.append(exc)
        finally:
            released.set()

    observer = threading.Thread(target=observe)
    observer.start()
    expected: type[BaseException] = GCEIndeterminateOperationError
    if failure is not None and not isinstance(failure, Exception):
        expected = type(failure)
    outcome = pytest.raises(expected) if failure is not None else nullcontext()
    try:
        with outcome:
            try:
                wait_for_power_operation(_Operation(), label="instance vm-a start", zone="us-central1-a", timeout=300)
            finally:
                events.append("caller-cleanup")
                cleanup.set()
    finally:
        entered.abort()
        released.set()
        observer.join(timeout=5)

    assert not observer.is_alive()
    assert not observer_failures
    assert events == ["result-exited", "caller-cleanup"]
