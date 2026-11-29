"""Joining an existing group and asking whether a user exists, by the shadow tools' documented exit statuses.

``usermod -aG`` exits 0 when it adds the membership and 6 for a missing user
or group; ``getent passwd`` exits 0 for a user it finds and 2 for one it does
not. Any other status is a failure.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks.execution.errors import CommandFailed
from agentworks.workspaces.guest import add_existing_group_member, user_exists
from tests.vm_access_support import guest_result

if TYPE_CHECKING:
    from agentworks.execution.results import Result


class _Access:
    """An access whose every request completes with ``status``."""

    vm_name = "box"

    def __init__(self, status: int) -> None:
        self.status = status

    def run(self, request: object) -> Result:
        return guest_result(self.status)


@pytest.mark.parametrize(("status", "joined"), [(0, True), (6, False)])
def test_a_join_reports_whether_it_added_the_membership(status: int, joined: bool) -> None:
    assert add_existing_group_member(_Access(status), "agt-bot", "ws-a") is joined  # type: ignore[arg-type]


@pytest.mark.parametrize("status", [1, 10])
def test_a_join_that_fails_otherwise_raises(status: int) -> None:
    with pytest.raises(CommandFailed):
        add_existing_group_member(_Access(status), "agt-bot", "ws-a")  # type: ignore[arg-type]


@pytest.mark.parametrize(("status", "exists"), [(0, True), (2, False)])
def test_a_user_lookup_reports_whether_the_user_exists(status: int, exists: bool) -> None:
    assert user_exists(_Access(status), "agt-bot") is exists  # type: ignore[arg-type]


def test_a_user_lookup_that_fails_otherwise_raises() -> None:
    with pytest.raises(CommandFailed):
        user_exists(_Access(1), "agt-bot")  # type: ignore[arg-type]
