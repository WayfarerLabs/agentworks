"""Caller-owned SESSION preparation and one all-or-nothing secret boundary."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from contextvars import Context
from dataclasses import replace
from sys import exception
from threading import Event, Thread
from typing import TYPE_CHECKING

import agentworks.sessions.manager as sessions
from agentworks import output
from agentworks.db import DesiredRuntimeState, SessionStatus, VMStatus
from agentworks.errors import StateError
from agentworks.interrupts import interrupts_deferred
from agentworks.native_locks import NativeLockBusyError, native_locks, probe_locks
from agentworks.orchestration.secrets import secret_union
from agentworks.sessions.manager._intent import session_request
from agentworks.sessions.manager._runtime import launch_inputs

from ._session_batch_models import SessionTarget, recheck

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from contextlib import ExitStack

    from agentworks.capabilities.harness_integration import HarnessLaunchIntent
    from agentworks.config import Config
    from agentworks.db import Database, SessionRow
    from agentworks.resources import Registry
    from agentworks.secrets.resolver import Resolver
    from agentworks.sessions.manager import SessionLaunchDefinition
    from agentworks.vms.manager.runtime import VMRuntimeContext
    from agentworks.vms.nodes import LiveVMNode

    from ._models import SessionDeclaration
    from ._session_batch_models import SessionBatchOperation


@contextmanager
def preparing(label: str) -> Iterator[None]:
    """Report a slow common phase without giving the reporter authority or values."""
    output.info(label)
    finished = Event()
    drained = Event()
    presentation = output.capture_presentation()
    reporting_errors: list[BaseException] = []

    def heartbeat() -> None:
        with output.target("session-batch", presentation=presentation):
            while not finished.wait(5):
                try:
                    output.info(f"Still waiting: {label}")
                except BaseException as error:
                    reporting_errors.append(error)
                    return

    def report() -> None:
        try:
            Context().run(heartbeat)
        finally:
            drained.set()

    reporter = Thread(target=report, name="session-preparation-progress")
    try:
        with interrupts_deferred():
            reporter.start()
        yield
    finally:
        unwinding = exception()
        interrupted: KeyboardInterrupt | None = None
        while True:
            try:
                finished.set()
                if reporter.ident is not None:
                    # A CPython join interrupted by SIGINT can report a stopped
                    # thread prematurely. Its own acknowledgement proves exit
                    # from presentation before resource disposal, then we join.
                    while not drained.wait(0.1):
                        pass
                    reporter.join()
                break
            except KeyboardInterrupt as error:
                interrupted = interrupted or error
        if unwinding is None:
            if interrupted is not None:
                raise interrupted
            if reporting_errors:
                raise reporting_errors[0]


def snapshot(db: Database, session: SessionRow) -> SessionTarget:
    workspace = sessions._require_workspace(db, session.workspace_name)
    vm = sessions._require_vm_for_workspace(db, workspace)
    agent = db.get_agent(session.agent_name) if session.agent_name is not None else None
    return SessionTarget(
        session,
        vm,
        session_request(db, session),
        launch_inputs(db, session, vm, workspace, agent),
        db.instance_state.get_desired_overlay("session", session.name),
    )


def prepare(
    db: Database,
    config: Config,
    targets: list[SessionTarget],
    *,
    registry: Registry,
    resolver: Resolver,
    operation: SessionBatchOperation,
    intent: HarnessLaunchIntent,
    force: bool,
    confirm: Callable[[], None],
    stack: ExitStack,
    declarations: Mapping[str, SessionDeclaration],
) -> tuple[tuple[SessionTarget, ...], dict[str, VMRuntimeContext]]:
    from agentworks.secrets.orchestration import compute_needed_secrets
    from agentworks.vms import manager as vms
    from agentworks.vms.nodes import live_vm_node

    nodes: dict[str, LiveVMNode] = {}
    definitions: dict[str, SessionLaunchDefinition] = {}
    contexts: dict[str, VMRuntimeContext] = {}
    launching = operation in {"start", "restart"}
    # Complete local validation precedes consent. Busy authority is a target
    # outcome, not a common selection failure and never a lock-wait policy.
    for index, target in enumerate(targets):
        recheck(db, target)
        try:
            probe_locks(db.path, target.request)
        except NativeLockBusyError as error:
            targets[index] = target = replace(target, blocked=str(error))
        if target.vm.name not in nodes:
            nodes[target.vm.name] = live_vm_node(db, config, registry, target.vm)
        if launching and target.name not in declarations:
            definitions[target.name] = sessions.prepare_session_definition(
                db,
                config,
                registry,
                target.session,
                vm_node=nodes[target.vm.name],
                replace_running=operation == "restart",
                force=force,
                intent=intent,
            )
            compute_needed_secrets((definitions[target.name].env_target,), registry, allow_transient_auto_declare=True)
    observations = {}
    observable = (
        [
            target.session
            for target in targets
            if target.blocked is None and target.vm.desired_runtime_state is not DesiredRuntimeState.STOPPED
        ]
        if launching
        else []
    )
    if observable:
        observations = sessions.observe_session_statuses(observable, db=db, config=config, include_legacy=True)
    for index, target in enumerate(targets):
        authorized = operation == "restart" and observations.get(target.name) is SessionStatus.RUNNING
        targets[index] = replace(target, running_authorized=authorized)
        if launching and target.blocked is None:
            sessions.validate_session_observed_policy(
                target.session,
                observations.get(target.name, SessionStatus.UNKNOWN),
                replace_running=operation == "restart",
                force=force,
                intent=intent,
                running_restart_authorized=authorized,
            )
    confirm()
    desired = DesiredRuntimeState.RUNNING if launching else DesiredRuntimeState.STOPPED
    for index, target in enumerate(targets):
        if target.blocked is not None:
            continue
        try:
            with native_locks(db.path, target.request) as held:
                current = recheck(db, target)
                declaration = declarations.get(target.name)
                if declaration is not None:
                    # A runtime can exit or start while consent is open without
                    # changing its persisted row. Reobserve under this brief set
                    # before accepting either the declaration or its intent.
                    status = SessionStatus.UNKNOWN
                    if target.vm.desired_runtime_state is not DesiredRuntimeState.STOPPED:
                        status = sessions.observe_session_statuses(
                            [current],
                            db=db,
                            config=config,
                            include_legacy=True,
                        ).get(target.name, SessionStatus.UNKNOWN)
                    sessions.validate_session_observed_policy(
                        current,
                        status,
                        replace_running=operation == "restart",
                        force=force,
                        intent=intent,
                        running_restart_authorized=target.running_authorized,
                    )
                    declaration.accept(status)
                accepted = sessions.accept_session_runtime_state(db, current, state=desired, held=held)
                targets[index] = target = replace(
                    snapshot(db, accepted),
                    running_authorized=target.running_authorized,
                    previous_intent=current.desired_runtime_state,
                    intent_changed=current.desired_runtime_state != desired,
                    declarations=target.declarations,
                )
                if launching:
                    definitions[target.name] = sessions.prepare_session_definition(
                        db,
                        config,
                        registry,
                        accepted,
                        vm_node=nodes[target.vm.name],
                        replace_running=operation == "restart",
                        force=force,
                        intent=intent,
                        running_restart_authorized=target.running_authorized,
                    )
                    if target.vm.desired_runtime_state is DesiredRuntimeState.STOPPED:
                        # Keep accepted child intent, but do not prepare a gate
                        # or contact a parent already known to forbid launch.
                        targets[index] = replace(target, blocked="parent VM has stopped desired state")
        except NativeLockBusyError as error:
            targets[index] = replace(target, blocked=str(error))
    # Gates retain the existing memo, including failures. After guest
    # classification, only actual launch workloads join the completed union.
    for index, target in enumerate(targets):
        if target.blocked is not None:
            continue
        names = nodes[target.vm.name].gate_secret_refs()
        targets[index] = replace(target, secret_names=tuple(names))
        for name in names:
            resolver.register_name(name)
    for target in targets:
        name = target.vm.name
        if target.blocked is not None or name in contexts:
            continue
        output.info(f"Preparing VM '{name}' for session {operation}")
        context = vms.prepare_vm_runtime(
            db,
            config,
            registry,
            target.vm,
            resolve_secret=resolver.resolve_gate,
            vm_node=nodes[name],
        )
        contexts[name] = context
        stack.callback(context.clear_values)
        if context.observed_status is VMStatus.UNKNOWN:
            raise StateError("provider power observation is unknown", entity_kind="vm", entity_name=name)
        if launching:
            notice = f"VM '{name}': start completed during preparation."
            try:
                vms.activate_vm_runtime(context)
                stack.enter_context(context.node.hold_active())
                context.observed_status = vms.observe_vm_runtime(context)
                if context.observed_status is not VMStatus.RUNNING:
                    raise StateError("VM is not running after activation", entity_kind="vm", entity_name=name)
            except BaseException:
                if context.started:
                    # Reporting cannot replace the error or control already
                    # unwinding a known provider effect. No compensation runs.
                    with suppress(BaseException):
                        output.notice(notice)
                raise
            if context.started:
                output.notice(notice)
    prepared_launches = {}
    for index, target in enumerate(targets):
        if target.blocked is not None:
            continue
        provider_names = tuple(nodes[target.vm.name].gate_secret_refs())
        workload_names: tuple[str, ...] = ()
        if launching:
            try:
                with native_locks(db.path, target.request):
                    recheck(db, target)
                    prepared = sessions.prepare_session_launch(definitions[target.name])
                    prepared_launches[target.name] = prepared
            except NativeLockBusyError as error:
                targets[index] = replace(target, blocked=str(error))
                continue
            workload_names = tuple(
                dict.fromkeys(
                    (
                        *secret_union(prepared.secret_nodes),
                        *(
                            decl.name
                            for decl in compute_needed_secrets(
                                prepared.secret_targets,
                                registry,
                                allow_transient_auto_declare=True,
                            )
                        ),
                    )
                )
            )
            for name in workload_names:
                resolver.register_name(name)
        targets[index] = replace(
            target,
            secret_names=tuple(dict.fromkeys((*provider_names, *workload_names))),
        )
    output.info("Collecting the session batch secret union")
    resolver.resolve()
    for target in targets:
        if target.name in prepared_launches:
            values = {name: resolver.get(name) for name in target.secret_names}
            try:
                sessions.validate_session_values(prepared_launches[target.name], values)
            finally:
                values.clear()
    return tuple(targets), contexts
