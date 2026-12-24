"""Cooperative cancellation for an invocation's owned execution flows.

Outside a bound flow these checks are inactive. Shielding is for established
effects' cleanup and receipt reconciliation, never admission of new work.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

from agentworks.errors import UserAbort

if TYPE_CHECKING:
    from collections.abc import Iterator
    from threading import Event

_event: ContextVar[Event | None] = ContextVar("execution_cancellation", default=None)


@contextmanager
def bind(event: Event) -> Iterator[None]:
    """Bind one invocation's event in this flow, restoring any previous binding."""
    token = _event.set(event)
    try:
        yield
    finally:
        _event.reset(token)


def requested() -> bool:
    """Whether this flow's invocation has explicitly requested cancellation."""
    event = _event.get()
    return event is not None and event.is_set()


def checkpoint() -> None:
    """Refuse new execution after cancellation, without claiming remote absence."""
    if requested():
        raise UserAbort("Operation canceled; remote work already delivered may have executed.")


@contextmanager
def shield() -> Iterator[None]:
    """Allow bounded cleanup of an established effect despite its canceled flow."""
    token = _event.set(None)
    try:
        yield
    finally:
        _event.reset(token)
