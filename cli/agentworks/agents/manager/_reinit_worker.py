"""Owned agent reinit execution with cached values and terminal held validation."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks.db import DatabaseOpenPlan, SchemaState, VMStatus, inspect_schema, open_database_safely
from agentworks.declared_files.prepare import PreparedFiles
from agentworks.errors import StateError
from agentworks.execution import cancellation
from agentworks.orchestration.secrets import ScopedSecrets
from agentworks.owner_setup.outcomes import raise_setup_failures, sanitize_setup_diagnostic
from agentworks.recheck import require_request_unchanged, require_unchanged

from ._reinit import execute_setup, prepare_candidate, prepare_setup, validate_completion, validate_setup
from ._reinit_batch_models import AgentBatchResult, failed, recheck_target

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.native_locks import NativeLockSet
    from agentworks.owner_setup.lifecycle import OwnerSetupPlan

    from ._reinit import ReinitSetup
    from ._reinit_batch_models import AgentWork


def execute_agent(work: AgentWork, *, database_path: Path, config: Config) -> AgentBatchResult:
    """Never migrate, activate, prompt, resolve a source or share the caller's facade."""
    target = work.target
    values = work.values
    db: Database | None = None
    result: AgentBatchResult | None = None
    cleanup_errors: list[str] = []
    try:
        if target.blocked is not None:
            return failed(target.name, target.blocked, values=values, status="blocked")
        cancellation.checkpoint()
        inspection = inspect_schema(database_path)
        if inspection.state is not SchemaState.CURRENT:
            raise StateError("agent worker requires an existing current state database", entity_kind="database")
        db = open_database_safely(database_path, DatabaseOpenPlan(inspection), create_backup=False).database
        recheck_target(db, target)
        candidate = prepare_candidate(db, config, name=target.name)
        setup = prepare_setup(db, config, candidate)
        with setup.vm_node.locked(target.request) as held:
            result = _execute_locked(work, db=db, config=config, setup=setup, held=held)
    except BaseException as error:
        if result is None:
            result = failed(target.name, error, values=values)
        else:
            cleanup_errors.append(
                sanitize_setup_diagnostic(f"native authority cleanup: {error}", redactions=values.values())
            )
    finally:
        try:
            if db is not None:
                try:
                    db.close()
                except BaseException as error:
                    cleanup_errors.append(
                        sanitize_setup_diagnostic(f"database facade cleanup: {error}", redactions=values.values())
                    )
        finally:
            values.clear()
    assert result is not None
    return replace(result, cleanup_errors=(*result.cleanup_errors, *cleanup_errors)) if cleanup_errors else result


def _declared(plan: OwnerSetupPlan | None) -> OwnerSetupPlan | None:
    return None if plan is None else plan.declared()


def _execute_locked(
    work: AgentWork, *, db: Database, config: Config, setup: ReinitSetup, held: NativeLockSet
) -> AgentBatchResult:
    """Freeze setup and log-closure outcomes while original authority is retained."""
    from agentworks.execution.oplog import OperationLogFile
    from agentworks.vms import manager as vms

    target, values = work.target, work.values
    candidate = setup.candidate
    path = None
    try:
        recheck_target(db, target)
        require_unchanged("agent", target.name, target.declaration_inputs, candidate.declaration_inputs)
        validate_setup(db, config, setup)
        require_request_unchanged("agent", target.name, target.request, candidate.request)
        require_unchanged("agent", target.name, target.template, candidate.template)
        require_unchanged("agent", target.name, target.layers, setup.layers)
        # A VM reinit may rewrite what the VM's features emit meanwhile. That is no declaration, and setup
        # composes with what it is now, so it refuses only when it needs a secret the batch did not resolve.
        require_unchanged("agent", target.name, _declared(target.plan), _declared(setup.plan))
        unresolved = frozenset(setup.secret_names) - frozenset(target.secret_names)
        require_unchanged("agent", target.name, frozenset(), unresolved)
        context = vms.prepare_vm_runtime(
            db,
            config,
            candidate.registry,
            target.vm,
            vm_node=setup.vm_node,
            resolve_secret=ScopedSecrets(values, target.secret_names).get,
        )
        try:
            if context.observed_status is not VMStatus.RUNNING:
                raise StateError(
                    "prepared parent VM is no longer running", entity_kind="agent", entity_name=target.name
                )
            cancellation.checkpoint()
            log = OperationLogFile(target.vm.name, "agent-reinit", redactions=tuple(values.values()))
            path = log.display_path
            try:
                # The template compared above is the plan's, so the coordinator's bytes are its sources'.
                declared_files = PreparedFiles(candidate.files, target.captured_files, work.selected_identifiers)
                execution = execute_setup(
                    db, config, setup, declared_files=declared_files, values=values, held=held, log=log
                )
                raise_setup_failures(list(execution.failures))
                validate_completion(db, config, setup, execution)
                if vms.observe_vm_runtime(context) is not VMStatus.RUNNING:
                    raise StateError("parent VM stopped before final agent validation")
            finally:
                log.close()
            return AgentBatchResult(target.name, "success", log_path=path)
        finally:
            context.clear_values()
    except BaseException as error:
        return failed(target.name, error, values=values, log_path=path)
