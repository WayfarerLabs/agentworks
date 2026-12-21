"""Copy admission, identity, workspace grants, and CLI argument forwarding."""

from __future__ import annotations

import importlib
import os
from contextlib import ExitStack, closing, contextmanager
from types import ModuleType, SimpleNamespace
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from agentworks.agents.manager import scp_agent
from agentworks.cli import app
from agentworks.config import Config
from agentworks.db import Database, ProvisioningStatus
from agentworks.errors import AgentworksError, AuthorizationError, NotFoundError, StateConflictError, ValidationError
from agentworks.execution.access import Admin, Agent
from agentworks.native_locks import LockRequest, NativeLockBusyError, native_locks, session_entity
from agentworks.native_locks.rows import agent_account_entity, workspace_entity_for
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.vms.manager import scp_vm
from agentworks.workspaces.locks import (
    workspace_delete_request,
    workspace_rehome_request,
    workspace_repair_request,
)
from tests.conftest import ManifestDoc, requires_symlinks, seed_vm_trust, stub_vm_ssh_identity


@pytest.fixture(autouse=True)
def local_source(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "agentworks.execution.ssh_process.spawn",
        lambda *a, **kw: pytest.fail("service control reached a real transport"),
    )
    source = tmp_path / "local"
    source.write_bytes(b"owned upload source")
    monkeypatch.chdir(tmp_path)
    return source


def seed(db: Database) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    seed_vm_trust("box")
    db.insert_agent("worker", "box", "agt-worker", template="default")
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES (?, ?, ?, ?)",
        ("project", "box", "/srv/project", "ws-project"),
    )
    db._conn.commit()
    db.insert_agent_grant("worker", "project", "explicit")


def module(kind: str) -> ModuleType:
    return importlib.import_module(f"agentworks.{kind}s.manager.scp")


def copy(
    kind: str,
    db: Database,
    config: Config,
    *,
    upload: bool = True,
    workspace: str | None = "project",
    local: str = "local",
    recursive: bool = True,
) -> int:
    remote = f"{'box' if kind == 'vm' else 'worker'}:relative/../literal"
    operands = (local, remote) if upload else (remote, local)
    service = scp_vm if kind == "vm" else scp_agent
    return service(
        db, config, *operands, recursive=recursive, workspace_name=workspace, interaction=TtyInteractionPolicy.REFUSE
    )


@pytest.mark.windows
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("remote", ["~", "~/", "~////"])
def test_bare_home_download_refuses_before_preparation(
    db, make_config, monkeypatch, tmp_path, resolve_counter, vm_access_recorder, kind, remote
):
    config = make_config()
    seed(db)
    for operation in ("load_request_registry", "gated_vm_boundary", "copy_paths"):
        monkeypatch.setattr(module(kind), operation, lambda *a, **kw: pytest.fail("bare home reached preparation"))
    name = "box" if kind == "vm" else "worker"
    service = scp_vm if kind == "vm" else scp_agent
    with pytest.raises(ValidationError):
        service(
            db,
            config,
            f"{name}:{remote}",
            str(tmp_path / "new"),
            recursive=True,
            workspace_name="project",
            interaction=TtyInteractionPolicy.REFUSE,
        )
    assert resolve_counter == []
    assert vm_access_recorder.calls == []
    assert not (tmp_path / "new").exists()


@pytest.mark.windows
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize(
    "root",
    [
        "missing",
        pytest.param("broken-link", marks=requires_symlinks),
        pytest.param("fifo", marks=pytest.mark.skipif(os.name != "posix", reason="POSIX FIFO")),
        "directory-without-recursive",
        "file-with-separator",
    ],
)
def test_invalid_upload_root_refuses_before_registry_preparation_gate_or_dispatch(
    db, make_config, monkeypatch, tmp_path, resolve_counter, vm_access_recorder, kind, root
):
    config = make_config()
    seed(db)
    source = tmp_path / "invalid-source"
    error: type[AgentworksError] = ValidationError
    if root == "broken-link":
        source.symlink_to(tmp_path / "absent")
    elif root == "fifo":
        os.mkfifo(source)
    elif root == "directory-without-recursive":
        source.mkdir()
    elif root == "file-with-separator":
        source.write_bytes(b"file")
    if root in ("missing", "broken-link"):
        error = NotFoundError
    spelling = str(source) + (os.sep if root == "file-with-separator" else "")
    mod = module(kind)
    for operation in ("load_request_registry", "gated_vm_boundary", "copy_paths"):
        monkeypatch.setattr(mod, operation, lambda *a, **kw: pytest.fail("invalid upload reached preparation"))
    with pytest.raises(error):
        copy(kind, db, config, local=spelling, recursive=False)
    assert resolve_counter == []
    assert vm_access_recorder.calls == []


