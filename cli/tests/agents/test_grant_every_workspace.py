"""The agent-side grant-all pass: every workspace it reads, without creating a group it does not hold."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks.agents import grants
from agentworks.errors import StateError
from agentworks.execution.requests import Command
from agentworks.native_locks import LockRequest, NativeLockSet, account_entity, workspace_entity
from tests.vm_access_support import command_line, guest_result, is_command_check, route_vm_access_to_guest

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.db import Database, VMRow
    from agentworks.execution.results import Result
    from tests.vm_access_support import Call


class _Guest:
    """The admin's guest: records each command; ``usermod -aG`` exits 6 for an absent group or user."""

    def __init__(self, absent: set[str], *, user_exists: bool) -> None:
        self.commands: list[str] = []
        self.absent = absent
        self.user_exists = user_exists
        self.before_join: Callable[[str], None] = lambda group: None

    def answer(self, call: Call) -> Result | None:
        line = command_line(call.request)
        if line is None or is_command_check(call.request):
            return None
        self.commands.append(line)
        request = call.request
        if isinstance(request, Command) and request.argv[:2] == ("usermod", "-aG"):
            self.before_join(request.argv[2])
            return guest_result(0 if self.user_exists and request.argv[2] not in self.absent else 6)
        if isinstance(request, Command) and request.argv[:2] == ("/usr/sbin/groupadd", "-f"):
            self.absent.discard(request.argv[2])
        if isinstance(request, Command) and request.argv[:2] == ("getent", "passwd"):
            return guest_result(0 if self.user_exists else 2)
        return guest_result(0)


def _setup(
    db: Database, monkeypatch: pytest.MonkeyPatch, *, absent: set[str], user_exists: bool = True
) -> tuple[VMRow, _Guest]:
    vm = db.insert_vm("box", site="stub", hostname="box")
    db.insert_vm("other", site="stub", hostname="other")
    for name in ("held", "late"):
        db.insert_workspace(name, f"/srv/{name}", "box", f"ws-{name}")
    db.insert_agent("bot", "box", "agt-bot", grant_all=True)
    guest = _Guest(absent, user_exists=user_exists)
    route_vm_access_to_guest(monkeypatch, guest.answer)
    return vm, guest


def _grant_every_workspace(db: Database, vm: VMRow) -> None:
    """Run the pass under a set that holds the account and ``held``, as if ``late`` was created after it was taken."""
    request = LockRequest(exclusive=(account_entity("box", "agt-bot"),), shared=(workspace_entity("box", "held"),))
    held = NativeLockSet(db.path, request, prompts=False)
    grants.grant_every_workspace(db, object(), vm, "bot", "agt-bot", held)  # type: ignore[arg-type]


def _groupadds(guest: _Guest) -> list[str]:
    return [line for line in guest.commands if line.startswith("/usr/sbin/groupadd")]


def test_a_held_workspace_has_its_group_ensured_and_a_late_one_is_only_joined(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    vm, guest = _setup(db, monkeypatch, absent={"ws-held"})
    _grant_every_workspace(db, vm)

    assert db.list_granted_workspaces("bot") == ["held", "late"]
    assert _groupadds(guest) == ["/usr/sbin/groupadd -f ws-held"]
    assert "usermod -aG ws-late agt-bot" in guest.commands


def test_a_late_workspace_whose_group_is_gone_is_skipped_without_recreating_it(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    vm, guest = _setup(db, monkeypatch, absent={"ws-late"})
    _grant_every_workspace(db, vm)

    assert db.list_granted_workspaces("bot") == ["held"]
    assert not any("ws-late" in line for line in _groupadds(guest))


def test_a_late_workspace_deleted_after_its_join_gets_no_grant_row(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    vm, guest = _setup(db, monkeypatch, absent=set())

    def delete_late(group: str) -> None:
        if group == "ws-late":
            db.delete_workspace("late")

    guest.before_join = delete_late
    _grant_every_workspace(db, vm)

    assert db.list_granted_workspaces("bot") == ["held"]


def test_a_same_name_replacement_on_another_vm_is_not_granted(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    vm, guest = _setup(db, monkeypatch, absent=set())

    def move_late(group: str) -> None:
        if group == "ws-late":
            db.delete_workspace("late")
            db.insert_workspace("late", "/srv/late", "other", "ws-late")

    guest.before_join = move_late
    _grant_every_workspace(db, vm)

    assert db.list_granted_workspaces("bot") == ["held"]


def test_a_missing_user_fails_the_pass_on_a_held_workspace(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the held workspace's group just ensured, a ``usermod`` that finds nothing means the user is gone."""
    vm, _guest = _setup(db, monkeypatch, absent=set(), user_exists=False)
    with pytest.raises(StateError):
        _grant_every_workspace(db, vm)
    assert db.list_granted_workspaces("bot") == []


def test_a_missing_user_fails_the_pass_on_a_late_workspace(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """A late workspace's group is present; the user is not, so the workspace is not skipped as being deleted."""
    vm, guest = _setup(db, monkeypatch, absent=set(), user_exists=False)
    db.delete_workspace("held")
    with pytest.raises(StateError):
        _grant_every_workspace(db, vm)
    assert db.list_granted_workspaces("bot") == []
    assert "getent passwd agt-bot" in guest.commands
    assert _groupadds(guest) == []
