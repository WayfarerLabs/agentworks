"""Explicit SESSION lifecycle batches, separate from family reconciliation."""

from __future__ import annotations

from contextlib import ExitStack, suppress
from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks.db import DatabaseDriverError
from agentworks.errors import AgentworksError, StateError, UserAbort
from agentworks.orchestration.batch import dispatch

from ._service import _publisher
from ._session_batch_models import failed, render, require_success, restore_advice, with_log
from ._session_batch_prepare import prepare, preparing, snapshot

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from agentworks.capabilities.harness_integration import HarnessLaunchIntent
    from agentworks.config import Config
    from agentworks.db import Database, SessionRow
    from agentworks.secrets.policy import TtyInteractionPolicy

    from ._models import SessionDeclaration
    from ._session_batch_models import SessionBatchOperation, SessionBatchResult, SessionTarget


def run_parallel_session_batch(
    db: Database,
    config: Config,
    selected: Sequence[SessionRow],
    *,
    operation: SessionBatchOperation,
    force: bool,
    intent: HarnessLaunchIntent,
    interaction: TtyInteractionPolicy,
    jobs: int,
    confirm: Callable[[], None],
    declarations: Mapping[str, SessionDeclaration] | None = None,
) -> None:
    """Prepare all common prerequisites, attempt every target, then aggregate frozen receipts."""
    from agentworks.bootstrap import load_request_registry
    from agentworks.secrets.resolver import Resolver

    from . import _session_batch_stop as stop
    from ._session_batch_start import StartWork, execute_start

    declarations = declarations or {}
    registry = load_request_registry(
        config,
        live_database=db,
        pending_publishers=tuple(_publisher(declaration) for declaration in declarations.values()),
    )
    resolver = Resolver(config, registry, interaction=interaction)
    with ExitStack() as resources:
        resources.callback(resolver.close)
        planning = [snapshot(db, session) for session in selected]
        states: list[stop.StopState] = []
        unexpected_failure: StateError | None = None
        try:
            with preparing(f"Planning session {operation} for {len(selected)} target(s)"):
                targets, contexts = prepare(
                    db,
                    config,
                    planning,
                    registry=registry,
                    resolver=resolver,
                    operation=operation,
                    intent=intent,
                    force=force,
                    confirm=confirm,
                    stack=resources,
                    declarations=declarations,
                )
            if operation in {"stop", "stop-all"}:
                with preparing("Validating session teardown authority"):
                    stop.prepare_stops(
                        db,
                        config,
                        targets,
                        bulk=operation == "stop-all",
                        force=force,
                        contexts=contexts,
                        resolver=resolver,
                        cleanup=resources,
                        states=states,
                    )
        except BaseException as error:
            from agentworks.harness_setup.outcomes import sanitize_setup_diagnostic, sanitize_setup_error

            redactions: list[str] = []
            resources.callback(redactions.clear)
            for target in planning:
                for name in target.secret_names:
                    with suppress(StateError):
                        redactions.append(resolver.get(name))
            if isinstance(error, AgentworksError):
                sanitize_setup_error(error, redactions=tuple(redactions))
            logs = {state.work.target.name: state.log_path for state in states}
            render(
                tuple(
                    with_log(
                        failed(
                            target,
                            target.blocked or error,
                            db=db,
                            redactions=tuple(redactions),
                            status="blocked"
                            if target.blocked is not None
                            else "canceled"
                            if isinstance(error, (KeyboardInterrupt, UserAbort))
                            else "skipped",
                        ),
                        logs.get(target.name),
                    )
                    for target in planning
                )
            )
            if isinstance(error, Exception) and not isinstance(error, (AgentworksError, DatabaseDriverError)):
                diagnostic = sanitize_setup_diagnostic(
                    f"{type(error).__name__}: {error}",
                    redactions=tuple(redactions),
                )
                unexpected_failure = StateError(diagnostic, entity_kind="session")
            else:
                raise
        if unexpected_failure is not None:
            # Leave the raw exception's handler before raising its sanitized
            # replacement, so Python cannot retain it as implicit context.
            raise unexpected_failure from None
        if operation in {"stop", "stop-all"}:
            with preparing(f"Executing session {operation}; waiting for owned target work"):
                batch = stop.dispatch_stops(db, tuple(states), jobs=jobs, contexts=contexts)
            results = tuple(
                state.receipt or failed(state.work.target, StateError("target completion was not acknowledged"))
                for state in states
            )
        else:
            database_path = db.path

            def admit(target: SessionTarget) -> StartWork:
                projection = {name: resolver.get(name) for name in target.secret_names}
                resources.callback(projection.clear)
                return StartWork(target, projection)

            def execute(work: StartWork) -> SessionBatchResult:
                try:
                    return execute_start(
                        work.target,
                        database_path=database_path,
                        config=config,
                        values=work.values,
                        operation=operation,
                        force=force,
                        intent=intent,
                    )
                finally:
                    work.values.clear()

            with preparing(f"Executing session {operation}; waiting for owned target work"):
                batch = dispatch(
                    targets,
                    jobs=jobs,
                    request=lambda target: target.request,
                    label=lambda target: f"session:{target.name}",
                    on_admit=admit,
                    execute=execute,
                )
            results = tuple(
                outcome.value
                or failed(
                    target,
                    outcome.error or StateError("target was not dispatched"),
                    status="skipped"
                    if batch.interrupted and not outcome.started
                    else "canceled"
                    if batch.interrupted
                    else "failed",
                )
                for target, outcome in zip(targets, batch.outcomes, strict=True)
            )
        for coordinator_error in batch.coordinator_errors:
            if coordinator_error.phase in {"admit", "submit"}:
                # Completion already classified this same pre-execution error,
                # including external native refusal as blocked rather than failed.
                continue
            current = results[coordinator_error.index]
            # Raw coordinator exceptions may retain logs. Only sanitized
            # value-free metadata leaves this invocation's consumer lifetime.
            target = targets[coordinator_error.index]
            projection = {name: resolver.get(name) for name in target.secret_names}
            try:
                failure = failed(target, coordinator_error.error, redactions=tuple(projection.values()), db=db)
                results = tuple(
                    replace(
                        failure,
                        log_path=current.log_path,
                        missing_log=current.missing_log,
                        reason=f"{current.reason}; completion: {failure.reason}" if current.reason else failure.reason,
                    )
                    if index == coordinator_error.index
                    else result
                    for index, result in enumerate(results)
                )
            finally:
                projection.clear()
        results = tuple(restore_advice(db, target, result) for target, result in zip(targets, results, strict=True))
        render(results)
        if batch.interrupted:
            raise KeyboardInterrupt
        require_success(results)
