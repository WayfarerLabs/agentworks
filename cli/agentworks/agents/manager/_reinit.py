"""Agent-owned declaration preparation and cached-value setup execution."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, cast

from agentworks import output
from agentworks.agents.locks import agent_reinit_request
from agentworks.errors import AgentworksError, ExternalError, NotFoundError
from agentworks.instance_specs import decode_stored_overlay, parse_instance_spec, replace_agent_overlay
from agentworks.native_locks import LockRequest, native_locks
from agentworks.native_locks.rows import agent_account_entity
from agentworks.orchestration.secrets import ScopedSecrets, secret_declarations, secret_union
from agentworks.recheck import (
    OwnerLayers,
    agent_fields,
    layer_inputs,
    require_layers_unchanged,
    require_request_unchanged,
    require_unchanged,
    require_vm_unchanged,
    stored_env,
)

from ._common import _require_vm, agent_scope

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import BaseModel

    from agentworks.agents.nodes import AgentTemplateNode
    from agentworks.agents.template import AgentTemplate
    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.capabilities.base import OperationScope
    from agentworks.config import Config
    from agentworks.db import AgentRow, Database, DesiredOverlayRecord, VMRow
    from agentworks.db.instance_state import StoredPayload
    from agentworks.declared_files.prepare import FilesPlan, PreparedFiles
    from agentworks.env.applied import ScopeTable
    from agentworks.execution.access import VMAccess
    from agentworks.instance_specs import InstanceOverlay, OverlayOutcome
    from agentworks.manifests import ManifestSet
    from agentworks.native_locks import NativeLockSet
    from agentworks.orchestration.node import Node
    from agentworks.owner_setup.lifecycle import OwnerSetupPlan
    from agentworks.owner_setup.outcomes import AppliedSetup, SetupFailure
    from agentworks.recheck import LayerInputs
    from agentworks.resources.declaration_inputs import DeclarationInputs
    from agentworks.resources.registry import Registry
    from agentworks.secrets.base import SecretDecl
    from agentworks.vms.initializer.steps import InitLog
    from agentworks.vms.nodes import LiveVMNode


@dataclass(frozen=True)
class ReinitCandidate:
    """Read-only candidate belonging to its preparing flow, not a worker input.

    ``files`` plans the agent's declared files and ``env`` the table it
    applies, both from ``template`` and its layers; a flow captures the files'
    sources after :func:`prepare_setup`.
    """

    agent: AgentRow
    vm: VMRow
    registry: Registry
    template: ResolvedAgentTemplate
    files: FilesPlan
    env: ScopeTable
    request: LockRequest
    declaration: tuple[str | None, DesiredOverlayRecord | None]
    original_overlay: DesiredOverlayRecord | None
    candidate_overlay: InstanceOverlay[BaseModel] | None
    parsed_overlay: InstanceOverlay[BaseModel] | None
    supplied_overlay: bool
    update_template: str | None
    declaration_inputs: DeclarationInputs = field(repr=False)


@dataclass(frozen=True)
class ReinitSetup:
    """One flow's local mutable graph and prepared setup, never shared with workers."""

    candidate: ReinitCandidate
    vm_node: LiveVMNode
    template_node: AgentTemplateNode
    nodes: tuple[Node, ...]
    scope: OperationScope
    layers: LayerInputs
    plan: OwnerSetupPlan | None
    secrets: tuple[SecretDecl, ...]
    """Every secret the setup needs, each once, in the order it is asked for."""

    @property
    def secret_names(self) -> tuple[str, ...]:
        return tuple(decl.name for decl in self.secrets)


@dataclass(frozen=True)
class ReinitExecution:
    failures: tuple[SetupFailure, ...]
    applied: AppliedSetup | None
    converted_overlay: DesiredOverlayRecord | None
    env: StoredPayload | None
    """The ``env`` record this setup wrote, as stored."""


def declaration(db: Database, name: str) -> tuple[str | None, DesiredOverlayRecord | None]:
    """Capture the selected binding and stored overlay, without accepting either."""
    agent = db.get_agent(name)
    return (None if agent is None else agent.template, db.instance_state.get_desired_overlay("agent", name))


