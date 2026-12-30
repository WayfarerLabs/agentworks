"""The warning a command gives when a scope it composes has declared changes that scope has not applied.

It covers every kind a scope applies, ``env`` and ``files`` alike, from one
resolution of each scope's declaration. It resolves no secret and connects to
nothing, so a command gives it before it resolves its secrets.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks import output
from agentworks.applied_set import warn_pending
from agentworks.declared_files.inspection import pending_files
from agentworks.env.inspection import pending_env
from agentworks.scope_declarations import scope_declarations

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.applied_set import ProvisionedScope
    from agentworks.db import AgentRow, Database, VMRow, WorkspaceRow
    from agentworks.declared_files.inspection import FilesOwnerKind
    from agentworks.resources.registry import Registry
    from agentworks.scope_declarations import DeclaresScope


def warn_if_pending(
    db: Database,
    registry: Registry,
    vm: VMRow,
    *,
    workspace: WorkspaceRow | None = None,
    agent: AgentRow | None = None,
    admin: bool = False,
) -> None:
    """Warn once per request for each composed scope and kind whose declarations differ from its record.

    ``vm`` and each row given are the scopes the command composes without
    applying them. A declaration that does not resolve or activates a feature
    that cannot be bound, or a record that does not decode, draws no warning,
    since describe reports it. A batch worker
    stays silent, since its coordinator composes the same scopes.
    """
    if output.in_worker():
        return
    declared = {
        scope: resolution.value
        for scope, resolution in scope_declarations(
            db, registry, vm, workspace=workspace, agent=agent, admin=admin
        ).items()
        if resolution is not None
    }

    def warn(owner_kind: FilesOwnerKind, owner_name: str, *scopes: ProvisionedScope) -> None:
        _warn_owner(
            db, registry, owner_kind, owner_name, {scope: declared[scope] for scope in scopes if scope in declared}
        )

    warn("vm", vm.name, "vm", "admin")
    if workspace is not None:
        warn("workspace", workspace.name, "workspace")
    if agent is not None:
        warn("agent", agent.name, "agent")


def _warn_owner(
    db: Database,
    registry: Registry,
    owner_kind: FilesOwnerKind,
    owner_name: str,
    declared: Mapping[ProvisionedScope, DeclaresScope],
) -> None:
    kinds = {
        "env": pending_env(db, owner_kind, owner_name, {scope: value.env for scope, value in declared.items()}),
        "files": pending_files(db, registry, owner_kind, owner_name, declared),
    }
    for scope in declared:
        for kind, comparisons in kinds.items():
            if (changes := comparisons.get(scope)) is not None:
                warn_pending(kind, owner_kind, owner_name, scope, changes)
