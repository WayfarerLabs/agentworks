"""Env that features emitted, joined to the applied ``env``: what a launch composes, records and reads as stale."""

from __future__ import annotations

from contextlib import closing
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import manager as agents
from agentworks.db import AppliedStateKey, Database, SessionStatus, VersionedPayload
from agentworks.env.applied import EnvScopes, ScopeTable, applied_scopes
from agentworks.env.identity import ResourceContext
from agentworks.env.record import EmittedVar, EnvRecord, read_env, write_env
from agentworks.errors import AgentworksError, StateError
from agentworks.instance_description import InstanceComparison, InstanceStateDescription, InstanceStateIssueCode
from agentworks.pending_changes import warn_if_pending
from agentworks.secrets.resolver import Resolver
from agentworks.sessions import manager as sessions
from agentworks.vms import manager as vms
from tests.env_support import DECLARED, emit, recorded
from tests.env_world import SCOPES, World
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.conftest import CapturedOutput

UNREADABLE = VersionedPayload(3, {"records": 7})
FUTURE = VersionedPayload(99, {})


def _start(world: World) -> None:
    sessions.start_session(world.db, world.config, name="run", interaction=REFUSE)


def _state(world: World) -> InstanceStateDescription:
    return sessions.session_description(world.db, world.config, name="run").instance_state


def _launch_env(state: InstanceStateDescription) -> InstanceComparison:
    [comparison] = [item for item in state.comparisons if item.key == "launch-env"]
    return comparison


def _damage(db: Database, kind: Any, name: str, payload: VersionedPayload) -> None:
    db.instance_state.replace_applied_slices(kind, name, "fixture", {AppliedStateKey.FEATURE_SETUP: payload})


# The applied scopes


def test_an_emitted_value_wins_below_its_own_scope_s_declarations_and_above_every_outer_scope() -> None:
    scopes = EnvScopes(
        vm=ScopeTable(
            {"OWN": recorded("vm-template", "base", "authored"), "OUTER": recorded("vm-template", "base", "vm")},
            {"OWN": EmittedVar("cloud", "beaten"), "FROM_VM": EmittedVar("cloud", "${agw:vm_name}")},
        ),
        agent=ScopeTable({}, {"OUTER": EmittedVar("tool", "agent"), "TAKEN": EmittedVar("tool", "beaten")}),
        session=ScopeTable({"TAKEN": recorded("session-template", "task", "session")}),
    )

    composed = scopes.compose({}, ResourceContext(vm_name="box", platform="lima", site="lima-local", user="agt"))

    assert {key: composed[key] for key in ("OWN", "OUTER", "FROM_VM", "TAKEN")} == {
        "OWN": "authored",
        "OUTER": "agent",
        "FROM_VM": "${agw:vm_name}",
        "TAKEN": "session",
    }
    assert {key: scope for key, (scope, _) in scopes.winners().items()} == {
        "OWN": "vm",
        "OUTER": "agent",
        "FROM_VM": "vm",
        "TAKEN": "session",
    }
    record = scopes.launch_record({"OUTER"})
    # What the session's own feature replaced is no ancestor's entry of this launch.
    assert record.ancestors == {
        "OWN": ("vm", recorded("vm-template", "base", "authored")),
        "FROM_VM": ("vm", EmittedVar("cloud", "${agw:vm_name}")),
    }
    assert record.launch_only == {"OUTER"}


def test_a_scope_the_operation_applies_never_takes_its_earlier_emission(world: World) -> None:
    emit(world.db, "vm", "box", vm={"cloud": {"FROM_VM": "one"}})
    emit(world.db, "agent", "builder", agent={"cloud": {"OLD": "earlier"}})
    vm, _, agent, _ = world.fleet
    applying = {"agent": ScopeTable(DECLARED["agent"])}

    scopes = applied_scopes(world.db, world.registry, vm, agent=agent, applying=applying)  # type: ignore[arg-type]

    assert scopes.vm.emitted == {"FROM_VM": EmittedVar("cloud", "one")}
    assert scopes.agent == applying["agent"]