def prepare_candidate(
    db: Database,
    config: Config,
    *,
    name: str,
    update_template: str | None = None,
    spec: str | None = None,
    manifests: ManifestSet | None = None,
) -> ReinitCandidate:
    """Validate the complete prospective declaration without writes or source access."""
    from agentworks.agents.templates import resolve_template_with_provenance
    from agentworks.bootstrap import load_request_registry
    from agentworks.declared_files.prepare import files_plan
    from agentworks.env.applied import planned_table
    from agentworks.instance_specs import ensure_effective_references_enabled
    from agentworks.manifests import RESOURCES_DIRNAME, load_manifests
    from agentworks.resources.access import ensure_recipe_enabled
    from agentworks.resources.declaration_inputs import declaration_inputs
    from agentworks.resources.live_publish import project_agent_live_resource

    manifests = manifests if manifests is not None else load_manifests(config.source_path.parent / RESOURCES_DIRNAME)
    registry = load_request_registry(config, manifests, include_live_resources=False)
    agent = db.get_agent(name)
    if agent is None:
        raise NotFoundError(f"agent '{name}' not found", entity_kind="agent", entity_name=name)
    vm = _require_vm(db, agent.vm_name)
    # Bind acceptance to the exact row and overlay used below. Re-reading
    # the row here could authorize a newer binding while preparing the old
    # row's template. A concurrent change instead fails the held comparison.
    stored = db.instance_state.get_desired_overlay("agent", name)
    saved = (agent.template, stored)
    parsed = None if spec is None else parse_instance_spec("agent", "{}" if spec == "" else spec)
    binding = agent.template if update_template is None else update_template
    base = resolve_template_with_provenance(registry, binding).value.harness_integrations
    original = stored if parsed is None else None
    candidate = parsed
    if original is not None:
        candidate = cast("InstanceOverlay[BaseModel]", decode_stored_overlay(original, legacy_user_base=base))
    if parsed is not None and not parsed.payload.value:
        candidate = None
    if update_template is not None:
        ensure_recipe_enabled(registry, "agent-template", update_template)
    layered = resolve_template_with_provenance(
        registry,
        binding,
        overlay=None if candidate is None else cast("AgentTemplate", candidate.declaration),
        instance_name=name,
    )
    files = files_plan(registry, "agent", name, layered)
    pending = project_agent_live_resource(
        name=name,
        vm_name=agent.vm_name,
        template_name="default" if binding is None else binding,
        layered=layered,
    )
    registry = load_request_registry(
        config, manifests, live_database=db, pending_publishers=(lambda target: target.add_live(pending),)
    )
    ensure_effective_references_enabled(registry, pending.outbound)
    ensure_recipe_enabled(registry, "agent-template", layered.value.name)
    structural = load_request_registry(
        config,
        manifests,
        warn=False,
        probe_host_readiness=False,
        live_database=db,
        pending_publishers=(lambda target: target.add_live(pending),),
    )
    return ReinitCandidate(
        agent,
        vm,
        registry,
        layered.value,
        files,
        planned_table(layered),
        agent_reinit_request(db, agent),
        saved,
        original,
        candidate,
        parsed,
        spec is not None,
        update_template,
        declaration_inputs(structural, (("agent", name),)),
    )


def accept_candidate(db: Database, candidate: ReinitCandidate) -> tuple[ReinitCandidate, OverlayOutcome | None]:
    """Accept a previously validated declaration under brief account authority."""
    agent = candidate.agent
    with native_locks(db.path, LockRequest(exclusive=(agent_account_entity(agent),))):
        require_unchanged("agent", agent.name, agent_fields(agent), agent_fields(db.get_agent(agent.name)))
        require_vm_unchanged(db, candidate.vm)
        require_unchanged("agent", agent.name, candidate.declaration, declaration(db, agent.name))
        with db.transaction():
            if candidate.update_template is not None:
                db.update_agent_template(agent.name, candidate.update_template)
            outcome = replace_agent_overlay(
                db, agent.name, candidate.parsed_overlay, supplied=candidate.supplied_overlay
            )
        current = db.get_agent(agent.name)
        assert current is not None
        previous = agent.template or "default"
        selected = current.template or "default"
        if selected != previous:
            output.info(
                f"Agent '{agent.name}' template binding saved as {selected!r} (previously {previous!r}). "
                "The binding remains if setup fails; use --update-template to choose a different template."
            )
        return replace(candidate, agent=current, declaration=declaration(db, agent.name)), outcome


