"""Caller-owned agent batch preparation, one secret union and frozen outcomes."""

from __future__ import annotations

from contextlib import ExitStack, suppress
from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.db import DatabaseDriverError, VMStatus
from agentworks.declared_files.prepare import capture_files
from agentworks.errors import AgentworksError, StateError, UserAbort
from agentworks.native_locks import NativeLockBusyError, probe_locks
from agentworks.orchestration.batch import dispatch
from agentworks.orchestration.progress import preparing
from agentworks.owner_setup.outcomes import sanitize_setup_diagnostic, sanitize_setup_error
from agentworks.recheck import OwnerLayers, agent_fields, require_unchanged, require_vm_unchanged
from agentworks.secrets.policy import TtyInteractionPolicy

from ._reinit import accept_candidate, prepare_candidate, prepare_setup
from ._reinit_batch_models import AgentTarget, AgentWork, failed, render, require_success, snapshot
from ._reinit_worker import execute_agent

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentworks.config import Config
    from agentworks.db import AgentRow, Database
    from agentworks.declared_files.prepare import CapturedSources
    from agentworks.instance_specs import OverlayOutcome
    from agentworks.manifests import ManifestSet
    from agentworks.orchestration.batch import BatchResult
    from agentworks.secrets.resolver import Resolver

    from ._reinit import ReinitSetup
    from ._reinit_batch_models import AgentBatchResult


def _confirm(names: tuple[str, ...], *, yes: bool, interaction: TtyInteractionPolicy) -> None:
    output.info(f"Agent reinit: {', '.join(names)}")
    if yes:
        return
    if interaction is TtyInteractionPolicy.REFUSE:
        raise StateError("agent batch requires confirmation", hint="Pass --yes to approve the selected set.")
    if not output.confirm(f"Reinitialize these {len(names)} agent(s)?"):
        raise UserAbort("agent batch cancelled")


