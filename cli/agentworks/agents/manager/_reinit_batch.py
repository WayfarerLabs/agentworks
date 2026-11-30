"""Caller-owned agent batch preparation, one secret union and frozen outcomes."""

from __future__ import annotations

from contextlib import ExitStack, suppress
from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.db import DatabaseDriverError, VMStatus
from agentworks.errors import AgentworksError, StateError, UserAbort
from agentworks.harness_setup.outcomes import sanitize_setup_diagnostic, sanitize_setup_error
from agentworks.native_locks import NativeLockBusyError, probe_locks
from agentworks.orchestration.batch import dispatch
from agentworks.orchestration.progress import preparing
from agentworks.recheck import agent_fields, require_unchanged, require_vm_unchanged
from agentworks.secrets.policy import TtyInteractionPolicy

from ._reinit import accept_candidate, prepare_candidate, prepare_setup
from ._reinit_batch_models import AgentTarget, AgentWork, failed, render, require_success, snapshot
from ._reinit_worker import execute_agent

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentworks.config import Config
    from agentworks.db import AgentRow, Database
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
    started_vms: list[str],
) -> tuple[AgentTarget, ...]:
    """No worker starts until declarations, common routes and all required values are ready."""
    from agentworks.capabilities.base import RunContext
    from agentworks.git_credentials import announce_git_credentials
    from agentworks.instance_specs import report_overlay_outcome
    from agentworks.orchestration.readiness import preflight_all
    from agentworks.orchestration.secrets import secret_declarations
    from agentworks.ssh_config import sync_ssh_config
    from agentworks.vms import manager as vms

    candidates = []
    blocked: dict[str, str] = {}
    for row in selected:
        candidate = prepare_candidate(db, config, name=row.name, update_template=update_template, spec=spec)
        require_unchanged("agent", row.name, agent_fields(row), agent_fields(candidate.agent))
        candidates.append(candidate)
        try:
            probe_locks(db.path, candidate.request)
        except NativeLockBusyError as error:
            blocked[row.name] = str(error)
    _confirm(tuple(row.name for row in selected), yes=yes, interaction=interaction)
    setups: list[ReinitSetup] = []
    for candidate in candidates:
        if candidate.agent.name not in blocked:
            try:
                candidate, outcome = accept_candidate(db, candidate)
                resources.enter_context(report_overlay_outcome(outcome))
            except NativeLockBusyError as error:
                blocked[candidate.agent.name] = str(error)
        setup = prepare_setup(db, config, candidate)
        setups.append(setup)
        planning.append(snapshot(setup, blocked=blocked.get(candidate.agent.name)))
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
            finally:
                if context.started:
                    started_vms.append(candidate.vm.name)
        context = contexts[candidate.vm.name]
        # Activation may establish a tailnet address, but cannot authorize a
        # different selected VM, binding or desired state.
        prepared_vm = replace(candidate.vm, tailscale_host=context.node.row.tailscale_host)
        require_vm_unchanged(db, prepared_vm)
        candidate = replace(candidate, vm=prepared_vm)
        setup = replace(setup, candidate=candidate)
        setups[index] = setup
        planning[index] = snapshot(setup)
        with output.section("Preflight"):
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
    from agentworks.secrets.resolver import Resolver

    resolver: Resolver | None = None
    planning: list[AgentTarget] = []
    started_vms: list[str] = []
    common_failure: StateError | None = None
    with ExitStack() as resources:
        try:
            with preparing(f"Planning agent reinit for {len(selected)} target(s)", target="agent-batch"):
                registry = load_request_registry(config, include_live_resources=False)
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
                    started_vms=started_vms,
                )
        except BaseException as error:
            for vm in started_vms:
                with suppress(BaseException):
                    output.notice(f"VM '{vm}': start completed during preparation.")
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

        def admit(target: AgentTarget) -> AgentWork:
            projection = {} if target.blocked is not None else {name: cache.get(name) for name in target.secret_names}
            resources.callback(projection.clear)
            return AgentWork(target, projection)

        def execute(work: AgentWork) -> AgentBatchResult:
            return execute_agent(work, database_path=path, config=config)

        with preparing("Executing agent reinit; waiting for owned target work", target="agent-batch"):
            batch = dispatch(
                targets,
                jobs=jobs,
                request=lambda target: target.request,
                label=lambda target: f"agent:{target.name}",
                on_admit=admit,
                execute=execute,
            )
        results = tuple(
            outcome.value
            or failed(
                target.name,
                outcome.error or StateError("target was not dispatched"),
                status="skipped"
                if batch.interrupted and not outcome.started
                else "canceled"
                if batch.interrupted
                else "failed",
            )
            for target, outcome in zip(targets, batch.outcomes, strict=True)
        )
        for completion_error in batch.coordinator_errors:
            if completion_error.phase in {"admit", "submit"}:
                continue
            target = targets[completion_error.index]
            projection = {name: resolver.get(name) for name in target.secret_names}
            try:
                current = results[completion_error.index]
                result = failed(target.name, completion_error.error, values=projection, log_path=current.log_path)
                results = tuple(
                    result if index == completion_error.index else item for index, item in enumerate(results)
                )
            finally:
                projection.clear()
        render(results)
        if batch.interrupted:
            raise KeyboardInterrupt
        require_success(results)
