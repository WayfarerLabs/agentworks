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
def preparing(label: str) -> Iterator[None]:
    """Report a slow common phase without giving the reporter authority or values."""
    finished = Event()
    drained = Event()
    phase = output.phase_progress(label)

    def heartbeat() -> None:
        while not finished.wait(5) and phase.tick():
            pass

    def report() -> None:
        try:
            Context().run(heartbeat)
        finally:
            drained.set()

    reporter = Thread(target=report, name="batch-preparation-progress")
    try:
        phase.start()
        with interrupts_deferred():
            reporter.start()
        yield
    finally:
        unwinding = exception()
        interrupted: KeyboardInterrupt | None = None
        join_error: BaseException | None = None
        reporting_error: BaseException | None = None
        while True:
            try:
                finished.set()
                if reporter.ident is not None:
                    # A CPython join interrupted by SIGINT can report a stopped
                    # thread prematurely. Its own acknowledgement proves exit
                    # from presentation before resource disposal, then we join.
                    while not drained.wait(0.1):
                        pass
                    try:
                        reporter.join()
                    except KeyboardInterrupt:
                        raise
                    except BaseException as error:
                        join_error = error
                reporting_error = phase.finish()
                break
            except KeyboardInterrupt as error:
                interrupted = interrupted or error
        if unwinding is None:
            if interrupted is not None:
                raise interrupted
            if join_error is not None:
                raise join_error
            if reporting_error is not None:
                raise reporting_error
