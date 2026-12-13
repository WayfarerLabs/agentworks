"""The lock sets of workspace operations, and the workspace trees they lock.

A workspace operation locks its workspace by name, and every tree it
creates, fills, removes or reads whole as a ``path`` entity named from the
tree's path on the workstation (:func:`tree_entity`), so its request is
complete at step 1 and the probe covers it. A stored path the guest reaches
through a ``..`` component also holds shared the directories that lookup
climbs out of (:func:`lookup_entities`).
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


def lookup_entities(vm: str, path: str) -> tuple[Entity, ...]:
    """The ``path`` entities of the directories the guest's lookup of ``path`` climbs out of, to hold shared.

    A guest command keeps a stored path's ``..`` components, so the kernel
    resolves ``/a/b/../ws`` through ``/a/b`` although :func:`tree_entity`
    locks ``/a/ws``. Holding each directory a ``..`` climbs out of, named as
    :func:`tree_entity` names a path, refuses an operation that would remove
    or move it meanwhile, which would leave the stored path naming nothing
    while its tree remains. Only a path an earlier release stored as typed
    has a ``..`` component; a path with none has no such directory. ``/``
    is never an entity and is always there, so a lookup climbing out of it
    adds nothing. A path that is not absolute is refused as
    :func:`~agentworks.workspaces.guest.stored_workspace_path` refuses it;
    every caller also names the path's tree with :func:`tree_entity`, which
    refuses the rest, such as a path that normalizes to ``/``.
    """
    parts = stored_workspace_path(path)[1:].split("/")
    climbed = (posixpath.normpath("/" + "/".join(parts[:index])) for index, part in enumerate(parts) if part == "..")
    return tuple(dict.fromkeys(path_entity(vm, directory) for directory in climbed if directory != "/"))


def workspace_create_request(config: Config, vm: VMRow, name: str) -> LockRequest:
    """Creating workspace ``name`` on ``vm``: the workspace and its tree at the default path, exclusive.

    The workspace is locked by name before its row exists, so two creates
    of one name refuse each other.
    """
    from agentworks.workspaces.backends.vm import default_workspace_path

    return LockRequest(
        exclusive=(workspace_entity(vm.name, name), tree_entity(vm.name, default_workspace_path(config, name)))
    )


def workspace_repair_request(workspace: WorkspaceRow) -> LockRequest:
    """Repairing ``workspace``: it exclusive."""
    return LockRequest(exclusive=(workspace_entity_for(workspace),))


def workspace_delete_request(db: Database, workspace: WorkspaceRow, stored_path: str | None) -> LockRequest:
    """Deleting ``workspace``: it, each of its sessions and the consoles holding them, and its tree, all exclusive.

    ``stored_path`` is the workspace's normalized stored path, or ``None``
    when it names no one directory, whose tree is then not locked. The
    directories its lookup climbs out of are held shared
    (:func:`lookup_entities`).
    """
    sessions = db.list_sessions(workspace_name=workspace.name)
    tree: tuple[Entity, ...] = ()
    lookups: tuple[Entity, ...] = ()
    if stored_path is not None:
        tree = (tree_entity(workspace.vm_name, stored_path),)
        lookups = lookup_entities(workspace.vm_name, stored_path)
    return LockRequest(
        exclusive=(
            workspace_entity_for(workspace),
            *(session_entity_for(db, session) for session in sessions),
            *consoles_holding(db, sessions),
            *tree,
        ),
        shared=lookups,
    )


def workspace_rehome_request(workspace: WorkspaceRow, new_path: str) -> LockRequest:
    """Moving ``workspace`` to ``new_path``: it and both trees exclusive, since the source is read whole.

    The directories the source's lookup climbs out of are held shared
    (:func:`lookup_entities`); the target, which the file operations accept,
    has none.
    """
    vm = workspace.vm_name
    return LockRequest(
        exclusive=(
            workspace_entity_for(workspace),
            tree_entity(vm, workspace.workspace_path),
            tree_entity(vm, new_path),
        ),
        shared=lookup_entities(vm, workspace.workspace_path),
    )


def workspace_copy_source_request(workspace: WorkspaceRow) -> LockRequest:
    """A bounded copy using ``workspace``: its tree exclusive, workspace and lookup directories shared.

    The workspace hold excludes repair, rehome and delete of this named
    workspace. The tree hold excludes overlapping path-holding copy,
    rehome and delete requests. Repair of a differently named overlapping
    workspace is not excluded. Sessions can keep running.
    """
    return LockRequest(
        exclusive=(tree_entity(workspace.vm_name, workspace.workspace_path),),
        shared=(workspace_entity_for(workspace), *lookup_entities(workspace.vm_name, workspace.workspace_path)),
    )


def workspace_copy_requests(
    config: Config, source: WorkspaceRow, destination_vm: VMRow, name: str
) -> dict[str, LockRequest]:
    """Copying ``source`` to a new workspace ``name`` on ``destination_vm``: one request per VM.

    The destination takes what workspace create takes. The source tree is
    read whole, so it is held exclusive, and the source workspace shared,
    so it cannot be deleted, rehomed or repaired mid-copy while its sessions
    keep running; the directories the source's lookup climbs out of are
    held shared too (:func:`lookup_entities`). Both on one VM make one
    request.
    """
    created = workspace_create_request(config, destination_vm, name)
    source_request = workspace_copy_source_request(source)
    if source.vm_name == destination_vm.name:
        return {
            source.vm_name: LockRequest(
                exclusive=(*created.exclusive, *source_request.exclusive), shared=source_request.shared
            )
        }
    return {
        source.vm_name: source_request,
        destination_vm.name: created,
    }
