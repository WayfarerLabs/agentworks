"""Agent workspace grants and their on-VM Linux group counterpart.

The grant model has two halves that must not drift: the DB rows (the
explicit and implicit grants plus the agent row's grant_all flag) and
the VM's Linux group memberships (each workspace's recorded
linux_group). This module owns the commands that reconcile the two
(``agent grant-workspaces`` / ``agent revoke-workspaces`` and the
workspace-delete grant sweep), the group-membership primitives
other domains call when they create or unwind grant-bearing state
(session create's implicit grant, agent realization's grant-all pass,
agent delete's membership cleanup), and the grant-all materialization
pass every workspace-inserting path runs
(:func:`materialize_grant_all_agents`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks import output
from agentworks.agents.locks import grant_request
from agentworks.agents.manager import agent_scope
from agentworks.errors import AgentworksError, BusyStateError, NotFoundError, StateError, ValidationError
from agentworks.execution.requests import Command
from agentworks.naming import LINUX_GROUPNAME_MAX_LENGTH
from agentworks.native_locks import LockMode, probe_locks
from agentworks.native_locks.rows import workspace_entity_for
from agentworks.recheck import agent_fields, require_request_unchanged, require_unchanged, require_vm_unchanged
from agentworks.vms.manager import gated_vm_boundary, operation_log
from agentworks.workspaces.guest import add_existing_group_member, ensure_group, remove_group_member, user_exists

if TYPE_CHECKING:
    from agentworks.config import Config
    from agentworks.db import AgentRow, Database, VMRow, WorkspaceRow
    from agentworks.execution.access import VMAccess
    from agentworks.native_locks import NativeLockSet
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.vms.initializer.phase_a import OperationLog

WS_GROUP_PREFIX = "ws-"

# Derived FROM the prefix so a prefix change cannot reintroduce an over-limit
# Linux group. ``workspace_group`` builds ``ws-<name>``, which must fit the
# 32-char Linux group limit: 32 - len("ws-") = 29. The ceiling is imported from
# the config layer (never the reverse); config.validation depends on nothing in
# the agents package, so this cannot cycle.
MAX_WORKSPACE_NAME_LENGTH = LINUX_GROUPNAME_MAX_LENGTH - len(WS_GROUP_PREFIX)


def workspace_group(workspace_name: str) -> str:
    """Derive the Linux group name for a newly-created workspace: ws-<name>.

    Existing workspaces retain whatever group was stored in the database at
    their creation time (legacy workspaces use the older ws-- prefix).
    Always read workspace_row.linux_group for the canonical value; this
    helper is only used at workspace-create time.
    """
    return f"{WS_GROUP_PREFIX}{workspace_name}"


def grant_workspaces(
    db: Database,
    config: Config,
    *,
    agent_name: str,
    workspace_names: list[str],
    grant_all: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    """Grant an agent explicit access to workspaces.

    Orchestrated (``vms.manager.gated_vm_boundary``): the graph is the
    live VM alone, no env-chain targets register (this command
    composes no runtime env), the activation gate replaces this
    command's ``keep_active`` (opening BEFORE the preflight sweep; its
    just-in-time values seed the boundary resolver), and the
    held-active span covers the group-membership SSH work. The
    empty-request and unknown-agent validations stay pre-gate: they
    fail with zero prompts and zero VM starts. The lock set (each named
    workspace and the account, shared, or with ``grant_all`` every workspace
    on the VM shared and the account exclusive) is probed before the gate and taken after it and its
    secrets; the agent row, and with ``grant_all`` the VM's workspaces, are
    read again under it.
    """
    if not grant_all and not workspace_names:
        raise ValidationError(
            f"grant for '{agent_name}' needs at least one workspace name or workspace_names empty + grant_all=True",
            entity_kind="agent",
            entity_name=agent_name,
        )

    agent = db.get_agent(agent_name)
    if agent is None:
        raise NotFoundError(
            f"agent '{agent_name}' not found",
            entity_kind="agent",
            entity_name=agent_name,
        )

    vm = _require_vm(db, agent.vm_name)
    request = grant_request(db, vm, agent, workspace_names, every=grant_all)
    probe_locks(db.path, request)

    from agentworks.bootstrap import load_request_registry

    registry = load_request_registry(config, live_database=db)
    with (
        gated_vm_boundary(
            db,
            config,
            registry,
            vm,
            scope=agent_scope(db, vm.name, agent_name),
            interaction=interaction,
        ) as (vm_node, _resolver, _ctx),
        vm_node.locked(request) as held,
    ):
        # The body runs on the row the gate admitted, the one compared here.
        vm = vm_node.row
        _require_agent_unchanged(db, vm, agent)
        require_request_unchanged(
            "vm", vm.name, request, grant_request(db, vm, agent, workspace_names, every=grant_all)
        )
        if grant_all:
            db.update_agent_grant_all(agent_name, True)
            grant_every_workspace(db, config, vm, agent_name, agent.linux_user, held)
            output.result(f"Agent '{agent_name}' granted access to all workspaces")
            return

        granted = 0
        for ws_name in workspace_names:
            found_ws = db.get_workspace(ws_name)
            if found_ws is None:
                output.warn(f"workspace '{ws_name}' not found, skipping")
                continue
            add_to_workspace_group(vm, config, db, agent.linux_user, ws_name, logger=None)
            db.insert_agent_grant(agent_name, ws_name, "explicit")
            output.info(f"Granted: {ws_name}")
            granted += 1
        output.result(f"Agent '{agent_name}' granted access to {output.count(granted, 'workspace')}")


def revoke_workspaces(
    db: Database,
    config: Config,
    *,
    agent_name: str,
    workspace_names: list[str],
    revoke_all: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    """Revoke explicit workspace grants from an agent.

    Orchestrated (``vms.manager.gated_vm_boundary``), mirroring
    :func:`grant_workspaces`: live-VM graph, no env-chain targets, the
    gate open before the preflight sweep, the held-active span
    covering the group-membership SSH work, the empty-request /
    unknown-agent validations pre-gate, and the same lock set, taken
    after the gate: ``revoke_all`` holds every workspace on the VM, not
    only the granted ones.
    """
    if not revoke_all and not workspace_names:
        raise ValidationError(
            f"revoke for '{agent_name}' needs at least one workspace name or workspace_names empty + revoke_all=True",
            entity_kind="agent",
            entity_name=agent_name,
        )

    agent = db.get_agent(agent_name)
    if agent is None:
        raise NotFoundError(
            f"agent '{agent_name}' not found",
            entity_kind="agent",
            entity_name=agent_name,
        )

    vm = _require_vm(db, agent.vm_name)
    request = grant_request(db, vm, agent, workspace_names, every=revoke_all)
    probe_locks(db.path, request)

    from agentworks.bootstrap import load_request_registry

    registry = load_request_registry(config, live_database=db)
    with (
        gated_vm_boundary(
            db,
            config,
            registry,
            vm,
            scope=agent_scope(db, vm.name, agent_name),
            interaction=interaction,
        ) as (vm_node, _resolver, _ctx),
        vm_node.locked(request),
        operation_log(vm.name, "agent-revoke") as log,
    ):
        # The body runs on the row the gate admitted, the one compared here.
        vm = vm_node.row
        _require_agent_unchanged(db, vm, agent)
        require_request_unchanged(
            "vm", vm.name, request, grant_request(db, vm, agent, workspace_names, every=revoke_all)
        )

        def remove_membership(ws_name: str) -> None:
            """Remove the agent from ``ws_name``'s group, before its last grant row there goes."""
            try:
                remove_from_workspace_group(vm, config, db, agent.linux_user, ws_name, logger=log)
            except AgentworksError as error:
                error.add_hint(
                    f"The grant on '{ws_name}' was kept; run the same 'agw agent revoke-workspaces' command again."
                )
                raise

        if revoke_all:
            # The flag is cleared, and committed, BEFORE the granted
            # workspaces are listed: a workspace create's grant-all pass
            # beside this revoke reads the flag in the transaction that
            # inserts its row, so either it sees the flag cleared and grants
            # nothing, or its row is in the list below and is revoked.
            # The list is taken BEFORE deleting any rows. Taking it
            # afterwards missed explicitly-granted-only workspaces (their
            # rows were already gone, so they never reached the
            # group-removal branch and the on-VM group membership survived
            # the revoke; issue #189).
            db.update_agent_grant_all(agent_name, False)
            granted = db.list_granted_workspaces(agent_name)
            # Where the explicit grant is the last one, the membership goes
            # before the row, so a failed removal keeps the row to retry from.
            remaining_implicit: list[str] = []
            for ws_name in granted:
                if holds_other_grant(db, agent_name, ws_name, grant_type="explicit"):
                    remaining_implicit.append(ws_name)
                else:
                    remove_membership(ws_name)
                db.delete_agent_grant(agent_name, ws_name, "explicit")
            output.result(f"All explicit grants revoked for agent '{agent_name}'")
            if remaining_implicit:
                output.warn(f"agent still has implicit access via sessions to: {', '.join(remaining_implicit)}")
            return

        for ws_name in workspace_names:
            if holds_other_grant(db, agent_name, ws_name, grant_type="explicit"):
                db.delete_agent_grant(agent_name, ws_name, "explicit")
                output.info(f"Revoked: {ws_name} (still has implicit access via sessions)")
            else:
                remove_membership(ws_name)
                db.delete_agent_grant(agent_name, ws_name, "explicit")
                output.info(f"Revoked: {ws_name}")
        output.result(f"Revoked {output.count(len(workspace_names), 'workspace grant')} from agent '{agent_name}'")


