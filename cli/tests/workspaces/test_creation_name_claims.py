"""Workspace creators claim the database name before guest or local materialization."""

from __future__ import annotations

from contextlib import ExitStack
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.errors import ExternalError, StateError
from agentworks.native_locks import LockRequest, native_locks, probe_locks, vm_entity
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.secrets.resolver import Resolver
from agentworks.sessions import manager as sessions
from agentworks.sessions.manager._create_types import SessionPlan
from agentworks.sessions.manager._intent import session_create_request
from agentworks.workspaces import manager as workspaces
from agentworks.workspaces.locks import workspace_create_request
from tests.vm_access_support import install_access_recorder
from tests.workspaces._lifecycle_support import make_config as make_config
from tests.workspaces._lifecycle_support import reachable, seed_vm_only
from tests.workspaces._lifecycle_support import stub_ssh_identity as stub_ssh_identity

if TYPE_CHECKING:
    from agentworks.db import Database, VMRow

pytestmark = [pytest.mark.windows, pytest.mark.usefixtures("stub_ssh_identity")]


def _request(config: Any, vm: VMRow, creator: str, name: str = "new") -> LockRequest:
    if creator == "workspace":
        return workspace_create_request(config, vm, name)
    return session_create_request(
        config,
        SessionPlan(
            name="session",
            workspace_name=name,
            new_workspace=True,
            workspace_template=None,
            agent_name=None,
            new_agent=False,
            agent_template=None,
            existing_ws=None,
            existing_agent=None,
            vm=vm,
            target_vm_name=vm.name,
        ),
    )


@pytest.mark.parametrize("first", ["workspace", "session"])
@pytest.mark.parametrize("second", ["workspace", "session"])
def test_all_creators_on_different_vms_refuse_same_name(
    db: Database, make_config: Any, first: str, second: str
) -> None:
    config = make_config()
    one = db.insert_vm("one", site="proxmox", hostname="one")
    two = db.insert_vm("two", site="proxmox", hostname="two")
    requests = (_request(config, one, first), _request(config, two, second))
    for held, asked in (requests, requests[::-1]):
        with native_locks(db.path, held), pytest.raises(StateError) as caught:
            probe_locks(db.path, asked)
        assert (caught.value.entity_kind, caught.value.entity_name) == ("workspace", "new")
    with native_locks(db.path, requests[0]), native_locks(db.path, _request(config, two, second, "other")):
        pass


@pytest.mark.parametrize("creator", ["workspace", "session"])
@pytest.mark.parametrize("when", ["probe", "final"])
def test_public_creator_refuses_cross_vm_competitor_before_materialization(
    db: Database, make_config: Any, monkeypatch: pytest.MonkeyPatch, creator: str, when: str
) -> None:
    config = make_config()
    seed_vm_only(db)
    other = db.insert_vm("other", site="proxmox", hostname="other")
    reachable(monkeypatch, True)
    recorder = install_access_recorder(monkeypatch)
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.generate_vscode_workspace",
        lambda *a, **k: pytest.fail("loser wrote a local VS Code workspace"),
    )
    resolve = Resolver.resolve

    with ExitStack() as competing:
        started = False

        def compete() -> None:
            nonlocal started
            if not started:
                started = True
                competing.enter_context(native_locks(db.path, _request(config, other, "workspace")))

        def resolve_then_compete(self: Resolver) -> None:
            resolve(self)
            compete()

        if when == "probe":
            compete()
        else:
            monkeypatch.setattr(Resolver, "resolve", resolve_then_compete)
        with pytest.raises(StateError) as caught:
            if creator == "workspace":
                workspaces.create_workspace(
                    db, config, name="new", vm_name="box", interaction=TtyInteractionPolicy.REFUSE
                )
            else:
                sessions.create_session(
                    db,
                    config,
                    name="session",
                    workspace_name="new",
                    new_workspace=True,
                    vm_name="box",
                    admin=True,
                    interaction=TtyInteractionPolicy.REFUSE,
                )

    assert started
    assert (caught.value.entity_kind, caught.value.entity_name) == ("workspace", "new")
    assert recorder.calls == []
    assert db.get_workspace("new") is None
    assert db.get_session("session") is None
    assert db.instance_state.get_desired_overlay("workspace", "new") is None
    vm = db.get_vm("box")
    assert vm is not None
    with native_locks(db.path, _request(config, vm, creator)):
        pass


