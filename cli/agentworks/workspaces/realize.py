"""The phase-free workspace realization body.

:func:`realize_workspace` is the choreography that makes a workspace
REAL: the bespoke mutation an orchestrator runs in its roll-forward,
between the boundary resolve and ``log.mark_realized``. It is domain
code with deliberately narrow duties: it frames no phases, resolves no
secrets, opens no gate, and re-checks nothing its caller already
validated (name shape, existence, VM anchoring). The calling
orchestrator owns all of that; this body owns only the mutation and
the mutation's own partial-state cleanup (files or a VS Code stub
written before the failure), which it attempts before re-raising.
The backend reports unconfirmed remote work or residual paths for inspection.
Rollback of a COMPLETED workspace belongs to the pending workspace node's
``teardown``, driven by the orchestrator's realization log.

Parity oracle: the mutation slice of the imperative ``workspaces
.manager.create_workspace``, exactly as ``session create
--new-workspace`` invoked it nested at the time this body was factored
out (same messages, same error wrapping, same grant-all
reconciliation, minus the nested command root's own registry build,
re-validation, and re-gate). The standalone ``workspace create`` now
runs this body too, so it is the SINGLE copy of the slice.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks import output
from agentworks.errors import AgentworksError, ExternalError
from agentworks.path_rendering import format_host_path

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from pydantic import BaseModel

    from agentworks.config import Config
    from agentworks.db import Database, VMRow
    from agentworks.declared_files.prepare import PreparedFiles
    from agentworks.env.applied import ScopeTable
    from agentworks.harness_setup.inputs import SetupInputs
    from agentworks.harness_setup.outcomes import SetupFailure
    from agentworks.instance_specs import InstanceOverlay
    from agentworks.native_locks import NativeLockSet
    from agentworks.resources.registry import Registry
    from agentworks.workspaces.templates import ResolvedTemplate


def realize_workspace(
    db: Database,
    config: Config,
    registry: Registry,
    *,
    name: str,
    vm: VMRow,
    template: ResolvedTemplate,
    overlay: InstanceOverlay[BaseModel] | None = None,
    defer_overlay_report: bool = False,
    setup_failures: list[SetupFailure],
    setup_inputs: SetupInputs | None = None,
    setup_values: Mapping[str, str] | None = None,
    declared_files: PreparedFiles,
    env: ScopeTable,
    held: NativeLockSet,
) -> Path:
    """Make workspace ``name`` real on ``vm``: create the on-VM
    directory from its RESOLVED template, generate the VS Code
    workspace stub, insert the DB row, and reconcile grant-all agents
    onto the new workspace's group.

    The calling orchestrator resolves the template, reports repo
    advisories, and checks VM usability before opening the activation
    gate. After any prompts, it repeats the VM init-status guard under
    the final lock set before calling this mutation body.

    Returns the VS Code workspace stub path, for callers with an
    open-in-VS-Code tail; callers without one ignore it. Core failures raise
    after attempting cleanup of confirmed partial state. Unconfirmed remote
    mutations can leave reported residue; the caller's realization log never
    marks a half-made workspace complete. Native setup failures join
    ``setup_failures`` while the row and setup progress are committed.

    The workspace's ``declared_files`` are applied once its directory exists
    and before its native setup, which leaves their paths alone, and recorded
    in the transaction that inserts the row; a create that fails removes them
    with the directory. ``env``, the table the workspace applies, is recorded
    in the same transaction.

    Runs under the caller's ``held`` set, which must cover
    :func:`workspace_create_request`; it acquires nothing.
    """
    from agentworks.agents.grants import materialize_grant_all_agents, workspace_group
    from agentworks.declared_files.apply import buffered_checkpoint
    from agentworks.vms.manager import operation_log
    from agentworks.workspaces.backends.vm import (
        admin_access,
        create_vm_workspace,
        delete_vm_workspace,
        generate_vscode_workspace,
    )
    from agentworks.workspaces.files_step import apply_workspace_files

    workspace_path: str | None = None
    vscode_path: Path | None = None

    def _cleanup() -> None:
        # The on-VM teardown (directory + the workspace's fresh Linux group)
        # is gated on workspace_path, which is set only once
        # create_vm_workspace RETURNS. So it covers failures AFTER a
        # successful create (the VS Code stub, the row insert), the same
        # window the directory cleanup already covered; the group teardown
        # rides along on exactly that window. The backend owns cleanup before
        # it returns, including unique clone attempts. It preserves and reports
        # unconfirmed or occupied reservations. With workspace_path unset here,
        # this layer must not guess a path and remove that unexplained residue.
        # The local stub goes whatever the on-VM removal does: that removal
        # raises when it cannot finish, and the stub must not outlive the row
        # this rollback never wrote.
        try:
            if workspace_path:
                delete_vm_workspace(vm, config, workspace_path, workspace_group(name), logger=log)
        finally:
            if vscode_path:
                vscode_path.unlink(missing_ok=True)

    def _safe_cleanup() -> None:
        # Rollback failures must not mask the original KI/exception. Surface
        # them as a warning (with workspace name and operation log path for the
        # user to follow up on) and continue propagating the original error.
        try:
            _cleanup()
        except Exception as cleanup_err:
            output.warn(
                f"rollback during workspace create '{name}' failed: {cleanup_err}. "
                f"VM may have residual files or VS Code workspace file. "
                f"Operation log: {log.display_path}"
            )

    from agentworks.harness_setup.lifecycle import require_prepared_setup
    from agentworks.workspaces.locks import workspace_create_request

    held.require(workspace_create_request(config, vm, name), database_path=db.path)
    require_prepared_setup(db, "workspace", name, ("workspace",), () if setup_inputs is None else (setup_inputs,))
    # The log closes exactly once, AFTER any rollback requests have been
    # logged. Closing earlier would write the "Finished" footer before the
    # rollback section, making the log misleading.
    with operation_log(
        vm.name, "workspace-create", redactions=tuple((setup_values or {}).values()) if setup_inputs else ()
    ) as log:
        try:
            output.info(f"Creating workspace '{name}' on VM '{vm.name}' (template: {template.name})...")
            workspace_path = create_vm_workspace(vm, config, name, template, logger=log)
            # The declared files come before native setup: a refusal stops the
            # create before setup changes anything, and setup leaves their paths alone.
            applied_files = apply_workspace_files(
                db,
                admin_access(vm, config, log).files(),
                name,
                workspace_path,
                admin_username=vm.admin_username,
                group=workspace_group(name),
                prepared=declared_files,
                checkpoint=buffered_checkpoint,
            )

            native_setup = None
            if setup_inputs is not None:
                from agentworks.harness_setup.lifecycle import apply_workspace_setup

                native_setup = apply_workspace_setup(
                    db,
                    config,
                    registry,
                    inputs=setup_inputs,
                    failures=setup_failures,
                    vm=vm,
                    root=workspace_path,
                    linux_group=workspace_group(name),
                    values=setup_values or {},
                    logger=log,
                    held=held,
                    operation="workspace-create",
                    reserved=applied_files.reserved,
                )

            vscode_path = generate_vscode_workspace(vm, config, name, workspace_path)
            output.detail(f"VS Code workspace: {format_host_path(vscode_path)}")

            from agentworks.env.record import EnvRecord, write_env
            from agentworks.instance_specs import persist_creation_overlay, refuse_orphan_creation_state

            with db.transaction():
                refuse_orphan_creation_state(db, "workspace", name)
                db.insert_workspace(
                    name,
                    workspace_path=workspace_path,
                    vm_name=vm.name,
                    template=template.name,
                    linux_group=workspace_group(name),
                )
                overlay_outcome = persist_creation_overlay(db, "workspace", name, overlay)
                write_env(db, "workspace", name, EnvRecord({"workspace": env.entries}), operation="workspace-create")
                if applied_files.entries:
                    from agentworks.declared_files.record import write_files

                    write_files(db, "workspace", name, "workspace", applied_files.entries, operation="workspace-create")
                if native_setup is not None:
                    from agentworks.harness_setup.state import write_native_setup

                    write_native_setup(db, "workspace", name, native_setup, operation="workspace-create")
                    if setup_inputs is not None and setup_inputs.artifact_snapshot is not None:
                        from agentworks.artifacts.state import write_capture

                        write_capture(
                            db,
                            "workspace",
                            name,
                            "workspace",
                            setup_inputs.artifact_snapshot,
                            operation="workspace-create",
                        )
        except KeyboardInterrupt:
            output.warn(f"Cancelling workspace create '{name}'... rolling back.")
            _safe_cleanup()
            raise
        except AgentworksError as e:
            _safe_cleanup()
            e.add_hint(f"Operation log: {log.display_path}")
            raise
        except Exception as e:
            _safe_cleanup()
            raise ExternalError(
                f"creating workspace: {e}",
                entity_kind="workspace",
                entity_name=name,
                hint=f"Operation log: {log.display_path}",
            ) from e

        from agentworks.instance_specs import report_overlay_outcome

        with report_overlay_outcome(None if defer_overlay_report else overlay_outcome):
            # Materialize grant_all agents onto the new workspace: one explicit
            # grant row plus the on-VM group membership per agent. Best-effort
            # (per-agent failures warn, they do not abort); the invariant,
            # ordering rationale, and KI handling live with the helper.
            materialize_grant_all_agents(db, config, vm, name, logger=log)

    from agentworks.harness_setup.outcomes import setup_completion_suffix

    setup_suffix = setup_completion_suffix(native_setup)
    output.info(f"Workspace '{name}' created{setup_suffix}")
    # vscode_path was assigned inside the try before the row insert;
    # reaching here means the body completed without raising, so it is
    # set. Assert for the type-checker.
    assert vscode_path is not None
    return vscode_path