@pytest.mark.parametrize("payload", [UNREADABLE, FUTURE], ids=["malformed", "newer"])
def test_a_command_refuses_a_feature_record_it_cannot_read(world: World, payload: VersionedPayload) -> None:
    _damage(world.db, "agent", "builder", payload)
    commands: tuple[Callable[[], object], ...] = (
        lambda: agents.exec_agent(world.db, world.config, name="builder", command=["true"], interaction=REFUSE),
        lambda: _start(world),
    )
    for command in commands:
        with pytest.raises(StateError):
            command()
    assert world.launched == [] and world.applied("session", "run") is None
    # The admin composes nothing of the agent's.
    vms.exec_vm(world.db, world.config, "box", ["true"], interaction=REFUSE)


# Stale


@pytest.mark.parametrize(
    ("before", "after", "fields"),
    [
        ({"REGION": "north"}, {"REGION": "north"}, []),
        ({"REGION": "north"}, {"REGION": "south"}, ["REGION"]),
        ({"REGION": "north"}, {}, ["REGION"]),
        ({}, {"REGION": "north"}, ["REGION"]),
        # The VM's own declaration, or the session's, wins the name whatever its feature emits.
        ({"VM_HOME": "a", "NAME": "a"}, {"VM_HOME": "b", "NAME": "b"}, []),
    ],
    ids=["unchanged", "changed", "gone", "new", "beaten"],
)
def test_a_running_session_is_stale_when_an_ancestor_s_emitted_winner_changes(
    world: World, before: dict[str, str], after: dict[str, str], fields: list[str]
) -> None:
    emit(world.db, "vm", "box", vm={"cloud": before})
    _start(world)
    assert _launch_env(_state(world)).state == "match"

    emit(world.db, "vm", "box", vm={"cloud": after})

    stale = _launch_env(_state(world))
    assert [item.field for item in stale.differences] == fields
    assert (stale.state, stale.remedy) == (("drift", "agw session restart run") if fields else ("match", None))


def test_a_placeholder_that_moves_from_a_declaration_to_a_feature_is_a_change(world: World) -> None:
    write_env(
        world.db,
        "vm",
        "box",
        EnvRecord({"vm": {"HERE": recorded("vm-template", "dev", "${agw:vm_name}")}, "admin": {}}),
        operation="vm-create",
    )
    _start(world)
    write_env(world.db, "vm", "box", EnvRecord({"vm": {}, "admin": {}}), operation="vm-reinit")
    emit(world.db, "vm", "box", vm={"cloud": {"HERE": "${agw:vm_name}"}})

    assert world.launched[0]["HERE"] == "box"
    assert [item.field for item in _launch_env(_state(world)).differences] == ["HERE"]


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (UNREADABLE, InstanceStateIssueCode.APPLIED_RECORD_MALFORMED),
        (FUTURE, InstanceStateIssueCode.APPLIED_RECORD_UNSUPPORTED),
    ],
    ids=["malformed", "newer"],
)
def test_a_feature_record_describe_cannot_read_leaves_a_session_unverifiable(
    world: World, payload: VersionedPayload, code: InstanceStateIssueCode
) -> None:
    _start(world)
    _damage(world.db, "workspace", "work", payload)

    state = _state(world)

    assert _launch_env(state).state == "unverifiable"
    assert [(item.code, item.slot, item.record_key) for item in state.issues] == [(code, "workspace", "feature-setup")]


def test_emission_is_neither_pending_nor_part_of_any_owner_s_record(
    world: World, captured_output: CapturedOutput
) -> None:
    write_env(world.db, "vm", "box", EnvRecord({"vm": SCOPES["vm"], "admin": SCOPES["admin"]}), operation="vm-create")
    write_env(world.db, "agent", "builder", EnvRecord({"agent": SCOPES["agent"]}), operation="agent-create")
    before = world.applied_ancestors()
    emit(world.db, "vm", "box", vm={"cloud": {"EDITOR": "x", "NEW": "y"}}, admin={"cloud": {"NEW": "z"}})
    emit(world.db, "agent", "builder", agent={"cloud": {"SHARED": "x", "NEW": "y"}})
    captured_output.warnings.clear()

    vm, _, agent, _ = world.fleet
    warn_if_pending(world.db, world.registry, vm, agent=agent, admin=True)

    assert captured_output.warnings == []
    state = agents.agent_description(world.db, world.config, name="builder").instance_state
    assert {item.key: item.state for item in state.comparisons}["env"] == "match"
    assert world.applied_ancestors() == before


# What moves between a launch's preparation and its lock set


def _create(world: World) -> None:
    sessions.create_session(
        world.db,
        world.config,
        name="run-2",
        template_name="task",
        workspace="work",
        agent="builder",
        interaction=REFUSE,
    )


