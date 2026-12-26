"""Session rollback reaches real owner deletion with its explicit family token."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock

import pytest

from agentworks.agents.nodes import AgentTemplateNode, PendingAgentNode, pending_agent_node
from agentworks.agents.templates import ResolvedAgentTemplate
from agentworks.db import Database
from agentworks.errors import AgentworksError, StateError, UserAbort
from agentworks.native_locks import NativeLockBusyError, native_locks
from agentworks.native_locks.rows import vm_exclusive
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.secrets.resolver import Resolver
from agentworks.sessions.manager import create_session
from agentworks.vms.nodes import LiveVMNode, VMSiteNode
from agentworks.workspaces.nodes import PendingWorkspaceNode, pending_workspace_node
from tests.conftest import _StubPlatform, stub_build_registry
from tests.declared_files._apply_support import applying_no_files
from tests.sessions.test_create_start_restart_orchestrated import _create_stubs

if TYPE_CHECKING:
    from agentworks.capabilities.vm_platform import VMPlatform
    from agentworks.config import Config

pytestmark = pytest.mark.windows


@pytest.fixture(autouse=True)
def stub_registry(monkeypatch):
    stub_build_registry(monkeypatch)


def _stub_ephemerals(tmp_path, monkeypatch) -> SimpleNamespace:
    """Let a new agent and workspace be created without a guest; returns the config."""
    config = SimpleNamespace(
        session=SimpleNamespace(history_limit=1),
        paths=SimpleNamespace(vm_workspaces="/srv", vscode_workspaces=tmp_path / "vscode"),
    )
    logger = MagicMock()
    logger.sanitize.side_effect = lambda message: message
    monkeypatch.setattr("agentworks.execution.oplog.OperationLogFile", lambda *a, **k: logger)
    monkeypatch.setattr("agentworks.agents.initializer.create_new_agent_user", lambda *a, **k: None)
    monkeypatch.setattr("agentworks.agents.initializer.create_agent_on_vm", applying_no_files(lambda *a, **k: None))
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: None)
    monkeypatch.setattr("agentworks.workspaces.backends.vm.create_vm_workspace", lambda *a, **k: "/srv/s1")
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.generate_vscode_workspace", lambda *a, **k: tmp_path / "s1.code-workspace"
    )
    return config


@pytest.mark.parametrize("failure", [StateError("launch failed"), UserAbort("cancelled launch"), KeyboardInterrupt()])
def test_session_failure_unwinds_actual_realized_owners_through_real_delete_services(tmp_path, monkeypatch, failure):
    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    config = _stub_ephemerals(tmp_path, monkeypatch)
    removed: list[str] = []

    def remote_remove(kind: str) -> Callable[..., None]:
        def remove(*args, **kwargs) -> None:
            with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive("vm1")):
                pytest.fail("owner deletion lost its enclosing lock set")
            removed.append(kind)

        return remove

    monkeypatch.setattr("agentworks.agents.initializer.delete_agent_on_vm", remote_remove("agent"))
    monkeypatch.setattr("agentworks.workspaces.backends.vm.delete_vm_workspace", remote_remove("workspace"))

    def fail_launch(*args, **kwargs):
        assert db.get_agent("s1") is not None and db.get_workspace("s1") is not None
        with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive("vm1")):
            pytest.fail("session launch lost its enclosing lock set")
        raise failure

    monkeypatch.setattr("agentworks.sessions.manager._require_workspace", fail_launch)
    try:
        with pytest.raises(type(failure)) as caught:
            create_session(
                db,
                config,
                name="s1",
                new_workspace=True,
                new_agent=True,
                vm_name="vm1",
                interaction=TtyInteractionPolicy.REFUSE,
            )
        assert caught.value is failure
        assert removed == ["agent", "workspace"]
        assert db.get_agent("s1") is None and db.get_workspace("s1") is None
        assert db.get_session("s1") is None
        assert db.get_workspace("ws1") is not None
        with native_locks(db.path, vm_exclusive("vm1")):
            pass
    finally:
        db.close()


@pytest.mark.parametrize(
    ("fails", "cleanup"),
    [
        ("agentworks.workspaces.backends.vm.generate_vscode_workspace", ["workspace"]),
        ("agentworks.agents.initializer.create_agent_on_vm", ["agent", "workspace"]),
        ("agentworks.sessions.manager._require_workspace", ["agent", "workspace"]),
        ("agentworks.sessions.tmux.create_session", ["membership"]),
    ],
    ids=["workspace", "agent", "before-session", "session"],
)
def test_a_failed_session_create_warns_without_the_secrets_it_resolved(
    tmp_path, monkeypatch, captured_output, fails, cleanup
):
    """Every cleanup that fails quotes its error, wherever the create itself stopped.

    A membership that stays keeps the session, which then blocks deleting its agent and workspace.
    """
    db = _create_stubs(tmp_path, monkeypatch, [])
    config = _stub_ephemerals(tmp_path, monkeypatch)
    monkeypatch.setattr(Resolver, "values", {"probe": "resolved-secret"})
    attempted: list[str] = []

    def failing(step: str) -> Callable[..., None]:
        def fail(*args, **kwargs) -> None:
            attempted.append(step)
            raise RuntimeError(f"{step}-sentinel resolved-secret")

        return fail

    monkeypatch.setattr(fails, failing("create"))
    monkeypatch.setattr("agentworks.agents.initializer.delete_agent_on_vm", failing("agent"))
    monkeypatch.setattr("agentworks.workspaces.backends.vm.delete_vm_workspace", failing("workspace"))
    monkeypatch.setattr("agentworks.agents.grants.remove_from_workspace_group", failing("membership"))
    try:
        with pytest.raises(AgentworksError):
            create_session(
                db,
                config,
                name="s1",
                new_workspace=True,
                new_agent=True,
                vm_name="vm1",
                interaction=TtyInteractionPolicy.REFUSE,
            )
    finally:
        db.close()
    assert attempted == ["create", *cleanup]
    warned = [step for line in captured_output.warnings for step in cleanup if f"{step}-sentinel" in line]
    assert warned == cleanup
    assert "resolved-secret" not in repr(captured_output.lines)


def _pending(
    db: Database, config: Config, name: str, vm_node: LiveVMNode, kind: str
) -> PendingAgentNode | PendingWorkspaceNode:
    if kind == "agent":
        db.insert_agent(name, vm_node.row.name, f"agt-{name}")
        return pending_agent_node(
            db,
            config,
            name,
            AgentTemplateNode(ResolvedAgentTemplate("default"), ()),
            vm_node,
            interaction=TtyInteractionPolicy.REFUSE,
        )
    db.insert_workspace(name, f"/srv/{name}", vm_node.row.name, f"ws-{name}")
    return pending_workspace_node(db, config, name, vm_node, None, interaction=TtyInteractionPolicy.REFUSE)


@pytest.mark.parametrize("kind", ["agent", "workspace"])
@pytest.mark.parametrize("invalid", ["family", "database", "completed"])
def test_real_nested_deletion_rejects_wrong_or_completed_lock_tokens(db, tmp_path, kind, invalid):
    vm = db.insert_vm("vm1", "local", "vm1")
    config = SimpleNamespace(paths=SimpleNamespace(vscode_workspaces=tmp_path))
    path = tmp_path / "different.db" if invalid == "database" else db.path
    family = "other" if invalid == "family" else vm.name
    with native_locks(path, vm_exclusive(family)) as lock:
        node = LiveVMNode(db, config, MagicMock(), vm, cast("VMSiteNode", MagicMock()), held=lock)
        pending = _pending(db, config, "new", node, kind)
        if invalid != "completed":
            with pytest.raises(StateError) as rejected:
                pending.teardown()
    if invalid == "completed":
        with pytest.raises(StateError) as rejected:
            pending.teardown()
    assert isinstance(rejected.value.__cause__, StateError)
    assert (db.get_agent("new") if kind == "agent" else db.get_workspace("new")) is not None


@pytest.mark.parametrize("kind", ["agent", "workspace"])
def test_pending_teardown_preserves_user_abort_from_actual_delete_path(db, tmp_path, monkeypatch, kind):
    vm = db.insert_vm("vm1", "local", "vm1")
    config = SimpleNamespace(paths=SimpleNamespace(vscode_workspaces=tmp_path))
    error = UserAbort("cancelled cleanup")

    def abort(*args, **kwargs):
        raise error

    monkeypatch.setattr("agentworks.execution.oplog.OperationLogFile", lambda *a, **k: MagicMock())
    monkeypatch.setattr("agentworks.agents.initializer.delete_agent_on_vm", abort)
    monkeypatch.setattr("agentworks.workspaces.backends.vm.delete_vm_workspace", abort)
    with native_locks(db.path, vm_exclusive(vm.name)) as lock:
        site = VMSiteNode("local", cast("VMPlatform", _StubPlatform()), (), MagicMock())
        node = LiveVMNode(db, config, MagicMock(), vm, site, held=lock)
        pending = _pending(db, config, "new", node, kind)
        with pytest.raises(UserAbort) as caught:
            pending.teardown()
    assert caught.value is error
