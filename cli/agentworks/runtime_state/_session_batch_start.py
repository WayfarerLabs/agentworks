"""Independent launch/restart workers, with validation before native release."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import agentworks.sessions.manager as sessions
from agentworks.db import DatabaseOpenPlan, SchemaState, SessionStatus, VMStatus, inspect_schema, open_database_safely
from agentworks.errors import StateError, UserAbort
from agentworks.execution import cancellation
from agentworks.native_locks import NativeLockBusyError
from agentworks.orchestration.secrets import ScopedSecrets, secret_union
from agentworks.recheck import require_unchanged, session_fields

from ._session_batch_models import SessionBatchResult, SessionTarget, failed, recheck, recheck_declarations, with_log

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from agentworks.capabilities.harness_integration import HarnessLaunchIntent
    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.resources import Registry
    from agentworks.vms.nodes import LiveVMNode

    from ._session_batch_models import SessionBatchOperation


@dataclass(frozen=True)
class StartWork:
    """One admitted launch's owned projection, never an all-target value lookup."""

    target: SessionTarget
    values: dict[str, str] = field(repr=False)


def _failure(
    target: SessionTarget, error: BaseException, values: Mapping[str, str], db: Database | None
) -> SessionBatchResult:
    return failed(
        target,
        error,
        status="blocked"
        if isinstance(error, NativeLockBusyError)
        else "canceled"
        if isinstance(error, (KeyboardInterrupt, UserAbort))
        else "failed",
        redactions=tuple(values.values()),
        db=db,
    )


def execute_start(
    target: SessionTarget,
    *,
    database_path: Path,
    config: Config,
    values: Mapping[str, str],
    operation: SessionBatchOperation,
    force: bool,
    intent: HarnessLaunchIntent,
) -> SessionBatchResult:
    """Use only an owned value projection, DB facade, graph, set and log."""
    from agentworks.bootstrap import load_request_registry
    from agentworks.manifests import RESOURCES_DIRNAME, load_manifests
    from agentworks.owner_setup.outcomes import sanitize_setup_diagnostic
    from agentworks.resources.declaration_inputs import declaration_inputs
    from agentworks.vms.nodes import live_vm_node

    if target.blocked is not None:
        return failed(target, target.blocked, status="blocked")
    owned_values = dict(values)
    result: SessionBatchResult | None = None
    db: Database | None = None
    cleanup_errors: list[str] = []
    try:
        # The caller retains its database-use lease through dispatch. Workers
        # join current state only; they never migrate or bootstrap it.
        inspection = inspect_schema(database_path)
        if inspection.state is not SchemaState.CURRENT:
            raise StateError("session worker requires an existing current state database", entity_kind="database")
        db = open_database_safely(database_path, DatabaseOpenPlan(inspection), create_backup=False).database
        cancellation.checkpoint()
        manifests = load_manifests(config.source_path.parent / RESOURCES_DIRNAME)
        registry = load_request_registry(config, manifests, live_database=db)
        with db.snapshot():
            structural = load_request_registry(config, manifests, live_database=db, probe_host_readiness=False)
            require_unchanged(
                "session", target.name, target.declarations, declaration_inputs(structural, (("session", target.name),))
            )
        node = live_vm_node(db, config, registry, target.vm)
        with node.locked(target.request):
            result = _execute_locked(
                target,
                db=db,
                config=config,
                registry=registry,
                node=node,
                values=owned_values,
                operation=operation,
                force=force,
                intent=intent,
            )
    except BaseException as error:
        if result is None:
            result = _failure(target, error, owned_values, None)
        else:
            cleanup_errors.append(
                sanitize_setup_diagnostic(f"native authority cleanup: {error}", redactions=owned_values.values())
            )
    finally:
        if db is not None:
            try:
                db.close()
            except BaseException as error:
                cleanup_errors.append(
                    sanitize_setup_diagnostic(f"database facade cleanup: {error}", redactions=owned_values.values())
                )
        owned_values.clear()
    assert result is not None
    return replace(result, cleanup_errors=result.cleanup_errors + tuple(cleanup_errors)) if cleanup_errors else result


def _execute_locked(
    target: SessionTarget,
    *,
    db: Database,
    config: Config,
    registry: Registry,
    node: LiveVMNode,
    values: Mapping[str, str],
    operation: SessionBatchOperation,
    force: bool,
    intent: HarnessLaunchIntent,
) -> SessionBatchResult:
    """Freeze all remote and validation outcomes while target authority is held."""
    from agentworks.secrets.orchestration import compute_needed_secrets
    from agentworks.vms import manager as vms

    context = None
    log_path = None
    try:
        current = recheck(db, target)
        recheck_declarations(db, config, target)
        context = vms.prepare_vm_runtime(
            db,
            config,
            registry,
            target.vm,
            vm_node=node,
            resolve_secret=ScopedSecrets(values, target.secret_names).get,
        )
        if context.observed_status is not VMStatus.RUNNING:
            raise StateError("prepared parent VM is no longer running", entity_kind="session", entity_name=target.name)
        definition = sessions.prepare_session_definition(
            db,
            config,
            registry,
            current,
            vm_node=node,
            replace_running=operation == "restart",
            running_restart_authorized=target.running_authorized,
            force=force,
            intent=intent,
        )
        prepared = sessions.prepare_session_launch(definition)
        names = frozenset(
            (
                *node.gate_secret_refs(),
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
        # A VM or agent reinit may rewrite what the ancestors' features emit meanwhile. The launch composes
        # what they emit now, so it refuses only when it needs a secret the batch did not resolve.
        require_unchanged("session", target.name, frozenset(), names - frozenset(target.secret_names))
        sessions.validate_session_values(prepared, values)
        cancellation.checkpoint()
        with vms.operation_log(target.vm.name, f"session-{operation}", redactions=tuple(values.values())) as log:
            log_path = log.display_path
            try:
                sessions.execute_session_start(prepared, secret_values=values, graph_secret_values=values, logger=log)
                final = db.get_session(target.name)
                require_unchanged("session", target.name, session_fields(target.session), session_fields(final))
                if final is None or final.desired_runtime_state != target.session.desired_runtime_state:
                    raise StateError("session target changed before final validation")
                if vms.observe_vm_runtime(context) is not VMStatus.RUNNING:
                    raise StateError("parent VM stopped before final validation")
                status = sessions.observe_session_runtime(
                    final,
                    admin=prepared.admin_access,
                    server=sessions.resolve_session_tmux_server(db, final),
                )
                if status is not SessionStatus.RUNNING:
                    raise StateError("final session observation does not satisfy running intent")
                recheck_declarations(db, config, target)
                result = SessionBatchResult(target.name, "success")
            except BaseException as error:
                result = _failure(target, error, values, db)
        return with_log(result, log_path)
    except BaseException as error:
        return with_log(_failure(target, error, values, db), log_path)
    finally:
        if context is not None:
            context.clear_values()
