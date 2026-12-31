"""Shared constants, scopes, and row-lookup guards for the agents manager.

Backing module for the ``agentworks.agents.manager`` package: the small
cross-cutting pieces ``lifecycle``, ``inspect``, and ``access`` all
depend on (the ``AGENT_PREFIX`` / ``MAX_GRANTS_DISPLAY`` constants, the
AGENT-level operation scope, the direct-shell/exec env-scope
resolution, and the ``_require_*`` row-lookup guards). Nothing here is
orchestrated; it is plain data shaping and DB lookups shared across the
package.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.errors import (
    AuthorizationError,
    NotFoundError,
    ValidationError,
)

# Importing the Linux username ceiling from the config layer (never the
# reverse) keeps the dependency direction safe: config.validation depends on
# nothing in the agents package, so this cannot cycle. It backs the derived
# MAX_AGENT_NAME_LENGTH co-located with AGENT_PREFIX below.
from agentworks.naming import LINUX_USERNAME_MAX_LENGTH

if TYPE_CHECKING:
    from agentworks.capabilities.base import OperationScope
    from agentworks.db import AgentRow, Database, VMRow, WorkspaceRow
    from agentworks.env.applied import EnvScopes
    from agentworks.resources import Registry

AGENT_PREFIX = "agt-"

# Derived FROM the prefix so a prefix change cannot reintroduce an over-limit
# Linux username. ``derive_linux_user`` builds ``agt-<name>`` and ``useradd -U``
# creates a same-named group, so the derived string must fit the 32-char Linux
# username/group limit: 32 - len("agt-") = 28.
MAX_AGENT_NAME_LENGTH = LINUX_USERNAME_MAX_LENGTH - len(AGENT_PREFIX)

MAX_GRANTS_DISPLAY = 60


def agent_scope(db: Database, vm_name: str, agent_name: str) -> OperationScope:
    """The agent commands' shared AGENT-level operation scope (public:
    ``agents.grants`` shares it): the operation is about the agent (on
    its VM), even though the composed graph is the live VM alone; pass
    the level of the entity the command is ABOUT, not of what it
    walks. The AGENT level's field rules (required vm + agent;
    forbidden workspace, session: agents are VM-scoped, a workspace
    relationship is a grant, never identity) are enforced by the
    scope's own constructor."""
    from agentworks.capabilities.base import OperationScope, ScopeLevel
    from agentworks.db import SYSTEM_SLUG_KEY

    return OperationScope(
        level=ScopeLevel.AGENT,
        system_slug=db.get_setting(SYSTEM_SLUG_KEY) or None,
        vm=vm_name,
        agent=agent_name,
    )


def agent_has_sessions(db: Database, name: str) -> bool:
    """Whether any session still runs under this agent.

    ``list_sessions(agent_name=...)`` matches the agent_name column directly
    and excludes admin sessions, which is exactly the set that keeps an agent
    alive. It reads live DB state, so a caller that wants the count AFTER a
    session row is removed must call it once the delete has committed.
    """
    return bool(db.list_sessions(agent_name=name))


def agent_has_grants(db: Database, name: str) -> bool:
    """Whether the agent holds any standing workspace grant.

    Standing grant intent takes two forms, both of which count:

    - The persisted ``grant_all`` flag on the agent row ("may access every
      workspace"). This is the strongest form and can hold with ZERO
      explicit rows (``grant_all`` only materializes explicit rows for
      workspaces that exist at grant time, and those rows cascade away when
      a workspace is deleted), so it must be read directly from the agent
      row, never inferred from the grant table.
    - An explicit grant row in ``agent_workspace_grants``.

    Implicit grants are tied to individual sessions (removed as those
    sessions are deleted), so they deliberately do not count here.
    """
    agent = db.get_agent(name)
    if agent is not None and agent.grant_all:
        return True
    return any(has_explicit for (_ws, has_explicit, _implicit) in db.list_granted_workspaces_with_types(name))