def _prepare(
    db: Database,
    config: Config,
    selected: Sequence[AgentRow],
    *,
    resources: ExitStack,
    yes: bool,
    update_template: str | None,
    spec: str | None,
    resolver: Resolver,
    interaction: TtyInteractionPolicy,
    planning: list[AgentTarget],
    manifests: ManifestSet,
) -> tuple[AgentTarget, ...]:
    """No worker starts until declarations, common routes and all required values are ready."""
    from agentworks.capabilities.base import RunContext
    from agentworks.git_credentials import announce_git_credentials
    from agentworks.instance_specs import render_overlay_outcome
    from agentworks.orchestration.readiness import preflight_all
    from agentworks.orchestration.secrets import secret_declarations
    from agentworks.ssh_config import sync_ssh_config
    from agentworks.vms import manager as vms

    setups: list[ReinitSetup] = []
    blocked: dict[str, str] = {}
    for row in selected:
        with output.target_output(f"agent:{row.name}"):
            candidate = prepare_candidate(
                db, config, name=row.name, update_template=update_template, spec=spec, manifests=manifests
            )
            require_unchanged("agent", row.name, agent_fields(row), agent_fields(candidate.agent))
            try:
                probe_locks(db.path, candidate.request)
            except NativeLockBusyError as error:
                blocked[row.name] = str(error)
            setup = prepare_setup(db, config, candidate)
            setups.append(setup)
            planning.append(snapshot(setup, {}, blocked=blocked.get(row.name)))

    def report_overlay(name: str, outcome: OverlayOutcome | None) -> None:
        with output.target_output(f"agent:{name}"):
            render_overlay_outcome(outcome)

    _confirm(tuple(row.name for row in selected), yes=yes, interaction=interaction)
    for index, setup in enumerate(setups):
        candidate = setup.candidate
        if candidate.agent.name not in blocked:
            try:
                with output.target_output(f"agent:{candidate.agent.name}"):
                    candidate, outcome = accept_candidate(db, candidate)
                    resources.callback(report_overlay, candidate.agent.name, outcome)
            except NativeLockBusyError as error:
                blocked[candidate.agent.name] = str(error)
        # Only this accepted agent declaration changes. Preserve the original
        # ancestor layers and applied env rather than adopting unrelated
        # concurrent intent.
        assert setup.layers.agent is not None
        layers = setup.layers._replace(agent=OwnerLayers(*candidate.declaration, setup.layers.agent.env))
        setup = replace(setup, candidate=candidate, layers=layers)
        setups[index] = setup
        planning[index] = snapshot(setup, {}, blocked=blocked.get(candidate.agent.name))
    # Once confirmed, each distinct source the unblocked agents declare is captured once; their workers write it.
    plans = {setup.candidate.agent.name: setup.candidate.files for setup in setups}
    plans = {name: plan for name, plan in plans.items() if name not in blocked}
    sources = capture_files(*plans.values())
    captured: dict[str, CapturedSources] = {
        name: {source: sources[source] for source in plan.sources} for name, plan in plans.items()
    }
    for setup in setups:
        if setup.candidate.agent.name not in blocked:
            resolver.register(secret_declarations(setup.secret_names, setup.candidate.registry))
    contexts = {}
    for index, setup in enumerate(setups):
        candidate = setup.candidate
        if candidate.agent.name in blocked:
            continue
        if candidate.vm.name not in contexts:
            output.info(f"Preparing VM '{candidate.vm.name}' for agent reinit")
            require_vm_unchanged(db, candidate.vm)
            vms.require_vm_ssh_boundary(db, config, candidate.vm)
            context = vms.prepare_vm_runtime(
                db,
                config,
                candidate.registry,
                candidate.vm,
                vm_node=setup.vm_node,
                resolve_secret=resolver.resolve_gate,
            )
            contexts[candidate.vm.name] = context
            resources.callback(context.clear_values)
            try:
                vms.activate_vm_runtime(context)
                resources.enter_context(context.node.hold_active())
                if vms.observe_vm_runtime(context) is not VMStatus.RUNNING:
                    raise StateError(
                        "VM is not running after agent preparation", entity_kind="vm", entity_name=candidate.vm.name
                    )
            except BaseException:
                if context.started:
                    with suppress(BaseException):
                        output.notice(f"VM '{candidate.vm.name}': start completed during preparation.")
                raise
            if context.started:
                output.notice(f"VM '{candidate.vm.name}': start completed during preparation.")
        context = contexts[candidate.vm.name]
        # Activation may establish a tailnet address, but cannot authorize a
        # different selected VM, binding or desired state.
        prepared_vm = replace(candidate.vm, tailscale_host=context.node.row.tailscale_host)
        require_vm_unchanged(db, prepared_vm)
        candidate = replace(candidate, vm=prepared_vm)
        setup = replace(setup, candidate=candidate)
        setups[index] = setup
        planning[index] = snapshot(setup, captured[candidate.agent.name])
        with output.target_output(f"agent:{candidate.agent.name}"), output.section("Preflight"):
            output.info(f"Checking agent-template/{candidate.template.name} for '{candidate.agent.name}'...")
            announce_git_credentials(setup.template_node.credentials)
            preflight_all(
                setup.nodes,
                RunContext(config=config, operation_scope=setup.scope),
                registry=candidate.registry,
                interaction=interaction,
            )
    output.info("Collecting the agent batch secret union")
    resolver.resolve()
    if any(target.blocked is None for target in planning):
        sync_ssh_config(config, db)
    return tuple(planning)


