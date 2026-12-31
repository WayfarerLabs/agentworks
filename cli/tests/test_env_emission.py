"""Env that features emitted, joined to the applied ``env``: what a launch composes, records and reads as stale."""

from __future__ import annotations

from contextlib import closing
from typing import TYPE_CHECKING, Any, cast

import pytest

from agentworks.agents import manager as agents
from agentworks.db import AppliedStateKey, Database, SessionStatus, VersionedPayload
from agentworks.env.applied import EnvScopes, ScopeTable, applied_scopes
from agentworks.env.entry import SecretEnvEntry
from agentworks.env.identity import ResourceContext
from agentworks.env.record import EnvRecord, emitted_var, read_env, write_env
from agentworks.errors import AgentworksError, ExternalError, StateConflictError, StateError
from agentworks.instance_description import (
    InstanceComparison,
    InstanceStateDescription,
    InstanceStateIssueCode,
    instance_state_data,
)
from agentworks.pending_changes import warn_if_pending
from agentworks.runtime_state import reconcile_session
from agentworks.secrets.resolver import Resolver
from agentworks.sessions import manager as sessions
from agentworks.sessions import tmux
from agentworks.vms import manager as vms
from tests.env_support import DECLARED, emit, recorded
from tests.env_world import SCOPES, World
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from agentworks.env.entry import EmittedValue
    from tests.conftest import CapturedOutput

UNREADABLE = VersionedPayload(3, {"records": 7})
FUTURE = VersionedPayload(99, {})
_RESOLVE = Resolver.resolve


def _start(world: World) -> None:
    sessions.start_session(world.db, world.config, name="run", interaction=REFUSE)


def _state(world: World) -> InstanceStateDescription:
    return sessions.session_description(world.db, world.config, name="run").instance_state


def _launch_env(state: InstanceStateDescription) -> InstanceComparison:
    [comparison] = [item for item in state.comparisons if item.key == "launch-env"]
    return comparison


def _damage(db: Database, kind: Any, name: str, payload: VersionedPayload) -> None:
    db.instance_state.replace_applied_slices(kind, name, "fixture", {AppliedStateKey.FEATURE_SETUP: payload})


def _named(secret: str) -> SecretEnvEntry:
    return SecretEnvEntry(secret=secret)


# The applied scopes


def test_an_emitted_value_wins_below_its_own_scope_s_declarations_and_above_every_outer_scope() -> None:
    scopes = EnvScopes(
        vm=ScopeTable(
            {"OWN": recorded("vm-template", "base", "authored"), "OUTER": recorded("vm-template", "base", "vm")},
            {"OWN": emitted_var("cloud", "beaten"), "FROM_VM": emitted_var("cloud", "${agw:vm_name}")},
            ("vm", "box"),
        ),
        agent=ScopeTable(
            {},
            {"OUTER": emitted_var("tool", "agent"), "TAKEN": emitted_var("tool", "beaten")},
            ("agent", "builder"),
        ),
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
        "FROM_VM": ("vm", emitted_var("cloud", "${agw:vm_name}")),
    }
    assert record.launch_only == {"OUTER"}


def test_a_scope_the_operation_applies_never_takes_its_earlier_emission(world: World) -> None:
    emit(world.db, "vm", "box", vm={"cloud": {"FROM_VM": "one"}})
    emit(world.db, "agent", "builder", agent={"cloud": {"OLD": "earlier"}})
    vm, _, agent, _ = world.fleet
    applying = {"agent": ScopeTable(DECLARED["agent"])}

    scopes = applied_scopes(world.db, world.registry, vm, agent=agent, applying=applying)  # type: ignore[arg-type]

    assert scopes.vm.emitted == {"FROM_VM": emitted_var("cloud", "one")}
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
        ({"TOKEN": _named("handed-on")}, {"TOKEN": _named("handed-on")}, []),
        ({"TOKEN": _named("handed-on")}, {"TOKEN": _named("other")}, ["TOKEN"]),
        ({"TOKEN": _named("handed-on")}, {"TOKEN": "handed-on"}, ["TOKEN"]),
    ],
    ids=["unchanged", "changed", "gone", "new", "beaten", "secret", "another-secret", "secret-to-literal"],
)
def test_a_running_session_is_stale_when_an_ancestor_s_emitted_winner_changes(
    world: World, before: dict[str, EmittedValue], after: dict[str, EmittedValue], fields: list[str]
) -> None:
    emit(world.db, "vm", "box", vm={"cloud": before})
    _start(world)
    assert _launch_env(_state(world)).state == "match"

    emit(world.db, "vm", "box", vm={"cloud": after})

    stale = _launch_env(_state(world))
    assert [item.field for item in stale.differences] == fields
    assert (stale.state, stale.remedy) == (("drift", "agw session restart run") if fields else ("match", None))


