"""Read-only, metadata-only artifact inspection for an owner's actual ancestry."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, get_args

from agentworks import output
from agentworks.artifacts.bundle import resolve_bundle
from agentworks.artifacts.model import ArtifactComponent
from agentworks.artifacts.names import is_artifact_name
from agentworks.errors import NotFoundError, StateError, ValidationError
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.outcomes import sanitize_setup_diagnostic
from agentworks.harness_setup.state import UnsupportedNativeSetupVersionError, read_native_setup
from agentworks.schema import CapabilityConfig
from agentworks.secrets.orchestration import SecretTarget

if TYPE_CHECKING:
    from agentworks.artifacts.application import ArtifactSkip
    from agentworks.artifacts.collection_evidence import CollectionEvidence
    from agentworks.artifacts.declarations import ArtifactsConfig
    from agentworks.artifacts.model import (
        ArtifactFacet,
        ArtifactGroup,
        ArtifactOwner,
        ArtifactReplacement,
    )
    from agentworks.artifacts.routing import ArtifactOwnerView
    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.harness_setup.model import NativeClaim
    from agentworks.machine_output import JsonObject
    from agentworks.resources.registry import Registry


@dataclass(frozen=True)
class ArtifactContext:
    vm: VMRow
    workspace: WorkspaceRow | None = None
    agent: AgentRow | None = None
    session: SessionRow | None = None
    admin: bool = False


def resolve_context(
    db: Database,
    *,
    vm_name: str | None = None,
    admin: bool = False,
    agent_name: str | None = None,
    workspace_name: str | None = None,
    session_name: str | None = None,
) -> ArtifactContext:
    """Reject selectors that do not describe one actual owner and its ancestors."""
    if not any((vm_name, agent_name, workspace_name, session_name)):
        raise ValidationError("Select an artifact owner with --vm, --agent, --workspace, or --session.")
    if admin and agent_name is not None:
        raise ValidationError("--admin and --agent select different users.")
    if session_name is None and workspace_name is not None and (agent_name is not None or admin):
        raise ValidationError("A workspace has no user ancestor; select a session to inspect their actual composition.")
    session = db.get_session(session_name) if session_name is not None else None
    if session_name is not None and session is None:
        raise NotFoundError("session not found", entity_kind="session", entity_name=session_name)
    if session is not None:
        if workspace_name is not None and workspace_name != session.workspace_name:
            raise ValidationError("The selected workspace is not the session's workspace.")
        if agent_name is not None and agent_name != session.agent_name:
            raise ValidationError("The selected agent is not the session's user.")
        if admin and session.agent_name is not None:
            raise ValidationError("The selected session runs as an agent, not the VM admin.")
        workspace_name = session.workspace_name
        agent_name = session.agent_name
        admin = session.agent_name is None
    workspace = db.get_workspace(workspace_name) if workspace_name is not None else None
    if workspace_name is not None and workspace is None:
        raise NotFoundError("workspace not found", entity_kind="workspace", entity_name=workspace_name)
    agent = db.get_agent(agent_name) if agent_name is not None else None
    if agent_name is not None and agent is None:
        raise NotFoundError("agent not found", entity_kind="agent", entity_name=agent_name)
    inferred = [owner.vm_name for owner in (workspace, agent) if owner is not None]
    if vm_name is not None:
        inferred.append(vm_name)
    if len(set(inferred)) != 1:
        raise ValidationError("The selected resources do not belong to one VM.")
    vm = db.get_vm(inferred[0])
    if vm is None:
        raise NotFoundError("VM not found", entity_kind="vm", entity_name=inferred[0])
    return ArtifactContext(vm, workspace, agent, session, admin)


@dataclass(frozen=True)
class ArtifactMetadata:
    bundle: str
    entry: str
    type: str
    declared: bool
    input_id: str | None = None
    origin_id: str | None = None
    native_name: str | None = None  # Canonical artifact name, also used for native MCP registration.
    source: str | None = None
    requested_ref: str | None = None
    revision: str | None = None
    selected_path: str | None = None
    replacements: tuple[ArtifactReplacement, ...] = ()
    declared_bundles: tuple[str, ...] = ()
    description: str | None = None
    declared_direct: bool = False
    membership_status: str = "explicit"


@dataclass(frozen=True)
class DeferralMetadata:
    input_id: str
    destination: str
    reason: str


@dataclass(frozen=True)
class PlacementMetadata:
    path: str
    native_identity: str | None
    origins: tuple[str, ...]


@dataclass(frozen=True)
class IntegrationMetadata:
    name: str
    activated: bool
    status: str
    reason: str
    recorded_handled: tuple[str, ...] = ()
    recorded_deferred: tuple[DeferralMetadata, ...] = ()
    placements: tuple[PlacementMetadata, ...] = ()
    passthrough_inputs: tuple[str, ...] = ()
    passthrough_destination: ArtifactFacet | None = None
    recorded_skipped: tuple[ArtifactSkip, ...] = ()
    recorded_incomplete_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class CollectionMetadata:
    bundle: str
    format: str
    location: str
    membership_status: str
    recorded: CollectionEvidence | None = None


@dataclass(frozen=True)
class OwnerMetadata:
    scope: ArtifactComponent
    resource_kind: str
    resource_name: str
    facet: str
    bundles: tuple[str, ...]
    capture_status: str
    artifacts: tuple[ArtifactMetadata, ...]
    integrations: tuple[IntegrationMetadata, ...]
    diagnostics: tuple[str, ...] = ()
    collections: tuple[CollectionMetadata, ...] = ()


@dataclass(frozen=True)
class ArtifactInspection:
    owners: tuple[OwnerMetadata, ...]


def _owner_inputs(db: Database, registry: Registry, context: ArtifactContext) -> tuple[SetupInputs, ...]:
    """Resolve declarations only; lifecycle preparation would acquire sources."""
    from agentworks.agents.templates import resolve_live_template as agent_template
    from agentworks.sessions.templates import resolve_live_template as session_template
    from agentworks.vms.admin_templates import resolve_live_template as admin_template
    from agentworks.vms.templates import resolve_live_template as vm_template
    from agentworks.workspaces.templates import resolve_live_template as workspace_template

    vm = vm_template(db, registry, context.vm.name, context.vm.template)
    owners = [SetupInputs("vm", context.vm.name, "vm", vm.harness_integrations, SecretTarget(vm=vm.env), vm.artifacts)]
    user_env, admin_env, workspace_env = None, None, None
    if context.admin:
        user = admin_template(db, registry, context.vm.name, context.vm.admin_template)
        admin_env = user.env
        owners.append(
            SetupInputs(
                "vm",
                context.vm.name,
                "admin",
                user.active_harness_integrations,
                SecretTarget(vm=vm.env, admin=user.env),
                user.artifacts,
            )
        )
    elif context.agent is not None:
        agent = agent_template(db, registry, context.agent.name, context.agent.template)
        user_env = agent.env
        owners.append(
            SetupInputs(
                "agent",
                context.agent.name,
                "agent",
                agent.harness_integrations,
                SecretTarget(vm=vm.env, agent=agent.env),
                agent.artifacts,
            )
        )
    if context.workspace is not None:
        workspace = workspace_template(db, registry, context.workspace.name, context.workspace.template)
        workspace_env = workspace.env
        owners.append(
            SetupInputs(
                "workspace",
                context.workspace.name,
                "workspace",
                workspace.harness_integrations,
                SecretTarget(vm=vm.env, workspace=workspace.env),
                workspace.artifacts,
            )
        )
    if context.session is not None:
        session = session_template(db, registry, context.session.name, context.session.template)
        owners.append(
            SetupInputs(
                "session",
                context.session.name,
                "session",
                {session.harness_integration: CapabilityConfig.model_validate(session.harness_integration_config)},
                SecretTarget(vm=vm.env, admin=admin_env, agent=user_env, workspace=workspace_env, session=session.env),
                session.artifacts,
            )
        )
    return tuple(owners)


def inspect_artifacts(
    db: Database,
    registry: Registry,
    *,
    vm_name: str | None = None,
    admin: bool = False,
    agent_name: str | None = None,
    workspace_name: str | None = None,
    session_name: str | None = None,
    integration_name: str | None = None,
) -> ArtifactInspection:
    """Project declarations and recorded application without acquiring or applying anything."""
    from agentworks.artifacts.routing import (
        inspect_owner_artifacts,
        session_inherited_inputs,
        setup_inherited_inputs,
    )

    with db.snapshot():
        context = resolve_context(
            db,
            vm_name=vm_name,
            admin=admin,
            agent_name=agent_name,
            workspace_name=workspace_name,
            session_name=session_name,
        )
        owners = _owner_inputs(db, registry, context)
        names: dict[str, None] = {}
        diagnostics: dict[ArtifactComponent, tuple[str, ...]] = {}
        for owner in owners:
            names.update((name, None) for name in owner.activations)
            try:
                names.update(
                    (record.integration, None)
                    for record in read_native_setup(db, owner.kind, owner.name).records
                    if record.component == owner.component
                )
            except UnsupportedNativeSetupVersionError as error:
                diagnostics[owner.component] = (" ".join(value for value in (str(error), error.hint) if value),)
            except StateError:
                diagnostics[owner.component] = ("Native setup evidence is malformed or unavailable.",)
        if integration_name is not None:
            try:
                registry.lookup("harness-integration", integration_name)
            except KeyError:
                raise NotFoundError(
                    "harness integration not found", entity_kind="harness-integration", entity_name=integration_name
                ) from None
            names = {integration_name: None}
        integrations: dict[ArtifactComponent, list[IntegrationMetadata]] = {owner.component: [] for owner in owners}
        for name in names:
            views: dict[ArtifactComponent, ArtifactOwnerView] = {}
            for owner in owners:
                inherited: dict[ArtifactOwner, ArtifactGroup] = {}
                unavailable_reasons: tuple[str, ...] = ()
                if owner.component in ("admin", "agent", "workspace"):
                    routed = setup_inherited_inputs(
                        views["vm"], "workspace" if owner.component == "workspace" else "user", name
                    )
                    inherited = dict(routed.inputs.deferred)
                    unavailable_reasons = routed.unavailable_reasons
                elif owner.component == "session":
                    ancestors = (views["vm"], views["admin" if context.admin else "agent"], views["workspace"])
                    routed = session_inherited_inputs(*ancestors, integration_name=name)
                    inherited = dict(routed.inputs.deferred)
                    unavailable_reasons = routed.unavailable_reasons
                view = inspect_owner_artifacts(db, registry, owner, name, inherited=inherited).with_unavailable_routes(
                    unavailable_reasons
                )
                views[owner.component] = view
                integrations[owner.component].append(_integration_metadata(owner, name, view))
        projected = []
        for owner in owners:
            view = inspect_owner_artifacts(db, registry, owner)
            projected.append(
                OwnerMetadata(
                    owner.component,
                    owner.kind,
                    owner.name,
                    owner.facet,
                    tuple(owner.artifacts.bundles or ()),
                    view.capture_status,
                    _artifact_metadata(registry, owner.artifacts, view),
                    tuple(integrations[owner.component]),
                    diagnostics.get(owner.component, ()) + ((view.diagnostic,) if view.diagnostic else ()),
                    _collection_metadata(registry, owner.artifacts, view),
                )
            )
        return ArtifactInspection(tuple(projected))


def _collection_metadata(
    registry: Registry,
    config: ArtifactsConfig,
    view: ArtifactOwnerView,
) -> tuple[CollectionMetadata, ...]:
    records = {} if view.captured is None else {item.bundle: item for item in view.captured.collections}
    result = []
    for bundle in config.bundles or ():
        try:
            selector = resolve_bundle(registry, bundle).value.source
        except KeyError:
            continue
        if selector is None:
            continue
        record = records.get(bundle)
        status = "captured" if record is not None and record.selector == selector else "unknown"
        result.append(CollectionMetadata(bundle, selector.format, selector.location, status, record))
    return tuple(result)


def _artifact_metadata(
    registry: Registry, config: ArtifactsConfig, view: ArtifactOwnerView
) -> tuple[ArtifactMetadata, ...]:
    entries: dict[tuple[str, str], list[str]] = {}
    collections = {item.bundle: item for item in _collection_metadata(registry, config, view)}
    for bundle in config.bundles or ():
        try:
            declaration = resolve_bundle(registry, bundle).value
        except KeyError:
            continue  # Missing bundle references remain visible in the owner declaration.
        for kind, definitions in declaration.type_maps():
            for name in definitions:
                entries.setdefault((kind.value, name), []).append(bundle)
        collection = collections.get(bundle)
        if collection is not None and collection.membership_status == "captured" and collection.recorded is not None:
            for member in (*collection.recorded.discovered, *collection.recorded.imported):
                names = entries.setdefault((member.type, member.name), [])
                if bundle not in names:
                    names.append(bundle)
    direct = dict.fromkeys(
        (kind.value, name)
        for kind, definitions in (() if config.declare is None else config.declare.type_maps())
        for name in definitions
    )
    for key in direct:
        entries.setdefault(key, [])
    rows = []
    captured = () if view.captured is None else view.captured.inputs.items()
    seen = set()
    for item in captured:
        key = (item.content.type.value, item.content.name)
        selected = tuple(entries.get(key, ()))
        collection = collections.get(item.origin.bundle)
        unknown = key not in entries and collection is not None and collection.membership_status == "unknown"
        if unknown:
            selected = (item.origin.bundle,)
        declared = key in entries or unknown
        seen.add(key)
        rows.append(
            ArtifactMetadata(
                item.origin.bundle,
                item.content.name,
                item.content.type.value,
                declared,
                item.identity,
                item.origin_identity,
                item.content.name,
                item.provenance.source,
                item.provenance.requested_ref or None,
                item.provenance.commit or None,
                item.provenance.selected_path or None,
                item.replacements,
                selected,
                item.content.description or None,
                key in direct,
                "unknown" if unknown else ("captured" if collection is not None else "explicit"),
            )
        )
    rows.extend(
        ArtifactMetadata(
            "" if (kind, name) in direct else bundles[-1],
            name,
            kind,
            True,
            native_name=name,
            declared_bundles=tuple(bundles),
            declared_direct=(kind, name) in direct,
        )
        for (kind, name), bundles in entries.items()
        if (kind, name) not in seen
    )
    return tuple(rows)


def _integration_metadata(owner: SetupInputs, name: str, view: ArtifactOwnerView) -> IntegrationMetadata:
    from agentworks.artifacts.routing import available_deferred_inputs, inactive_destination, owner_remediation

    destination = (
        inactive_destination(owner.facet) if name not in owner.activations and owner.component != "session" else None
    )
    passthrough = available_deferred_inputs(view, destination, name) if destination is not None else {}
    record = view.record
    deferred = (
        ()
        if record is None
        else tuple(DeferralMetadata(item.input_id, item.destination, item.reason) for item in record.deferred)
    )
    deferred_ids = {item.input_id for item in deferred}
    skipped = () if record is None else record.skipped
    skipped_origins = {origin for item in skipped for origin in item.origins}
    skipped_ids = {
        item.identity
        for item in (() if view.prepared is None else view.prepared.items())
        if item.origin_identity in skipped_origins
    }
    handled = (
        ()
        if record is None or not record.complete or (skipped and view.prepared is None)
        else tuple(input_id for input_id in record.artifact_inputs or () if input_id not in deferred_ids | skipped_ids)
    )
    placements = (
        ()
        if record is None
        else (
            *(PlacementMetadata(item.path, item.native_identity, item.origins) for item in record.artifact_files),
            *_mcp_placements(record.claims),
        )
    )
    return IntegrationMetadata(
        name,
        name in owner.activations,
        view.status,
        f"{view.diagnostic} {owner_remediation(view)}"
        if view.status in ("incomplete", "retirement")
        else view.diagnostic,
        handled,
        deferred,
        placements,
        tuple(item.identity for group in passthrough.values() for item in group.items()),
        destination if passthrough else None,
        skipped,
        () if record is None else record.incomplete_reasons,
    )


def _is_mcp_receiving_name(name: str) -> bool:
    if is_artifact_name(name):
        return True
    component, _, canonical = name.partition("-")
    return component in get_args(ArtifactComponent) and is_artifact_name(canonical)


def _mcp_placements(claims: tuple[NativeClaim, ...]) -> tuple[PlacementMetadata, ...]:
    """Project registration metadata only, including retained withdrawn entries."""
    return tuple(
        PlacementMetadata(claim.destination, claim.identifier, (claim.source,))
        for claim in claims
        if claim.role == "artifact-mcp-server"
        and claim.source is not None
        and re.fullmatch(r"[0-9a-f]{64}", claim.source) is not None
        and _is_mcp_receiving_name(claim.identifier)
        and claim.destination.startswith("/")
        and claim.destination.isprintable()
        and all(part not in {"", ".", ".."} for part in claim.destination.split("/")[1:])
    )


def render_artifacts(inspection: ArtifactInspection) -> None:
    """Render only the safe metadata projection, never capture bodies or config."""
    for owner in inspection.owners:
        output.info(f"{owner.scope}/{owner.resource_name} (facet: {owner.facet}; capture: {owner.capture_status})")
        output.info(f"  Bundles: {', '.join(owner.bundles) or '(none declared)'}")
        for collection in owner.collections:
            count = (
                "unknown"
                if collection.membership_status == "unknown" or collection.recorded is None
                else str(len(collection.recorded.discovered) + len(collection.recorded.imported))
            )
            output.info(
                f"  Collection {collection.bundle}: {collection.format}; "
                f"membership {collection.membership_status} ({count}); {collection.location}"
            )
            if collection.recorded is not None:
                for label, source in (
                    ("definition", collection.recorded.definition),
                    ("collection", collection.recorded.collection),
                ):
                    if source is not None:
                        output.info(
                            f"    Captured {label}: {source.source}; revision {source.commit or 'not applicable'}"
                        )
        for diagnostic in owner.diagnostics:
            output.info(f"  {sanitize_setup_diagnostic(diagnostic)}")
        for artifact in owner.artifacts:
            content = artifact.input_id[:12] if artifact.input_id is not None else "contents unknown"
            revision = artifact.revision or ("not applicable" if artifact.input_id is not None else "unknown")
            current = (
                "membership unknown"
                if artifact.membership_status == "unknown"
                else ("declared" if artifact.declared else "removed declaration")
            )
            declaration = artifact.bundle or "direct declaration"
            output.info(f"  {artifact.type} {declaration}/{artifact.entry}: {content}; {current}; revision {revision}")
            if artifact.declared_bundles:
                output.info(f"    Declaration bundles: {', '.join(artifact.declared_bundles)}")
            if artifact.declared:
                selected = (
                    "direct declaration" if artifact.declared_direct else f"bundle '{artifact.declared_bundles[-1]}'"
                )
                output.info(f"    Selected: {selected}")
            for previous in artifact.replacements:
                output.info(
                    f"    Replaced {previous.origin.declaration_label}: {previous.digest[:12]}; "
                    f"source {previous.provenance.source}"
                )
            if artifact.source is not None:
                if artifact.description is not None:
                    output.info(f"    Description: {artifact.description}")
                output.info(f"    Source: {artifact.source}; artifact name: {artifact.native_name}")
                if artifact.selected_path:
                    output.info(
                        f"    Selected path: {artifact.selected_path}; "
                        f"requested ref: {artifact.requested_ref or 'default'}"
                    )
        for integration in owner.integrations:
            activation = "activated" if integration.activated else "inactive"
            details = [activation]
            if integration.status != activation:
                details.append(integration.status)
            if integration.reason:
                details.append(sanitize_setup_diagnostic(integration.reason))
            output.info(f"  {integration.name}: {'; '.join(details)}")
            for reason in integration.recorded_incomplete_reasons:
                output.info(f"    Recorded incomplete: {sanitize_setup_diagnostic(reason)}")
            for input_id in integration.passthrough_inputs:
                output.info(f"    Core passthrough: {input_id[:12]} to {integration.passthrough_destination}")
            for input_id in integration.recorded_handled:
                output.info(f"    Recorded handled: {input_id[:12]}")
            for item in integration.recorded_deferred:
                if owner.facet == "session":
                    output.info(
                        f"    Recorded unhandled: {item.input_id[:12]}: {sanitize_setup_diagnostic(item.reason)}"
                    )
                else:
                    output.info(
                        f"    Recorded deferred: {item.input_id[:12]} to {item.destination}: "
                        f"{sanitize_setup_diagnostic(item.reason)}"
                    )
            for skipped in integration.recorded_skipped:
                output.info(f"    Recorded skipped: {skipped.path}: {sanitize_setup_diagnostic(skipped.reason)}")
            for placement in integration.placements:
                output.info(f"    Recorded placement: {placement.path} ({placement.native_identity or 'file'})")
    output.info("Recorded application does not verify current native files or model context.")


def inspection_data(inspection: ArtifactInspection) -> JsonObject:
    """Encode only explicit metadata fields into the standard machine-output envelope."""
    return {
        "owners": [
            {
                "scope": owner.scope,
                "resource_kind": owner.resource_kind,
                "resource_name": owner.resource_name,
                "facet": owner.facet,
                "bundles": list(owner.bundles),
                "capture_status": owner.capture_status,
                "diagnostics": list(owner.diagnostics),
                "collections": [
                    {
                        "bundle": item.bundle,
                        "format": item.format,
                        "location": item.location,
                        "membership_status": item.membership_status,
                        "recorded": item.recorded.model_dump(mode="json") if item.recorded is not None else None,
                    }
                    for item in owner.collections
                ],
                "artifacts": [
                    {
                        "bundle": item.bundle,
                        "entry": item.entry,
                        "type": item.type,
                        "declared": item.declared,
                        "declared_bundles": list(item.declared_bundles),
                        "declared_direct": item.declared_direct,
                        "membership_status": item.membership_status,
                        "input_id": item.input_id,
                        "origin_id": item.origin_id,
                        "native_name": item.native_name,
                        "description": item.description,
                        "source": item.source,
                        "requested_ref": item.requested_ref,
                        "revision": item.revision,
                        "selected_path": item.selected_path,
                        "replacements": [
                            {
                                "bundle": previous.origin.bundle,
                                "producer": previous.origin.producer,
                                "source": previous.provenance.source,
                                "requested_ref": previous.provenance.requested_ref,
                                "selected_path": previous.provenance.selected_path,
                                "revision": previous.provenance.commit,
                                "digest": previous.digest,
                            }
                            for previous in item.replacements
                        ],
                    }
                    for item in owner.artifacts
                ],
                "integrations": [
                    {
                        "name": item.name,
                        "activated": item.activated,
                        "status": item.status,
                        "reason": item.reason,
                        "recorded_handled": list(item.recorded_handled),
                        "recorded_incomplete_reasons": list(item.recorded_incomplete_reasons),
                        "passthrough_inputs": list(item.passthrough_inputs),
                        "passthrough_destination": item.passthrough_destination,
                        "recorded_deferred": [
                            {"input_id": value.input_id, "destination": value.destination, "reason": value.reason}
                            for value in item.recorded_deferred
                        ],
                        "recorded_skipped": [
                            {"path": value.path, "origins": list(value.origins), "reason": value.reason}
                            for value in item.recorded_skipped
                        ],
                        "placements": [
                            {
                                "path": value.path,
                                "native_identity": value.native_identity,
                                "origins": list(value.origins),
                            }
                            for value in item.placements
                        ],
                    }
                    for item in owner.integrations
                ],
            }
            for owner in inspection.owners
        ]
    }
