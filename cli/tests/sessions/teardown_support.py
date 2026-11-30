"""Real database snapshots and local authority for stop-adapter tests."""

from __future__ import annotations

from contextlib import ExitStack
from typing import TYPE_CHECKING

from agentworks.bootstrap import build_registry
from agentworks.resources.declaration_inputs import declaration_inputs
from agentworks.runtime_state._session_batch_models import SessionTarget
from agentworks.runtime_state._session_batch_stop import StopState, StopWork
from agentworks.sessions.manager._intent import session_request
from agentworks.sessions.manager._runtime import launch_inputs
from agentworks.sessions.manager._teardown import prepare_dedicated_teardown
from tests.orchestrated_fixtures import PLUGINS_ENABLED, proxmox_site, write_operator_config
from tests.runtime_state.runtime_support import running_session, seed_vm
from tests.vm_access_support import Admin, RecordingVMAccess

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentworks.db import Database, SessionRow, SessionStatus
    from agentworks.execution.access import VMAccess


def prepared_stop_state(db: Database, session: SessionRow, *, access: VMAccess, force: bool = False) -> StopState:
    """Build the actual adapter input without common preparation or network I/O."""
    directory = db.path.parent / "stop-adapter-config"
    directory.mkdir(exist_ok=True)
    config = write_operator_config(directory, PLUGINS_ENABLED, manifests=[proxmox_site()])
    registry = build_registry(config, live_database=db, probe_host_readiness=False)
    workspace = db.get_workspace(session.workspace_name)
    assert workspace is not None
    vm = db.get_vm(workspace.vm_name)
    assert vm is not None
    agent = db.get_agent(session.agent_name) if session.agent_name is not None else None
    target = SessionTarget(
        session=session,
        vm=vm,
        request=session_request(db, session),
        inputs=launch_inputs(db, session, vm, workspace, agent),
        overlay=db.instance_state.get_desired_overlay("session", session.name),
        declarations=declaration_inputs(registry, (("session", session.name),)),
    )
    plan = prepare_dedicated_teardown(
        db, session, vm_name=vm.name, access=access, target_owns_session=True, force=force
    )
    return StopState(StopWork(target, plan, ()), ExitStack(), config)


def seeded_stop_states(db: Database, names: Sequence[str]) -> tuple[StopState, ...]:
    """Seed complete independent native identities on one actual test database."""
    seed_vm(db, "box")
    statuses: dict[str, SessionStatus] = {}
    states = []
    for name in names:
        running_session(db, statuses, name, "box")
        session = db.get_session(name)
        assert session is not None
        states.append(prepared_stop_state(db, session, access=RecordingVMAccess([], Admin())))
    return tuple(states)