@pytest.mark.parametrize(
    ("text", "launched", "stale"),
    [("north", "north", []), ("${agw:vm_name}", "box", ["HERE"])],
    ids=["literal", "placeholder"],
)
@pytest.mark.parametrize("to_feature", [True, False])
def test_a_value_that_changes_producer_is_stale_only_when_the_session_would_get_another(
    world: World, text: str, launched: str, stale: list[str], to_feature: bool
) -> None:
    declared = EnvRecord({"vm": {"HERE": recorded("vm-template", "dev", text)}, "admin": {}})
    undeclared = EnvRecord({"vm": {}, "admin": {}})

    def supply(*, by_feature: bool) -> None:
        write_env(world.db, "vm", "box", undeclared if by_feature else declared, operation="vm-reinit")
        emit(world.db, "vm", "box", vm={"cloud": {"HERE": text} if by_feature else {}})

    supply(by_feature=not to_feature)
    _start(world)
    assert world.launched[0]["HERE"] == (launched if to_feature else text)

    supply(by_feature=to_feature)

    assert [item.field for item in _launch_env(_state(world)).differences] == stale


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


def _start_both(world: World) -> None:
    sessions.start_sessions(world.db, world.config, names=["run", "run-2"], jobs=2, yes=True, interaction=REFUSE)


def _start_batch(world: World) -> None:
    world.add_session("run-2")
    _start_both(world)


def _reconcile(world: World) -> None:
    reconcile_session(world.db, world.config, name="run", dry_run=False, interaction=REFUSE)


def _elsewhere_before_the_set(
    world: World, launch: Callable[[World], None], change: Callable[[Database], None]
) -> None:
    """Make ``change``, as another command would, once ``launch`` has read its scopes and before it holds its set.

    A single start takes that set before it resolves its secrets; a create,
    and each worker of a batch, after.
    """

    def then(real: Callable[..., Any]) -> Callable[..., Any]:
        def run(*args: Any, **kwargs: Any) -> Any:
            result = real(*args, **kwargs)
            with closing(Database(world.db.path)) as other:
                change(other)
            return result

        return run

    if launch is _start:
        world.monkeypatch.setattr(sessions, "prepare_session_definition", then(sessions.prepare_session_definition))
    else:
        world.monkeypatch.setattr(Resolver, "resolve", then(Resolver.resolve))


@pytest.mark.parametrize("launch", [_create, _start, _start_batch])
def test_a_launch_composes_and_records_the_emission_that_stands_under_its_set(
    world: World, launch: Callable[[World], None]
) -> None:
    emit(world.db, "vm", "box", vm={"cloud": {"FROM_VM": "old"}})
    emit(world.db, "agent", "builder", agent={"tool": {"GONE": "old"}})

    def reinit(db: Database) -> None:
        emit(db, "vm", "box", vm={"cloud": {"FROM_VM": "new"}})
        emit(db, "agent", "builder", agent={"tool": {"ADDED": "new"}})

    _elsewhere_before_the_set(world, launch, reinit)
    launch(world)

    names = ["run-2"] if launch is _create else ["run"] if launch is _start else ["run", "run-2"]
    assert len(world.launched) == len(names)
    for env in world.launched:
        assert (env["FROM_VM"], env["ADDED"]) == ("new", "new") and "GONE" not in env
    for name in names:
        record = read_env(world.db, "session", name)
        assert record is not None and record.ancestors is not None
        assert record.ancestors["FROM_VM"] == ("vm", emitted_var("cloud", "new"))
        assert record.ancestors["ADDED"] == ("agent", emitted_var("tool", "new"))
        assert "GONE" not in record.ancestors


