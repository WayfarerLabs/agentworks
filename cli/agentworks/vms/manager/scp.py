"""Admin-account file copies through the held VM boundary."""

from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING

import agentworks.execution as execution
from agentworks.bootstrap import load_request_registry
from agentworks.execution.access import Admin
from agentworks.execution.copy import check_local_upload, copy_paths
from agentworks.native_locks import probe_locks
from agentworks.recheck import require_unchanged, require_vm_unchanged, workspace_fields
from agentworks.scp import parse_operands
from agentworks.workspaces.locks import workspace_copy_source_request

from ._helpers import _guard_incomplete_vm, _require_vm, _resolve_workspace_for_vm
from .boundary import gated_vm_boundary

if TYPE_CHECKING:
    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.secrets.policy import TtyInteractionPolicy


def scp_vm(
    db: Database,
    config: Config,
    source: str,
    destination: str,
    *,
    recursive: bool = False,
    workspace_name: str | None = None,
    interaction: TtyInteractionPolicy,
) -> int:
    """Copy one local path and one VM:path as the VM's admin account."""
    execution.resolve_ssh()
    operands = parse_operands(source, destination)
    vm = _require_vm(db, operands.name)
    _guard_incomplete_vm(vm, allow_failed_init=True)
    ws = _resolve_workspace_for_vm(db, vm, workspace_name)
    request = workspace_copy_source_request(ws) if ws is not None else None
    if request is not None:
        probe_locks(db.path, request)
    check_local_upload(operands, recursive=recursive)
    registry = load_request_registry(config, live_database=db)
    with (
        gated_vm_boundary(db, config, registry, vm, interaction=interaction) as (node, _resolver, _ctx),
        node.locked(request) if request is not None else nullcontext(),
    ):
        require_unchanged(
            "vm",
            vm.name,
            (vm.vm_uuid, vm.desired_runtime_state, vm.template, vm.admin_template),
            (node.row.vm_uuid, node.row.desired_runtime_state, node.row.template, node.row.admin_template),
        )
        require_vm_unchanged(db, node.row)
        if ws is not None:
            require_unchanged("workspace", ws.name, workspace_fields(ws), workspace_fields(db.get_workspace(ws.name)))
        return copy_paths(
            execution.vm_access(node.row, config, Admin()),
            operands,
            recursive=recursive,
            cwd=ws.workspace_path if ws else None,
        )
