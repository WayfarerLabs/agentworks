"""The lock sets of agent operations, built from the rows a command read.

Each builder returns only the request. A command builds it at step 1,
probes it, and once it holds it rebuilds it from a fresh read and compares
the two (``recheck.require_request_unchanged``), so a workspace, session or
console that came or went in between refuses the command.

Adding an agent to a workspace's group can create the group, so every
operation that adds memberships holds those workspaces shared, which
refuses their deletion meanwhile; a workspace created after the set was
taken has its group joined but never created
(``grants.join_workspace_group``). Removing a membership tolerates a group
already gone, so agent delete names none.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.native_locks import LockRequest, account_entity, workspace_entity
from agentworks.native_locks.rows import (
    agent_account_entity,
    consoles_holding,
    session_entity_for,
    workspace_entity_for,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentworks.db import AgentRow, Database, SessionRow, VMRow


def agent_create_request(db: Database, vm: VMRow, name: str, *, grant_all: bool) -> LockRequest:
    """Creating agent ``name``: its account exclusive, and for a grant-all agent every workspace on the VM shared.

    The account is locked by the Linux user the agent will have, before it
    exists, so two creates of one name refuse each other. A workspace
    created meanwhile and this agent each read the other's row after
    writing their own, so at least one of them grants it.
    """
    from agentworks.agents.manager import derive_linux_user

    account = account_entity(vm.name, derive_linux_user(name))
    workspaces = tuple(workspace_entity_for(ws) for ws in db.list_workspaces(vm_name=vm.name)) if grant_all else ()
    return LockRequest(exclusive=(account,), shared=workspaces)


def agent_delete_request(db: Database, agent: AgentRow, sessions: Sequence[SessionRow]) -> LockRequest:
    """Deleting ``agent`` and ``sessions``: the account, the sessions and the consoles holding them, all exclusive."""
    return LockRequest(
        exclusive=(
            agent_account_entity(agent),
            *(session_entity_for(db, session) for session in sessions),
            *consoles_holding(db, sessions),
        )
    )


def agent_reinit_request(db: Database, agent: AgentRow) -> LockRequest:
    """Reinitializing ``agent``: its account exclusive, and each workspace whose membership it replays shared."""
    workspaces = tuple(workspace_entity(agent.vm_name, ws) for ws in db.list_granted_workspaces(agent.name))
    return LockRequest(exclusive=(agent_account_entity(agent),), shared=workspaces)


def grant_request(
    db: Database, vm: VMRow, agent: AgentRow, workspace_names: Sequence[str], *, every: bool
) -> LockRequest:
    """A grant or revoke: each named workspace shared, or with ``every`` each workspace on the VM; and the account.

    Each named workspace is locked by name, whether or not it exists. A
    named grant or revoke holds the account shared, even with no workspace,
    so an agent delete refuses it; two of them for one agent and workspace
    run together, and may leave a mismatch ``workspace repair`` fixes. With
    ``every`` the account is exclusive, since the grant-all flag it writes
    is the account's state and repair, which follows grant rows, cannot
    restore it.
    """
    account = agent_account_entity(agent)
    names = tuple(ws.name for ws in db.list_workspaces(vm_name=vm.name)) if every else tuple(workspace_names)
    workspaces = tuple(workspace_entity(vm.name, name) for name in names)
    if every:
        return LockRequest(exclusive=(account,), shared=workspaces)
    return LockRequest(shared=(account, *workspaces))
