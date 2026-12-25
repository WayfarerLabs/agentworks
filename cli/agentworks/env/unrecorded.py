"""The upgrade fallback: a scope whose owner has no ``env`` record composes from its live declarations.

An instance that predates the record has none until its next apply, and an
empty table would strip its environment. Removed in 0.23.0, from which such a
scope must be applied before anything composes from it
(:data:`UNRECORDED_ENV_REMOVAL`).
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.db import AgentRow, SessionRow, VMRow, WorkspaceRow
from agentworks.env.applied import ScopeTable, planned_table
from agentworks.errors import ConfigError, NotFoundError

if TYPE_CHECKING:
    from agentworks.db import Database
    from agentworks.env.applied import DeclaresEnv
    from agentworks.env.record import EnvScope
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry

UNRECORDED_ENV_REMOVAL = "0.23.0"
"""The release in which an owner with no ``env`` record stops composing."""


def unrecorded_table(
    db: Database,
    registry: Registry,
    scope: EnvScope,
    owner: VMRow | WorkspaceRow | AgentRow | SessionRow,
    *,
    tolerant_workspace: bool = False,
) -> ScopeTable:
    """``scope``'s live declaration: the template ``owner`` selects for it, with the owner's stored overlay.

    A declaration that does not resolve raises, except a workspace's under
    ``tolerant_workspace``.
    """
    resolution = (
        _tolerant_workspace_resolution(db, registry, owner)
        if tolerant_workspace and isinstance(owner, WorkspaceRow)
        else _live_resolution(db, registry, scope, owner)
    )
    table = ScopeTable({}) if resolution is None else planned_table(resolution)
    return replace(table, unrecorded=True)


def _live_resolution(
    db: Database, registry: Registry, scope: EnvScope, owner: VMRow | WorkspaceRow | AgentRow | SessionRow
) -> LayeredResolution[DeclaresEnv]:
    from agentworks.agents import templates as agents
    from agentworks.sessions import templates as sessions
    from agentworks.vms import admin_templates as admins
    from agentworks.vms import templates as vms
    from agentworks.workspaces import templates as workspaces

    match owner:
        case VMRow():
            if scope == "admin":
                return admins.resolve_live_template_with_provenance(db, registry, owner.name, owner.admin_template)
            return vms.resolve_live_template_with_provenance(db, registry, owner.name, owner.template)
        case WorkspaceRow():
            return workspaces.resolve_live_template_with_provenance(db, registry, owner.name, owner.template)
        case AgentRow():
            return agents.resolve_live_template_with_provenance(db, registry, owner.name, owner.template)
        case SessionRow():
            return sessions.resolve_live_template_with_provenance(db, registry, owner.name, owner.template)


def _tolerant_workspace_resolution(
    db: Database, registry: Registry, workspace: WorkspaceRow
) -> LayeredResolution[DeclaresEnv] | None:
    """A workspace's declaration as far as it resolves, or ``None`` when nothing does.

    A stored instance spec this release cannot use warns and leaves the base
    template.
    """
    from agentworks.instance_specs import UnsupportedStoredOverlayError
    from agentworks.workspaces.templates import resolve_template_with_provenance

    try:
        try:
            return _live_resolution(db, registry, "workspace", workspace)
        except UnsupportedStoredOverlayError as error:
            output.warn(
                f"{error}; using its base template for this environment." + (f"\n{error.hint}" if error.hint else "")
            )
            return resolve_template_with_provenance(registry, workspace.template)
    except (ValueError, ConfigError, NotFoundError):
        return None
