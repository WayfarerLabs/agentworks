"""Parent deletion ignores native applied-state records while excluding concurrent setup."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agentworks.agents.manager import delete_agent
from agentworks.capabilities.harness_integration.kinds import HarnessIntegrationEntry
from agentworks.capabilities.harness_integration.shell import ShellIntegration
from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.errors import ConnectivityError, ExternalError, StateError
from agentworks.execution.errors import ExecutionIncomplete
from agentworks.execution.results import Result, Unknown, UnknownReason
from agentworks.harness_setup.model import NativeClaim, NativeSetupState, SetupRecord
from agentworks.harness_setup.state import write_native_setup
from agentworks.native_locks import NativeLockBusyError, native_locks
from agentworks.native_locks.rows import vm_exclusive
from agentworks.origin import Origin
from agentworks.resources.registry import Registry
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.ssh_config import sync_ssh_config
from agentworks.vms.manager import delete_vm
from agentworks.workspaces.manager import delete_workspace
from tests.conftest import admitting_boundary, locking_node
from tests.vm_access_support import install_access_recorder


def _record(component) -> SetupRecord:
    return SetupRecord(
        component=component,
        integration="shell",
        destination_id="a" * 64,
        declaration={"config": {"name": "shell"}},
        complete=True,
        claims=(
            NativeClaim(role="fixture", identifier="first", destination="native"),
            NativeClaim(role="fixture", identifier="second", destination="native"),
        ),
    )


@pytest.fixture
def deletion(db, tmp_path, monkeypatch):
    vm = db.insert_vm("box", site="fixture", hostname="box", admin_username="admin")
    db.insert_agent("agent", "box", "agt-agent")
    db.insert_workspace("project", "/work/project", "box", "ws-project")
    registry = Registry.empty()
    origin = Origin.built_in(source="fixture")
    registry.add("harness-integration", "shell", HarnessIntegrationEntry("shell", origin), origin)
    registry.finalize()
    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", lambda *a, **k: registry)
    monkeypatch.setattr("agentworks.agents.manager.lifecycle.gated_vm_boundary", admitting_boundary)
    monkeypatch.setattr("agentworks.workspaces.manager.delete.gated_vm_boundary", admitting_boundary)
    # Session teardown and console cleanup run on the admin's access.
    install_access_recorder(monkeypatch)
    monkeypatch.setattr("agentworks.owner_setup.lifecycle.site_platform_name", lambda *a: "fixture")
    monkeypatch.setattr("agentworks.harness_setup.dispatch.destination_id", lambda *a, **kw: "a" * 64)
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: None)
    monkeypatch.setattr("agentworks.agents.grants.revoke_workspace_grants", lambda *a, **k: None)
    from agentworks.agents.initializer import delete_agent_on_vm
    from agentworks.workspaces.backends.vm import delete_vm_workspace

    removed = []

    def remove_agent(*args, **kwargs):
        with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive("box")):
            pass
        removed.append("agent")

    def remove_workspace(*args, **kwargs):
        with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive("box")):
            pass
        removed.append("workspace")

    monkeypatch.setattr("agentworks.agents.initializer.delete_agent_on_vm", remove_agent)
    monkeypatch.setattr("agentworks.workspaces.backends.vm.delete_vm_workspace", remove_workspace)
    logs = []

    class Logger:
        closed = False
        display_path = "fixture.log"
        path = Path("fixture.log")
        redactions: tuple[str, ...] = ()

        def __init__(self, *a, **k):
            logs.append(self)

        def close(self):
            self.closed = True

        def record(self, request, result):
            pass

        def step(self, name):
            pass

        def warning(self, msg):
            pass

        def exception(self, error):
            pass

        def sanitize(self, text):
            return text

    monkeypatch.setattr("agentworks.execution.oplog.OperationLogFile", Logger)
    config = SimpleNamespace(paths=SimpleNamespace(vscode_workspaces=tmp_path))
    return SimpleNamespace(
        vm=vm,
        registry=registry,
        config=config,
        removed=removed,
        logs=logs,
        delete_agent_on_vm=delete_agent_on_vm,
        delete_vm_workspace=delete_vm_workspace,
    )


def _store_applied_state(db, kind, name, applied_state) -> None:
    if applied_state == "claims":
        component = "admin" if kind == "vm" else kind
        write_native_setup(db, kind, name, NativeSetupState(records=(_record(component),)), operation=f"{kind}-create")
    else:
        payload = (
            VersionedPayload(99, {"future": True})
            if applied_state == "unknown"
            else VersionedPayload(1, {"records": False})
        )
        db.instance_state.replace_applied_slices(
            kind, name, f"{kind}-create", {AppliedStateKey.HARNESS_NATIVE_SETUP: payload}
        )


@pytest.mark.parametrize("kind,name", [("agent", "agent"), ("workspace", "project")])
@pytest.mark.parametrize("applied_state", ["claims", "unknown", "malformed"])
def test_parent_deletion_does_not_require_native_applied_state_cleanup(
    db, deletion, monkeypatch, kind, name, applied_state
):
    _store_applied_state(db, kind, name, applied_state)
    monkeypatch.setattr(ShellIntegration, "user_init", lambda *a: pytest.fail("individual plugin cleanup"))
    monkeypatch.setattr(ShellIntegration, "workspace_init", lambda *a: pytest.fail("individual plugin cleanup"))
    if kind == "agent":
        delete_agent(db, deletion.config, name=name, yes=True, interaction=TtyInteractionPolicy.REFUSE)
    else:
        delete_workspace(db, deletion.config, name, yes=True, interaction=TtyInteractionPolicy.REFUSE)
    assert deletion.removed == [kind]
    assert (db.get_agent(name) if kind == "agent" else db.get_workspace(name)) is None
    assert db.instance_state.get_applied_slices(kind, name) == ()
    assert deletion.logs[0].closed


@pytest.mark.parametrize("applied_state", ["claims", "unknown", "malformed"])
@pytest.mark.parametrize("outcome", ["success", "binding-failed", "delete-failed"])
def test_forced_vm_deletion_retires_owners_whatever_the_backend_outcome(
    db, deletion, monkeypatch, applied_state, outcome
):
    """``vm delete --force`` removes the VM's owners and their applied state even when the backend stays."""
    owners = [("vm", "box"), ("agent", "agent"), ("workspace", "project")]
    for kind, name in owners:
        _store_applied_state(db, kind, name, applied_state)
    removed = []

    def remove(vm, ctx):
        with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive("box")):
            pass
        if outcome == "delete-failed":
            raise ConnectivityError("platform refused")
        removed.append(vm.name)

    def boundary(db, _config, vm, **kwargs):
        if outcome == "binding-failed":
            raise StateError("platform unavailable")
        return locking_node(db, vm, site=SimpleNamespace(platform=SimpleNamespace(delete=remove))), Mock()

    monkeypatch.setattr("agentworks.vms.manager.power._live_vm_boundary", boundary)
    delete_vm(db, deletion.config, "box", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)
    assert removed == (["box"] if outcome == "success" else [])
    assert db.get_vm("box") is None and db.get_agent("agent") is None and db.get_workspace("project") is None
    for kind, name in owners:
        assert db.instance_state.get_applied_slices(kind, name) == ()
    assert deletion.removed == []