def revoke_workspace_grants(
    db: Database,
    config: Config,
    ws_name: str,
    vm: VMRow,
) -> None:
    """Remove all agent grants for a workspace (called during workspace deletion).

    Agents are VM-scoped and not deleted with workspaces. Only their grants
    and group memberships for this workspace are removed.
    """
    # Find agents that have grants for this workspace
    # We need to remove group membership for each
    with operation_log(vm.name, "workspace-delete-grants") as log:
        for agent in db.list_agents(vm_name=vm.name):
            if db.has_any_grant(agent.name, ws_name):
                remove_from_workspace_group(vm, config, db, agent.linux_user, ws_name, logger=log)


# -- Group-membership primitives -------------------------------------------


def _resolve_ws_group(db: Database, workspace_name: str) -> str:
    """Look up the Linux group stored for a workspace.

    Callers must use the recorded group rather than re-deriving it, so
    legacy workspaces (with the older ws-- prefix on their on-VM group)
    keep working after the prefix change.
    """
    ws = db.get_workspace(workspace_name)
    if ws is None:
        raise NotFoundError(
            f"workspace '{workspace_name}' not found",
            entity_kind="workspace",
            entity_name=workspace_name,
        )
    return ws.linux_group


def add_to_workspace_group(
    vm: VMRow,
    config: Config,
    db: Database,
    linux_user: str,
    workspace_name: str,
    *,
    logger: OperationLog | None = None,
) -> None:
    """Add an agent user to a workspace's Linux group, as root on the admin's access."""
    from agentworks.workspaces.backends.vm import admin_access

    admin = admin_access(vm, config, logger)
    ws_grp = _resolve_ws_group(db, workspace_name)
    admin.run(ensure_group(ws_grp), check=True)
    admin.run(Command(("usermod", "-aG", ws_grp, linux_user), elevated=True), check=True)