@pytest.mark.windows
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("spelling", ["relative", "absolute", pytest.param("parent-link", marks=requires_symlinks)])
def test_missing_download_parent_refuses_before_registry_preparation_gate_or_dispatch(
    db, make_config, monkeypatch, tmp_path, resolve_counter, vm_access_recorder, kind, spelling
):
    config = make_config()
    seed(db)
    parent = tmp_path / "missing"
    if spelling == "parent-link":
        link = tmp_path / "parent-link"
        link.symlink_to(parent, target_is_directory=True)
        parent = link
    destination = str(parent / "new") if spelling != "relative" else os.path.join("missing", "new")
    for operation in ("load_request_registry", "gated_vm_boundary", "copy_paths"):
        monkeypatch.setattr(
            module(kind), operation, lambda *a, **kw: pytest.fail("invalid download reached preparation")
        )
    with pytest.raises(NotFoundError):
        copy(kind, db, config, upload=False, local=destination, recursive=False)
    assert resolve_counter == []
    assert vm_access_recorder.calls == []
    assert not (tmp_path / "missing").exists()


@pytest.mark.windows
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("leaf", ["new", ""])
def test_file_download_parent_refuses_before_preparation(
    db, make_config, monkeypatch, tmp_path, resolve_counter, vm_access_recorder, kind, leaf
):
    config = make_config()
    seed(db)
    parent = tmp_path / "file-parent"
    parent.write_bytes(b"preserve")
    for operation in ("load_request_registry", "gated_vm_boundary", "copy_paths"):
        monkeypatch.setattr(module(kind), operation, lambda *a, **kw: pytest.fail("invalid parent reached preparation"))
    with pytest.raises(ValidationError):
        copy(kind, db, config, upload=False, local=str(parent) + os.sep + leaf, recursive=False)
    assert parent.read_bytes() == b"preserve"
    assert resolve_counter == []
    assert vm_access_recorder.calls == []


@pytest.mark.windows
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize(
    "destination", ["new-leaf", "existing-directory", pytest.param("parent-link", marks=requires_symlinks)]
)
def test_download_parent_preflight_preserves_valid_destination_placement(
    db, make_config, monkeypatch, tmp_path, vm_access_recorder, kind, destination
):
    config = make_config()
    stub_vm_ssh_identity(monkeypatch)
    seed(db)
    parent = tmp_path / "parent"
    parent.mkdir()
    target = parent / "new"
    if destination == "existing-directory":
        target.mkdir()
    elif destination == "parent-link":
        link = tmp_path / "link"
        link.symlink_to(parent, target_is_directory=True)
        target = link / "new"
    scandir = os.scandir

    def guarded_scandir(path="."):
        if str(path) in (str(parent), str(target)):
            pytest.fail("download preflight walked the destination")
        return scandir(path)

    monkeypatch.setattr(os, "scandir", guarded_scandir)
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda host: True)
    transferred = []
    monkeypatch.setattr(module(kind), "copy_paths", lambda *a, **kw: transferred.append(a[1].local) or 0)
    assert copy(kind, db, config, upload=False, local=str(target)) == 0
    assert transferred == [str(target)]


