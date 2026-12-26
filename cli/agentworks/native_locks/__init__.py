"""Hierarchical native locks: one workstation operation at a time per entity of a VM.

Every native mutation locks what it changes. The rules:

- **The tree.** Locks name entities within one VM: the ``vm``; below it each
  ``workspace``, ``account`` (an agent's or the admin's, by Linux user) and
  ``path`` (a directory tree on the guest by its normalized path, whose
  parent is its parent directory); below a workspace and an account
  together, each ``session``; and below the vm and its member sessions,
  each console. :class:`Entity` enforces each kind's parents.
- **Workspace creation names.** A new workspace claims its name exclusive
  across the state database, independently of its VM. The probe and final
  set both include this claim, and the final set keeps it through the last
  absence check, all writes and rollback. These claims precede the VM tree
  locks in sorted name order. A VM exclusive does not cover them. Other
  names and databases remain independent.
- **Memberships have no entity.** Adding an agent to a workspace's group can
  create the group, so whatever may create it holds that workspace at least
  shared; joining an existing group without creating it needs no hold, and
  removing one tolerates a missing group or account, while a workspace row
  already gone fails it with its typed error for a rerun to finish. Two
  operations changing one agent's membership in one workspace can run
  together and leave a mismatch ``workspace repair`` fixes.
- **Account files have no entity either.** No native lock wraps the
  guest's account and group edits: shadow-utils serializes its own tools
  through ``lckpwdf``. The edits therefore use tools that take that lock
  before they read: ``groupadd -f`` to create a group, and ``usermod -aG``
  and ``usermod -r -G`` to change a membership, never ``gpasswd -d``, which
  reads the member list before locking and writes it back whole.
- **Two modes.** An operation holds exclusive every entity it changes and
  shared every ancestor of those, which :class:`LockRequest` adds itself.
  Two holds of one entity conflict unless both are shared, so a change
  refuses and is refused by any change at, above or below it, and changes
  in non-overlapping subtrees run together. Exclusive on one parent of a
  two-parent entity does not reach it, so an operation that changes the
  descendants it finds names each of them.
- **Read, then lock the whole request.** An operation builds its request from
  what it read before locking, acquires it once, then re-reads what it
  depends on and refuses if anything changed. A set never grows; a nested
  operation calls :meth:`NativeLockSet.require` with its own request rather
  than locking again, since a second open of a held file conflicts even
  within one process.
- **One order, no waiting.** After workspace name claims, every acquisition
  takes its entities in ``(kind, name)`` order, kinds in :class:`EntityKind`
  declaration order, and
  fails at once at the first refusal, releasing what it took. Nothing waits,
  so nothing deadlocks, and two contending acquisitions never both fail.
- **No upgrade.** Neither ``flock`` nor ``LockFileEx`` converts a held shared
  lock to exclusive safely, so a request names the strongest mode it needs.
- **Records are advisory.** Each held set keeps a holder record, with its
  process ID, so a refusal can name who holds what; the OS locks alone
  decide, and a missing record, or one whose process has exited, only
  makes the message generic.
- **No prompt under a set** except at the acquisitions marked
  ``prompts=True``, which show a notice before their first prompt; a prompt
  under any other held set raises (:func:`prompt_notice`).

Every command that changes native state, except the runtime families below,
runs one sequence, whose steps code comments cite by number:

1. **Read** the rows that build the whole request, target choosers included.
2. **Probe** the request (:func:`probe_locks`), so a conflict fails before
   any prompt or boot.
3. **Confirm early**: confirmations that need no guest observation.
4. **Gate**, when the command needs the VM running and it is not confirmed
   active: resolve the gate secrets and observe the provider, boot a stopped
   VM under a brief vm exclusive, then admit the ``vm_active`` hold under a
   brief vm shared.
5. **Prepare** with nothing locked: preflight, read-only guest probes,
   secret resolution, and the confirmations that render probe results.
6. **Acquire** the request once, with the vm shared unless the command
   changes the VM itself.
7. **Re-check** under the set what steps 1, 4 and 5 read
   (:mod:`agentworks.recheck`).
8. **Run** the body on the VM row step 7 compared; nested operations call
   :meth:`NativeLockSet.require`.

The runtime families (session and console start, stop, restart and
reconcile, and ``vm reconcile``) record intent under a brief
hold of their own set before step 4, and take their final sets, which may
prompt, only once every family is prepared. The orchestration README
describes them.

The vm level keeps the file and byte every release since v0.19.0 locks.
0.19 locks it exclusive for the native mutations it guards, so a 0.19
process and this one exclude each other there. The files below the vm
level were renamed after 0.20.1, so a 0.20.0 or 0.20.1 process contends with
this one only at the vm level. The OS releases every lock when its holder exits or crashes.
"""

from ._entities import (
    Entity,
    EntityKind,
    LockMode,
    LockRequest,
    account_entity,
    console_entity,
    path_entity,
    session_entity,
    vm_entity,
    workspace_entity,
)
from ._os import open_lock_file, try_lock, unlock
from ._records import HolderInfo, operation_label
from ._sets import NativeLockBusyError, NativeLockSet, native_locks, probe_locks, prompt_notice

__all__ = [
    "Entity",
    "EntityKind",
    "HolderInfo",
    "LockMode",
    "LockRequest",
    "NativeLockBusyError",
    "NativeLockSet",
    "account_entity",
    "console_entity",
    "native_locks",
    "open_lock_file",
    "operation_label",
    "path_entity",
    "probe_locks",
    "prompt_notice",
    "session_entity",
    "try_lock",
    "unlock",
    "vm_entity",
    "workspace_entity",
]