def remove_from_workspace_group(
    vm: VMRow,
    config: Config,
    db: Database,
    linux_user: str,
    workspace_name: str,
    *,
    logger: OperationLog | None = None,
) -> None:
    """Remove an agent user from a workspace's Linux group, as root on the admin's access.

    A user who is not a member, or whose account or group is gone, counts as
    removed; any other failure raises its typed error
    (:func:`~agentworks.workspaces.guest.remove_group_member`). A caller that
    drops the agent's last grant on the workspace calls this first and deletes
    the grant row only once it returns, so a failure leaves the row for a
    rerun to retry from.
    """
    from agentworks.workspaces.backends.vm import admin_access

    admin = admin_access(vm, config, logger)
    remove_group_member(admin, linux_user, _resolve_ws_group(db, workspace_name))


def holds_other_grant(
    db: Database, agent_name: str, workspace_name: str, *, grant_type: str, session_name: str | None = None
) -> bool:
    """Whether the agent keeps a grant on the workspace besides the named one.

    The named grant is the ``(grant_type, session_name)`` row a caller is about
    to delete; whether it exists does not matter. ``False`` means deleting it
    drops the agent's last grant there, so the caller removes the membership
    first.
    """
    return any(
        (grant.grant_type, grant.session_name) != (grant_type, session_name)
        for grant in db.list_agent_grants(agent_name)
        if grant.workspace_name == workspace_name
    )


