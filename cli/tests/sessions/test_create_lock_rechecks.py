"""Session create reads again under its lock set what it prepared from, and refuses what changed since."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks.errors import StateConflictError
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions import manager as session_manager
from agentworks.vms import manager as vm_manager
from tests.workspaces._lifecycle_support import Guest, seed
from tests.workspaces._lifecycle_support import guest as guest
from tests.workspaces._lifecycle_support import make_config as make_config
from tests.workspaces._lifecycle_support import stub_ssh_identity as stub_ssh_identity

if TYPE_CHECKING:
    from agentworks.db import Database


def test_a_session_for_an_existing_agent_refuses_its_layer_replaced_while_its_secrets_resolved(
    db: Database,
    make_config,  # noqa: ANN001
    guest: Guest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An ``agent reinit --spec`` finishing during the create's prompt: the graph was built from the old agent layer."""
    from agentworks.instance_specs import parse_instance_spec
    from agentworks.secrets.resolver import Resolver

    seed(db)
    db.insert_agent("a1", "box", "agt-a1", template="default")
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    resolve = Resolver.resolve

    def resolve_then_the_agent_layer_is_replaced(self: Resolver) -> None:
        resolve(self)
        db.instance_state.put_desired_overlay(
            "agent", "a1", parse_instance_spec("agent", '{"env":{"LATER":"y"}}').payload
        )

    monkeypatch.setattr(Resolver, "resolve", resolve_then_the_agent_layer_is_replaced)
    realized: list[object] = []
    monkeypatch.setattr("agentworks.sessions.manager._create._roll_forward", lambda *a, **k: realized.append(k))

    with pytest.raises(StateConflictError):
        session_manager.create_session(
            db,
            make_config(),
            name="s1",
            workspace="ws1",
            agent="a1",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert realized == []
    assert db.get_session("s1") is None


@pytest.mark.windows
def test_session_create_refuses_same_name_same_account_agent_recreation(
    db: Database,
    make_config,
    guest: Guest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import closing

    from agentworks.db import Database
    from agentworks.secrets.resolver import Resolver

    seed(db)
    original = db.insert_agent("a1", "box", "agt-a1", template="default")
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    resolve = Resolver.resolve

    def replace_after_resolution(resolver):
        resolve(resolver)
        with closing(Database(db.path)) as other:
            other.delete_agent("a1")
            current = other.insert_agent("a1", "box", "agt-a1", template="default")
            assert current.agent_uuid != original.agent_uuid

    monkeypatch.setattr(Resolver, "resolve", replace_after_resolution)
    rolled = []
    monkeypatch.setattr("agentworks.sessions.manager._create._roll_forward", lambda *a, **k: rolled.append(True))
    with pytest.raises(StateConflictError):
        session_manager.create_session(
            db,
            make_config(),
            name="s1",
            workspace="ws1",
            agent="a1",
            interaction=TtyInteractionPolicy.REFUSE,
        )
    assert rolled == [] and db.get_session("s1") is None