def prepare_setup(db: Database, config: Config, candidate: ReinitCandidate) -> ReinitSetup:
    """Build this flow's local graph and source-free required-name footprint."""
    from agentworks.agents.nodes import agent_template_node, live_agent_node
    from agentworks.env.applied import applied_scopes
    from agentworks.orchestration.walk import walk
    from agentworks.owner_setup.lifecycle import needs_setup, prepare_agent_setup
    from agentworks.vms.nodes import live_vm_node

    agent, vm, registry = candidate.agent, candidate.vm, candidate.registry
    node = live_vm_node(db, config, registry, vm)
    template = agent_template_node(registry, candidate.template)
    nodes = walk(live_agent_node(agent, node), template)
    with db.snapshot():
        layers = layer_inputs(db, vm, agent=agent)
        scopes = (
            applied_scopes(db, registry, vm, applying={"agent": candidate.env})
            if needs_setup(db, "agent", agent.name, candidate.template)
            else None
        )
    plan = prepare_agent_setup(db, registry, vm=vm, name=agent.name, template=candidate.template, scopes=scopes)
    secrets: dict[str, SecretDecl] = {}
    for decl in (
        *secret_declarations(secret_union(nodes), registry),
        *(() if plan is None else plan.secret_declarations(registry)),
        *secret_declarations(candidate.files.secret_names, registry),
    ):
        secrets.setdefault(decl.name, decl)
    return ReinitSetup(
        candidate,
        node,
        template,
        nodes,
        agent_scope(db, agent.vm_name, agent.name),
        layers,
        plan,
        tuple(secrets.values()),
    )


def validate_setup(db: Database, config: Config, setup: ReinitSetup) -> None:
    """Compare prepared authority under its acquired set, without accepting drift."""
    candidate = setup.candidate
    agent = candidate.agent
    require_vm_unchanged(db, candidate.vm)
    require_unchanged("agent", agent.name, agent_fields(agent), agent_fields(db.get_agent(agent.name)))
    require_unchanged("agent", agent.name, candidate.declaration, declaration(db, agent.name))
    require_layers_unchanged(db, "agent", agent.name, setup.layers, vm_name=candidate.vm.name, agent_name=agent.name)
    require_request_unchanged("agent", agent.name, candidate.request, agent_reinit_request(db, agent))
    require_declaration_inputs_unchanged(db, config, candidate)


def validate_completion(db: Database, config: Config, setup: ReinitSetup, execution: ReinitExecution) -> None:
    """Retain incarnation/layer fences without rejecting legitimate late join-only grants.

    The agent's own layers are compared with what this setup wrote: its
    ``env`` record, and its converted overlay if any.
    """
    candidate = setup.candidate
    agent = candidate.agent
    require_vm_unchanged(db, candidate.vm)
    require_unchanged("agent", agent.name, agent_fields(agent), agent_fields(db.get_agent(agent.name)))
    expected = candidate.declaration
    if execution.converted_overlay is not None:
        expected = (agent.template, execution.converted_overlay)
    layers = setup.layers._replace(agent=OwnerLayers(*expected, execution.env))
    require_unchanged("agent", agent.name, expected, declaration(db, agent.name))
    require_layers_unchanged(db, "agent", agent.name, layers, vm_name=candidate.vm.name, agent_name=agent.name)
    require_declaration_inputs_unchanged(db, config, candidate)


def require_declaration_inputs_unchanged(db: Database, config: Config, candidate: ReinitCandidate) -> None:
    """Compare fresh structural authored inputs without adopting their behavior."""
    from agentworks.bootstrap import load_request_registry
    from agentworks.resources.declaration_inputs import declaration_inputs

    with db.snapshot():
        registry = load_request_registry(config, warn=False, probe_host_readiness=False, live_database=db)
        current = declaration_inputs(registry, (("agent", candidate.agent.name),))
    require_unchanged("agent", candidate.agent.name, candidate.declaration_inputs, current)