@pytest.mark.parametrize("failure", [ExternalError, KeyboardInterrupt])
def test_creation_claim_survives_insert_failure_through_rollback(
    db: Database, make_config: Any, monkeypatch: pytest.MonkeyPatch, failure: type[BaseException]
) -> None:
    config = make_config()
    seed_vm_only(db)
    other = db.insert_vm("other", site="proxmox", hostname="other")
    reachable(monkeypatch, True)
    install_access_recorder(monkeypatch)
    checkpoints: list[str] = []

    def still_claimed(stage: str) -> None:
        with pytest.raises(StateError):
            probe_locks(db.path, workspace_create_request(config, other, "new"))
        checkpoints.append(stage)

    def create(*args: Any, **kwargs: Any) -> str:
        still_claimed("guest")
        return "/srv/new"

    def cleanup(*args: Any, **kwargs: Any) -> None:
        still_claimed("rollback")

    insert = db.insert_workspace

    def insert_then_fail(*args: Any, **kwargs: Any) -> None:
        still_claimed("insert")
        insert(*args, **kwargs)
        raise failure("insert failed")

    monkeypatch.setattr("agentworks.workspaces.backends.vm.create_vm_workspace", create)
    monkeypatch.setattr("agentworks.workspaces.backends.vm.delete_vm_workspace", cleanup)
    monkeypatch.setattr(db, "insert_workspace", insert_then_fail)
    with pytest.raises(failure):
        workspaces.create_workspace(db, config, name="new", vm_name="box", interaction=TtyInteractionPolicy.REFUSE)
    assert checkpoints == ["guest", "insert", "rollback"]
    assert db.get_workspace("new") is None
    assert not (config.paths.vscode_workspaces / "new.code-workspace").exists()
    with native_locks(db.path, workspace_create_request(config, other, "new")):
        pass


def test_losing_creator_preserves_winning_row_overlay_and_vscode_file(
    db: Database, make_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.instance_specs import parse_instance_spec

    config = make_config()
    seed_vm_only(db)
    other = db.insert_vm("other", site="proxmox", hostname="other")
    reachable(monkeypatch, True)
    recorder = install_access_recorder(monkeypatch)
    resolve = Resolver.resolve
    stub = config.paths.vscode_workspaces / "new.code-workspace"
    winner: dict[str, object] = {}

    with ExitStack() as competing:

        def resolve_then_win(self: Resolver) -> None:
            resolve(self)
            if winner:
                return
            competing.enter_context(native_locks(db.path, workspace_create_request(config, other, "new")))
            row = db.insert_workspace("new", "/srv/winner", other.name, "ws-new")
            db.instance_state.put_desired_overlay(
                "workspace", "new", parse_instance_spec("workspace", '{"env":{"WINNER":"yes"}}').payload
            )
            stub.parent.mkdir(parents=True, exist_ok=True)
            stub.write_bytes(b"winner")
            winner.update(row=row, overlay=db.instance_state.get_desired_overlay("workspace", "new"))

        monkeypatch.setattr(Resolver, "resolve", resolve_then_win)
        with pytest.raises(StateError):
            workspaces.create_workspace(db, config, name="new", vm_name="box", interaction=TtyInteractionPolicy.REFUSE)

    assert winner
    assert db.get_workspace("new") == winner["row"]
    assert db.instance_state.get_desired_overlay("workspace", "new") == winner["overlay"]
    assert stub.read_bytes() == b"winner"
    assert recorder.calls == []


def test_shared_realizer_refuses_vm_only_hold_before_guest_changes(
    db: Database, make_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.vms.nodes import LiveVMNode

    config = make_config()
    seed_vm_only(db)
    reachable(monkeypatch, True)
    recorder = install_access_recorder(monkeypatch)
    locked = LiveVMNode.locked

    def without_claim(self: LiveVMNode, request: LockRequest, **kwargs: Any) -> Any:
        return locked(self, LockRequest(exclusive=(vm_entity(request.vm),)), **kwargs)

    monkeypatch.setattr(LiveVMNode, "locked", without_claim)
    with pytest.raises(StateError):
        workspaces.create_workspace(db, config, name="new", vm_name="box", interaction=TtyInteractionPolicy.REFUSE)
    assert recorder.calls == []
    assert db.get_workspace("new") is None
