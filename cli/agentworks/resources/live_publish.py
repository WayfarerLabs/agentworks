"""Publish typed database-backed live resources into a mutable Registry."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, cast

from agentworks.resources.live import LiveResource
from agentworks.resources.reference import ResourceReference

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from typing import NoReturn

    from agentworks.agents.template import AgentTemplate
    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry
    from agentworks.sessions.template import SessionTemplate
    from agentworks.sessions.templates import ResolvedSessionTemplate
    from agentworks.vms.admin import AdminConfig
    from agentworks.vms.templates import ResolvedVMTemplate
    from agentworks.workspaces.template import WorkspaceTemplate
    from agentworks.workspaces.templates import ResolvedTemplate as ResolvedWorkspaceTemplate


def _selected(
    source: tuple[str, str],
    kind: str,
    name: str,
    usage: str,
) -> ResourceReference:
    return ResourceReference(name=name, kind=kind, usage=usage, source=source)


def _targets(references: tuple[ResourceReference, ...]) -> tuple[tuple[str, str], ...]:
    return tuple(dict.fromkeys((ref.kind, ref.name) for ref in references))


def _raise_malformed_database(error: BaseException) -> NoReturn:
    from agentworks.errors import StateError

    raise StateError(
        "state database is unavailable or malformed",
        entity_kind="database",
        hint="Restore a valid state database backup before retrying.",
    ) from error


def _read_database[T](read: Callable[[], T]) -> T:
    """Run one persisted read, translating only its malformed-data failures."""
    from agentworks.db import DatabaseDriverError

    try:
        return read()
    except (DatabaseDriverError, IndexError, RecursionError, TypeError, ValueError) as error:
        _raise_malformed_database(error)


class _ReplacementRequired:
    """Marks a stored instance layer that needs an explicit replacement (``ExplicitReplacementRequired``)."""


_REPLACEMENT_REQUIRED = _ReplacementRequired()


def _stored_layer[T](read: Callable[[], T]) -> T | _ReplacementRequired:
    """Read an owner's stored instance layer, or mark it as one that needs an explicit replacement.

    Such an owner is published identity-only, its selection and owner edges
    without layer references, so one unusable record never takes down the
    registry every other command loads. A command acting on that owner
    decodes the record itself and refuses with its value-free repair hint.
    """
    from agentworks.instance_specs import ExplicitReplacementRequired

    try:
        return _read_database(read)
    except ExplicitReplacementRequired:
        return _REPLACEMENT_REQUIRED


def _is_published(registry: Registry, kind: str, name: str) -> bool:
    try:
        registry.lookup(kind, name)
    except KeyError:
        return False
    return True


def _published_name(registry: Registry, kind: str, name: str) -> str | None:
    """Retain a durable selector only while its target is published."""
    return name if _is_published(registry, kind, name) else None


def _published_live(registry: Registry, kind: str, name: str | None) -> LiveResource | None:
    if name is None:
        return None
    try:
        resource = registry.lookup(kind, name)
    except KeyError:
        return None
    return resource if isinstance(resource, LiveResource) else None


def _outbound_target(resource: LiveResource | None, kind: str) -> str | None:
    if resource is None:
        return None
    return next((ref.name for ref in resource.outbound if ref.kind == kind), None)


def project_agent_live_resource(
    *,
    name: str,
    vm_name: str | None,
    template_name: str | None,
    layered: LayeredResolution[ResolvedAgentTemplate] | None,
) -> LiveResource:
    """Project one agent from its identity and typed effective declaration."""
    from agentworks.agents.template import effective_references
    from agentworks.capabilities.activations import validate_activations
    from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_ACTIVATIONS

    source = ("agent", name)

    if layered is not None:
        validate_activations(
            layered.value.harness_integrations,
            field=HARNESS_INTEGRATION_ACTIVATIONS,
            facet="user",
            source=source,
            provenance=layered.provenance,
        )
    desired = (
        *(
            ()
            if template_name is None
            else (_selected(source, "agent-template", template_name, "the selected agent template"),)
        ),
        *(() if layered is None else effective_references(layered.value, source, layered.provenance)),
    )
    owner = () if vm_name is None else (_selected(source, "vm", vm_name, "the owning VM"),)
    return LiveResource(*source, (*owner, *desired), environment_targets=_targets(desired))


def project_workspace_live_resource(
    *,
    name: str,
    vm_name: str | None,
    template_name: str | None,
    layered: LayeredResolution[ResolvedWorkspaceTemplate] | None,
) -> LiveResource:
    """Project one workspace from its identity and typed effective declaration."""
    from agentworks.capabilities.activations import validate_activations
    from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_ACTIVATIONS
    from agentworks.workspaces.template import effective_references

    source = ("workspace", name)

    if layered is not None:
        validate_activations(
            layered.value.harness_integrations,
            field=HARNESS_INTEGRATION_ACTIVATIONS,
            facet="workspace",
            source=source,
            provenance=layered.provenance,
        )
    desired = (
        *(
            ()
            if template_name is None
            else (_selected(source, "workspace-template", template_name, "the selected workspace template"),)
        ),
        *(() if layered is None else effective_references(layered.value, source, layered.provenance)),
    )
    owner = () if vm_name is None else (_selected(source, "vm", vm_name, "the owning VM"),)
    return LiveResource(*source, (*owner, *desired), environment_targets=_targets(desired))


def project_session_live_resource(
    *,
    name: str,
    workspace_name: str | None,
    agent_name: str | None,
    template_name: str | None,
    layered: LayeredResolution[ResolvedSessionTemplate] | None,
) -> LiveResource:
    """Project one session from its identity and typed effective declaration."""
    from agentworks.sessions.template import effective_references, validate_effective_harness

    source = ("session", name)
    owner_refs = (
        *(() if workspace_name is None else (_selected(source, "workspace", workspace_name, "the owning workspace"),)),
        *(() if agent_name is None else (_selected(source, "agent", agent_name, "the session agent"),)),
    )
    if layered is not None:
        validate_effective_harness(layered.value, source, layered.provenance)
    desired = (
        *(
            ()
            if template_name is None
            else (_selected(source, "session-template", template_name, "the selected session template"),)
        ),
        *(() if layered is None else effective_references(layered.value, source, layered.provenance)),
    )
    return LiveResource(*source, (*owner_refs, *desired), environment_targets=_targets(desired))


def project_vm_live_resource(
    *,
    name: str,
    site: str | None,
    vm_template_name: str | None,
    admin_template_name: str | None,
    layered_vm: LayeredResolution[ResolvedVMTemplate] | None,
    layered_admin: LayeredResolution[AdminConfig] | None,
) -> LiveResource:
    """Project one VM from its identity and paired effective declarations."""
    from agentworks.capabilities.activations import validate_activations
    from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_ACTIVATIONS
    from agentworks.vms.admin import effective_references as admin_effective_references
    from agentworks.vms.template import effective_references as vm_effective_references

    source = ("vm", name)

    if layered_vm is not None:
        validate_activations(
            layered_vm.value.harness_integrations,
            field=HARNESS_INTEGRATION_ACTIVATIONS,
            facet="vm",
            source=source,
            provenance=layered_vm.provenance,
        )
    if layered_admin is not None:
        validate_activations(
            layered_admin.value.active_harness_integrations,
            field=HARNESS_INTEGRATION_ACTIVATIONS,
            facet="user",
            source=source,
            provenance=layered_admin.provenance,
        )
    vm_desired = (
        *(
            ()
            if vm_template_name is None
            else (_selected(source, "vm-template", vm_template_name, "the selected VM template"),)
        ),
        *(() if layered_vm is None else vm_effective_references(layered_vm.value, source, layered_vm.provenance)),
    )
    admin_desired = (
        *(
            ()
            if admin_template_name is None
            else (_selected(source, "admin-template", admin_template_name, "the selected admin template"),)
        ),
        *(
            ()
            if layered_admin is None
            else admin_effective_references(
                layered_admin.value,
                source,
                layered_admin.provenance,
            )
        ),
    )
    placement = () if site is None else (_selected(source, "vm-site", site, "the VM site"),)
    return LiveResource(
        *source,
        (*placement, *vm_desired, *admin_desired),
        environment_targets=_targets(vm_desired),
        admin_environment_targets=_targets(admin_desired),
    )


def project_console_live_resource(
    *,
    name: str,
    vm_name: str | None,
    session_names: tuple[str, ...],
) -> LiveResource:
    """Project one named console and its intrinsic live relationships."""
    source = ("console", name)
    refs = (
        *(() if vm_name is None else (_selected(source, "vm", vm_name, "the console VM"),)),
        _selected(source, "named-console-template", "default", "the named console template"),
        *(_selected(source, "session", session_name, "a console session") for session_name in session_names),
    )
    return LiveResource(*source, refs)


def agent_live_resource(db: Database, registry: Registry, row: AgentRow) -> LiveResource:
    """Project one persisted agent's fully resolved desired references."""
    from agentworks.agents.templates import resolve_template_with_provenance
    from agentworks.instance_specs import get_instance_overlay

    selected = "default" if row.template is None else row.template
    base = (
        resolve_template_with_provenance(registry, selected).value.harness_integrations
        if _is_published(registry, "agent-template", selected)
        else None
    )
    overlay = _stored_layer(lambda: get_instance_overlay(db, "agent", row.name, legacy_user_base=base))
    if isinstance(overlay, _ReplacementRequired) or not _is_published(registry, "agent-template", selected):
        return project_agent_live_resource(
            name=row.name,
            vm_name=_published_name(registry, "vm", row.vm_name),
            template_name=_published_name(registry, "agent-template", selected),
            layered=None,
        )
    layered = resolve_template_with_provenance(
        registry,
        selected,
        overlay=None if overlay is None else cast("AgentTemplate", overlay.declaration),
        instance_name=row.name,
    )
    return project_agent_live_resource(
        name=row.name,
        vm_name=_published_name(registry, "vm", row.vm_name),
        template_name=selected,
        layered=layered,
    )