def test_an_emitted_secret_is_recorded_and_described_by_name_alone(world: World) -> None:
    emit(world.db, "vm", "box", vm={"cloud": {"TOKEN": _named("handed-on")}})

    _start(world)

    [env] = world.launched
    assert env["TOKEN"] == "handed-on-value"
    record = read_env(world.db, "session", "run")
    assert record is not None and record.ancestors is not None
    assert record.ancestors["TOKEN"] == ("vm", emitted_var("cloud", _named("handed-on")))
    stored = world.applied("session", "run")
    described = instance_state_data(_state(world))
    assert "handed-on-value" not in f"{stored} {described}"
    [evidence] = [item for item in cast("Any", described)["lifecycle_evidence"] if item["key"] == "env"]
    [listed] = [item for item in evidence["value"]["ancestors"] if item["key"] == "TOKEN"]
    assert (listed["declared_by"], listed["kind"], listed["secret"]) == ("feature/cloud", "secret", "handed-on")


@pytest.mark.parametrize("launch", [_create, _start_batch])
def test_a_launch_refuses_an_emission_that_names_a_secret_it_did_not_resolve(
    world: World, launch: Callable[[World], None]
) -> None:
    emit(world.db, "vm", "box", vm={"cloud": {"TOKEN": "literal"}})
    reinit = {"cloud": {"TOKEN": _named("handed-on")}}
    _elsewhere_before_the_set(world, launch, lambda db: emit(db, "vm", "box", vm=reinit))

    with pytest.raises(StateError) as refused:
        launch(world)

    # A batch reports its targets' refusals together, under one error.
    assert launch is _start_batch or isinstance(refused.value, StateConflictError)
    assert world.launched == []
    assert (world.db.get_session("run-2") is None) == (launch is _create)
    assert world.applied("session", "run") is None

    # Running the command again settles it.
    world.monkeypatch.setattr(Resolver, "resolve", _RESOLVE)
    (_create if launch is _create else _start_both)(world)
    assert {env["TOKEN"] for env in world.launched} == {"handed-on-value"}


def test_a_batch_start_goes_ahead_when_an_emission_stops_naming_a_secret_it_resolved(world: World) -> None:
    emit(world.db, "vm", "box", vm={"cloud": {"TOKEN": _named("handed-on")}})
    _elsewhere_before_the_set(world, _start_batch, lambda db: emit(db, "vm", "box"))

    _start_batch(world)

    assert len(world.launched) == 2 and not any("TOKEN" in env for env in world.launched)


@pytest.mark.parametrize("emitter", ["agent", "vm"])
def test_a_create_refuses_an_owner_s_new_secret_before_it_makes_another_owner(
    world: World, make_config: Callable[..., Config], emitter: str
) -> None:
    """An existing agent's beside a new workspace, or the VM's beside a new workspace and agent that run no setup."""
    from agentworks.agents import realize as agent_realize
    from agentworks.workspaces import realize as workspace_realize

    world.setups()
    world.drop_setup(make_config)
    made: list[str] = []

    def recording(real: Callable[..., Any]) -> Callable[..., Any]:
        def run(*args: Any, **kwargs: Any) -> Any:
            made.append(real.__name__)
            return real(*args, **kwargs)

        return run

    for module, name in ((workspace_realize, "realize_workspace"), (agent_realize, "realize_agent")):
        world.monkeypatch.setattr(module, name, recording(getattr(module, name)))
    agent: dict[str, Any] = (
        {"agent": "builder"} if emitter == "agent" else {"new_agent": True, "agent_template": "coder"}
    )
    owner = "builder" if emitter == "agent" else "box"
    reinit: dict[str, Any] = {emitter: {"cloud": {"TOKEN": _named("handed-on")}}}

    def create() -> None:
        sessions.create_session(
            world.db,
            world.config,
            name="run-2",
            template_name="task",
            new_workspace=True,
            workspace_template="team",
            interaction=REFUSE,
            **agent,
        )

    _elsewhere_before_the_set(world, _create, lambda db: emit(db, emitter, owner, **reinit))  # type: ignore[arg-type]
    with pytest.raises(StateConflictError):
        create()
    assert (made, world.launched, world.db.get_session("run-2")) == ([], [], None)
    assert [workspace.name for workspace in world.db.list_workspaces()] == ["work"]

    # Running the command again settles it.
    world.monkeypatch.setattr(Resolver, "resolve", _RESOLVE)
    create()
    assert made == ["realize_workspace", "realize_agent"][: 1 if emitter == "agent" else 2]
    assert [env["TOKEN"] for env in world.launched] == ["handed-on-value"]


