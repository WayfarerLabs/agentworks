"""Owning workspace writers exclude competing native mutations through their bodies."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import grants
from agentworks.native_locks import NativeLockBusyError, native_locks
from agentworks.native_locks.rows import vm_exclusive
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.secrets.resolver import Resolver
from agentworks.vms.manager import gated_vm_boundary
from agentworks.workspaces import manager
from agentworks.workspaces.guest import ensure_group
from tests.vm_access_support import Call, install_access_recorder
from tests.workspaces._lifecycle_support import FailingGuest, reachable, seed
from tests.workspaces._lifecycle_support import make_config as make_config
from tests.workspaces._lifecycle_support import stub_ssh_identity as stub_ssh_identity

if TYPE_CHECKING:
    from agentworks.db import Database
    from agentworks.execution.results import Result

pytestmark = [pytest.mark.windows, pytest.mark.usefixtures("stub_ssh_identity")]


def _run(operation: str, db: Database, config: Any) -> None:
    if operation == "repair":
        manager.repair_workspace(db, config, "ws1", interaction=TtyInteractionPolicy.REFUSE)
    elif operation == "grant":
        grants.grant_workspaces(
            db, config, agent_name="dev", workspace_names=[], grant_all=True, interaction=TtyInteractionPolicy.REFUSE
        )
    else:
        manager.create_workspace(db, config, name="ws2", vm_name="box", interaction=TtyInteractionPolicy.REFUSE)


@pytest.mark.parametrize("operation", ["repair", "grant", "create"])
def test_group_writes_and_create_grants_keep_the_lock(
    db: Database, make_config: Any, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    config = make_config()
    seed(db)
    db.insert_agent("dev", "box", "agt-dev", template="default", grant_all=operation == "create")
    reachable(monkeypatch, True)
    guest = FailingGuest()
    recorder = install_access_recorder(monkeypatch)
    locked_writes: list[object] = []
    group = "ws-ws2" if operation == "create" else "ws-ws1"

    def answer(call: Call) -> Result:
        if call.request == ensure_group(group):
            # This is the native writer itself, after activation admitted the
            # operation. A competing operation must still fail at this point.
            with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive("box")):
                pass
            locked_writes.append(call.request)
        if operation == "repair" and getattr(call.request, "argv", ()) == ("getent", "group", group):
            from agentworks.execution.results import Completed, Result

            return Result(Completed(2))
        return guest.answer(call)

    recorder.answer = answer
    _run(operation, db, config)

    # Create makes its group and materializes grant-all membership under the
    # same body lock. A nested acquisition would instead abort the create.
    assert len(locked_writes) == (2 if operation == "create" else 1)
    if operation == "create":
        assert db.get_workspace("ws2") is not None
        assert db.list_agent_grants("dev")
    with native_locks(db.path, vm_exclusive("box")):
        pass


@pytest.mark.parametrize("operation", ["repair", "grant"])
def test_contended_lock_refuses_before_guest_or_grant_state_changes(
    db: Database, make_config: Any, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    config = make_config()
    seed(db)
    db.insert_agent("dev", "box", "agt-dev", template="default")
    reachable(monkeypatch, True)
    recorder = install_access_recorder(monkeypatch)

    with native_locks(db.path, vm_exclusive("box")), pytest.raises(NativeLockBusyError):
        _run(operation, db, config)

    assert recorder.calls == []
    agent = db.get_agent("dev")
    assert agent is not None and not agent.grant_all
    assert db.list_agent_grants("dev") == []


def test_create_contention_after_admission_refuses_before_guest_changes(
    db: Database, make_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config()
    seed(db)
    reachable(monkeypatch, True)
    recorder = install_access_recorder(monkeypatch)
    resolve = Resolver.resolve

    with contextlib.ExitStack() as competing:

        def resolve_then_compete(self: Resolver) -> None:
            resolve(self)
            competing.enter_context(native_locks(db.path, vm_exclusive("box")))

        monkeypatch.setattr(Resolver, "resolve", resolve_then_compete)
        with pytest.raises(NativeLockBusyError):
            _run("create", db, config)

    assert db.get_workspace("ws2") is None
    assert recorder.calls == []


@pytest.mark.parametrize("revoke_all", [False, True], ids=["named", "all"])
def test_revoke_contention_after_admission_refuses_before_guest_or_grant_state_changes(
    db: Database, make_config: Any, monkeypatch: pytest.MonkeyPatch, revoke_all: bool
) -> None:
    config = make_config()
    seed(db)
    db.insert_agent("dev", "box", "agt-dev", template="default", grant_all=revoke_all)
    db.insert_agent_grant("dev", "ws1", "explicit")
    reachable(monkeypatch, True)
    recorder = install_access_recorder(monkeypatch)
    boundary = gated_vm_boundary

    @contextlib.contextmanager
    def competing_after_admission(*args: Any, **kwargs: Any):  # noqa: ANN202
        with boundary(*args, **kwargs) as admitted, native_locks(db.path, vm_exclusive("box")):
            yield admitted

    monkeypatch.setattr("agentworks.agents.grants.gated_vm_boundary", competing_after_admission)
    with pytest.raises(NativeLockBusyError):
        grants.revoke_workspaces(
            db,
            config,
            agent_name="dev",
            workspace_names=[] if revoke_all else ["ws1"],
            revoke_all=revoke_all,
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert recorder.calls == []
    agent = db.get_agent("dev")
    assert agent is not None and agent.grant_all == revoke_all
    assert db.has_any_grant("dev", "ws1")