@pytest.mark.parametrize("kind,name", [("agent", "agent"), ("workspace", "project"), ("vm", "box")])
def test_deletion_refuses_vm_family_contention_before_native_mutation(db, deletion, kind, name):
    with native_locks(db.path, vm_exclusive("box")), pytest.raises(NativeLockBusyError):
        if kind == "agent":
            delete_agent(db, deletion.config, name=name, yes=True, interaction=TtyInteractionPolicy.REFUSE)
        elif kind == "workspace":
            delete_workspace(db, deletion.config, name, yes=True, interaction=TtyInteractionPolicy.REFUSE)
        else:
            delete_vm(db, deletion.config, name, force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)
    assert deletion.removed == [] and deletion.logs == []


def test_orphan_workspace_deletion_does_not_require_native_target(db, deletion):
    _store_applied_state(db, "workspace", "project", "claims")
    db._conn.execute("PRAGMA foreign_keys = OFF")
    db._conn.execute("DELETE FROM vms WHERE name = 'box'")
    db._conn.commit()
    delete_workspace(db, deletion.config, "project", yes=True, interaction=TtyInteractionPolicy.REFUSE)
    assert db.get_workspace("project") is None
    assert deletion.removed == []


@pytest.mark.parametrize("kind,name", [("agent", "agent"), ("workspace", "project")])
def test_remote_cleanup_failure_keeps_the_row_for_a_rerun(db, deletion, monkeypatch, kind, name):
    """An account or workspace that was not confirmed removed keeps its row, so a rerun retries the removal."""
    _store_applied_state(db, kind, name, "claims")
    # The user delete and the workspace's own removal run on the admin's access.
    install_access_recorder(monkeypatch).access().default_outcome = Result(Unknown(UnknownReason.CONNECTION))
    if kind == "agent":
        monkeypatch.setattr("agentworks.agents.initializer.delete_agent_on_vm", deletion.delete_agent_on_vm)
        with pytest.raises(ExecutionIncomplete):
            delete_agent(db, deletion.config, name=name, yes=True, interaction=TtyInteractionPolicy.REFUSE)
        assert db.get_agent(name) is not None
    else:
        monkeypatch.setattr("agentworks.workspaces.backends.vm.delete_vm_workspace", deletion.delete_vm_workspace)
        db.update_vm_tailscale("box", "box")
        with pytest.raises(ExecutionIncomplete):
            delete_workspace(db, deletion.config, name, yes=True, interaction=TtyInteractionPolicy.REFUSE)
        assert db.get_workspace(name) is not None
    assert deletion.logs[0].closed


