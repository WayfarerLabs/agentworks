"""SESSION stop: pure remote work and caller-owned locks, receipts and logs."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from threading import Event
from typing import TYPE_CHECKING

import agentworks.sessions.manager as sessions
from agentworks import output
from agentworks.db import PID_STOPPED, SessionMode, SessionRuntimeSnapshot, SessionStatus
from agentworks.errors import StateError, UserAbort
from agentworks.native_locks import NativeLockBusyError, native_locks
from agentworks.orchestration.batch import BatchResult, CoordinatorError, WorkerOutcome, dispatch
from agentworks.recheck import require_unchanged
from agentworks.sessions.manager import _teardown

from ._prepare import OFF
from ._session_batch_models import SessionBatchResult, SessionTarget, failed, recheck, recheck_declarations, with_log

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.execution.access import VMAccess
    from agentworks.secrets.resolver import Resolver
    from agentworks.vms.manager.runtime import VMRuntimeContext


@dataclass(frozen=True)
class LegacyTeardown:
    name: str
    access: VMAccess


@dataclass(frozen=True)
class StopWork:
    target: SessionTarget
    remote: _teardown.DedicatedTeardownPlan | LegacyTeardown | None
    redactions: tuple[str, ...] = field(repr=False)
    parent_off: bool = False


@dataclass
class StopState:
    """Caller-only authority; no instance is sent to a worker."""

    work: StopWork
    resources: ExitStack = field(repr=False)
    config: Config = field(repr=False)
    log_path: str | None = None
    held: ExitStack | None = field(default=None, repr=False)
    receipt: SessionBatchResult | None = None
    admin: VMAccess | None = field(default=None, repr=False)


def prepare_stops(
    db: Database,
    config: Config,
    targets: Sequence[SessionTarget],
    *,
    bulk: bool,
    force: bool,
    contexts: Mapping[str, VMRuntimeContext],
    resolver: Resolver,
    cleanup: ExitStack,
    states: list[StopState],
) -> None:
    """Repair and validate the complete authority set before wave one, under brief target sets."""
    from agentworks.sessions.manager._runtime_observation import checkpoint_session_identity
    from agentworks.vms import manager as vms

    for target in targets:
        resources = ExitStack()
        cleanup.callback(resources.close)
        values = {name: resolver.get(name) for name in target.secret_names}
        redactions = tuple(values.values())
        values.clear()
        remote: _teardown.DedicatedTeardownPlan | LegacyTeardown | None = None
        parent_off = target.blocked is None and contexts[target.vm.name].observed_status in OFF
        state = StopState(StopWork(target, remote, redactions, parent_off), resources, config)
        states.append(state)
        if target.blocked is None:
            try:
                with output.target_output(f"session:{target.name}"), native_locks(db.path, target.request):
                    current = recheck(db, target)
                    recheck_declarations(db, config, target)
                    require_unchanged(
                        "session",
                        target.name,
                        SessionRuntimeSnapshot.from_session(target.session),
                        SessionRuntimeSnapshot.from_session(current),
                    )
                    if not parent_off:
                        log = resources.enter_context(
                            vms.operation_log(
                                target.vm.name, "session-stop-all" if bulk else "session-stop", redactions=redactions
                            )
                        )
                        state.log_path = log.display_path
                        vms.require_vm_ssh_boundary(db, config, target.vm)
                        admin = sessions._identity_access(target.vm, config, None, logger=log)
                        state.admin = admin
                        if sessions._needs_repair(current):
                            current = sessions._ensure_pid(current, admin=admin, db=db)
                        elif (
                            current.socket_path is not None
                            and current.pid != PID_STOPPED
                            and current.tmux_server_start_ticks is None
                        ):
                            sessions._repair_session_pid(current, admin=admin, db=db)
                            current = sessions._require_session(db, target.name)
                        # Bulk stop uses only admin transport. Named targets retain
                        # direct owner verification, including force/checkpoint rules.
                        if bulk:
                            status = sessions.observe_session_statuses(
                                [current], db=db, config=config, include_legacy=True
                            ).get(target.name, SessionStatus.UNKNOWN)
                            if status is SessionStatus.UNKNOWN:
                                raise StateError(
                                    "session runtime state is unknown", entity_kind="session", entity_name=target.name
                                )
                            if status is SessionStatus.BROKEN and not force:
                                raise StateError(
                                    "session runtime requires explicit force recovery",
                                    entity_kind="session",
                                    entity_name=target.name,
                                )
                            access = admin
                            owns = current.mode == SessionMode.ADMIN.value
                        else:
                            prepared = sessions.prepare_session_stop(db, config, current, force=force, logger=log)
                            if prepared.checkpoint_only:
                                checkpoint_session_identity(
                                    db,
                                    current,
                                    vm=target.vm,
                                    admin=admin,
                                    server=sessions.resolve_session_tmux_server(db, current),
                                )
                                current = sessions._require_session(db, target.name)
                                prepared = sessions.prepare_session_stop(db, config, current, force=force, logger=log)
                            status = prepared.observed_status
                            access = prepared.session_access or admin
                            owns = True
                        if status is not SessionStatus.STOPPED:
                            if current.pid == PID_STOPPED:
                                raise StateError("session has live runtime evidence but is marked stopped")
                            if current.socket_path is None:
                                remote = LegacyTeardown(target.name, access)
                            else:
                                remote = _teardown.prepare_dedicated_teardown(
                                    db,
                                    current,
                                    vm_name=target.vm.name,
                                    access=access,
                                    target_owns_session=owns,
                                    force=force,
                                    deadline=_teardown.DEDICATED_TEARDOWN_TIMEOUT_SECONDS,
                                )
                        target = replace(target, session=current)
            except NativeLockBusyError as error:
                target = replace(target, blocked=str(error))
                with output.target_output(f"session:{target.name}"):
                    resources.close()
        state.work = StopWork(target, remote, redactions, parent_off)
    _teardown.validate_concurrent_dedicated_teardown_plans(
        [state.work.remote for state in states if isinstance(state.work.remote, _teardown.DedicatedTeardownPlan)]
    )


def admit(db: Database, state: StopState) -> StopWork:
    """Publish local authority only; no network operation runs under admission deferral."""
    target = state.work.target
    if target.blocked is not None:
        return state.work
    held = ExitStack()
    try:
        held.enter_context(native_locks(db.path, target.request))
        current = recheck(db, target)
        recheck_declarations(db, state.config, target)
        require_unchanged(
            "session",
            target.name,
            SessionRuntimeSnapshot.from_session(target.session),
            SessionRuntimeSnapshot.from_session(current),
        )
        state.held = held
        return state.work
    except BaseException:
        held.close()
        raise


def execute(work: StopWork) -> SessionBatchResult:
    """Pure remote teardown, returning only sanitized, value-free evidence."""
    if work.target.blocked is not None:
        return failed(work.target, work.target.blocked, status="blocked")
    try:
        if isinstance(work.remote, _teardown.DedicatedTeardownPlan):
            _teardown.execute_dedicated_teardown(work.remote)
        elif isinstance(work.remote, LegacyTeardown):
            from agentworks.sessions.manager._lifecycle import execute_legacy_teardown

            execute_legacy_teardown(work.remote.name, access=work.remote.access, running_authorized=True)
        return SessionBatchResult(work.target.name, "success", parent_off=work.parent_off)
    except BaseException as error:
        return failed(
            work.target,
            error,
            status="canceled" if isinstance(error, (KeyboardInterrupt, UserAbort)) else "failed",
            redactions=work.redactions,
        )


def complete(
    db: Database,
    state: StopState,
    outcome: WorkerOutcome[SessionBatchResult],
    *,
    context: VMRuntimeContext | None = None,
) -> None:
    """Acknowledge the same receipt on retry, never repeating native work or a failed CAS."""
    if state.receipt is None:
        target = state.work.target
        result = outcome.value
        if result is None:
            error = outcome.error or StateError("target was not dispatched")
            from agentworks.native_locks import NativeLockBusyError

            result = failed(
                target,
                error,
                status="blocked"
                if isinstance(error, NativeLockBusyError)
                else "skipped"
                if isinstance(error, UserAbort) and not outcome.started
                else "canceled"
                if isinstance(error, (KeyboardInterrupt, UserAbort))
                else "failed",
                redactions=state.work.redactions,
                db=db,
            )
        if result.status == "success" and state.work.remote is not None:
            try:
                if isinstance(state.work.remote, _teardown.DedicatedTeardownPlan):
                    _teardown.reconcile_dedicated_teardown(db, state.work.remote)
                else:
                    db.compare_and_set_session_stopped(SessionRuntimeSnapshot.from_session(target.session))
            except KeyboardInterrupt:
                raise
            except BaseException as error:
                result = failed(target, error, redactions=state.work.redactions, db=db)
        elif result.status == "success":
            from agentworks.vms.manager import observe_vm_runtime

            try:
                current = recheck(db, target)
                require_unchanged(
                    "session",
                    target.name,
                    SessionRuntimeSnapshot.from_session(target.session),
                    SessionRuntimeSnapshot.from_session(current),
                )
                if context is None:
                    raise StateError("stopped validation requires its prepared provider context")
                power = observe_vm_runtime(context)
                if state.work.parent_off:
                    if power not in OFF:
                        raise StateError("parent inactivity changed before stopped validation")
                elif power in OFF:
                    result = replace(result, parent_off=True)
                else:
                    from agentworks.db import VMStatus

                    if power is not VMStatus.RUNNING or state.admin is None:
                        raise StateError("parent power is unavailable for stopped validation")
                    status = sessions.observe_session_runtime(
                        current,
                        admin=state.admin,
                        server=sessions.resolve_session_tmux_server(db, current),
                    )
                    if status is not SessionStatus.STOPPED:
                        raise StateError("session stopped observation changed before completion")
            except KeyboardInterrupt:
                raise
            except BaseException as error:
                result = failed(target, error, redactions=state.work.redactions, db=db)
        if result.status == "success":
            try:
                recheck_declarations(db, state.config, target)
            except KeyboardInterrupt:
                raise
            except BaseException as error:
                result = failed(target, error, redactions=state.work.redactions, db=db)
        state.receipt = with_log(result, state.log_path)
    notify(state)


def notify(state: StopState) -> None:
    """Acknowledge a frozen receipt; interruption retries this without repeating CAS."""
    assert state.receipt is not None
    output.info(f"Session '{state.work.target.name}': {state.receipt.status}")


def release(state: StopState) -> None:
    """Close target log and release authority on its acquiring thread, idempotently."""
    try:
        state.resources.close()
    finally:
        if state.held is not None:
            state.held.close()
            state.held = None


def dispatch_stops(
    db: Database,
    states: tuple[StopState, ...],
    *,
    jobs: int,
    contexts: Mapping[str, VMRuntimeContext],
) -> BatchResult[SessionBatchResult]:
    """Share one cancellation owner across parallel dedicated and serial exact-legacy lanes."""
    cancel = Event()
    indices = {state.work.target.name: index for index, state in enumerate(states)}
    outcomes: dict[str, WorkerOutcome[SessionBatchResult]] = {}
    errors: list[CoordinatorError] = []
    interrupted = False
    parallel = tuple(state for state in states if not isinstance(state.work.remote, LegacyTeardown))
    legacy = tuple(state for state in states if isinstance(state.work.remote, LegacyTeardown))
    for lane, bound in ((parallel, jobs), (legacy, 1)):
        if not lane:
            continue
        batch = dispatch(
            lane,
            jobs=bound,
            request=lambda state: state.work.target.request,
            label=lambda state: f"session:{state.work.target.name}",
            on_admit=lambda state: admit(db, state),
            execute=execute,
            on_complete=lambda state, outcome: complete(
                db, state, outcome, context=contexts.get(state.work.target.vm.name)
            ),
            on_release=release,
            cancel=cancel,
        )
        interrupted = interrupted or batch.interrupted
        outcomes.update((state.work.target.name, outcome) for state, outcome in zip(lane, batch.outcomes, strict=True))
        errors.extend(
            replace(error, index=indices[lane[error.index].work.target.name]) for error in batch.coordinator_errors
        )
    return BatchResult(tuple(outcomes[state.work.target.name] for state in states), interrupted, tuple(errors))
