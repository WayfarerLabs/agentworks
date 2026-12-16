"""The canonical workspace ACL, in one place.

Every workspace ACL application uses ``workspace_acl_commands``: create,
repair, copy, rehome, and the VM init driver. A freshly created, copied, or
rehomed workspace is already in repair's canonical state.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from typing import TYPE_CHECKING

from agentworks.execution.requests import Command
from agentworks.workspaces.guest import repair_tree_command

if TYPE_CHECKING:
    from agentworks.execution.files import Files

ACL_DEADLINE = 120
"""Seconds one recursive ACL pass over a workspace tree may take."""

_PRIVATE_CLONE_PATTERN = "*.agentworks-clone-*"


def workspace_acl_commands(path: str) -> tuple[Command, ...]:
    """The three recursive ``setfacl`` passes over ``path``, as root, each a literal argv with no shell.

    VM initialization repairs the parent recursively while clones may still
    be running, so every pass prunes private clone attempts and never shares
    one or any of its descendants.
    """
    prune = ("find", path, "-type", "d", "-name", _PRIVATE_CLONE_PATTERN, "-prune", "-o")
    directory_or_executable = ("(", "-type", "d", "-o", "(", "-type", "f", "-perm", "/111", ")", ")")
    group_rwx, deny_other = ("-m", "g::rwx"), ("-m", "o::---", "{}", "+")
    passes = (
        ("-type", "d", "-exec", "setfacl", "-d", *group_rwx, "-m", "m::rwx", *deny_other),
        (*directory_or_executable, "-exec", "setfacl", *group_rwx, "-m", "m::rwx", *deny_other),
        ("-type", "f", "!", "-perm", "/111", "-exec", "setfacl", *group_rwx, "-m", "m::rw", *deny_other),
    )
    return tuple(Command((*prune, *rest), elevated=True, deadline=ACL_DEADLINE) for rest in passes)


def workspace_file_mode(mode: int) -> int:
    """The permission bits a regular file with ``mode`` has once :func:`workspace_acl_commands` have run.

    The passes leave the owner's bits, give the group read and write, with
    execute when any execute bit is set, and others nothing. A declared
    workspace file must already have this mode, or each repair would undo it.
    """
    group = 0o070 if mode & 0o111 else 0o060
    return mode & 0o700 | group


def repair_workspace_acl_commands(path: str) -> tuple[Command, ...]:
    """Build the canonical passes for repair's checked directory.

    Find can still prune descendants by name. Check the starting directory's
    stored basename separately because the operand is now ``.``.
    """
    if fnmatchcase(path.rpartition("/")[2], _PRIVATE_CLONE_PATTERN):
        return ()
    return tuple(repair_tree_command(path, command) for command in workspace_acl_commands("."))


def apply_workspace_acls(files: Files, path: str) -> None:
    """Share the tree with its owning group without inventing executable files.

    Directory defaults grant group rwx, with no other access. Regular files
    inherit that group entry but their creation mode masks out execution.
    Preserve this shape on existing files: the access mask is rw for ordinary
    files and rwx for directories and files already executable by any actor.
    This matches group-owned native publication and leaves its first repair
    unchanged. Inspect effective mode bits before modifying the ACL; setfacl's
    conditional X also sees masked inherited execute entries and would turn
    non-executable files into executable ones.

    Runs as root on ``files.access``; any pass that does not exit 0 raises.
    """
    for command in workspace_acl_commands(path):
        files.access.run(command, check=True)