@pytest.mark.windows
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize(
    "root",
    [
        "file",
        "directory",
        "directory-with-separator",
        pytest.param("file-link", marks=requires_symlinks),
        pytest.param("directory-link-with-separator", marks=requires_symlinks),
        "download-missing-destination",
    ],
)
def test_valid_local_operand_reaches_transfer_without_preflight_walk(
    db, make_config, monkeypatch, tmp_path, vm_access_recorder, kind, root
):
    config = make_config()
    stub_vm_ssh_identity(monkeypatch)
    seed(db)
    source = tmp_path / "source"
    directory = "directory" in root
    if directory:
        source.mkdir()
        # A shallow root check must leave descendant inspection to packing.
        (source / "nested").mkdir()
        (source / "nested" / "payload").write_bytes(b"nested payload")
        scandir = os.scandir

        def guarded_scandir(path="."):
            if path == source or path == str(source):
                pytest.fail("preflight walked the source")
            return scandir(path)

        monkeypatch.setattr(os, "scandir", guarded_scandir)
    elif root != "download-missing-destination":
        source.write_bytes(b"payload")
    if "link" in root:
        link = tmp_path / "link"
        link.symlink_to(source, target_is_directory=directory)
        source = link
    spelling = str(source) + (os.sep if "separator" in root else "")
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda host: True)
    transferred = []
    monkeypatch.setattr(module(kind), "copy_paths", lambda *a, **kw: transferred.append(a[1]) or 0)
    assert (
        copy(
            kind,
            db,
            config,
            local=spelling,
            upload=root != "download-missing-destination",
            recursive=directory,
        )
        == 0
    )
    assert len(transferred) == 1
    assert transferred[0].local == spelling


def maintenance(db: Database, operation: str):
    workspace = db.get_workspace("project")
    assert workspace is not None
    if operation == "repair":
        return workspace_repair_request(workspace)
    if operation == "rehome":
        return workspace_rehome_request(workspace, "/moved/project")
    if operation == "delete":
        return workspace_delete_request(db, workspace, workspace.workspace_path)
    if operation == "legacy-lookup":
        db._conn.execute("UPDATE workspaces SET workspace_path = '/srv/lookup/../project' WHERE name = 'project'")
        db._conn.commit()
        path = "/srv/lookup"
    else:
        path = "/srv" if operation == "parent-tree" else "/srv/project/nested"
    db.insert_workspace("neighbor", path, "box", "ws-neighbor")
    neighbor = db.get_workspace("neighbor")
    assert neighbor is not None
    return workspace_delete_request(db, neighbor, path)


@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("operation", ["repair", "rehome", "delete", "parent-tree", "nested-tree", "legacy-lookup"])
def test_workspace_maintenance_conflict_refuses_before_preparation(
    db, make_config, monkeypatch, resolve_counter, kind, operation
):
    config = make_config()
    seed(db)
    request = maintenance(db, operation)
    monkeypatch.setattr(module(kind), "gated_vm_boundary", lambda *a, **kw: pytest.fail("gate opened while busy"))
    with native_locks(db.path, request), pytest.raises(NativeLockBusyError):
        copy(kind, db, config)
    assert resolve_counter == []


@pytest.mark.parametrize("kind", ["vm", "agent"])
def test_workspace_conflict_after_preparation_refuses_before_transfer(
    db, make_config, vm_access_recorder, monkeypatch, kind
):
    from agentworks.secrets.resolver import Resolver

    config = make_config()
    stub_vm_ssh_identity(monkeypatch)
    seed(db)
    request = maintenance(db, "repair")
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda host: True)
    resolve = Resolver.resolve
    with ExitStack() as other_operation:

        def prepare(resolver):
            resolve(resolver)
            other_operation.enter_context(native_locks(db.path, request))

        monkeypatch.setattr(Resolver, "resolve", prepare)
        monkeypatch.setattr(module(kind), "copy_paths", lambda *a, **kw: pytest.fail("copy dispatched while busy"))
        with pytest.raises(NativeLockBusyError):
            copy(kind, db, config)
    assert vm_access_recorder.calls == []


@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("upload", [True, False])
@pytest.mark.parametrize("operation", ["repair", "rehome", "delete", "parent-tree", "nested-tree", "legacy-lookup"])
def test_workspace_transfer_holds_against_maintenance(
    db, make_config, vm_access_recorder, monkeypatch, kind, upload, operation
):
    config = make_config()
    stub_vm_ssh_identity(monkeypatch)
    seed(db)
    request = maintenance(db, operation)
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda host: True)
    copied = []

    def transfer(*args, **kwargs):
        with pytest.raises(NativeLockBusyError), native_locks(db.path, request):
            pass
        copied.append(True)
        return 0

    monkeypatch.setattr(module(kind), "copy_paths", transfer)
    assert copy(kind, db, config, upload=upload) == 0
    assert copied == [True]
    # Success releases the workspace/tree hold.
    with native_locks(db.path, request):
        pass


