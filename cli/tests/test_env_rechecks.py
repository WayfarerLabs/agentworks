"""A command composes only the ``env`` it re-checks: records that move around its preparation refuse or go unseen."""

from __future__ import annotations

from contextlib import closing
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import manager as agents
from agentworks.agents.manager import _reinit
from agentworks.db import Database
from agentworks.env import applied
from agentworks.env.record import EnvRecord, write_env
from agentworks.errors import AgentworksError, StateConflictError
from agentworks.harness_setup import lifecycle
from agentworks.secrets.resolver import Resolver
from agentworks.sessions import manager as sessions
from agentworks.workspaces import manager as workspaces
from tests.env_support import recorded
from tests.env_world import SCOPES, World
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.db.instance_state import InstanceKind

VM_RECORD = EnvRecord({"vm": SCOPES["vm"], "admin": SCOPES["admin"]})
BETWEEN = {"SHARED": recorded("vm-template", "dev", "between")}


def _create_agent(world: World) -> None:
    agents.create_agent(world.db, world.config, name="new", vm_name="box", template="coder", interaction=REFUSE)


def _reinit_agent(world: World) -> None:
    agents.reinit_agent(world.db, world.config, name="builder", interaction=REFUSE)


def _create_workspace(world: World) -> None:
    workspaces.create_workspace(
        world.db, world.config, name="fresh", vm_name="box", template_name="team", interaction=REFUSE
    )


def _create_session(world: World) -> None:
    sessions.create_session(
        world.db,
        world.config,
        name="second",
        template_name="task",
        workspace="work",
        agent="builder",
        interaction=REFUSE,
    )


def _create_session_and_owners(world: World) -> None:
    sessions.create_session(
        world.db,
        world.config,
        name="second",
        template_name="task",
        new_workspace=True,
        workspace_template="team",
        new_agent=True,
        agent_template="coder",
        vm_name="box",
        interaction=REFUSE,
    )


def _start_session(world: World) -> None:
    sessions.start_session(world.db, world.config, name="run", interaction=REFUSE)


def _write_elsewhere(world: World, kind: InstanceKind, name: str, record: EnvRecord) -> None:
    """Write ``record`` as another command would, over its own connection."""
    with closing(Database(world.db.path)) as other:
        write_env(other, kind, name, record, operation="elsewhere")


OWNER: dict[Callable[[World], None], tuple[InstanceKind, str]] = {
    _create_agent: ("agent", "new"),
    _reinit_agent: ("agent", "builder"),
    _create_workspace: ("workspace", "fresh"),
    _create_session: ("session", "second"),
    _create_session_and_owners: ("session", "second"),
    _start_session: ("session", "run"),
}
"""The record each command writes for its own owner."""


@pytest.mark.parametrize("command", [c for c in OWNER if c is not _start_session])
def test_a_vm_applied_while_a_command_resolves_refuses_it_with_nothing_recorded(
    world: World, command: Callable[[World], None]
) -> None:
    world.setups()
    write_env(world.db, "vm", "box", VM_RECORD, operation="vm-create")
    resolve = Resolver.resolve

    def resolve_then_the_vm_is_applied(self: Resolver) -> None:
        resolve(self)
        _write_elsewhere(world, "vm", "box", EnvRecord({"vm": BETWEEN, "admin": {}}))

    world.monkeypatch.setattr(Resolver, "resolve", resolve_then_the_vm_is_applied)
    with pytest.raises(StateConflictError):
        command(world)

    assert world.applied(*OWNER[command]) is None
    assert world.launched == []


def test_a_vm_applied_after_a_session_start_prepared_refuses_it_with_nothing_recorded(world: World) -> None:
    write_env(world.db, "vm", "box", VM_RECORD, operation="vm-create")
    prepare = sessions.prepare_session_definition

    def prepare_then_the_vm_is_applied(*args: Any, **kwargs: Any) -> Any:
        definition = prepare(*args, **kwargs)
        _write_elsewhere(world, "vm", "box", EnvRecord({"vm": BETWEEN, "admin": {}}))
        return definition

    world.monkeypatch.setattr(sessions, "prepare_session_definition", prepare_then_the_vm_is_applied)
    with pytest.raises(AgentworksError):
        _start_session(world)

    assert world.applied("session", "run") is None
    assert world.launched == []


@pytest.mark.parametrize("launch", [sessions.start_sessions, sessions.restart_sessions])
def test_a_vm_applied_while_a_batch_resolves_refuses_every_session_with_nothing_recorded(
    world: World, launch: Callable[..., None]
) -> None:
    world.add_session("second")
    write_env(world.db, "vm", "box", VM_RECORD, operation="vm-create")
    resolve = Resolver.resolve

    def resolve_then_the_vm_is_applied(self: Resolver) -> None:
        resolve(self)
        _write_elsewhere(world, "vm", "box", EnvRecord({"vm": BETWEEN, "admin": {}}))

    world.monkeypatch.setattr(Resolver, "resolve", resolve_then_the_vm_is_applied)
    with pytest.raises(AgentworksError):
        launch(world.db, world.config, names=["run", "second"], jobs=2, yes=True, interaction=REFUSE)

    assert world.launched == []
    assert (world.applied("session", "run"), world.applied("session", "second")) == (None, None)


