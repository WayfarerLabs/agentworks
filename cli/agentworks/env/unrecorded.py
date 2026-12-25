"""The upgrade fallback: a scope whose owner has no ``env`` record composes from its live declarations.

An instance that predates the record has none until its next apply, and an
empty table would strip its environment. Removed in 0.23.0, from which such a
scope must be applied before anything composes from it.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.env.applied import ScopeTable, planned_table
from agentworks.errors import ConfigError, NotFoundError

if TYPE_CHECKING:
    from agentworks.db import Database
    from agentworks.env.applied import DeclaresEnv
    from agentworks.env.record import EnvScope
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry


def unrecorded_table(
    db: Database,
    registry: Registry,
    scope: EnvScope,
    owner_name: str,
    template: str | None,
    *,
    tolerant_workspace: bool = False,
) -> ScopeTable:
    """``scope``'s live declaration: the template its owner selects, with the owner's stored overlay.

    A declaration that does not resolve raises, except a workspace's under
    ``tolerant_workspace``.
    """
    if scope == "workspace" and tolerant_workspace:
        return _tolerant_workspace_table(db, registry, owner_name, template)
    return replace(planned_table(_live_resolution(db, registry, scope, owner_name, template)), unrecorded=True)


def _live_resolution(
    db: Database, registry: Registry, scope: EnvScope, owner_name: str, template: str | None
) -> LayeredResolution[DeclaresEnv]:
    from agentworks.agents import templates as agents
    from agentworks.sessions import templates as sessions
    from agentworks.vms import admin_templates as admins
    from agentworks.vms import templates as vms
    from agentworks.workspaces import templates as workspaces

    match scope:
        case "vm":
            return vms.resolve_live_template_with_provenance(db, registry, owner_name, template)
        case "admin":
            return admins.resolve_live_template_with_provenance(db, registry, owner_name, template)
        case "workspace":
            return workspaces.resolve_live_template_with_provenance(db, registry, owner_name, template)
        case "agent":
            return agents.resolve_live_template_with_provenance(db, registry, owner_name, template)
        case "session":
            return sessions.resolve_live_template_with_provenance(db, registry, owner_name, template)


def _tolerant_workspace_table(db: Database, registry: Registry, name: str, template: str | None) -> ScopeTable:
    """A workspace's table when its binding may not resolve: its base template's alone, or else an empty one.

    A stored instance spec this release cannot use warns and leaves the base
    template's table.
    """
    from agentworks.instance_specs import ExplicitReplacementRequired, UnsupportedStoredOverlayError
    from agentworks.workspaces.templates import resolve_template_with_provenance

    try:
        return replace(planned_table(_live_resolution(db, registry, "workspace", name, template)), unrecorded=True)
    except ExplicitReplacementRequired as error:
        output.warn(
            f"{error}; using its base template for this environment." + (f"\n{error.hint}" if error.hint else "")
        )
    except UnsupportedStoredOverlayError:
        output.warn(
            f"Stored workspace instance spec for {name!r} requires a compatible or newer Agentworks release; "
            "using its base template for this environment."
        )
    except (ValueError, ConfigError, NotFoundError):
        return ScopeTable({}, unrecorded=True)
    try:
        return replace(planned_table(resolve_template_with_provenance(registry, template)), unrecorded=True)
    except (ValueError, ConfigError, NotFoundError):
        return ScopeTable({}, unrecorded=True)