@pytest.mark.parametrize("applied_state", ["none", "claims", "malformed", "future"])
def test_rehome_holds_its_vm_lock_without_interpreting_applied_state(db, deletion, monkeypatch, applied_state):
    from agentworks.workspaces.manager import rehome_workspace

    if applied_state != "none":
        _store_applied_state(db, "workspace", "project", applied_state)
    previous = db.instance_state.get_applied_slices("workspace", "project")
    locked: list[bool] = []

    def probe_paths(*args, **kwargs):
        try:
            with native_locks(db.path, vm_exclusive("box")):
                locked.append(False)
        except NativeLockBusyError:
            locked.append(True)
            raise RuntimeError("fixture stop") from None

    from agentworks.db import InitStatus

    db.update_vm_init_status("box", InitStatus.COMPLETE)
    monkeypatch.setattr("agentworks.workspaces.manager.rehome.gated_vm_boundary", admitting_boundary)
    monkeypatch.setattr("agentworks.workspaces.manager.rehome._refuse_unusable_paths", probe_paths)
    with pytest.raises(ExternalError, match="fixture stop"):
        rehome_workspace(
            db,
            deletion.config,
            "project",
            target_path="/new/project",
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )
    # The directory checks run once unlocked, before the confirmation, and again under the lock.
    assert locked == [False, True]

    assert db.instance_state.get_applied_slices("workspace", "project") == previous


@pytest.mark.parametrize("applied_state", ["unknown", "malformed"])
def test_workspace_delete_keeps_parent_policy_for_unreadable_session_artifacts(
    db, deletion, monkeypatch, applied_state
):
    from agentworks.db import SessionMode

    db.update_vm_tailscale("box", "box")
    db.insert_session(
        "session",
        "project",
        "shell",
        SessionMode.AGENT,
        agent_name="agent",
        socket_path="/run/agentworks/agent-tmux-sockets/agt-agent/session.sock",
    )
    _store_applied_state(db, "session", "session", applied_state)
    monkeypatch.setattr("agentworks.sessions.manager.ensure_pids_batch", lambda sessions, **kwargs: sessions)
    monkeypatch.setattr("agentworks.sessions.manager._teardown_session", lambda *args, **kwargs: None)
    delete_workspace(db, deletion.config, "project", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)
    assert db.get_workspace("project") is None and db.get_session("session") is None
    assert deletion.removed == ["workspace"]


@pytest.mark.parametrize("kind", ["agent", "vm"])
def test_a_completed_delete_only_warns_when_the_ssh_config_rebuild_lock_is_held(
    db, deletion, monkeypatch, captured_output, kind
):
    """The rows are gone once the rebuild runs, so a rebuild that cannot take its turn warns instead of failing."""
    from agentworks import ssh_config_lock

    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", sync_ssh_config)
    monkeypatch.setattr(ssh_config_lock, "WAIT_SECONDS", 0.05)

    def boundary(db, _config, vm, **kwargs):
        site = SimpleNamespace(platform=SimpleNamespace(delete=lambda vm, ctx: None))
        return locking_node(db, vm, site=site), Mock()

    monkeypatch.setattr("agentworks.vms.manager.power._live_vm_boundary", boundary)
    with ssh_config_lock.ssh_config_rebuild_lock():
        if kind == "agent":
            delete_agent(db, deletion.config, name="agent", yes=True, interaction=TtyInteractionPolicy.REFUSE)
        else:
            delete_vm(db, deletion.config, "box", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_agent("agent") is None
    assert (db.get_vm("box") is None) is (kind == "vm")
    assert captured_output.warnings
