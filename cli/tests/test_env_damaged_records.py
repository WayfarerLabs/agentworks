"""Damaged applied-state rows: another kind's stops nothing here, and an ``env`` row's is replaced by an apply."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks.agents import manager as agents
from agentworks.applied_set import apply_remedy
from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.env.record import EnvRecord, read_env
from agentworks.env.show import show_env
from agentworks.errors import StateError
from agentworks.sessions import manager as sessions
from agentworks.vms import manager as vms
from agentworks.workspaces import manager as workspaces
from tests.env_world import SCOPES, World
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from agentworks.db.instance_state import InstanceKind, JsonObject

ENV = AppliedStateKey.ENV


def _create_workspace(world: World) -> None:
    workspaces.create_workspace(
        world.db, world.config, name="fresh", vm_name="box", template_name="team", interaction=REFUSE
    )


def _create_agent(world: World) -> None:
    agents.create_agent(world.db, world.config, name="new", vm_name="box", template="coder", interaction=REFUSE)


def _start(world: World) -> None:
    sessions.start_session(world.db, world.config, name="run", interaction=REFUSE)


@pytest.mark.parametrize(
    "key", [AppliedStateKey.FILES, AppliedStateKey.HARNESS_NATIVE_SETUP, AppliedStateKey.ARTIFACT_INPUTS]
)
def test_a_damaged_row_of_another_kind_stops_no_command_that_reads_only_env(
    world: World, make_config: Callable[..., Config], key: AppliedStateKey
) -> None:
    world.setups()
    world.drop_setup(make_config)
    world.truncate("vm", "box", key)
    world.truncate("workspace", "work", key)
    world.truncate("agent", "builder", key)

    vms.exec_vm(world.db, world.config, "box", ["true"], workspace_name="work", interaction=REFUSE)
    agents.exec_agent(
        world.db, world.config, name="builder", command=["true"], workspace_name="work", interaction=REFUSE
    )
    show_env(world.db, world.config, session_name="run", interaction=REFUSE)
    _create_workspace(world)
    _create_agent(world)
    _start(world)

    assert len(world.launched) == 1
    assert read_env(world.db, "workspace", "fresh") is not None


def test_an_owner_without_setup_is_created_over_a_vm_whose_env_row_is_damaged(
    world: World, make_config: Callable[..., Config]
) -> None:
    world.setups()
    world.drop_setup(make_config)
    world.truncate("vm", "box", ENV)
    _create_workspace(world)
    _create_agent(world)
    assert read_env(world.db, "workspace", "fresh") is not None
    assert read_env(world.db, "agent", "new") is not None


def test_each_apply_replaces_its_owner_s_damaged_env_row(world: World) -> None:
    """The VM's own reinit is in ``vms/test_env_record.py``."""
    world.setups()
    world.truncate("workspace", "work", ENV)
    world.truncate("agent", "builder", ENV)
    world.truncate("session", "run", ENV)

    workspaces.repair_workspace(world.db, world.config, "work", interaction=REFUSE)
    agents.reinit_agent(world.db, world.config, name="builder", interaction=REFUSE)
    _start(world)

    assert read_env(world.db, "workspace", "work") == EnvRecord({"workspace": SCOPES["workspace"]})
    assert read_env(world.db, "agent", "builder") == EnvRecord({"agent": SCOPES["agent"]})
    session = read_env(world.db, "session", "run")
    assert session is not None and session.components == {"session": SCOPES["session"]}


@pytest.mark.parametrize(("kind", "name"), [("vm", "box"), ("workspace", "work"), ("agent", "builder")])
def test_a_launch_over_a_damaged_env_row_names_its_owner_and_the_apply(
    world: World, kind: InstanceKind, name: str
) -> None:
    world.truncate(kind, name, ENV)
    with pytest.raises(StateError) as caught:
        agents.exec_agent(
            world.db, world.config, name="builder", command=["true"], workspace_name="work", interaction=REFUSE
        )
    assert (caught.value.entity_kind, caught.value.entity_name) == (kind, name)
    assert name in str(caught.value)
    assert apply_remedy(kind, name) in (caught.value.hint or "")


def test_an_entry_edited_to_look_emitted_is_refused_as_a_malformed_record(world: World) -> None:
    entry: JsonObject = {
        "key": "TOKEN",
        "declared_by": {"kind": "feature", "name": "cloud"},
        "content": {"secret": "vm-token"},
    }
    payload = VersionedPayload(1, {"components": {"vm": {"entries": [entry]}, "admin": {"entries": []}}})
    world.db.instance_state.replace_applied_slices("vm", "box", "fixture", {ENV: payload})
    commands: tuple[Callable[[], object], ...] = (
        lambda: vms.exec_vm(world.db, world.config, "box", ["true"], interaction=REFUSE),
        lambda: show_env(world.db, world.config, vm_name="box", interaction=REFUSE),
        lambda: _start(world),
    )
    for command in commands:
        with pytest.raises(StateError):
            command()
    assert world.launched == []