def workspace_live_resource(db: Database, registry: Registry, row: WorkspaceRow) -> LiveResource:
    """Project one persisted workspace's fully resolved desired references."""
    from agentworks.instance_specs import get_instance_overlay
    from agentworks.workspaces.templates import resolve_template_with_provenance

    selected = "default" if row.template is None else row.template
    overlay = _stored_layer(lambda: get_instance_overlay(db, "workspace", row.name))
    if isinstance(overlay, _ReplacementRequired) or not _is_published(registry, "workspace-template", selected):
        return project_workspace_live_resource(
            name=row.name,
            vm_name=_published_name(registry, "vm", row.vm_name),
            template_name=_published_name(registry, "workspace-template", selected),
            layered=None,
        )
    layered = resolve_template_with_provenance(
        registry,
        selected,
        overlay=None if overlay is None else cast("WorkspaceTemplate", overlay.declaration),
        instance_name=row.name,
    )
    return project_workspace_live_resource(
        name=row.name,
        vm_name=_published_name(registry, "vm", row.vm_name),
        template_name=selected,
        layered=layered,
    )


def session_live_resource(db: Database, registry: Registry, row: SessionRow) -> LiveResource:
    """Project one persisted session's fully resolved desired references."""
    from agentworks.instance_specs import get_instance_overlay
    from agentworks.sessions.templates import resolve_template_with_provenance

    overlay = _stored_layer(lambda: get_instance_overlay(db, "session", row.name))
    if isinstance(overlay, _ReplacementRequired) or not _is_published(registry, "session-template", row.template):
        projected = project_session_live_resource(
            name=row.name,
            workspace_name=_published_name(registry, "workspace", row.workspace_name),
            agent_name=(None if row.agent_name is None else _published_name(registry, "agent", row.agent_name)),
            template_name=_published_name(registry, "session-template", row.template),
            layered=None,
        )
    else:
        layered = resolve_template_with_provenance(
            registry,
            row.template,
            overlay=None if overlay is None else cast("SessionTemplate", overlay.declaration),
            instance_name=row.name,
        )
        projected = project_session_live_resource(
            name=row.name,
            workspace_name=_published_name(registry, "workspace", row.workspace_name),
            agent_name=(None if row.agent_name is None else _published_name(registry, "agent", row.agent_name)),
            template_name=row.template,
            layered=layered,
        )

    targets = list(projected.environment_targets)
    workspace = _published_live(registry, "workspace", row.workspace_name)
    if workspace is not None:
        targets.extend(workspace.environment_targets)
    vm = _published_live(registry, "vm", _outbound_target(workspace, "vm"))
    if vm is not None:
        targets.extend(vm.environment_targets)

    from agentworks.db import SessionMode

    if row.mode == SessionMode.ADMIN.value:
        if vm is not None:
            targets.extend(vm.admin_environment_targets)
    elif row.mode == SessionMode.AGENT.value and row.agent_name is not None:
        agent = _published_live(registry, "agent", row.agent_name)
        if agent is not None:
            targets.extend(agent.environment_targets)

    return replace(projected, environment_targets=tuple(dict.fromkeys(targets)))


