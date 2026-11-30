"""Joined preparation progress with presentation-only, fresh-context ownership."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import Context
from sys import exception
from threading import Event, Thread
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.interrupts import interrupts_deferred

if TYPE_CHECKING:
    from collections.abc import Iterator


@contextmanager
def preparing(label: str, *, target: str) -> Iterator[None]:
    """Report a slow common phase without giving the reporter authority or values."""
    output.info(label)
    finished = Event()
    drained = Event()
    presentation = output.capture_presentation()
    reporting_errors: list[BaseException] = []

    def heartbeat() -> None:
        with output.target(target, presentation=presentation):
            while not finished.wait(5):
                try:
                    output.info(f"Still waiting: {label}")
                except BaseException as error:
                    reporting_errors.append(error)
                    return

    def report() -> None:
        try:
            Context().run(heartbeat)
        finally:
            drained.set()

    reporter = Thread(target=report, name=f"{target}-preparation-progress")
    try:
        with interrupts_deferred():
            reporter.start()
        yield
    finally:
        unwinding = exception()
        interrupted: KeyboardInterrupt | None = None
        while True:
            try:
                finished.set()
                if reporter.ident is not None:
                    # A CPython join interrupted by SIGINT can report a stopped
                    # thread prematurely. Its own acknowledgement proves exit
                    # from presentation before resource disposal, then we join.
                    while not drained.wait(0.1):
                        pass
                    reporter.join()
                break
            except KeyboardInterrupt as error:
                interrupted = interrupted or error
        if unwinding is None:
            if interrupted is not None:
                raise interrupted
            if reporting_errors:
                raise reporting_errors[0]
