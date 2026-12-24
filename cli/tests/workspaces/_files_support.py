"""Routing a workspace command's guest to a modeled file system, for its files step's tests.

The workspace commands' other requests go to a fallback answer (the
lifecycle ``Guest``, or the destination identity setup probes), while the
file program's requests and the files step's Git ignore check go to a
:class:`ModeledGuest`. Every request lands in one ordered ``events`` list, so
a test can see where the files step ran among the command's other steps.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.execution import files as file_client
from agentworks.execution.requests import Command, PythonProgram
from tests.declared_files._apply_support import ADMIN_UID, WORKSPACE_GID, ModeledGuest
from tests.workspaces._lifecycle_support import label

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.execution.results import Result
    from tests.vm_access_support import Call

type Answer = Callable[[Call], Result | BaseException | None]

ADMIN = "agentworks"
"""The admin a seeded VM row names by default."""

MODELED = frozenset({"observe", "write_if", "remove_if", "read"})
"""The file program operations the modeled guest answers."""


def workspace_guest(group: str) -> ModeledGuest:
    """A modeled guest where the seeded admin and workspace ``group`` resolve."""
    return ModeledGuest(users={"root": 0, ADMIN: ADMIN_UID}, groups={"root": 0, ADMIN: ADMIN_UID, group: WORKSPACE_GID})


def routed(guest: ModeledGuest, fallback: Answer, events: list[str]) -> Answer:
    """Answer the file program and the ignore check from ``guest``, recorded in its calls, anything else from
    ``fallback``."""

    def answer(call: Call) -> Result | BaseException | None:
        request = call.request
        if isinstance(request, PythonProgram) and request.source == file_client.program_source():
            operation = request.args[0]
            events.append(f"files:{operation}")
            if operation not in MODELED:
                return fallback(call)
            guest.calls.append(call)
            return guest.answer(call)
        if isinstance(request, Command) and request.argv[:1] == ("git",) and "check-ignore" in request.argv:
            events.append("files:check-ignore")
            guest.calls.append(call)
            return guest.answer(call)
        events.append(label(request))
        return fallback(call)

    return answer
