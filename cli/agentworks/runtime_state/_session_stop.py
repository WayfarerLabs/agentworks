"""Explicit stop repairs and tears down only after the shared secret barrier."""

from __future__ import annotations

import contextlib
from dataclasses import replace
from typing import TYPE_CHECKING

import agentworks.sessions.manager as sessions
from agentworks.db import DatabaseDriverError, SessionRuntimeSnapshot, SessionStatus
from agentworks.errors import StateConflictError, UserAbort

from ._models import Outcome
from ._prepare import OFF, _guest_stop_failure

if TYPE_CHECKING:
    from agentworks.db import SessionRow, VMRow
    from agentworks.execution.access import VMAccess
    from agentworks.vms.initializer.steps import InitLog

    from ._models import RuntimeInvocation


def _selected_session(invocation: RuntimeInvocation, expected: SessionRow) -> SessionRow:
    from agentworks.sessions.manager._lifecycle import _require_selected_session

    current = _require_selected_session(invocation.db, expected.name, expected.session_uuid)
    workspace = sessions._require_workspace(invocation.db, current.workspace_name)
    vm = sessions._require_vm_for_workspace(invocation.db, workspace)
    parent = dict(invocation.selection.session_routes)[expected.name]
    if (
        workspace.vm_name != parent
        or current.workspace_name != expected.workspace_name
        or vm.vm_uuid != invocation.vms[parent].vm_uuid
        or current.desired_runtime_state != expected.desired_runtime_state
        or SessionRuntimeSnapshot.from_session(current) != SessionRuntimeSnapshot.from_session(expected)
    ):
        raise StateConflictError(
            "session changed before bulk teardown", entity_kind="session", entity_name=expected.name
        )
    return current


def _completed(invocation: RuntimeInvocation, name: str, *, changed: bool) -> None:
    invocation.record(
        "session",
        name,
        observation=SessionStatus.STOPPED,
        observation_from_parent=invocation.stops[name].parent_off,
        outcome=Outcome.CHANGED if changed or name in invocation.accepted_changes else Outcome.UNCHANGED,
    )
    invocation.completed.add(("session", name))


def execute_public_stops(invocation: RuntimeInvocation) -> None:
    """Repair and execute ordinary named stop on the caller, inside its operation log."""
    with contextlib.ExitStack() as logs:
        _execute_public_stops(invocation, logs)


def _execute_public_stops(invocation: RuntimeInvocation, logs: contextlib.ExitStack) -> None:
    from agentworks.vms.manager import operation_log, require_vm_ssh_boundary

    live = []
    vm_logs: dict[str, InitLog] = {}
    vm_admins: dict[str, VMAccess] = {}

    def log_of(vm: VMRow) -> InitLog:
        if vm.name not in vm_logs:
            vm_logs[vm.name] = logs.enter_context(operation_log(vm.name, f"session-{invocation.operation}"))
        return vm_logs[vm.name]

    def admin_of(vm: VMRow) -> VMAccess:
        if vm.name not in vm_admins:
            vm_admins[vm.name] = sessions._identity_access(vm, invocation.config, None, logger=log_of(vm))
        return vm_admins[vm.name]

    for name, selected in invocation.sessions.items():
        parent = dict(invocation.selection.session_routes)[name]
        if invocation.unavailable("session", name):
            continue
        context = invocation.contexts[parent]
        try:
            current = _selected_session(invocation, selected)
            if context.observed_status in OFF:
                invocation.stops[name] = sessions.prepare_session_stop(
                    invocation.db, invocation.config, current, parent_off=True, force=invocation.force
                )
                continue
            require_vm_ssh_boundary(invocation.db, invocation.config, context.vm)
            workspace = sessions._require_workspace(invocation.db, current.workspace_name)
            invocation.stops[name] = sessions.PreparedSessionStop(
                db=invocation.db,
                config=invocation.config,
                session=current,
                workspace=workspace,
                vm=context.vm,
                admin_access=admin_of(context.vm),
                session_access=None,
                observed_status=SessionStatus.UNKNOWN,
                parent_off=False,
                force=invocation.force,
            )
            live.append(current)
        except (UserAbort, StateConflictError, DatabaseDriverError):
            raise
        except Exception as error:
            _guest_stop_failure(invocation, "session", name, parent, error)

    # These safe writes remain on the caller thread, after shared secret success.
    # Repair conflicts/writer failures must escape before any teardown is submitted.
    repaired = []
    for session in live:
        try:
            admin = invocation.stops[session.name].admin_access
            assert admin is not None
            repaired.append(
                sessions._ensure_pid(session, admin=admin, db=invocation.db)
                if sessions._needs_repair(session)
                else session
            )
        except (UserAbort, StateConflictError, DatabaseDriverError):
            raise
        except Exception as error:
            parent = invocation.stops[session.name].vm.name
            _guest_stop_failure(invocation, "session", session.name, parent, error)
    live = repaired
    for session in live:
        prepared_before_repair = invocation.stops[session.name]
        if (
            session.session_uuid != prepared_before_repair.session.session_uuid
            or session.run_id != prepared_before_repair.session.run_id
            or session.workspace_name != prepared_before_repair.session.workspace_name
            or session.desired_runtime_state != prepared_before_repair.session.desired_runtime_state
        ):
            raise StateConflictError(
                "session changed during bulk repair", entity_kind="session", entity_name=session.name
            )
        _selected_session(invocation, session)
        invocation.stops[session.name] = replace(prepared_before_repair, session=session)
    for name, prepared in tuple(invocation.stops.items()):
        if invocation.unavailable("session", name):
            continue
        try:
            current = _selected_session(invocation, prepared.session)
            if not prepared.parent_off:
                prepared = sessions.prepare_session_stop(
                    invocation.db, invocation.config, current, force=invocation.force, logger=log_of(prepared.vm)
                )
                invocation.stops[name] = prepared
        except (UserAbort, StateConflictError, DatabaseDriverError):
            raise
        except Exception as error:
            _guest_stop_failure(invocation, "session", name, prepared.vm.name, error)
            continue
        try:
            changed = sessions.execute_session_stop(prepared)
            _completed(invocation, name, changed=changed)
        except UserAbort:
            raise
        except Exception as error:
            invocation.fail("session", name, error)