def vm_live_resource(db: Database, registry: Registry, row: VMRow) -> LiveResource:
    """Project one persisted VM's paired VM and admin desired references."""
    from agentworks.instance_specs import get_vm_instance_overlays
    from agentworks.vms.admin_templates import resolve_template_with_provenance as resolve_admin
    from agentworks.vms.templates import resolve_template_with_provenance as resolve_vm

    selected_vm = "default" if row.template is None else row.template
    selected_admin = "default" if row.admin_template is None else row.admin_template
    base = (
        resolve_admin(registry, selected_admin).value.active_harness_integrations
        if _is_published(registry, "admin-template", selected_admin)
        else None
    )
    overlays = _stored_layer(lambda: get_vm_instance_overlays(db, row.name, legacy_user_base=base))
    vm_template_name = _published_name(registry, "vm-template", selected_vm)
    admin_template_name = _published_name(registry, "admin-template", selected_admin)
    if isinstance(overlays, _ReplacementRequired):
        return project_vm_live_resource(
            name=row.name,
            site=_published_name(registry, "vm-site", row.site),
            vm_template_name=vm_template_name,
            admin_template_name=admin_template_name,
            layered_vm=None,
            layered_admin=None,
        )
    layered_vm = (
        None
        if vm_template_name is None
        else resolve_vm(
            registry,
            selected_vm,
            overlay=None if overlays is None or overlays.vm is None else overlays.vm.declaration,
            instance_name=row.name,
        )
    )
    layered_admin = (
        None
        if admin_template_name is None
        else resolve_admin(
            registry,
            selected_admin,
            overlay=None if overlays is None else overlays.admin,
            instance_name=row.name,
        )
    )
    return project_vm_live_resource(
        name=row.name,
        site=_published_name(registry, "vm-site", row.site),
        vm_template_name=vm_template_name,
        admin_template_name=admin_template_name,
        layered_vm=layered_vm,
        layered_admin=layered_admin,
    )