def agent_is_unused(db: Database, name: str) -> bool:
    """Whether the agent has neither sessions nor standing workspace grants.

    This public predicate composes :func:`agent_has_sessions` and
    :func:`agent_has_grants` into the complete live-state definition of an
    unused agent.
    """
    return not agent_has_sessions(db, name) and not agent_has_grants(db, name)


def derive_linux_user(agent_name: str) -> str:
    """Derive the Linux username for a newly-created agent: agt-<name>.

    Existing agents retain whatever username was stored in the database at
    their creation time (older agents use the legacy agt-- prefix). Always
    read agent_row.linux_user for the canonical value; this helper is only
    used at agent-create time.
    """
    return f"{AGENT_PREFIX}{agent_name}"


def _resolve_agent_direct_env_scopes(
    db: Database,
    registry: Registry,
    vm: VMRow,
    agent: AgentRow,
    *,
    ws: WorkspaceRow | None = None,
) -> EnvScopes:
    """The applied env scopes ``agent shell`` / ``agent exec`` compose: the VM, the agent and ``ws`` if given.

    As a composition root it also warns once per request for each composed
    scope with declared changes it has not applied, then validates the
    scopes' plaintext against the command's context, before any secret
    resolves. The warning comes first since applying those changes may be what
    corrects an invalid value.
    """
    from agentworks.env.applied import applied_scopes
    from agentworks.interpolation import context_values
    from agentworks.pending_changes import warn_if_pending

    scopes = applied_scopes(db, registry, vm, workspace=ws, agent=agent)
    warn_if_pending(db, registry, vm, workspace=ws, agent=agent)
    scopes.target(label=f"agent={agent.name}").validate_context(
        context_values(
            vm_name=vm.name,
            user=agent.linux_user,
            agent_name=agent.name,
            workspace_name=ws.name if ws else None,
            workspace_dir=ws.workspace_path if ws else None,
        ),
    )
    return scopes


def _resolve_workspace_for_agent(
    db: Database,
    vm: VMRow,
    agent: AgentRow,
    workspace_name: str | None,
) -> WorkspaceRow | None:
    """Resolve a ``--workspace`` flag for ``agent shell`` / ``agent exec``.

    Returns ``None`` when ``workspace_name`` is ``None``. Otherwise loads
    the workspace and validates (in order) that it exists, belongs to the
    agent's VM, and the agent has access. All failures surface as clean
    typed errors before any SSH work.
    """
    if workspace_name is None:
        return None
    ws = db.get_workspace(workspace_name)
    if ws is None:
        raise NotFoundError(
            f"workspace '{workspace_name}' not found",
            entity_kind="workspace",
            entity_name=workspace_name,
        )
    if ws.vm_name != vm.name:
        raise ValidationError(
            f"workspace '{workspace_name}' belongs to VM '{ws.vm_name}', not '{vm.name}'",
            entity_kind="workspace",
            entity_name=workspace_name,
        )
    if not db.has_any_grant(agent.name, workspace_name):
        raise AuthorizationError(
            f"agent '{agent.name}' does not have access to workspace '{workspace_name}'",
            entity_kind="agent",
            entity_name=agent.name,
            hint=f"Run 'agent grant-workspaces {agent.name} {workspace_name}' to grant access.",
        )
    return ws


def _require_vm(db: Database, vm_name: str) -> VMRow:
    vm = db.get_vm(vm_name)
    if vm is None:
        raise NotFoundError(
            f"VM '{vm_name}' not found",
            entity_kind="vm",
            entity_name=vm_name,
        )
    return vm


def _require_workspace(db: Database, workspace_name: str) -> WorkspaceRow:
    ws = db.get_workspace(workspace_name)
    if ws is None:
        raise NotFoundError(
            f"workspace '{workspace_name}' not found",
            entity_kind="workspace",
            entity_name=workspace_name,
        )
    return ws


def _require_vm_for_workspace(db: Database, ws: WorkspaceRow) -> VMRow:
    vm = db.get_vm(ws.vm_name)
    if vm is None:
        raise NotFoundError(
            f"VM '{ws.vm_name}' not found",
            entity_kind="vm",
            entity_name=ws.vm_name,
        )
    return vm