# -- Grant-all materialization ---------------------------------------------


def grant_every_workspace(
    db: Database, config: Config, vm: VMRow, agent_name: str, linux_user: str, held: NativeLockSet
) -> None:
    """Grant a grant-all agent every workspace on ``vm`` as it is now, skipping one deleted meanwhile.

    The caller holds ``held``, with the agent's account exclusive, and has
    already written the agent's row or its grant-all flag; the workspaces are
    read only now, so a workspace create beside it, which writes its row
    before it reads the grant-all agents, is granted by this pass or by that
    create. A workspace this read finds but ``held`` does not hold can be
    deleted at any moment, so its group is joined but never created
    (:func:`join_workspace_group`) and a group already gone skips it. Each
    grant row is written in its own transaction, and only while that
    workspace's row is still on ``vm`` with the group that was joined, so a
    grant never binds a replacement of the same name on another VM; a
    replacement on ``vm`` is due the grant anyway, as this agent is
    grant-all there. A membership that outlives a skipped row belongs to a
    group the workspace's delete removes. A database that stays busy raises
    ``BusyStateError``.
    """
    from agentworks.workspaces.backends.vm import admin_access

    admin = admin_access(vm, config, None)
    for ws in db.list_workspaces(vm_name=vm.name):
        if not join_workspace_group(admin, held, ws, agent_name, linux_user):
            output.detail(f"Skipped workspace '{ws.name}': its group is gone, so it is being deleted")
            continue
        with db.transaction():
            current = db.get_workspace(ws.name)
            found = None if current is None else (current.vm_name, current.linux_group)
            same_workspace = found == (vm.name, ws.linux_group)
            if same_workspace:
                db.insert_agent_grant(agent_name, ws.name, "explicit")
        if not same_workspace:
            output.detail(f"Skipped workspace '{ws.name}': deleted while it was being granted")


def join_workspace_group(
    admin: VMAccess, held: NativeLockSet, workspace: WorkspaceRow, agent_name: str, linux_user: str
) -> bool:
    """Add agent ``agent_name``'s ``linux_user`` to ``workspace``'s group, creating it only while ``held`` holds it.

    A workspace the caller's set holds cannot be deleted meanwhile, so its
    group is ensured first (``groupadd -f``), which also restores one lost
    on the VM. One the set does not hold can be deleted at any moment, and
    creating its group then would leave a group no workspace owns, which a
    later workspace of that name would inherit; its group is only joined,
    and ``False`` reports it absent, with nothing changed. A missing Linux
    user raises ``StateError``: the caller holds the agent's account, so the
    user is not coming back on its own.
    """
    covered = held.covers(workspace_entity_for(workspace), LockMode.SHARED)
    if covered:
        admin.run(ensure_group(workspace.linux_group), check=True)
    if add_existing_group_member(admin, linux_user, workspace.linux_group):
        return True
    # With the group just ensured, only the user can be missing; otherwise ask.
    if covered or not user_exists(admin, linux_user):
        raise StateError(
            f"agent '{agent_name}' has no Linux user '{linux_user}' on VM '{admin.vm_name}'",
            entity_kind="agent",
            entity_name=agent_name,
            hint=f"Recreate the agent's account with 'agw agent reinit {agent_name}'.",
        )
    return False


