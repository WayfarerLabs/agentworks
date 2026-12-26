"""Wait until a VM answers over SSH.

:func:`wait` polls one fixed, read-only probe through a :class:`VMAccess`, and
only while the failure is one that waiting can fix: the connection failed, was
cut short or timed out. Anything else is raised at once, so a changed host key
or a refused key is neither waited out nor repeated against the VM's sshd
(Debian 13's ``PerSourcePenalties`` penalizes repeated authentication
failures). The caller owns what an exhausted wait means: whether to warn and
proceed, or to fail.
"""

from __future__ import annotations

import time
from enum import Enum
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.deadline import Deadline
from agentworks.execution.errors import ExecutionIncomplete
from agentworks.execution.requests import Command
from agentworks.execution.results import Unknown, UnknownReason

if TYPE_CHECKING:
    from agentworks.execution.access import VMAccess

# A cold tailnet path can need minutes, and a longer bound only lengthens a failure. The count bounds
# fast failures, such as refused connections, to 16 probes over about 75 seconds, where the window alone
# would allow about 50 over its 251; the window bounds slow ones, whose probes take the allowance.
ATTEMPTS = 16
PROBE_DEADLINE = 10
PAUSE_SECONDS = 5
CONFIRM_PAUSE_SECONDS = 2
PROBE_OVERRUN_SECONDS = 1
"""What a real probe may take beyond its deadline: starting and reaping ssh, and scheduling."""
WAIT_SECONDS = ATTEMPTS * (PROBE_DEADLINE + PROBE_OVERRUN_SECONDS) + (ATTEMPTS - 1) * PAUSE_SECONDS
"""The window the probes' deadlines are cut to, 251 seconds: :data:`ATTEMPTS` probes that each overrun theirs.

With no allowance the count ends the wait first, after the same 16 probes as ever; the overrun margin
keeps real per-probe overruns from costing the last of them. Each probe takes the network-latency
allowance on top of its deadline, in ``VMAccess.run``, so a slow link gets fewer, longer probes, and the
last of them can end one allowance past the window."""
PROBE_MIN_SECONDS = 1.0
"""The least deadline a probe is sent with: a wait with less room ends instead.

It is the request's own deadline, before the allowance ``VMAccess.run`` adds, which a caller of
``VMAccess`` cannot cut. ``PublicSSH``'s probe loop composes its probe's whole deadline itself, so its
floor includes the allowance."""

PROBE = Command(("true",), deadline=PROBE_DEADLINE)

POLLED = (Unknown(UnknownReason.CONNECTION), Unknown(UnknownReason.TRUNCATED), Unknown(UnknownReason.DEADLINE))
"""The outcomes that mean "not yet"; every other one is raised."""


class Wording(Enum):
    """What the operator is told while waiting and once the VM answers.

    ``RECONNECT`` is for a VM whose network just changed, where a wait of
    minutes is possible; ``VERIFY`` is for confirming a VM that was never
    known to be down.
    """

    RECONNECT = (
        "Waiting for Tailscale to reconnect (this may take several minutes)...",
        "Tailscale SSH reconnected",
    )
    VERIFY = (
        "Verifying Tailscale connectivity...",
        "Tailscale SSH reachable",
    )

    @property
    def waiting_message(self) -> str:
        return self.value[0]

    @property
    def success_message(self) -> str:
        return self.value[1]


def wait(access: VMAccess, *, wording: Wording) -> bool:
    """Whether the VM answered and held, polling up to :data:`ATTEMPTS` times within :data:`WAIT_SECONDS`.

    An answer on the first attempt returns at once. One after a failed attempt
    is confirmed by a second probe after :data:`CONFIRM_PAUSE_SECONDS`, since a
    path that just came up can flap; a failed confirmation is one more failed
    attempt. Failed attempts are :data:`PAUSE_SECONDS` apart. Returns ``False``
    when the attempts run out, or the window has no room for a pause and
    another probe. Each attempt's deadline is cut
    to the window's remainder, never below :data:`PROBE_MIN_SECONDS`. A
    confirmation always gets the full :data:`PROBE`, since cutting it would
    fail a VM that answered: the wait can outlast its window by that much,
    :data:`CONFIRM_PAUSE_SECONDS` plus :data:`PROBE_DEADLINE` plus the
    allowance. Errors raised before dispatch (``TrustMissing``,
    ``ClientUnsupported``) propagate from the first attempt, and so does every
    outcome outside :data:`POLLED`, with its typed error.
    """
    output.detail(wording.waiting_message)
    window = Deadline.after(WAIT_SECONDS)
    for attempt in range(ATTEMPTS):
        if attempt:
            if _room(window) < PAUSE_SECONDS + PROBE_MIN_SECONDS:
                break
            time.sleep(PAUSE_SECONDS)
        if not _answered(access, _within(window)):
            continue
        if attempt:
            time.sleep(CONFIRM_PAUSE_SECONDS)
            if not _answered(access, PROBE):
                continue
        output.detail(wording.success_message)
        return True
    return False


def _room(window: Deadline) -> float:
    """What the window has left for a probe's deadline."""
    return window.remaining() or 0.0


def _within(window: Deadline) -> Command:
    """:data:`PROBE`, cut to what the window has left but never below :data:`PROBE_MIN_SECONDS`."""
    room = _room(window)
    return PROBE if room >= PROBE_DEADLINE else Command(("true",), deadline=max(PROBE_MIN_SECONDS, room))


def _answered(access: VMAccess, probe: Command) -> bool:
    """One probe: ``True`` when it completed with 0, ``False`` for a polled outcome; anything else raises."""
    try:
        access.run(probe, check=True)
    except ExecutionIncomplete as error:
        if error.result.completion in POLLED:
            return False
        raise
    return True
