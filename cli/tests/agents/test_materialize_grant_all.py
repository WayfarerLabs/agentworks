"""The workspace-side grant-all pass grants only agents still due it, and never leaves the database write-locked."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest

from agentworks.agents import grants
from agentworks.db import Database
from agentworks.errors import BusyStateError
from agentworks.vms.manager import operation_log
from tests.secret_support import FAILURE, SECRET

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.db import VMRow
    from tests.conftest import CapturedOutput


def _seed(db: Database) -> VMRow:
    vm = db.insert_vm("box", site="stub", hostname="box")
    db.insert_vm("other", site="stub", hostname="other")
    db.insert_workspace("new", "/srv/new", "box", "ws-new")
    db.insert_agent("bot", "box", "agt-bot", grant_all=True)
    return vm


def _materialize(db: Database, vm: VMRow, workspace: str, *, redactions: tuple[str, ...] = ()) -> None:
    with operation_log(vm.name, "workspace-create", redactions=redactions) as log:
        grants.materialize_grant_all_agents(db, object(), vm, workspace, logger=log)  # type: ignore[arg-type]


def _record_group_adds(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    added: list[tuple[str, str]] = []

    def add(vm: object, config: object, db: Database, user: str, workspace: str, **kwargs: object) -> None:
        added.append((user, workspace))

    monkeypatch.setattr(grants, "add_to_workspace_group", add)
    return added


def _clear_flag(db: Database) -> None:
    db.update_agent_grant_all("bot", False)


def _delete(db: Database) -> None:
    db.delete_agent("bot")


def _recreate_without_flag(db: Database) -> None:
    db.delete_agent("bot")
    db.insert_agent("bot", "box", "agt-bot")


def _recreate_on_another_vm(db: Database) -> None:
    db.delete_agent("bot")
    db.insert_agent("bot", "other", "agt-bot", grant_all=True)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(_clear_flag, id="flag-cleared"),
        # The foreign key refuses this insert even without the re-read: the case guards that backstop.
        pytest.param(_delete, id="deleted-fk-backstop"),
        pytest.param(_recreate_without_flag, id="recreated-without-flag"),
        pytest.param(_recreate_on_another_vm, id="recreated-on-another-vm"),
    ],
)
def test_an_agent_no_longer_grant_all_after_the_listing_gets_no_grant(
    db: Database, monkeypatch: pytest.MonkeyPatch, change: Callable[[Database], None]
) -> None:
    """The listing is read once; a revoke --all, or a delete and recreate, between it and the insert wins."""
    vm = _seed(db)
    added = _record_group_adds(monkeypatch)
    listed = db.list_agents_on_vm_with_grant_all

    def list_then_change(vm_name: str) -> list[object]:
        agents = listed(vm_name)
        change(db)
        return agents  # type: ignore[return-value]

    monkeypatch.setattr(db, "list_agents_on_vm_with_grant_all", list_then_change)
    _materialize(db, vm, "new")

    assert db.list_agent_grants("bot") == []
    assert added == []


def test_an_agent_still_grant_all_is_granted_as_its_current_user(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    vm = _seed(db)
    added = _record_group_adds(monkeypatch)
    listed = db.list_agents_on_vm_with_grant_all

    def list_then_recreate(vm_name: str) -> list[object]:
        agents = listed(vm_name)
        db.delete_agent("bot")
        db.insert_agent("bot", "box", "agt-bot-2", grant_all=True)
        return agents  # type: ignore[return-value]

    monkeypatch.setattr(db, "list_agents_on_vm_with_grant_all", list_then_recreate)
    _materialize(db, vm, "new")

    assert db.list_granted_workspaces("bot") == ["new"]
    assert added == [("agt-bot-2", "new")]


def test_a_refused_grant_insert_ends_its_transaction(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """A foreign-key refusal is reported as a failed agent and rolls back, so another connection can write."""
    vm = _seed(db)
    added = _record_group_adds(monkeypatch)

    _materialize(db, vm, "missing")

    assert added == []
    other = Database(db.path)
    try:
        other.update_agent_grant_all("bot", False)
    finally:
        other.close()
    agent = db.get_agent("bot")
    assert agent is not None and not agent.grant_all


def test_a_busy_database_grants_nothing_and_raises_nothing(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whether the agent is still grant-all was never read, so nothing is granted and the create carries on."""
    vm = _seed(db)
    added = _record_group_adds(monkeypatch)

    def busy(*args: object) -> None:
        raise BusyStateError()

    monkeypatch.setattr(grants, "_insert_grant_if_grant_all", busy)
    _materialize(db, vm, "new")

    assert db.list_agent_grants("bot") == []
    assert added == []


def _fail_group_add(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    def add(vm: object, config: object, db: Database, user: str, workspace: str, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(grants, "add_to_workspace_group", add)


def _raising(error: BaseException) -> contextlib.AbstractContextManager[object]:
    return pytest.raises(KeyboardInterrupt) if isinstance(error, KeyboardInterrupt) else contextlib.nullcontext()


@pytest.mark.parametrize("error", [RuntimeError("fixture group add failure"), KeyboardInterrupt()], ids=type)
def test_a_failed_group_add_keeps_the_grant_row(
    db: Database, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    """The agent is due the grant; the row with no membership grants no access, and repair adds the membership."""
    vm = _seed(db)
    _fail_group_add(monkeypatch, error)

    with _raising(error):
        _materialize(db, vm, "new")

    assert db.list_granted_workspaces("bot") == ["new"]


@pytest.mark.parametrize("error", [RuntimeError("fixture group add failure"), KeyboardInterrupt()], ids=type)
def test_a_replacement_grant_at_a_reused_row_id_survives_a_failed_group_add(
    db: Database, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    """While the group add runs, the agent is deleted, its grant row with it, and recreated grant-all; the
    recreated agent's grant takes the same row id. The failure that follows leaves that grant."""
    vm = _seed(db)
    reused: list[bool] = []

    def replace_then_fail(
        vm: object, config: object, db_: Database, user: str, workspace: str, **kwargs: object
    ) -> None:
        row_id = db._conn.execute("SELECT rowid FROM agent_workspace_grants").fetchone()[0]
        db.delete_agent("bot")
        db.insert_agent("bot", "box", "agt-bot", grant_all=True)
        db.insert_agent_grant("bot", "new", "explicit")
        reused.append(db._conn.execute("SELECT rowid FROM agent_workspace_grants").fetchone()[0] == row_id)
        raise error

    monkeypatch.setattr(grants, "add_to_workspace_group", replace_then_fail)
    with _raising(error):
        _materialize(db, vm, "new")

    assert reused == [True]
    assert db.list_granted_workspaces("bot") == ["new"]


def test_a_cancelled_insert_leaves_another_command_s_grant(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    vm = _seed(db)
    db.insert_agent_grant("bot", "new", "explicit")

    def cancelled(*args: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(grants, "_insert_grant_if_grant_all", cancelled)
    with pytest.raises(KeyboardInterrupt):
        _materialize(db, vm, "new")

    assert len(db.list_agent_grants("bot")) == 1


@pytest.mark.parametrize("step", ["_insert_grant_if_grant_all", "add_to_workspace_group"])
def test_a_failed_grant_warns_without_the_secret(
    db: Database, monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput, step: str
) -> None:
    vm = _seed(db)

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError(FAILURE)

    monkeypatch.setattr(grants, step, fail)
    _materialize(db, vm, "new", redactions=(SECRET,))

    shown = repr(captured_output.lines)
    assert "failure-sentinel" in shown and SECRET not in shown