def materialize_grant_all_agents(
    db: Database,
    config: Config,
    vm: VMRow,
    workspace_name: str,
    *,
    logger: OperationLog | None = None,
) -> None:
    """Materialize every grant_all agent on ``vm`` onto the just-created
    workspace ``workspace_name``: one explicit grant row plus the on-VM
    group membership per agent.

    Every path that inserts a workspace row must run this pass, so the
    invariant holds that a grant_all agent has a grant row for every
    workspace on its VM (issue #321). Agent reinit's reconcile (#280)
    replays ON-VM state from the recorded rows, so grant_all agents would
    silently lack access to a workspace this pass skipped, and even a
    reinit could not restore it.

    Best-effort: the workspace itself was already created and inserted by
    the caller, so a per-agent failure (DB error, SSH hiccup) does not
    abort the whole command. Failures surface as warnings with accurate
    counts so the user can re-grant manually with
    'agent grant-workspaces'.

    The DB grant is inserted BEFORE the on-VM group add. If the order
    were reversed and the DB write failed after the group add, the agent
    would have VM-side membership with no DB grant backing it (a silent
    authorization drift). With this ordering, a group-add failure can be
    cleanly compensated by deleting the just-inserted grant row.

    The pass holds no agent's account, so the agents it lists can change
    before their grants land. Each row is inserted in a transaction that
    first reads the agent again and requires it still grant-all on ``vm``
    (``_insert_grant_if_grant_all``), so a concurrent ``revoke --all``, which
    clears the flag before it lists the agent's grants, or an agent delete
    and recreate of the same name, never leaves a grant the agent is no
    longer due. The caller holds the workspace exclusive, so its row and
    group stay put. An agent whose read the busy database refused is
    reported apart from the failures, since whether it is still due the
    grant is unknown.
    """
    grant_all_agents = db.list_agents_on_vm_with_grant_all(vm.name)
    if not grant_all_agents:
        return
    added = 0
    failed: list[str] = []
    undecided: list[str] = []
    for candidate in grant_all_agents:
        try:
            inserted = _insert_grant_if_grant_all(db, vm, candidate.name, workspace_name)
        except KeyboardInterrupt:
            # Not reverted: the transaction either rolled back, or committed a
            # grant the agent was just read to be due, whose missing
            # membership 'workspace repair' adds.
            output.warn(
                f"Cancelled while inserting grant for agent '{candidate.name}' on workspace '{workspace_name}'. "
                "The grant may have been recorded without its group membership; "
                f"run 'agw workspace repair {workspace_name}' to add it."
            )
            raise
        except BusyStateError:
            # Whether the agent is still grant-all was never read, so it is
            # not reported as due a grant.
            undecided.append(candidate.name)
            continue
        except Exception as e:
            failed.append(candidate.name)
            output.warn(f"Failed to insert grant for agent '{candidate.name}' on workspace '{workspace_name}': {e}")
            continue
        if inserted is None:
            output.detail(f"Skipped agent '{candidate.name}': no longer a grant-all agent on VM '{vm.name}'")
            continue
        agent, row_id = inserted
        try:
            add_to_workspace_group(vm, config, db, agent.linux_user, workspace_name, logger=logger)
            added += 1
        except KeyboardInterrupt:
            # KI is a BaseException and slips past `except Exception`,
            # so it needs its own branch. Without this, Ctrl-C during
            # the SSH call would leave a committed grant row with no
            # VM-side group membership (silent authorization drift).
            output.warn(
                f"Cancelled while adding agent '{agent.name}' to workspace "
                f"'{workspace_name}' group. Reverting just-inserted DB grant."
            )
            _revert_grant_on_failure(db, row_id, agent.name, workspace_name)
            raise
        except Exception as e:
            failed.append(agent.name)
            output.warn(
                f"Failed to add agent '{agent.name}' to workspace '{workspace_name}' "
                f"group: {e}. Reverting DB grant to keep state consistent."
            )
            _revert_grant_on_failure(db, row_id, agent.name, workspace_name)
    if added:
        output.detail(f"Added {added} grant-all agent(s) to workspace")
    if failed:
        output.warn(
            f"Grant-all agents not added: {', '.join(failed)}. "
            f"Re-grant manually with 'agent grant-workspaces <name> {workspace_name}'."
        )
    if undecided:
        output.warn(
            f"Grant-all agents not checked, as the state database stayed busy: {', '.join(undecided)}. "
            f"Any of them still granted all workspaces needs 'agent grant-workspaces <name> {workspace_name}'."
        )


