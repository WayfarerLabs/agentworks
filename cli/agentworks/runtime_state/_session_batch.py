"""Explicit SESSION lifecycle batches, separate from family reconciliation."""

from __future__ import annotations

from contextlib import ExitStack, suppress
from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.db import DatabaseDriverError
from agentworks.errors import AgentworksError, StateError, UserAbort
from agentworks.orchestration.batch import BatchResult, dispatch
from agentworks.orchestration.progress import preparing

from ._service import _publisher
from ._session_batch_models import failed, render, require_success, restore_advice, with_log
from ._session_batch_prepare import prepare, snapshot

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from agentworks.capabilities.harness_integration import HarnessLaunchIntent
    from agentworks.config import Config
    from agentworks.db import Database, SessionRow
    from agentworks.manifests import ManifestSet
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
    manifests: ManifestSet | None = None,
) -> None:
    """Prepare all common prerequisites, attempt every target, then aggregate frozen receipts."""
    from agentworks.bootstrap import load_request_registry
    from agentworks.harness_setup.outcomes import sanitize_setup_diagnostic
    from agentworks.manifests import RESOURCES_DIRNAME, load_manifests
    from agentworks.resources.declaration_inputs import declaration_inputs
    from agentworks.secrets.resolver import Resolver

    from . import _session_batch_stop as stop
    from ._session_batch_start import StartWork, execute_start

    declarations = declarations or {}
    manifests = manifests if manifests is not None else load_manifests(config.source_path.parent / RESOURCES_DIRNAME)
    publishers = tuple(_publisher(declaration) for declaration in declarations.values())
    registry = load_request_registry(
        config,
        manifests,
        live_database=db,
        pending_publishers=publishers,
    )
    resolver = Resolver(config, registry, interaction=interaction)
    with ExitStack() as resources:
        resources.callback(resolver.close)
        with db.snapshot():
            structural = load_request_registry(
                config, manifests, live_database=db, pending_publishers=publishers, probe_host_readiness=False
            )
            planning = [
                replace(
                    snapshot(db, session), declarations=declaration_inputs(structural, (("session", session.name),))
                )
                for session in selected
            ]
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
        database_path = db.path

        def cached_values(target: SessionTarget) -> dict[str, str]:
            return {} if target.blocked is not None else {name: resolver.get(name) for name in target.secret_names}

        def admit(target: SessionTarget) -> StartWork:
            projection = cached_values(target)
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

        batch: BatchResult[SessionBatchResult] | None = None
        reporter_diagnostic: str | None = None
        reporter_control: BaseException | None = None
        try:
            with preparing(f"Executing session {operation}; waiting for owned target work"):
                if operation in {"stop", "stop-all"}:
                    batch = stop.dispatch_stops(db, tuple(states), jobs=jobs, contexts=contexts)
                else:
                    batch = dispatch(
                        targets,
                        jobs=jobs,
                        request=lambda target: target.request,
                        label=lambda target: f"session:{target.name}",
                        on_admit=admit,
                        execute=execute,
                    )
        except BaseException as error:
            if batch is None:
                # Without a published result, do not infer unknown effects.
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
                    reporter_diagnostic = f"Session batch progress reporting: {reason}"
            finally:
                values.clear()
        assert batch is not None
        completed = []
        for index, (target, outcome) in enumerate(zip(targets, batch.outcomes, strict=True)):
            receipt = states[index].receipt if states else outcome.value
            if receipt is not None:
                completed.append(receipt)
                continue
            projection = cached_values(target)
            try:
                synthesized = failed(
                    target,
                    outcome.error or StateError("target completion was not acknowledged"),
                    redactions=tuple(projection.values()),
                    status="skipped"
                    if batch.interrupted and not outcome.started
                    else "canceled"
                    if batch.interrupted
                    else "failed",
                )
                completed.append(with_log(synthesized, states[index].log_path) if states else synthesized)
            finally:
                projection.clear()
        results = tuple(completed)
        diagnostics = []
        for coordinator_error in batch.coordinator_errors:
            target = targets[coordinator_error.index]
            projection = cached_values(target)
            try:
                coordinator_reason = failed(
                    target, coordinator_error.error, redactions=tuple(projection.values())
                ).reason
                diagnostics.append(
                    (
                        coordinator_error.index,
                        f"session '{target.name}' coordinator {coordinator_error.phase}: {coordinator_reason}",
                    )
                )
            finally:
                projection.clear()
        results = tuple(restore_advice(db, target, result) for target, result in zip(targets, results, strict=True))
        # Before the summary, whose line for a target says whether anything warned about it.
        for index, diagnostic in diagnostics:
            with output.target_output(f"session:{targets[index].name}"):
                output.warn(diagnostic)
        render(results)
        if reporter_diagnostic is not None:
            output.warn(reporter_diagnostic)
        reporting_failed = bool(diagnostics) or reporter_diagnostic is not None
        if batch.interrupted:
            raise KeyboardInterrupt
        if reporter_control is not None:
            if (
                isinstance(reporter_control, SystemExit)
                and reporter_control.code in (None, 0)
                and (reporting_failed or any(result.status != "success" or result.cleanup_errors for result in results))
            ):
                reporter_control = SystemExit(1)
            raise reporter_control
        if reporting_failed:
            raise StateError("session batch coordinator did not complete cleanly", entity_kind="session")
        require_success(results)