def _start_batch(world: World) -> None:
    world.add_session("run-2")
    sessions.start_sessions(world.db, world.config, names=["run", "run-2"], jobs=2, yes=True, interaction=REFUSE)


def _elsewhere_before_the_values_resolve(world: World, change: Callable[[Database], None]) -> None:
    """Make ``change``, as another command's connection would, once the launch has read its scopes."""
    resolve = Resolver.resolve

    def change_then_resolve(self: Resolver) -> None:
        with closing(Database(world.db.path)) as other:
            change(other)
        resolve(self)

    world.monkeypatch.setattr(Resolver, "resolve", change_then_resolve)


@pytest.mark.parametrize("launch", [_create, _start, _start_batch])
def test_a_launch_composes_and_records_the_emission_that_stands_under_its_set(
    world: World, launch: Callable[[World], None]
) -> None:
    emit(world.db, "vm", "box", vm={"cloud": {"FROM_VM": "old"}})
    emit(world.db, "agent", "builder", agent={"tool": {"GONE": "old"}})

    def reinit(db: Database) -> None:
        emit(db, "vm", "box", vm={"cloud": {"FROM_VM": "new"}})
        emit(db, "agent", "builder", agent={"tool": {"ADDED": "new"}})

    _elsewhere_before_the_values_resolve(world, reinit)
    launch(world)

    names = ["run-2"] if launch is _create else ["run"] if launch is _start else ["run", "run-2"]
    assert len(world.launched) == len(names)
    for env in world.launched:
        assert (env["FROM_VM"], env["ADDED"]) == ("new", "new") and "GONE" not in env
    for name in names:
        record = read_env(world.db, "session", name)
        assert record is not None and record.ancestors is not None
        assert record.ancestors["FROM_VM"] == ("vm", EmittedVar("cloud", "new"))
        assert record.ancestors["ADDED"] == ("agent", EmittedVar("tool", "new"))
        assert "GONE" not in record.ancestors


@pytest.mark.parametrize("launch", [_create, _start])
def test_an_emission_that_disappears_uncovers_a_secret_the_launch_has_resolved(
    world: World, launch: Callable[[World], None]
) -> None:
    emit(world.db, "agent", "builder", agent={"tool": {"VM_TOKEN": "emitted"}})
    _elsewhere_before_the_values_resolve(world, lambda db: emit(db, "agent", "builder"))

    launch(world)

    [env] = world.launched
    assert env["VM_TOKEN"] == "vm-token-value"


@pytest.mark.parametrize("launch", [_create, _start])
def test_a_feature_record_that_becomes_unreadable_refuses_the_launch_before_it_starts(
    world: World, launch: Callable[[World], None]
) -> None:
    _elsewhere_before_the_values_resolve(world, lambda db: _damage(db, "vm", "box", UNREADABLE))

    with pytest.raises(AgentworksError):
        launch(world)

    assert world.launched == []
    assert (world.db.get_session("run-2"), world.applied("session", "run")) == (None, None)


def test_a_created_owner_s_emission_reaches_the_session_created_with_it(world: World) -> None:
    from agentworks.agents import realize

    world.setups()
    real = realize.realize_agent

    def realize_with_features(db: Database, *args: Any, **kwargs: Any) -> Any:
        agent = real(db, *args, **kwargs)
        emit(db, "agent", kwargs["name"], agent={"tool": {"FROM_NEW": "yes"}})
        return agent

    world.monkeypatch.setattr(realize, "realize_agent", realize_with_features)
    sessions.create_session(
        world.db,
        world.config,
        name="fresh",
        template_name="task",
        workspace="work",
        new_agent=True,
        agent_template="coder",
        interaction=REFUSE,
    )

    [env] = world.launched
    assert env["FROM_NEW"] == "yes"
    record = read_env(world.db, "session", "fresh")
    assert record is not None and record.ancestors is not None
    assert record.ancestors["FROM_NEW"] == ("agent", EmittedVar("tool", "yes"))


def test_a_stopped_session_reads_no_ancestor_s_emission(world: World, runtime: Any) -> None:
    _start(world)
    _, statuses, _ = runtime
    statuses["run"] = SessionStatus.STOPPED
    _damage(world.db, "vm", "box", UNREADABLE)
    assert "launch-env" not in {item.key for item in _state(world).comparisons}
