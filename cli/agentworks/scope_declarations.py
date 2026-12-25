"""Each scope's current declaration, resolved as the verb that applies it resolves it.

Reporting compares these with what each scope last applied. Resolving one
reads the registry and the stored instance spec: it resolves no secret,
captures no source and connects to nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Protocol

from agentworks.errors import AgentworksError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from agentworks.db import AgentRow, Database, VMRow, WorkspaceRow
    from agentworks.declared_files.entry import FileEntry
    from agentworks.env.entry import EnvEntry
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry

type OwnedScope = Literal["vm", "admin", "workspace", "agent"]
"""A scope whose owner's create, reinit or repair applies it; a session's launch applies its own."""


class DeclaresScope(Protocol):
    """What a VM, admin, workspace or agent template declares to be applied."""

    @property
    def env(self) -> Mapping[str, EnvEntry]: ...

    @property
    def files(self) -> Mapping[str, FileEntry]: ...


type ScopeDeclaration = LayeredResolution[DeclaresScope] | None
"""One scope's declaration with its layers, or ``None`` when it does not resolve."""


def scope_declarations(
    db: Database,
    registry: Registry,
    vm: VMRow,
    *,
    workspace: WorkspaceRow | None = None,
    agent: AgentRow | None = None,
    admin: bool = False,
) -> dict[OwnedScope, ScopeDeclaration]:
    """The current declaration of the VM's scope and of each other scope named.

    A workspace's comes from strict selection, as its repair's does: falling
    back to its instance spec alone would show everything its missing template
    declared as removed.
    """
    from agentworks.agents import templates as agents
    from agentworks.vms import admin_templates as admins
    from agentworks.vms import templates as vms
    from agentworks.workspaces.templates import resolve_strict_template_with_provenance

    def declared(resolve: Callable[[], LayeredResolution[DeclaresScope]]) -> ScopeDeclaration:
        try:
            return resolve()
        except AgentworksError:
            return None

    found: dict[OwnedScope, ScopeDeclaration] = {
        "vm": declared(lambda: vms.resolve_live_template_with_provenance(db, registry, vm.name, vm.template))
    }
    if admin:
        found["admin"] = declared(
            lambda: admins.resolve_live_template_with_provenance(db, registry, vm.name, vm.admin_template)
        )
    if workspace is not None:
        found["workspace"] = declared(
            lambda: resolve_strict_template_with_provenance(db, registry, workspace.name, workspace.template)
        )
    if agent is not None:
        found["agent"] = declared(
            lambda: agents.resolve_live_template_with_provenance(db, registry, agent.name, agent.template)
        )
    return found
