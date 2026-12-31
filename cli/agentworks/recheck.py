"""What a command compares, once it holds its native lock set, with what it read before taking it.

A command reads its rows, opens the VM's activation gate, resolves its
secrets and asks its confirmations with nothing locked, so that no prompt
keeps another operation waiting. Another command may change those rows in
between; after acquiring its set (step 7 of the operation sequence), the
command reads them again and refuses with ``StateConflictError`` if any
field it relied on differs.

The lock set itself is re-checked the same way: the command builds its
request again from what it reads under the set and refuses if any entity
or mode or database name claim differs (:func:`require_request_unchanged`),
so a session, member
or workspace that came or went since the command read its rows is never
acted on without its lock.

Each ``*_fields`` function names those fields for one row and returns
``None`` for a missing row, so presence is compared too. Only identity and
placement are compared, never whole rows: timestamps and recorded pids
change under ordinary use.

VMs, agents and sessions carry an identity (``vm_uuid``, ``agent_uuid``,
``session_uuid``) that the compare includes. Workspaces and consoles have none, so their fields
bind the named slot: a replacement under the same name with the same fields
passes, by design, since the operator confirmed the name.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from agentworks.db import AppliedStateKey
from agentworks.errors import StateConflictError

if TYPE_CHECKING:
    from agentworks.db import AgentRow, ConsoleRow, ConsoleSessionRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.db.instance_state import DesiredOverlayRecord, InstanceKind, StoredPayload
    from agentworks.native_locks import LockRequest

type Fields = tuple[object, ...] | None


def require_unchanged(entity_kind: str, entity_name: str, read: object, current: object) -> None:
    """Refuse when what the command reads now differs from what it read before it took its lock set."""
    if read != current:
        raise StateConflictError(
            f"{entity_kind} '{entity_name}' changed since this command read it",
            entity_kind=entity_kind,
            entity_name=entity_name,
            hint="Run the command again.",
        )


def require_request_unchanged(entity_kind: str, entity_name: str, read: LockRequest, current: LockRequest) -> None:
    """Refuse when the lock set the command's rows build now differs from ``read``, the one it holds.

    Compares each entity's key and mode, its ancestors included, so a
    console whose members changed differs although its own key does not.
    """
    require_unchanged(entity_kind, entity_name, _keys(read), _keys(current))


def _keys(request: LockRequest) -> tuple[tuple[str, object], ...]:
    return (
        *((entity.key, mode) for entity, mode in request.modes().items()),
        *((f"workspace-name/{name}", "exclusive") for name in request.workspace_names),
    )


def vm_fields(row: VMRow | None) -> Fields:
    """The VM's identity, intent, address and template bindings, from the row the command's body runs on.

    That is the row the activation gate admitted; for a command that opens no
    gate (``vm start`` and ``stop``, ``console stop``), the row its preparation
    last read; and for one that runs on its first read (``vm reinit``, the
    batch families), that read. The bindings are the templates every
    environment on the VM composes from, so a command that resolved secrets
    for one binding refuses another.
    """
    if row is None:
        return None
    return (row.vm_uuid, row.desired_runtime_state, row.tailscale_host, row.template, row.admin_template)


def vm_release_fields(row: VMRow | None) -> Fields:
    """:func:`vm_fields` and the recorded Debian release, for the command that adopts a release."""
    fields = vm_fields(row)
    return None if row is None or fields is None else (*fields, row.debian_release)


def workspace_fields(row: WorkspaceRow | None) -> Fields:
    return None if row is None else (row.vm_name, row.workspace_path, row.linux_group)


def agent_fields(row: AgentRow | None) -> Fields:
    return None if row is None else (row.agent_uuid, row.vm_name, row.linux_user, row.grant_all)


def session_fields(row: SessionRow | None) -> Fields:
    return None if row is None else (row.session_uuid, row.workspace_name, row.agent_name, row.mode)


def console_member_fields(row: ConsoleSessionRow | None) -> Fields:
    """A console member's place in its console and its configured shells, what a window is rebuilt from."""
    return None if row is None else (row.position, row.shells)