def _insert_grant_if_grant_all(
    db: Database, vm: VMRow, agent_name: str, workspace_name: str
) -> tuple[AgentRow, int | None] | None:
    """Insert ``agent_name``'s explicit grant on ``workspace_name`` if the agent is still grant-all on ``vm``.

    The agent is read again and the row inserted in one transaction. Returns
    the agent's row as read there, whose Linux user the membership then
    uses, with the inserted row's id, or ``None`` with nothing written when
    the agent is gone, recreated without the flag or on another VM, or had
    the flag cleared. A failure rolls the transaction back, so it never
    leaves the database write-locked.
    """
    with db.transaction():
        agent = db.get_agent(agent_name)
        if agent is None or not agent.grant_all or agent.vm_name != vm.name:
            return None
        return agent, db.insert_agent_grant(agent_name, workspace_name, "explicit")


def _revert_grant_on_failure(db: Database, row_id: int | None, agent_name: str, ws_name: str) -> None:
    """Best-effort: drop the grant row this pass inserted after the on-VM group add failed (or was cancelled).

    Only that row goes, by its id and while it still records this grant:
    an agent create or ``grant --all`` beside this pass can have recorded
    the same relationship in a row of its own, with its membership, and
    that grant stands. A ``row_id`` of ``None``, an insert ``INSERT OR
    IGNORE`` ignored, leaves nothing of this pass's to revert. Used by
    :func:`materialize_grant_all_agents` to keep DB and VM authorization
    aligned. A failure to revert is logged but does not raise, so it never
    masks the caller's original exception (or KeyboardInterrupt).
    """
    if row_id is None:
        return
    try:
        with db.transaction():
            db.delete_explicit_agent_grant_row(row_id, agent_name, ws_name)
    except Exception as revert_err:
        output.warn(
            f"Could not revert grant for '{agent_name}' on workspace '{ws_name}': "
            f"{revert_err}. DB has a grant row with no VM-side group membership; "
            f"'agw workspace repair {ws_name}' adds the membership, or revoke the grant explicitly."
        )


# -- Helpers ---------------------------------------------------------------


def _require_agent_unchanged(db: Database, admitted: VMRow, agent: AgentRow) -> None:
    """Under the set: the VM the gate admitted and the agent read before it are still the same."""
    require_vm_unchanged(db, admitted)
    require_unchanged("agent", agent.name, agent_fields(agent), agent_fields(db.get_agent(agent.name)))


def _require_vm(db: Database, vm_name: str) -> VMRow:
    vm = db.get_vm(vm_name)
    if vm is None:
        raise NotFoundError(
            f"VM '{vm_name}' not found",
            entity_kind="vm",
            entity_name=vm_name,
        )
    return vm
