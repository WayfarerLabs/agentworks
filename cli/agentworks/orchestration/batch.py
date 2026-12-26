"""Bounded admission of lifecycle targets using their native request closure.

Admission ordering is not native authority. Domains acquire and recheck their
own sets. Stop acquires on the coordinator and retains that set through its
completion acknowledgement; launch and reinit acquire inside the worker.
"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import suppress
from contextvars import Context
from dataclasses import dataclass, field
from threading import Event
from time import sleep
from typing import TYPE_CHECKING, Literal

from agentworks import output
from agentworks.errors import UserAbort
from agentworks.execution import cancellation
from agentworks.interrupts import interrupts_deferred
from agentworks.native_locks import LockMode, operation_label

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.native_locks import LockRequest


def is_batch_request(names: Sequence[str] | None, *, all_targets: bool, jobs: int | None) -> bool:
    """Recognize batch request forms without validating or selecting targets."""
    return (
        all_targets
        or jobs is not None
        or (isinstance(names, Sequence) and not isinstance(names, str) and len(names) > 1)
    )


type TargetStatus = Literal["success", "failed", "blocked", "skipped", "canceled"]
"""How one target of a batch ended."""


def summarize_target(
    kind: str, name: str, status: TargetStatus, detail: str, *, cleanup_errors: tuple[str, ...] = ()
) -> None:
    """Emit a batch target's one summary line, in the role its outcome calls for, then its cleanup errors.

    A success counts as one with warnings when its cleanup failed or when
    anything warned under the target's identity while the batch ran.
    """
    selected = output.selected_target(f"{kind}:{name}")
    warned = bool(cleanup_errors) or (selected is not None and selected.warned.is_set())
    if status in ("failed", "blocked"):
        emit = output.error
    elif status != "success" or warned:
        emit = output.warn
    else:
        emit = output.result
    shown = "success with warnings" if status == "success" and warned else status
    with output.target(selected):
        emit(f"{kind} '{name}': {shown}{detail}")
        for diagnostic in cleanup_errors:
            output.warn(f"{kind} '{name}' cleanup: {diagnostic}")


@dataclass(frozen=True)
class WorkerOutcome[R]:
    """Internal execution evidence, not a public or serialized domain result.

    Errors remain data, including worker KeyboardInterrupt and UserAbort.
    Domains freeze sanitized result metadata before disposing their resources.
    """

    value: R | None = field(default=None, repr=False)
    error: BaseException | None = field(default=None, repr=False)
    started: bool = False


@dataclass(frozen=True)
class CoordinatorError:
    """A target's coordinator-side failure, separate from remote evidence."""

    index: int
    phase: Literal["admit", "submit", "complete", "release"]
    error: BaseException = field(repr=False)


@dataclass(frozen=True)
class BatchResult[R]:
    """Input-ordered execution evidence after every submitted consumer drained."""

    outcomes: tuple[WorkerOutcome[R], ...]
    interrupted: bool
    coordinator_errors: tuple[CoordinatorError, ...]


class _SubmissionGate:
    """A submitted wrapper has no effects until its future has an owner."""

    def __init__(self) -> None:
        self.ready = Event()
        self.permitted = False

    def release(self) -> None:
        self.permitted = True
        self.ready.set()

    def abort(self) -> None:
        self.permitted = False
        self.ready.set()


def _conflict(first: LockRequest, second: LockRequest) -> bool:
    return bool(set(first.workspace_names) & set(second.workspace_names)) or any(
        entity in second.modes() and (mode is LockMode.EXCLUSIVE or second.modes()[entity] is LockMode.EXCLUSIVE)
        for entity, mode in first.modes().items()
    )


def _run[W, R](
    gate: _SubmissionGate,
    work: W,
    execute: Callable[[W], R],
    event: Event,
    identity: output.Target | None,
    presentation: output.Presentation,
    command: tuple[str, ...],
) -> WorkerOutcome[R]:
    def run() -> WorkerOutcome[R]:
        operation_label.set(command)
        with cancellation.bind(event), output.target(identity, presentation=presentation), output.worker():
            cancellation.checkpoint()
            try:
                return WorkerOutcome(value=execute(work), started=True)
            except BaseException as error:
                return WorkerOutcome(error=error, started=True)

    try:
        gate.ready.wait()
        if not gate.permitted:
            return WorkerOutcome(error=UserAbort("Target was not dispatched."))
        # Never copy the coordinator's native held sets, Resolver or other
        # ambient authority. Each submitted flow starts independently.
        return Context().run(run)
    except BaseException as error:
        return WorkerOutcome(error=error)