def _publish_database_rows(registry: Registry, db: Database) -> None:
    for vm in _read_database(db.list_vms):
        if registry.has_live("vm", vm.name):
            continue
        registry.add_live(vm_live_resource(db, registry, vm))
    for workspace in _read_database(db.list_workspaces):
        if registry.has_live("workspace", workspace.name):
            continue
        registry.add_live(workspace_live_resource(db, registry, workspace))
    for agent in _read_database(db.list_agents):
        if registry.has_live("agent", agent.name):
            continue
        registry.add_live(agent_live_resource(db, registry, agent))
    for session in _read_database(db.list_sessions):
        if registry.has_live("session", session.name):
            continue
        registry.add_live(session_live_resource(db, registry, session))
    for console in _read_database(db.list_consoles):
        if registry.has_live("console", console.name):
            continue
        console_name = console.name
        members = _read_database(partial(db.list_console_sessions, console_name))
        registry.add_live(
            project_console_live_resource(
                name=console_name,
                vm_name=_published_name(registry, "vm", console.vm_name),
                session_names=tuple(
                    member.session_name for member in members if _is_published(registry, "session", member.session_name)
                ),
            )
        )


def publish_open_database_live_resources(registry: Registry, db: Database) -> None:
    """Publish from a caller-owned writable or read-only database snapshot."""
    _publish_database_snapshot(registry, db)


def _publish_database_snapshot(registry: Registry, db: Database) -> None:
    """Publish one snapshot, translating malformed driver state at the boundary."""
    from agentworks.db import DatabaseDriverError

    try:
        with db.snapshot():
            _publish_database_rows(registry, db)
    except DatabaseDriverError as error:
        _raise_malformed_database(error)


def publish_database_live_resources(registry: Registry, database_path: Path) -> None:
    """Publish every database-backed resource from one read snapshot.

    An absent database is a normal empty publisher. Existing databases are
    opened read-only and must have the current schema; malformed, outdated,
    and unsupported desired state remains a typed failure rather than an
    incomplete graph.
    """
    try:
        database_path.stat()
    except FileNotFoundError:
        return
    except OSError as error:
        from agentworks.errors import StateError

        raise StateError("state database inspection failed", entity_kind="database") from error

    from agentworks.db import Database

    db = Database(database_path, read_only=True)
    try:
        _publish_database_snapshot(registry, db)
    finally:
        db.close()
