"""A prepared launch binds an agent incarnation, not only its account and name."""

from __future__ import annotations

from contextlib import closing

import pytest

from agentworks.bootstrap import load_request_registry
from agentworks.db import Database, SessionMode
from agentworks.errors import StateConflictError
from agentworks.native_locks import LockRequest, native_locks
from agentworks.native_locks.rows import session_entity_for
from agentworks.sessions.manager import prepare_session_definition, require_launch_inputs_unchanged
from agentworks.vms.nodes import live_vm_node
from tests.workspaces._lifecycle_support import make_config as make_config
from tests.workspaces._lifecycle_support import seed
from tests.workspaces._lifecycle_support import stub_ssh_identity as stub_ssh_identity


@pytest.mark.windows
def test_prepared_launch_refuses_same_name_same_account_replacement(db: Database, make_config) -> None:
    seed(db)
    original = db.insert_agent("dev", "box", "agt-dev", template="default")
    session = db.insert_session(
        "run", "ws1", "default", SessionMode.AGENT, agent_name="dev", socket_path="/tmp/run.sock"
    )
    config = make_config()
    registry = load_request_registry(config, live_database=db)
    vm = db.get_vm("box")
    assert vm is not None
    definition = prepare_session_definition(
        db, config, registry, session, vm_node=live_vm_node(db, config, registry, vm)
    )
    persisted_session = db.get_session("run")
    assert persisted_session is not None
    request = LockRequest(exclusive=(session_entity_for(db, session),))
    with native_locks(db.path, request):
        require_launch_inputs_unchanged(definition)

    # Preserve the name-based session FK across a real transactional replacement.
    # The final relationships are valid; only the agent incarnation changes.
    with closing(Database(db.path)) as other, other.transaction():
        other._conn.execute("PRAGMA defer_foreign_keys = ON")
        other.delete_agent("dev")
        replacement = other.insert_agent("dev", "box", "agt-dev", template="default")
        assert replacement.agent_uuid != original.agent_uuid
        assert other.get_session("run") == persisted_session
        assert not other._conn.execute("PRAGMA foreign_key_check").fetchall()

    assert LockRequest(exclusive=(session_entity_for(db, session),)).modes() == request.modes()
    with native_locks(db.path, request), pytest.raises(StateConflictError) as refused:
        require_launch_inputs_unchanged(definition)
    assert (refused.value.entity_kind, refused.value.entity_name) == ("session", "run")
    assert db.get_session("run") == persisted_session