def dispatch[T, W, R](
    targets: Sequence[T],
    *,
    jobs: int,
    request: Callable[[T], LockRequest],
    label: Callable[[T], str],
    on_admit: Callable[[T], W],
    execute: Callable[[W], R],
    on_complete: Callable[[T, WorkerOutcome[R]], None] | None = None,
    on_release: Callable[[T], None] | None = None,
    cancel: Event | None = None,
) -> BatchResult[R]:
    """Attempt every branch unless the coordinator is explicitly interrupted.

    Hooks are fixed for the homogeneous command. ``on_admit`` acquires and
    rechecks stop authority, returning immutable remote work; launch/reinit
    return their worker input without acquiring coordinator-owned sets.
    Admission is strictly local, never guest or provider I/O. Its short
    ownership-publication span defers signals until successful return is owned.
    An admission failure cleans up its own partially acquired resources.

    Completion runs on the coordinator while its slot and request remain
    reserved. Actual coordinator Ctrl-C retries the same stored outcome, so
    receipt/CAS and notification callbacks must be idempotent. Completion
    errors are recorded separately and never replace remote evidence.
    ``on_release`` follows acknowledgement or finalized completion failure;
    it must tolerate retry after interrupted local release. Completion may
    make idempotent terminal validation reads, never dispatch or replay a
    mutation. Release remains strictly local. Worker exceptions never
    cancel their peers.
    """
    plans = tuple(targets)
    requests = tuple(request(target) for target in plans)
    identities = tuple(output.selected_target(label(target)) for target in plans)
    presentation = output.capture_presentation()
    command = operation_label.get()
    event = cancel if cancel is not None else Event()
    pending = list(range(len(plans)))
    active: dict[Future[WorkerOutcome[R]], int] = {}
    outcomes: dict[int, WorkerOutcome[R]] = {}
    errors: list[CoordinatorError] = []
    interrupted = False
    notice_attempted = False
    wait_failed = False

    def interrupt() -> None:
        nonlocal interrupted, notice_attempted
        while True:
            try:
                # Cancellation publication is local and idempotent. A later
                # interrupt cannot escape a caller's drain/shutdown handler.
                with interrupts_deferred():
                    interrupted = True
                    event.set()
                if not notice_attempted:
                    notice_attempted = True
                    # Reporting must not bypass gate denial, receipt
                    # reconciliation or owned-consumer shutdown.
                    with suppress(BaseException), output.target(None):
                        output.notice("Cancellation requested; draining submitted lifecycle work before exit.")
                return
            except KeyboardInterrupt:
                continue

    def abort_gate(gate: _SubmissionGate) -> None:
        while True:
            try:
                with interrupts_deferred():
                    gate.abort()
                return
            except KeyboardInterrupt:
                interrupt()

    def finish(index: int, outcome: WorkerOutcome[R], *, admitted: bool) -> None:
        if index in outcomes:
            return
        with output.target(identities[index]), cancellation.shield():
            while True:
                try:
                    if on_complete is not None:
                        on_complete(plans[index], outcome)
                    break
                except KeyboardInterrupt:
                    interrupt()
                except BaseException as error:
                    errors.append(CoordinatorError(index, "complete", error))
                    break
            while index not in outcomes:
                try:
                    # Release is local cleanup, never remote work. Publish
                    # retirement before delivering a pending signal, so an
                    # interrupt before active-map removal cannot repeat it.
                    with interrupts_deferred():
                        try:
                            if admitted and on_release is not None:
                                on_release(plans[index])
                        except KeyboardInterrupt:
                            raise
                        except BaseException as error:
                            errors.append(CoordinatorError(index, "release", error))
                        outcomes[index] = outcome
                except KeyboardInterrupt:
                    interrupt()

    executor = ThreadPoolExecutor(max_workers=jobs)
    try:
        while pending or active:
            try:
                if event.is_set():
                    interrupted = True
                    while pending:
                        index = pending[0]
                        finish(
                            index, WorkerOutcome(error=UserAbort("Target skipped after cancellation.")), admitted=False
                        )
                        pending.remove(index)
                else:
                    for index in tuple(pending):
                        if event.is_set() or len(active) >= jobs:
                            break
                        if any(_conflict(requests[index], requests[other]) for other in active.values()):
                            continue
                        admitted = False
                        gate = _SubmissionGate()
                        submitted: Future[WorkerOutcome[R]] | None = None
                        phase: Literal["admit", "submit"] = "admit"
                        try:
                            pending.remove(index)
                            with (
                                output.target(identities[index]),
                                interrupts_deferred(),
                            ):
                                work = on_admit(plans[index])
                                admitted = True
                            phase = "submit"
                            submitted = executor.submit(
                                _run, gate, work, execute, event, identities[index], presentation, command
                            )
                            active[submitted] = index
                            gate.release()
                        except BaseException as error:
                            # An interrupted submit may have created a future
                            # without returning it. The denied wrapper cannot
                            # mutate, and executor shutdown still drains it.
                            abort_gate(gate)
                            if isinstance(error, KeyboardInterrupt):
                                interrupt()
                            else:
                                errors.append(CoordinatorError(index, phase, error))
                            if submitted is None or submitted not in active:
                                finish(index, WorkerOutcome(error=error), admitted=admitted)
                if not active:
                    continue
                if wait_failed:
                    done = {future for future in active if future.done()}
                    if not done:
                        sleep(0.01)
                else:
                    done, _ = wait(active, timeout=0.1, return_when=FIRST_COMPLETED)
                for future in sorted(done, key=active.__getitem__):
                    index = active[future]
                    # Stored BaseException is data. Never rethrow worker KI
                    # from Future.result and mistake it for caller Ctrl-C.
                    worker_error = future.exception()
                    outcome = WorkerOutcome[R](error=worker_error) if worker_error is not None else future.result()
                    finish(index, outcome, admitted=True)
                    del active[future]
            except KeyboardInterrupt:
                interrupt()
            except BaseException as error:
                # Even a broken wait/report path must drain submitted work.
                # Fall back to observing futures, without resubmitting effects.
                errors.extend(CoordinatorError(index, "complete", error) for index in active.values())
                wait_failed = True
    finally:
        while True:
            try:
                executor.shutdown(wait=True)
                break
            except KeyboardInterrupt:
                interrupt()
    return BatchResult(tuple(outcomes[index] for index in range(len(plans))), interrupted, tuple(errors))
