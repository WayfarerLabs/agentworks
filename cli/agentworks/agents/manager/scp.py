"""Direct-agent-account file copies through the held VM boundary."""

from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING

import agentworks.execution as execution
from agentworks.bootstrap import load_request_registry
from agentworks.errors import NotFoundError
from agentworks.execution.access import Admin, Agent
from agentworks.execution.copy import check_local_upload, copy_paths
from agentworks.native_locks import probe_locks
from agentworks.recheck import require_unchanged, workspace_fields
from agentworks.scp import parse_operands
from agentworks.vms.manager import gated_vm_boundary
from agentworks.workspaces.locks import workspace_copy_source_request

from ._common import _require_vm, _resolve_workspace_for_agent, agent_scope
from .access import _assert_agent_access_works, _require_access_preparation_unchanged

if TYPE_CHECKING:
    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.secrets.policy import TtyInteractionPolicy


def scp_agent(
    db: Database,
    config: Config,
    source: str,
    destination: str,
    *,
    recursive: bool = False,
    workspace_name: str | None = None,
    interaction: TtyInteractionPolicy,
) -> int:
    """Copy one local path and one AGENT:path without elevating the transfer."""
    execution.resolve_ssh()
    operands = parse_operands(source, destination)
    agent = db.get_agent(operands.name)
    if agent is None:
        raise NotFoundError(f"agent '{operands.name}' not found", entity_kind="agent", entity_name=operands.name)
    vm = _require_vm(db, agent.vm_name)
    ws = _resolve_workspace_for_agent(db, vm, agent, workspace_name)
    request = workspace_copy_source_request(ws) if ws is not None else None
    if request is not None:
        probe_locks(db.path, request)
    check_local_upload(operands, recursive=recursive)
    registry = load_request_registry(config, live_database=db)
    with (
        gated_vm_boundary(
            db, config, registry, vm, scope=agent_scope(db, vm.name, agent.name), interaction=interaction
        ) as (node, _resolver, _ctx),
        node.locked(request) if request is not None else nullcontext(),
    ):
        _require_access_preparation_unchanged(db, vm, node.row, agent)
        if ws is not None:
            require_unchanged("workspace", ws.name, workspace_fields(ws), workspace_fields(db.get_workspace(ws.name)))
            # Grants may have changed while activation or secret preparation prompted.
            _resolve_workspace_for_agent(db, node.row, agent, ws.name)
        access = execution.vm_access(node.row, config, Agent(agent.name, agent.linux_user))
        _assert_agent_access_works(access, execution.vm_access(node.row, config, Admin()), agent)
        return copy_paths(access, operands, recursive=recursive, cwd=ws.workspace_path if ws else None)
