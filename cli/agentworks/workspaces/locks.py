"""The lock sets of workspace operations, and the workspace trees they lock.

A workspace operation locks its workspace by name, and every tree it
creates, fills, removes or reads whole as a ``path`` entity named from the
tree's path on the workstation (:func:`tree_entity`), so its request is
complete at step 1 and the probe covers it.
"""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING

from agentworks.errors import StateError
from agentworks.native_locks import LockRequest, path_entity, workspace_entity
from agentworks.native_locks.rows import consoles_holding, session_entity_for, workspace_entity_for
from agentworks.workspaces.guest import stored_workspace_path

if TYPE_CHECKING:
    from agentworks.config import Config
    from agentworks.db import Database, VMRow, WorkspaceRow
    from agentworks.native_locks import Entity


def tree_entity(vm: str, path: str) -> Entity:
    """The ``path`` entity of the workspace tree at ``path`` on ``vm``.

    The path is normalized as spelled, ``..`` components collapsed, so its
    ancestors are its proper prefixes and nothing on the VM is consulted. A
    symbolic link can make two spellings one directory; their trees then
    lock independently. ``path`` is a stored workspace path or a target
    path, and one that is not absolute refuses as
    :func:`~agentworks.workspaces.guest.stored_workspace_path` does. A path
    that normalizes to ``/`` names no tree any operation may hold and is
    refused as a plain ``StateError``.
    """
    normalized = posixpath.normpath(stored_workspace_path(path))
    if normalized == "/":
        raise StateError(
            f"workspace path {path!r} on VM '{vm}' names '/'",
            entity_kind="vm",
            entity_name=vm,
            hint="Store the workspace at a directory below '/'.",
        )
    return path_entity(vm, normalized)


def workspace_create_request(vm: str, name: str, path: str) -> LockRequest:
    """Creating workspace ``name`` at ``path``: the workspace and its tree, exclusive.

    The workspace is locked by name before its row exists, so two creates
    of one name refuse each other.
    """
    return LockRequest(exclusive=(workspace_entity(vm, name), tree_entity(vm, path)))


def workspace_request(workspace: WorkspaceRow, *more: Entity) -> LockRequest:
    """``workspace`` exclusive, with ``more`` exclusive beside it."""
    return LockRequest(exclusive=(workspace_entity_for(workspace), *more))


def workspace_delete_request(db: Database, workspace: WorkspaceRow, stored_path: str | None) -> LockRequest:
    """Deleting ``workspace``: it, each of its sessions and the consoles holding them, and its tree, all exclusive.

    ``stored_path`` is the workspace's normalized stored path, or ``None``
    when it names no one directory. The tree is locked only when there is
    one and the VM row still exists, since only then are its files removed.
    """
    sessions = db.list_sessions(workspace_name=workspace.name)
    tree: tuple[Entity, ...] = ()
    if stored_path is not None and db.get_vm(workspace.vm_name) is not None:
        tree = (tree_entity(workspace.vm_name, stored_path),)
    return workspace_request(
        workspace,
        *(session_entity_for(db, session) for session in sessions),
        *consoles_holding(db, sessions),
        *tree,
    )


def workspace_rehome_request(workspace: WorkspaceRow, new_path: str) -> LockRequest:
    """Moving ``workspace`` to ``new_path``: it and both trees exclusive, since the source is read whole."""
    vm = workspace.vm_name
    return workspace_request(workspace, tree_entity(vm, workspace.workspace_path), tree_entity(vm, new_path))


def workspace_copy_requests(
    config: Config, source: WorkspaceRow, destination_vm: VMRow, name: str
) -> dict[str, LockRequest]:
    """Copying ``source`` to a new workspace ``name`` on ``destination_vm``: one request per VM.

    The destination takes what workspace create takes. The source tree is
    read whole, so it is held exclusive, and the source workspace shared,
    so it cannot be deleted, rehomed or repaired mid-copy while its sessions
    keep running. Both on one VM make one request.
    """
    from agentworks.workspaces.backends.vm import default_workspace_path

    created = workspace_create_request(destination_vm.name, name, default_workspace_path(config, name))
    source_tree = tree_entity(source.vm_name, source.workspace_path)
    if source.vm_name == destination_vm.name:
        return {
            source.vm_name: LockRequest(
                exclusive=(*created.exclusive, source_tree), shared=(workspace_entity_for(source),)
            )
        }
    return {
        source.vm_name: LockRequest(exclusive=(source_tree,), shared=(workspace_entity_for(source),)),
        destination_vm.name: created,
    }