def run_agent_batch(
    db: Database,
    config: Config,
    selected: Sequence[AgentRow],
    *,
    jobs: int,
    yes: bool,
    update_template: str | None,
    spec: str | None,
    interaction: TtyInteractionPolicy,
) -> None:
    """Complete common preparation, then attempt each target under independent ownership."""
    from agentworks.bootstrap import load_request_registry
    from agentworks.manifests import RESOURCES_DIRNAME, load_manifests
    from agentworks.secrets.resolver import Resolver

    resolver: Resolver | None = None
    planning: list[AgentTarget] = []
    common_failure: StateError | None = None
    with ExitStack() as resources:
        try:
            with preparing(f"Planning agent reinit for {len(selected)} target(s)"):
                manifests = load_manifests(config.source_path.parent / RESOURCES_DIRNAME)
                registry = load_request_registry(config, manifests, include_live_resources=False)
                resolver = Resolver(config, registry, interaction=interaction)
                resources.callback(resolver.close)
                targets = _prepare(
                    db,
                    config,
                    selected,
                    resources=resources,
                    yes=yes,
                    resolver=resolver,
                    update_template=update_template,
                    spec=spec,
                    interaction=interaction,
                    planning=planning,
                    manifests=manifests,
                )
        except BaseException as error:
            redactions: list[str] = []
            resources.callback(redactions.clear)
            # A Resolver created inside failed common preparation is registered
            # for cleanup. Values remain scoped to that owned lifetime.
            if resolver is not None:
                for target in planning:
                    for name in target.secret_names:
                        with suppress(StateError):
                            redactions.append(resolver.get(name))
            if isinstance(error, AgentworksError):
                sanitize_setup_error(error, redactions=redactions)
            reason = sanitize_setup_diagnostic(str(error), redactions=redactions)
            with suppress(BaseException):
                render(
                    tuple(
                        failed(
                            row.name,
                            reason,
                            status="canceled" if isinstance(error, (KeyboardInterrupt, UserAbort)) else "skipped",
                        )
                        for row in selected
                    )
                )
            if isinstance(error, (AgentworksError, DatabaseDriverError, KeyboardInterrupt, SystemExit)):
                raise
            common_failure = StateError(reason, entity_kind="agent")
        if common_failure is not None:
            # Raise outside the original handler: an implicit exception context
            # must not restore unsanitized provider text.
            raise common_failure
        assert resolver is not None
        path = db.path

        cache = resolver

        def cached_values(target: AgentTarget) -> dict[str, str]:
            return {} if target.blocked is not None else {name: cache.get(name) for name in target.secret_names}

        def admit(target: AgentTarget) -> AgentWork:
            projection = cached_values(target)
            resources.callback(projection.clear)
            return AgentWork(target, projection, cache.selected_identifiers)

        def execute(work: AgentWork) -> AgentBatchResult:
            return execute_agent(work, database_path=path, config=config)

        batch: BatchResult[AgentBatchResult] | None = None
        reporter_diagnostic: str | None = None
        reporter_control: BaseException | None = None
        try:
            with preparing("Executing agent reinit; waiting for owned target work"):
                batch = dispatch(
                    targets,
                    jobs=jobs,
                    request=lambda target: target.request,
                    label=lambda target: f"agent:{target.name}",
                    on_admit=admit,
                    execute=execute,
                )
        except BaseException as error:
            if batch is None:
                # No published outcome exists to aggregate. Do not infer
                # target effects from an incomplete dispatch/reporting span.
                raise
            values = resolver.values
            try:
                reason = sanitize_setup_diagnostic(str(error), redactions=values.values())
                if isinstance(error, KeyboardInterrupt):
                    reporter_control = KeyboardInterrupt(reason)
                elif isinstance(error, UserAbort):
                    reporter_control = UserAbort(reason)
                elif isinstance(error, SystemExit):
                    reporter_control = SystemExit(
                        error.code
                        if error.code is None or isinstance(error.code, int)
                        else sanitize_setup_diagnostic(str(error.code), redactions=values.values())
                    )
                else:
                    reporter_diagnostic = f"Agent batch progress reporting: {reason}"
            finally:
                values.clear()
        assert batch is not None
        completed = []
        for target, outcome in zip(targets, batch.outcomes, strict=True):
            if outcome.value is not None:
                completed.append(outcome.value)
                continue
            projection = cached_values(target)
            try:
                completed.append(
                    failed(
                        target.name,
                        outcome.error or StateError("target was not dispatched"),
                        values=projection,
                        status="skipped"
                        if batch.interrupted and not outcome.started
                        else "canceled"
                        if batch.interrupted
                        else "failed",
                    )
                )
            finally:
                projection.clear()
        results = tuple(completed)
        diagnostics = []
        for completion_error in batch.coordinator_errors:
            target = targets[completion_error.index]
            projection = cached_values(target)
            try:
                reason = failed(target.name, completion_error.error, values=projection).reason
                diagnostics.append(
                    (completion_error.index, f"agent '{target.name}' coordinator {completion_error.phase}: {reason}")
                )
            finally:
                projection.clear()
        # Before the summary, whose line for a target says whether anything warned about it.
        for index, diagnostic in diagnostics:
            with output.target_output(f"agent:{targets[index].name}"):
                output.warn(diagnostic)
        render(results)
        if reporter_diagnostic is not None:
            output.warn(reporter_diagnostic)
        reporting_failed = bool(diagnostics) or reporter_diagnostic is not None
        if batch.interrupted:
            raise KeyboardInterrupt
        if reporter_control is not None:
            # Constructed from safe metadata and raised outside the handler;
            # no original reporter traceback/context travels past aggregation.
            if (
                isinstance(reporter_control, SystemExit)
                and reporter_control.code in (None, 0)
                and (reporting_failed or any(result.status != "success" or result.cleanup_errors for result in results))
            ):
                # A success-coded control cannot mask known batch failures.
                reporter_control = SystemExit(1)
            raise reporter_control
        if reporting_failed:
            raise StateError("agent reinit coordinator did not complete cleanly", entity_kind="agent")
        require_success(results)