def execute_setup(
    db: Database,
    config: Config,
    setup: ReinitSetup,
    *,
    declared_files: PreparedFiles,
    values: Mapping[str, str],
    held: NativeLockSet,
    log: InitLog,
) -> ReinitExecution:
    """Apply one prepared setup using supplied values and existing target authority.

    ``declared_files`` are the candidate's planned files with their sources
    captured; each change to them is recorded as it is made, so a failure
    keeps the changes before it. The ``env`` record is written first, since
    applying it needs nothing of the guest.
    """
    from agentworks.agents.initializer import create_agent_on_vm
    from agentworks.capabilities.base import RunContext
    from agentworks.env.record import EnvRecord, write_env
    from agentworks.git_credentials import credential_requests
    from agentworks.owner_setup.lifecycle import (
        apply_agent_setup,
        require_prepared_setup,
        require_setup_secrets_resolved,
        withdraw_outdated_emissions,
    )
    from agentworks.vms.admin_templates import resolve_live_template as resolve_admin_template
    from agentworks.vms.templates import resolve_live_template as resolve_vm_template

    candidate = setup.candidate
    agent, vm, registry = candidate.agent, setup.vm_node.row, candidate.registry
    name = agent.name

    def scoped_ctx(
        secret_names: tuple[str, ...], *, admin_access: VMAccess | None = None, agent_access: VMAccess | None = None
    ) -> RunContext:
        return RunContext(
            config=config,
            operation_scope=setup.scope,
            admin_access=admin_access,
            agent_access=agent_access,
            secrets=ScopedSecrets(values, secret_names),
        )

    credentials = credential_requests(setup.template_node.credentials, scoped_ctx)
    plans = () if setup.plan is None else (setup.plan,)
    require_prepared_setup(db, "agent", name, ("agent",), plans)
    require_setup_secrets_resolved(db, vm, setup.plan, values)
    with db.transaction():
        write_env(db, "agent", name, EnvRecord({"agent": candidate.env.entries}), operation="agent-reinit")
        env = stored_env(db, "agent", name)
    withdraw_outdated_emissions(db, registry, plans, operation="agent-reinit")
    failures: list[SetupFailure] = []
    applied = None
    converted = None
    try:
        from agentworks.declared_files.apply import direct_checkpoint

        applied_files = create_agent_on_vm(
            vm,
            config,
            registry,
            candidate.template,
            agent.linux_user,
            db=db,
            agent_name=name,
            credential_requests=credentials,
            logger=log,
            admin_git_force_safe_directory=resolve_admin_template(
                db, registry, vm.name, vm.admin_template
            ).git_force_safe_directory,
            mise_enabled=resolve_vm_template(db, registry, vm.name, vm.template).mise_enabled,
            declared_files=declared_files,
            values=values,
            files_checkpoint=direct_checkpoint(db, "agent", name, "agent", operation="agent-reinit"),
        )
        if setup.plan is not None:
            applied = apply_agent_setup(
                db,
                config,
                registry,
                plan=setup.plan,
                failures=failures,
                vm=vm,
                username=agent.linux_user,
                values=values,
                logger=log,
                held=held,
                operation="agent-reinit",
                reserved=applied_files.reserved,
            )
        _replay_grants(db, config, setup, held=held, log=log)
        from agentworks.legacy_claude import checkpoint_conversion, legacy_component

        if (
            candidate.candidate_overlay is not None
            and not failures
            and candidate.original_overlay is not None
            and legacy_component(candidate.original_overlay) is not None
        ):
            with db.transaction():
                checkpoint_conversion(db, candidate.original_overlay, candidate.candidate_overlay.payload)
                converted = db.instance_state.get_desired_overlay("agent", name)
    except KeyboardInterrupt:
        with suppress(BaseException):
            output.warn(
                f"Cancelling agent reinit '{name}'. The agent may be in a partial state. "
                f"Re-run 'agent reinit {name}' to retry. Operation log: {log.display_path}"
            )
        raise
    except AgentworksError as error:
        if error.entity_kind is None and error.entity_name is None:
            error.entity_kind, error.entity_name = "agent", name
        raise
    except Exception as error:
        raise ExternalError(
            f"reinitializing agent: {error}",
            entity_kind="agent",
            entity_name=name,
            hint=f"Operation log: {log.display_path}",
        ) from error
    return ReinitExecution(tuple(failures), applied, converted, env)


def _replay_grants(db: Database, config: Config, setup: ReinitSetup, *, held: NativeLockSet, log: InitLog) -> None:
    """Reconcile the recorded ledger; a newly observed uncovered group is joined only."""
    from agentworks.agents.grants import join_workspace_group
    from agentworks.workspaces.backends.vm import admin_access

    agent, vm = setup.candidate.agent, setup.vm_node.row
    reconciled = 0
    for name in db.list_granted_workspaces(agent.name):
        workspace = db.get_workspace(name)
        if workspace is None:
            output.warn(
                f"agent '{agent.name}': skipping stale grant for workspace '{name}' (workspace no longer exists)"
            )
        elif join_workspace_group(admin_access(vm, config, log), held, workspace, agent.name, agent.linux_user):
            reconciled += 1
        else:
            output.detail(
                f"agent '{agent.name}': skipped workspace '{name}': its group is gone, so it is being deleted"
            )
    if reconciled:
        output.info(f"Reconciled {output.count(reconciled, 'workspace grant')}")