@pytest.mark.parametrize("kind", ["vm", "agent"])
def test_workspace_transfer_allows_sessions_and_unrelated_maintenance(
    db, make_config, vm_access_recorder, monkeypatch, kind
):
    config = make_config()
    stub_vm_ssh_identity(monkeypatch)
    seed(db)
    workspace, agent = db.get_workspace("project"), db.get_agent("worker")
    assert workspace is not None and agent is not None
    session = LockRequest(
        exclusive=(
            session_entity("work", workspace=workspace_entity_for(workspace), account=agent_account_entity(agent)),
        )
    )
    db.insert_workspace("other", "/other", "box", "ws-other")
    other = db.get_workspace("other")
    assert other is not None
    unrelated = workspace_delete_request(db, other, other.workspace_path)
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda host: True)
    copied = []

    def transfer(*args, **kwargs):
        with native_locks(db.path, session), native_locks(db.path, unrelated):
            copied.append(True)
        return 0

    monkeypatch.setattr(module(kind), "copy_paths", transfer)
    assert copy(kind, db, config) == 0
    assert copied == [True]


@pytest.mark.parametrize("kind", ["vm", "agent"])
def test_home_copy_does_not_infer_workspace_coordination(db, make_config, vm_access_recorder, monkeypatch, kind):
    config = make_config()
    stub_vm_ssh_identity(monkeypatch)
    seed(db)
    request = maintenance(db, "repair")
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda host: True)
    copied = []
    monkeypatch.setattr(module(kind), "copy_paths", lambda *a, **kw: copied.append(True) or 0)
    with native_locks(db.path, request):
        assert copy(kind, db, config, workspace=None) == 0
    assert copied == [True]


@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("upload", [True, False])
@pytest.mark.parametrize("workspace", [None, "project"])
def test_copy_uses_selected_identity_and_held_gate_without_env_secrets(
    db, make_config, vm_access_recorder, monkeypatch, resolve_counter, kind, upload, workspace
):
    config = make_config(
        manifests=[
            ManifestDoc("vm-template", "default", {"env": {"UNRELATED": {"secret": "must-not-resolve"}}}),
            ManifestDoc("agent-template", "default", {"env": {"UNRELATED": {"secret": "also-unrelated"}}}),
        ]
    )
    stub_vm_ssh_identity(monkeypatch)
    seed(db)
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda host: True)
    mod = module(kind)
    original = mod.gated_vm_boundary
    held = []
    observed = []

    @contextmanager
    def boundary(*args, **kwargs):
        assert not kwargs.get("targets")
        with original(*args, **kwargs) as value:
            held.append(True)
            try:
                yield value
            finally:
                held.clear()

    def transfer(access, operands, *, recursive, cwd):
        assert held
        assert access.identity == (Admin() if kind == "vm" else Agent("worker", "agt-worker"))
        assert operands.upload == upload and operands.remote == "relative/../literal" and recursive
        assert cwd == ("/srv/project" if workspace else None)
        observed.append(operands)
        return 0

    monkeypatch.setattr(mod, "gated_vm_boundary", boundary)
    monkeypatch.setattr(mod, "copy_paths", transfer)
    assert copy(kind, db, config, upload=upload, workspace=workspace) == 0
    assert observed and not held and resolve_counter == [["proxmox-token"]]
    assert all(not getattr(call.request, "elevated", False) for call in vm_access_recorder.calls)


@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("change", ["vm-identity", "vm-template", "workspace", "address", "agent", "grant"])
def test_preparation_changes_refuse_before_copy(db, make_config, vm_access_recorder, monkeypatch, kind, change):
    from agentworks.secrets.resolver import Resolver

    if kind == "vm" and change in ("agent", "grant"):
        pytest.skip("agent identity and grants do not apply to admin copies")
    config = make_config()
    stub_vm_ssh_identity(monkeypatch)
    seed(db)
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda host: True)
    resolve = Resolver.resolve

    def mutate(resolver):
        resolve(resolver)
        with closing(Database(db.path)) as other:
            if change == "vm-identity":
                other._conn.execute("UPDATE vms SET vm_uuid = ? WHERE name = 'box'", (str(uuid4()),))
            elif change == "vm-template":
                other._conn.execute("UPDATE vms SET template = 'changed' WHERE name = 'box'")
            elif change == "address":
                other.update_vm_tailscale("box", "100.64.0.10")
            elif change == "workspace":
                other._conn.execute("UPDATE workspaces SET workspace_path = '/different' WHERE name = 'project'")
            elif change == "agent":
                other.delete_agent("worker")
                other.insert_agent("worker", "box", "agt-worker", template="default")
            else:
                other.delete_agent_grant("worker", "project", "explicit")
            other._conn.commit()

    monkeypatch.setattr(Resolver, "resolve", mutate)
    monkeypatch.setattr(
        module(kind), "copy_paths", lambda *a, **kw: pytest.fail("copy dispatched after identity change")
    )
    error = AuthorizationError if change == "grant" else StateConflictError
    with pytest.raises(error):
        copy(kind, db, config)
    assert vm_access_recorder.calls == []


