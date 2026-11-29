"""The lock sets of grants, revokes and the other membership writers, and which of them refuse each other."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents.locks import agent_create_request, agent_reinit_request, grant_request
from agentworks.native_locks import LockMode, LockRequest, NativeLockBusyError, native_locks
from agentworks.native_locks.rows import agent_account_entity
from agentworks.workspaces.locks import workspace_create_request, workspace_delete_request, workspace_repair_request

if TYPE_CHECKING:
    from agentworks.db import AgentRow, Database, VMRow, WorkspaceRow

pytestmark = pytest.mark.windows

CONFIG: Any = SimpleNamespace(paths=SimpleNamespace(vm_workspaces="/srv"))


def _seed(db: Database, *workspaces: str) -> tuple[VMRow, AgentRow]:
    db.insert_vm("box", site="stub", hostname="box")
    for name in workspaces:
        db.insert_workspace(name, f"/srv/{name}", "box", f"ws-{name}")
    db.insert_agent("bot", "box", "agt-bot")
    vm, agent = db.get_vm("box"), db.get_agent("bot")
    assert vm is not None and agent is not None
    return vm, agent


def _workspace(db: Database, name: str) -> WorkspaceRow:
    workspace = db.get_workspace(name)
    assert workspace is not None
    return workspace


def _refuse_each_other(db: Database, first: LockRequest, second: LockRequest) -> None:
    for held, asked in ((first, second), (second, first)):
        with native_locks(db.path, held), pytest.raises(NativeLockBusyError), native_locks(db.path, asked):
            pass


def _run_together(db: Database, first: LockRequest, second: LockRequest) -> None:
    with native_locks(db.path, first), native_locks(db.path, second):
        pass


def test_a_grant_holds_the_account_and_each_named_workspace_shared(db: Database) -> None:
    vm, agent = _seed(db, "a", "b")
    request = grant_request(db, vm, agent, ["a", "missing"], every=False)
    assert {entity.key: mode for entity, mode in request.modes().items()} == {
        "vm/box": LockMode.SHARED,
        "workspace/a": LockMode.SHARED,
        "workspace/missing": LockMode.SHARED,
        "account/agt-bot": LockMode.SHARED,
    }


def test_a_bulk_grant_or_revoke_holds_every_workspace_on_the_vm(db: Database) -> None:
    vm, agent = _seed(db, "a", "b")
    request = grant_request(db, vm, agent, [], every=True)
    for name in ("a", "b"):
        _refuse_each_other(db, request, workspace_repair_request(_workspace(db, name)))


def test_a_grant_and_a_revoke_of_one_agent_and_workspace_run_together(db: Database) -> None:
    vm, agent = _seed(db, "a")
    named = grant_request(db, vm, agent, ["a"], every=False)
    _run_together(db, named, named)


def test_a_bulk_grant_or_revoke_holds_the_account_exclusive(db: Database) -> None:
    """The grant-all flag is the account's state, which repair cannot restore, so bulk writers refuse each other."""
    vm, agent = _seed(db, "a")
    bulk = grant_request(db, vm, agent, [], every=True)
    _refuse_each_other(db, bulk, bulk)
    _refuse_each_other(db, bulk, grant_request(db, vm, agent, ["a"], every=False))


def test_a_grant_refuses_and_is_refused_by_a_delete_or_repair_of_its_workspace(db: Database) -> None:
    vm, agent = _seed(db, "a")
    grant = grant_request(db, vm, agent, ["a"], every=False)
    _refuse_each_other(db, grant, workspace_delete_request(db, _workspace(db, "a"), "/srv/a"))
    _refuse_each_other(db, grant, workspace_repair_request(_workspace(db, "a")))


def test_bulk_revoke_on_a_vm_with_no_workspace_still_holds_the_account(db: Database) -> None:
    vm, agent = _seed(db)
    revoke_all = grant_request(db, vm, agent, [], every=True)
    agent_delete = LockRequest(exclusive=(agent_account_entity(agent),))
    _refuse_each_other(db, revoke_all, agent_delete)


def test_a_grant_all_agent_create_refuses_and_is_refused_by_a_workspace_delete(db: Database) -> None:
    vm, _agent = _seed(db, "a")
    agent_create = agent_create_request(db, vm, "grantee", grant_all=True)
    _refuse_each_other(db, agent_create, workspace_delete_request(db, _workspace(db, "a"), "/srv/a"))
    _run_together(
        db, agent_create_request(db, vm, "plain", grant_all=False), workspace_repair_request(_workspace(db, "a"))
    )


def test_a_workspace_create_and_a_grant_all_agent_create_run_together(db: Database) -> None:
    vm, _agent = _seed(db, "old")
    _run_together(
        db, workspace_create_request(CONFIG, vm, "new"), agent_create_request(db, vm, "grantee", grant_all=True)
    )


def test_an_agent_reinit_refuses_and_is_refused_by_a_delete_of_a_workspace_it_replays(db: Database) -> None:
    _vm, agent = _seed(db, "granted", "other")
    db.insert_agent_grant("bot", "granted", "explicit")
    reinit = agent_reinit_request(db, agent)
    _refuse_each_other(db, reinit, workspace_delete_request(db, _workspace(db, "granted"), "/srv/granted"))
    _run_together(db, reinit, workspace_delete_request(db, _workspace(db, "other"), "/srv/other"))


def test_grants_of_different_workspaces_run_together(db: Database) -> None:
    vm, agent = _seed(db, "a", "b")
    _run_together(
        db, grant_request(db, vm, agent, ["a"], every=False), grant_request(db, vm, agent, ["b"], every=False)
    )
