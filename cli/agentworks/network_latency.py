"""The operator's allowance for a slow network link: extra seconds added to remote deadlines.

``AGW_MAX_NETWORK_LATENCY_SECONDS`` is the extra time a slow link needs. Each
deadline sized for a fast link gets it on top, once, where that deadline
becomes a timer; ``cli/agentworks/execution/README.md`` lists those places and
what takes no allowance. An unbounded wait stays unbounded.

The CLI parses the variable once, at entry, and records it with
:func:`set_allowance`, so an invalid value fails before any work starts. A
caller that never goes through the CLI (a library caller, a test) gets 0.
"""

from __future__ import annotations

import math
from typing import overload

from agentworks.errors import ValidationError

VARIABLE = "AGW_MAX_NETWORK_LATENCY_SECONDS"
"""The environment variable that sets the allowance, in seconds."""

MAX_SECONDS = 3600
"""The largest allowance accepted: an hour on top of every remote deadline is already no bound at all."""

_allowance: float = 0.0


def parse(raw: str | None) -> float:
    """The allowance ``raw`` sets, in seconds: ``None`` or empty is the default of 0.

    The boundary is operator input from the environment. Any number of
    seconds from 0 to :data:`MAX_SECONDS` is accepted, fractions included;
    anything else raises :class:`ValidationError` rather than falling back
    to the default the operator meant to change.
    """
    if not raw:
        return 0.0
    try:
        seconds = float(raw)
    except ValueError:
        seconds = math.nan
    if not 0 <= seconds <= MAX_SECONDS:  # NaN fails every comparison
        raise ValidationError(
            f"{VARIABLE} must be a number of seconds from 0 to {MAX_SECONDS}, not {raw!r}",
            hint="Set it to the extra seconds a slow link needs, such as 30, or unset it.",
        )
    return seconds


def set_allowance(seconds: float) -> None:
    """Record this invocation's allowance; called once from the CLI's global-options callback."""
    global _allowance  # noqa: PLW0603
    _allowance = seconds


@overload
def with_allowance(seconds: float) -> float: ...
@overload
def with_allowance(seconds: None) -> None: ...
def with_allowance(seconds: float | None) -> float | None:
    """A remote deadline of ``seconds``, sized for a fast link, plus the allowance; ``None`` stays unbounded."""
    return None if seconds is None else seconds + _allowance


def allowance() -> float:
    """The allowance in seconds, for a wait whose window must fit deadlines that already take it."""
    return _allowance