@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("failure", ["unknown", "missing-workspace", "wrong-vm", "local-only", "two-remote", "grant"])
def test_early_refusals_do_not_open_gate(db, make_config, monkeypatch, kind, failure):
    if kind == "vm" and failure == "grant":
        pytest.skip("admin copies do not require an agent grant")
    config = make_config()
    seed(db)
    mod = module(kind)
    monkeypatch.setattr(mod, "gated_vm_boundary", lambda *a, **kw: pytest.fail("gate opened for invalid input"))
    monkeypatch.setattr(mod, "check_local_copy", lambda *a, **kw: pytest.fail("local check before resource checks"))
    source, destination = "local", f"{'box' if kind == 'vm' else 'worker'}:file"
    workspace = "project"
    error: type[AgentworksError] = ValidationError
    if failure == "unknown":
        destination = "unknown:file"
        error = NotFoundError
    elif failure == "missing-workspace":
        workspace = "missing"
        error = NotFoundError
    elif failure == "wrong-vm":
        db.insert_vm("other", site="proxmox", hostname="other")
        db._conn.execute("UPDATE workspaces SET vm_name = 'other' WHERE name = 'project'")
        db._conn.commit()
    elif failure == "local-only":
        destination = "local"
    elif failure == "two-remote":
        source = "other:source"
    else:
        db.delete_agent_grant("worker", "project", "explicit")
        error = AuthorizationError
    with pytest.raises(error):
        getattr(mod, f"scp_{kind}")(
            db, config, source, destination, workspace_name=workspace, interaction=TtyInteractionPolicy.REFUSE
        )


@pytest.mark.parametrize("kind", ["vm", "agent"])
def test_cli_requires_both_operands_and_forwards_modifiers(monkeypatch, kind):
    commands = importlib.import_module(f"agentworks.cli.commands.{kind}")
    observed = []
    monkeypatch.setattr(commands, "get_db", lambda: SimpleNamespace())
    monkeypatch.setattr("agentworks.config.load_config", lambda: SimpleNamespace())
    monkeypatch.setattr(f"agentworks.{kind}s.manager.scp_{kind}", lambda *a, **kw: observed.append((a[2:], kw)) or 7)
    runner = CliRunner()
    assert runner.invoke(app, [kind, "scp", "--workspace", "project", "box:."]).exit_code != 0
    assert not observed
    assert runner.invoke(app, [kind, "scp", "-r", "--workspace", "project", ".", "box:."]).exit_code == 7
    assert observed[0][0] == (".", "box:.")
    assert observed[0][1]["recursive"] and observed[0][1]["workspace_name"] == "project"


@pytest.mark.windows
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("remote", ["reports/", "reports///", ".", "..", "/", "~/.", "reports/.."])
def test_directory_only_download_without_recursive_refuses_before_preparation(
    db, make_config, monkeypatch, tmp_path, resolve_counter, vm_access_recorder, kind, remote
):
    config = make_config()
    seed(db)
    for operation in ("load_request_registry", "gated_vm_boundary", "copy_paths"):
        monkeypatch.setattr(
            module(kind), operation, lambda *a, **kw: pytest.fail("directory-only copy reached preparation")
        )
    name = "box" if kind == "vm" else "worker"
    service = scp_vm if kind == "vm" else scp_agent
    destination = tmp_path / "out"
    destination.write_bytes(b"preserve")
    with pytest.raises(ValidationError):
        service(
            db,
            config,
            f"{name}:{remote}",
            str(destination),
            recursive=False,
            workspace_name="project",
            interaction=TtyInteractionPolicy.REFUSE,
        )
    assert destination.read_bytes() == b"preserve"
    assert resolve_counter == []
    assert vm_access_recorder.calls == []
