"""Detached agent target comparisons and sanitized terminal result metadata."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from agentworks import output
from agentworks.errors import AgentworksError, StateError, UserAbort
from agentworks.harness_setup.outcomes import sanitize_setup_diagnostic
from agentworks.native_locks import NativeLockBusyError
from agentworks.recheck import agent_fields, require_unchanged, vm_fields

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.db import AgentRow, Database, VMRow
    from agentworks.declared_files.prepare import CapturedSources
    from agentworks.harness_setup.inputs import SetupInputs
    from agentworks.native_locks import LockRequest
    from agentworks.recheck import LayerInputs
    from agentworks.resources.declaration_inputs import DeclarationInputs

    from ._reinit import ReinitSetup


@dataclass(frozen=True)
class AgentTarget:
    """Detached value-free preparation evidence, not a live execution graph.

    ``captured_files`` holds each source the agent's declared files name,
    which the coordinator captures once per batch after confirmation; the
    worker writes them for the plan it rebuilds from ``template``, which it
    compares. A blocked agent's is empty.
    """

    agent: AgentRow
    vm: VMRow
    request: LockRequest
    declaration: tuple[object, ...]
    template: ResolvedAgentTemplate
    layers: LayerInputs
    inputs: SetupInputs | None
    secret_names: tuple[str, ...]
    captured_files: CapturedSources = field(repr=False)
    declaration_inputs: DeclarationInputs = field(repr=False)
    blocked: str | None = None

    @property
    def name(self) -> str:
        return self.agent.name


@dataclass(frozen=True)
class AgentBatchResult:
    name: str
    status: Literal["success", "failed", "blocked", "skipped", "canceled"]
    reason: str = ""
    log_path: str | None = None
    cleanup_errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentWork:
    """An admitted target with its resolved secrets, and what each was read from where its backend named it."""

    target: AgentTarget
    values: dict[str, str] = field(repr=False)
    selected_identifiers: Mapping[str, str]


def snapshot(setup: ReinitSetup, captured_files: CapturedSources, *, blocked: str | None = None) -> AgentTarget:
    candidate = setup.candidate
    return AgentTarget(
        candidate.agent,
        candidate.vm,
        candidate.request,
        candidate.declaration,
        candidate.template,
        setup.layers,
        setup.inputs,
        setup.secret_names,
        captured_files,
        candidate.declaration_inputs,
        blocked,
    )


def recheck_target(db: Database, target: AgentTarget) -> None:
    """Reject a selected incarnation or route replaced during preparation."""
    from ._reinit import declaration

    require_unchanged("agent", target.name, agent_fields(target.agent), agent_fields(db.get_agent(target.name)))
    require_unchanged("vm", target.vm.name, vm_fields(target.vm), vm_fields(db.get_vm(target.vm.name)))
    require_unchanged("agent", target.name, target.declaration, declaration(db, target.name))


def failed(
    name: str,
    error: BaseException | str,
    *,
    values: Mapping[str, str] | None = None,
    log_path: str | None = None,
    status: Literal["failed", "blocked", "skipped", "canceled"] | None = None,
) -> AgentBatchResult:
    """Freeze an external failure without retaining exceptions, graphs or values."""
    selected = status or (
        "blocked"
        if isinstance(error, NativeLockBusyError)
        else "canceled"
        if isinstance(error, (KeyboardInterrupt, UserAbort))
        else "failed"
    )
    reason = str(error)
    if isinstance(error, AgentworksError) and error.hint:
        reason += f" {error.hint}"
    return AgentBatchResult(
        name,
        selected,
        sanitize_setup_diagnostic(reason, redactions=tuple((values or {}).values())),
        log_path,
    )


def render(results: tuple[AgentBatchResult, ...]) -> None:
    """One summary line per target, in the role its outcome calls for."""
    for result in results:
        target = output.selected_target(f"agent:{result.name}")
        warned = bool(result.cleanup_errors) or (target is not None and target.warned.is_set())
        if result.status in ("failed", "blocked"):
            emit = output.error
        elif result.status != "success" or warned:
            emit = output.warn
        else:
            emit = output.result
        status = "success with warnings" if result.status == "success" and warned else result.status
        with output.target_output(f"agent:{result.name}"):
            reason = f": {result.reason}" if result.reason else ""
            log = f"log {result.log_path}" if result.log_path else "no log: target did not reach logged execution"
            emit(f"agent '{result.name}': {status}{reason}; {log}")
            for diagnostic in result.cleanup_errors:
                output.warn(f"agent '{result.name}' cleanup: {diagnostic}")


def require_success(results: tuple[AgentBatchResult, ...]) -> None:
    count = sum(result.status != "success" for result in results)
    if count:
        raise StateError(f"{count} agent(s) could not complete reinit", entity_kind="agent")
    if any(result.cleanup_errors for result in results):
        raise StateError("agent reinit cleanup did not complete cleanly", entity_kind="agent")