def console_row_fields(row: ConsoleRow | None) -> Fields:
    """The console row's fields a re-check compares: its VM and its admin shell, without its members or intent.

    A console has no identity field, so these fields bind its named slot: a
    replacement under the same name, VM and admin shell passes. Console
    start, restart and stop compare them from their first read to their
    brief intent write, and with the intent they recorded from that write
    to their final set; ``intent_restore`` compares them, with the intent,
    before it gives restore words; and a command that rewrites a member
    list from what it reads under the lock (``add-sessions``,
    ``add-shell``) compares only them, so a member another command added or
    removed meanwhile is kept.
    """
    return None if row is None else (row.vm_name, row.admin_shell)


def console_fields(db: Database, name: str) -> Fields:
    """The console's placement, its admin shell and its ordered member sessions, as stored now.

    The members live outside the console row, so this reads both by name;
    a command calls it once before its set and once under it.
    """
    console = db.get_console(name)
    if console is None:
        return None
    members = tuple(member.session_name for member in db.list_console_sessions(name))
    return (console.vm_name, console.admin_shell, members)


class OwnerLayers(NamedTuple):
    """One owner's template binding, its desired overlay and its applied ``env`` record as stored."""

    template: str | None
    overlay: DesiredOverlayRecord | None
    env: StoredPayload | None


class LayerInputs(NamedTuple):
    """What :func:`layer_inputs` reads: each entity's layers, ``None`` for one not given or missing."""

    vm: OwnerLayers | None
    admin_template: str | None
    workspace: OwnerLayers | None
    agent: OwnerLayers | None


def stored_env(db: Database, kind: InstanceKind, name: str) -> StoredPayload | None:
    """The owner's ``env`` record as stored, or ``None`` when it has none.

    Undecoded, since a re-check asks only whether it changed: a damaged one
    must not stop the command that replaces it.
    """
    return db.instance_state.get_stored_payload(kind, name, AppliedStateKey.ENV)


def layer_inputs(
    db: Database, vm: VMRow | None, workspace: WorkspaceRow | None = None, agent: AgentRow | None = None
) -> LayerInputs:
    """The template bindings, desired layers and applied ``env`` that setup or a launch is prepared from.

    For the VM, and the workspace and agent where given: the template
    binding (the VM's admin binding too), the desired overlay record, which
    for the VM carries its vm and admin layers, and the applied ``env``
    record as stored. Every environment composed for those entities reads
    them, so a command that prepared its setup inputs, graph or launch from
    them before its final set records them then and refuses under the set if
    any differs (:func:`require_layers_unchanged`). A command that composes
    reads them in one ``db.snapshot()`` with the scopes it composes from:
    apart, a record that changed between the two reads and changed back
    before the set would go unseen.
    """

    def layers(kind: InstanceKind, name: str, template: str | None) -> OwnerLayers:
        return OwnerLayers(template, db.instance_state.get_desired_overlay(kind, name), stored_env(db, kind, name))

    return LayerInputs(
        vm=None if vm is None else layers("vm", vm.name, vm.template),
        admin_template=None if vm is None else vm.admin_template,
        workspace=None if workspace is None else layers("workspace", workspace.name, workspace.template),
        agent=None if agent is None else layers("agent", agent.name, agent.template),
    )


def require_layers_unchanged(
    db: Database,
    entity_kind: str,
    entity_name: str,
    read: LayerInputs,
    *,
    vm_name: str,
    workspace_name: str | None = None,
    agent_name: str | None = None,
) -> None:
    """Refuse when :func:`layer_inputs` for these entities, as they are now, differs from ``read``."""
    current = layer_inputs(
        db,
        db.get_vm(vm_name),
        None if workspace_name is None else db.get_workspace(workspace_name),
        None if agent_name is None else db.get_agent(agent_name),
    )
    require_unchanged(entity_kind, entity_name, read, current)


def require_session_unchanged(db: Database, name: str, read: SessionRow | None) -> None:
    """Refuse when the session row differs from the one the command read before it took its lock set."""
    require_unchanged("session", name, session_fields(read), session_fields(db.get_session(name)))


def require_console_row_unchanged(db: Database, read: ConsoleRow) -> None:
    """Refuse when the console row differs from ``read``, the one the command read before it took its lock set."""
    require_unchanged("console", read.name, console_row_fields(read), console_row_fields(db.get_console(read.name)))


def require_vm_unchanged(db: Database, admitted: VMRow) -> VMRow:
    """Check the admitted VM's fields and return the fresh row for any further guards."""
    current = db.get_vm(admitted.name)
    require_unchanged("vm", admitted.name, vm_fields(admitted), vm_fields(current))
    assert current is not None
    return current