def test_a_start_resolves_the_secret_an_emission_names_once_it_holds_its_set(world: World) -> None:
    emit(world.db, "vm", "box", vm={"cloud": {"TOKEN": _named("unsupplied")}})
    reinit = {"cloud": {"TOKEN": _named("handed-on")}}
    _elsewhere_before_the_set(world, _start, lambda db: emit(db, "vm", "box", vm=reinit))

    _start(world)

    [env] = world.launched
    assert env["TOKEN"] == "handed-on-value"


@pytest.mark.parametrize("launch", [_create, _start])
def test_an_emission_that_disappears_uncovers_a_secret_the_launch_has_resolved(
    world: World, launch: Callable[[World], None]
) -> None:
    emit(world.db, "agent", "builder", agent={"tool": {"VM_TOKEN": "emitted"}})
    _elsewhere_before_the_set(world, launch, lambda db: emit(db, "agent", "builder"))

    launch(world)

    [env] = world.launched
    assert env["VM_TOKEN"] == "vm-token-value"


@pytest.mark.parametrize("launch", [_create, _start])
def test_a_feature_record_that_becomes_unreadable_refuses_the_launch_before_it_starts(
    world: World, launch: Callable[[World], None]
) -> None:
    _elsewhere_before_the_set(world, launch, lambda db: _damage(db, "vm", "box", UNREADABLE))

    with pytest.raises(AgentworksError):
        launch(world)

    assert world.launched == []
    assert (world.db.get_session("run-2"), world.applied("session", "run")) == (None, None)


@pytest.mark.parametrize("payload", [UNREADABLE, FUTURE], ids=["malformed", "newer"])
@pytest.mark.parametrize("launch", [_create, _start, _start_batch])
def test_a_launch_over_a_feature_record_it_cannot_read_refuses_before_it_collects_a_secret(
    world: World, launch: Callable[[World], None], payload: VersionedPayload
) -> None:
    _damage(world.db, "vm", "box", payload)
    world.monkeypatch.setattr(Resolver, "resolve", lambda self: pytest.fail("the launch's secrets were resolved"))

    with pytest.raises(AgentworksError):
        launch(world)

    assert world.launched == []
    assert (world.db.get_session("run-2") is None) == (launch is not _start_batch)
    assert world.applied("session", "run") is None


@pytest.mark.parametrize("payload", [UNREADABLE, FUTURE], ids=["malformed", "newer"])
@pytest.mark.parametrize("command", [_start, _reconcile, _start_both])
def test_a_command_that_launches_nothing_needs_no_feature_record(
    world: World, command: Callable[[World], None], payload: VersionedPayload
) -> None:
    _start_batch(world)
    world.monkeypatch.setattr(tmux, "startup_protection_enabled", lambda *a, **k: False)
    records = [world.applied("session", name) for name in ("run", "run-2")]
    launched = len(world.launched)
    for kind, name in (("vm", "box"), ("workspace", "work"), ("agent", "builder")):
        _damage(world.db, kind, name, payload)

    command(world)

    assert len(world.launched) == launched
    assert [world.applied("session", name) for name in ("run", "run-2")] == records


def test_startup_recovery_needs_no_feature_record(world: World) -> None:
    def interrupted(*args: Any, **kwargs: Any) -> None:
        raise ExternalError("the client left before startup finished")

    world.monkeypatch.setattr(tmux, "finalize_session_start", interrupted)
    with pytest.raises(AgentworksError):
        _start(world)
    finalized: list[str] = []
    world.monkeypatch.setattr(tmux, "startup_protection_enabled", lambda *a, **k: True)
    world.monkeypatch.setattr(tmux, "finalize_session_start", lambda name, **k: finalized.append(name))
    _damage(world.db, "vm", "box", UNREADABLE)

    _start(world)

    assert finalized == ["run"] and len(world.launched) == 1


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
    assert record.ancestors["FROM_NEW"] == ("agent", emitted_var("tool", "yes"))


def test_a_stopped_session_reads_no_ancestor_s_emission(world: World, runtime: Any) -> None:
    _start(world)
    _, statuses, _ = runtime
    statuses["run"] = SessionStatus.STOPPED
    _damage(world.db, "vm", "box", UNREADABLE)
    assert "launch-env" not in {item.key for item in _state(world).comparisons}