@pytest.mark.parametrize(
    ("kind", "name", "record"),
    [
        ("workspace", "work", EnvRecord({"workspace": BETWEEN})),
        ("agent", "builder", EnvRecord({"agent": BETWEEN})),
    ],
    ids=["workspace", "agent"],
)
def test_an_existing_owner_applied_while_a_session_create_resolves_refuses_it(
    world: World, kind: InstanceKind, name: str, record: EnvRecord
) -> None:
    resolve = Resolver.resolve

    def resolve_then_the_owner_is_applied(self: Resolver) -> None:
        resolve(self)
        _write_elsewhere(world, kind, name, record)

    world.monkeypatch.setattr(Resolver, "resolve", resolve_then_the_owner_is_applied)
    with pytest.raises(StateConflictError):
        _create_session(world)

    assert (world.db.get_session("second"), world.applied("session", "second")) == (None, None)
    assert world.launched == []


@pytest.mark.parametrize("command", OWNER)
def test_nothing_is_recorded_before_the_command_resolves(world: World, command: Callable[[World], None]) -> None:
    world.setups()
    resolve = Resolver.resolve
    resolved: list[object] = []

    def recording(self: Resolver) -> None:
        resolved.append([*world.applied_ancestors(), world.applied(*OWNER[command])])
        resolve(self)

    world.monkeypatch.setattr(Resolver, "resolve", recording)
    command(world)

    assert resolved and all(seen == [None] * 4 for seen in resolved)
    assert world.applied(*OWNER[command]) is not None


def _apply_and_revert_around_the_scopes(
    world: World, kind: InstanceKind, name: str, before: EnvRecord, between: EnvRecord
) -> list[object]:
    """Apply ``between`` once a command has read its layers, and ``before`` again once it has read its scopes."""
    from agentworks import recheck

    read: list[object] = []
    layer_inputs, applied_scopes = recheck.layer_inputs, applied.applied_scopes

    def layers_then_applied(*args: Any, **kwargs: Any) -> Any:
        layers = layer_inputs(*args, **kwargs)
        if not read:
            read.append(layers)
            _write_elsewhere(world, kind, name, between)
        return layers

    def scopes_then_reverted(*args: Any, **kwargs: Any) -> Any:
        scopes = applied_scopes(*args, **kwargs)
        if len(read) == 1:
            read.append(scopes)
            _write_elsewhere(world, kind, name, before)
        return scopes

    for module in (recheck, _reinit):
        world.monkeypatch.setattr(module, "layer_inputs", layers_then_applied)
    world.monkeypatch.setattr(applied, "applied_scopes", scopes_then_reverted)
    return read


@pytest.mark.parametrize("command", [_create_agent, _reinit_agent, _create_workspace, _create_session])
def test_a_vm_record_that_changes_and_changes_back_is_never_composed_in_between(
    world: World, command: Callable[[World], None]
) -> None:
    """Its layers read the same before and under the set, so only one read of both can keep the value out."""
    world.setups()
    write_env(world.db, "vm", "box", VM_RECORD, operation="vm-create")
    read = _apply_and_revert_around_the_scopes(
        world, "vm", "box", VM_RECORD, EnvRecord({"vm": BETWEEN, "admin": SCOPES["admin"]})
    )

    command(world)

    _, scopes = read
    assert isinstance(scopes, applied.EnvScopes)
    assert scopes.vm.entries == SCOPES["vm"]


def test_a_workspace_record_that_changes_and_changes_back_is_never_launched_in_between(world: World) -> None:
    before = EnvRecord({"workspace": SCOPES["workspace"]})
    write_env(world.db, "workspace", "work", before, operation="workspace-create")
    between = {"TEAM": recorded("workspace-template", "team", "between")}
    read = _apply_and_revert_around_the_scopes(world, "workspace", "work", before, EnvRecord({"workspace": between}))

    _start_session(world)

    assert len(read) == 2
    assert [env["TEAM"] for env in world.launched] == ["green"]


@pytest.mark.parametrize("command", [_create_agent, _reinit_agent, _create_workspace, _create_session_and_owners])
def test_artifact_capture_runs_outside_any_snapshot(world: World, command: Callable[[World], None]) -> None:
    world.setups()
    captured: list[bool] = []

    def recording(prepare: Callable[..., Any]) -> Callable[..., Any]:
        def run(*args: Any, **kwargs: Any) -> Any:
            captured.append(world.db._conn.in_transaction)
            return prepare(*args, **kwargs)

        return run

    for name in ("prepare_agent_setup", "prepare_workspace_setup"):
        world.monkeypatch.setattr(lifecycle, name, recording(getattr(lifecycle, name)))

    command(world)
    assert captured and not any(captured)
