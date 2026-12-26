"""Value-free SESSION plans and terminal, pre-release results."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from agentworks import output
from agentworks.db import DatabaseDriverError
from agentworks.errors import AgentworksError, StateError
from agentworks.harness_setup.outcomes import sanitize_setup_diagnostic
from agentworks.recheck import require_request_unchanged, require_unchanged, session_fields, vm_fields

if TYPE_CHECKING:
    from agentworks.config import Config
    from agentworks.db import Database, DesiredOverlayRecord, DesiredRuntimeState, SessionRow, VMRow
    from agentworks.native_locks import LockRequest
    from agentworks.resources.declaration_inputs import DeclarationInputs

type SessionBatchOperation = Literal["start", "restart", "stop", "stop-all"]


@dataclass(frozen=True)
class SessionTarget:
    session: SessionRow
    vm: VMRow
    request: LockRequest
    inputs: tuple[object, ...]
    overlay: DesiredOverlayRecord | None
    secret_names: tuple[str, ...] = ()
    running_authorized: bool = False
    previous_intent: DesiredRuntimeState | None = None
    intent_changed: bool = False
    blocked: str | None = None
    declarations: DeclarationInputs = field(default=(), repr=False)

    @property
    def name(self) -> str:
        return self.session.name


@dataclass(frozen=True)
class SessionBatchResult:
    name: str
    status: output.TargetStatus
    reason: str | None = None
    log_path: str | None = None
    missing_log: str | None = "target did not reach logged execution"
    parent_off: bool = False
    restore_intent: tuple[str, ...] | None = None
    cleanup_errors: tuple[str, ...] = ()


def failed(
    target: SessionTarget,
    error: BaseException | str,
    *,
    status: output.TargetStatus = "failed",
    redactions: tuple[str, ...] = (),
    db: Database | None = None,
) -> SessionBatchResult:
    detail = f"{error} {error.hint}" if isinstance(error, AgentworksError) and error.hint else str(error)
    reason = sanitize_setup_diagnostic(detail, redactions=redactions)[:500]
    restore = None
    if target.intent_changed and db is not None:
        from agentworks.intent_restore import restore_command, while_recorded

        restore = while_recorded(
            restore_command("session", target.name, target.previous_intent),
            recorded=target.session,
            stored=db.get_session(target.name),
        )
    return SessionBatchResult(target.name, status, reason=reason, restore_intent=restore)


def recheck(db: Database, target: SessionTarget) -> SessionRow:
    """Compare persisted identity, route, request and declarations under target authority."""
    import agentworks.sessions.manager as sessions
    from agentworks.sessions.manager._intent import session_request
    from agentworks.sessions.manager._runtime import launch_inputs

    current = sessions._require_session(db, target.name)
    workspace = sessions._require_workspace(db, current.workspace_name)
    vm = sessions._require_vm_for_workspace(db, workspace)
    require_unchanged("session", target.name, session_fields(target.session), session_fields(current))
    require_unchanged("vm", vm.name, (target.vm.name, vm_fields(target.vm)), (vm.name, vm_fields(vm)))
    require_unchanged("session", target.name, target.session.desired_runtime_state, current.desired_runtime_state)
    require_unchanged(
        "session", target.name, target.overlay, db.instance_state.get_desired_overlay("session", target.name)
    )
    agent = db.get_agent(current.agent_name) if current.agent_name is not None else None
    require_unchanged("session", target.name, target.inputs, launch_inputs(db, current, vm, workspace, agent))
    require_request_unchanged("session", target.name, target.request, session_request(db, current))
    return current


def with_log(result: SessionBatchResult, log_path: str | None) -> SessionBatchResult:
    return replace(result, log_path=log_path, missing_log=None if log_path else result.missing_log)


def recheck_declarations(db: Database, config: Config, target: SessionTarget) -> None:
    """Compare only selected authored inputs, without probing or resolving sources."""
    from agentworks.bootstrap import load_request_registry
    from agentworks.resources.declaration_inputs import declaration_inputs

    with db.snapshot():
        registry = load_request_registry(config, live_database=db, warn=False, probe_host_readiness=False)
        current = declaration_inputs(registry, (("session", target.name),))
    require_unchanged("session", target.name, target.declarations, current)


def restore_advice(db: Database, target: SessionTarget, result: SessionBatchResult) -> SessionBatchResult:
    """Refresh advisory intent restoration only, never a released target's runtime outcome."""
    if result.status not in {"failed", "blocked"} or not target.intent_changed:
        return result
    from agentworks.intent_restore import restore_command, while_recorded

    try:
        stored = db.get_session(target.name)
    except DatabaseDriverError:
        # Advisory text cannot claim an identity that could not be read, or
        # replace the authoritative runtime outcome with a diagnostic-read error.
        return replace(result, restore_intent=None)
    restore = while_recorded(
        restore_command("session", target.name, target.previous_intent),
        recorded=target.session,
        stored=stored,
    )
    return replace(result, restore_intent=restore)


def render(results: tuple[SessionBatchResult, ...]) -> None:
    from agentworks.intent_restore import restore_wording

    for result in results:
        label, subject = f"session:{result.name}", f"session '{result.name}'"
        detail = f": {result.reason}" if result.reason else ""
        if result.parent_off:
            detail += "; parent VM inactive, guest uninspected; recorded runtime evidence retained"
        if result.restore_intent is not None:
            detail += f"; {restore_wording(result.restore_intent)}"
        log = f"log {result.log_path}" if result.log_path else f"no log: {result.missing_log}"
        output.summarize_target(label, subject, result.status, f"{detail}; {log}", warned=bool(result.cleanup_errors))
        with output.target_output(label):
            for diagnostic in result.cleanup_errors:
                output.warn(f"Session '{result.name}' cleanup: {diagnostic}")


def require_success(results: tuple[SessionBatchResult, ...]) -> None:
    failures = sum(result.status != "success" or bool(result.cleanup_errors) for result in results)
    if failures:
        raise StateError(f"{failures} session(s) could not complete the requested operation", entity_kind="session")
