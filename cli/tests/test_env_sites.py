"""Every site that composes or fingerprints ``env``, over one fleet: what each one gets from it.

Each site runs over the fleet twice with one expected result: with no ``env``
record, where every scope reads its live declaration, and recorded, with every
ancestor's declaration edited after it was applied.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple
from unittest.mock import Mock

import pytest

from agentworks.agents import manager as agents
from agentworks.artifacts import inspection, routing
from agentworks.env.entry import SecretEnvEntry
from agentworks.env.record import EnvRecord, write_env
from agentworks.env.show import show_env
from agentworks.errors import AgentworksError
from agentworks.harness_setup import readiness
from agentworks.owner_setup import lifecycle
from agentworks.sessions import manager as sessions
from agentworks.sessions import multi_console as consoles
from agentworks.vms import manager as vms
from agentworks.workspaces import manager as workspaces
from tests._tmux_model import TmuxModel
from tests.console_helpers import create_console_record
from tests.env_support import emit, recorded
from tests.env_world import SCOPES, SECRETS, World, apply_then_edit
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.owner_setup_support import harness_inputs
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from agentworks.config import Config
    from agentworks.env.merge import EnvScope
    from agentworks.env.record import RecordedVar
    from agentworks.harness_setup.inputs import SetupInputs

# What a site gave: a composed environment, or the tables its setup or artifact inputs carry, by owner.
type Env = dict[str, str]
type Tables = dict[str, dict[str, Mapping[str, object]]]


class Site(NamedTuple):
    run: Callable[[World], Env | Tables]
    expected: Env | Tables
    applies: tuple[str, ...] = ()
    """The template kinds the site's own command applies, which it reads live whatever is recorded."""


# Commands that send a composed environment

VM = {"EDITOR": "vim", "SHARED": "vm", "VM_HOME": "/dev", "VM_TOKEN": "vm-token-value"}
AUTHORED_IDENTITY = {"AGENTWORKS_WORKSPACE": "authored-ws", "AGENTWORKS_SESSION": "authored-session"}
ADMIN = {**VM, "SHARED": "admin", "ADMIN_TOKEN": "overridden"}
AGENT = {**VM, "SHARED": "agent", "HOME_TOOL": "/home/agt-builder/.tool", "AGENT_TOKEN": "agent-token-value"}
IN_WORKSPACE = {
    "TEAM": "green",
    "AGENTWORKS_WORKSPACE": "work",
    "AGENTWORKS_WORKSPACE_DIR": "/srv/work",
    "AGENTWORKS_SESSION": "authored-session",
}


def _in_session(name: str, kind: str) -> Env:
    return {
        "EDITOR": "emacs",
        "SHARED": "session",
        "NAME": name,
        "AGENTWORKS_SESSION": name,
        "AGENTWORKS_SESSION_KIND": kind,
    }


def _vm(command: str, workspace: str | None) -> Callable[[World], Env]:
    def run(world: World) -> Env:
        if command == "exec":
            vms.exec_vm(world.db, world.config, "box", ["true"], workspace_name=workspace, interaction=REFUSE)
        else:
            vms.shell_vm(world.db, world.config, "box", workspace_name=workspace, interaction=REFUSE)
        return _sent(world, command)

    return run


def _agent(command: str, workspace: str | None) -> Callable[[World], Env]:
    def run(world: World) -> Env:
        options: dict[str, Any] = {"name": "builder", "workspace_name": workspace, "interaction": REFUSE}
        if command == "exec":
            agents.exec_agent(world.db, world.config, command=["true"], **options)
        else:
            agents.shell_agent(world.db, world.config, **options)
        return _sent(world, command)

    return run


def _sent(world: World, command: str) -> Env:
    [request] = world.recorder.requests("stream" if command == "exec" else "attach")
    return dict(request.env)


def _start(world: World) -> Env:
    sessions.start_session(world.db, world.config, name="run", interaction=REFUSE)
    [env] = world.launched
    return env


def _create(**options: Any) -> Callable[[World], Env]:
    def run(world: World) -> Env:
        sessions.create_session(
            world.db,
            world.config,
            name="fresh",
            template_name="task",
            spec='{"env":{"EDITOR":"emacs"}}',
            interaction=REFUSE,
            **options,
        )
        [env] = world.launched
        return env

    return run


def _pane(is_admin: bool) -> Callable[[World], Env]:
    def run(world: World) -> Env:
        db, registry, fleet = world.db, world.registry, world.fleet
        options: dict[str, Any] = {"vm": fleet.vm, "session": fleet.session, "is_admin_pane": is_admin}
        target = consoles._pane_secret_target(db, registry, **options)
        assert target is not None
        user = "agentworks" if is_admin else "agt-builder"
        return consoles._resolve_pane_env(db, registry, values=_values(target), pane_user=user, **options)

    return run


def _console_admin_shell(world: World) -> Env:
    target = consoles._admin_only_secret_target(world.db, world.registry, world.fleet.vm, label="console")
    return consoles._resolve_admin_env(world.db, world.registry, values=_values(target), vm=world.fleet.vm)


def _values(target: Any) -> dict[str, str]:
    """Only the secrets ``target`` collects, so composing any other fails."""
    needed = (*target.authored_secrets().values(), *(decl.name for decl in target.handed_on))
    return {name: SECRETS[name] for name in needed}


def _show(**names: str) -> Callable[[World], Env]:
    def run(world: World) -> Env:
        rows = show_env(world.db, world.config, reveal_secrets=True, interaction=REFUSE, **names).rows
        return {row.key: row.rendered_value for row in rows}

    return run


# Setup and artifact inputs, which fingerprint the declared tables


def _tables(*inputs: SetupInputs) -> Tables:
    scopes = ("vm", "workspace", "admin", "agent", "session")
    return {
        item.component: {scope: table for scope in scopes if (table := getattr(item.target, scope)) is not None}
        for item in inputs
    }


class _Prepared(Exception):
    """Stops a command once it has prepared its setup inputs."""


def _setup(command: Callable[[World], object], *prepares: str) -> Callable[[World], Tables]:
    """The inputs ``command`` prepares with each of ``prepares``, the last of which ends it."""

    def run(world: World) -> Tables:
        prepared: list[SetupInputs] = []
        for prepare in prepares:
            real = getattr(lifecycle, prepare)

            def recording(*args: Any, _real: Any = real, _last: bool = prepare == prepares[-1], **kwargs: Any) -> Any:
                plan = _real(*args, **kwargs)
                prepared.append(harness_inputs(plan))
                if _last:
                    raise _Prepared
                return plan

            world.monkeypatch.setattr(lifecycle, prepare, recording)
        with pytest.raises(_Prepared):
            command(world)
        return _tables(*prepared)

    return run


def _create_agent(world: World) -> None:
    agents.create_agent(world.db, world.config, name="new", vm_name="box", template="coder", interaction=REFUSE)


def _reinit_agent(world: World) -> None:
    agents.reinit_agent(world.db, world.config, name="builder", interaction=REFUSE)


def _create_workspace(world: World) -> None:
    workspaces.create_workspace(
        world.db, world.config, name="new", vm_name="box", template_name="team", interaction=REFUSE
    )


def _readiness(world: World) -> Tables:
    evaluated: list[SetupInputs] = []
    world.monkeypatch.setattr(readiness, "evaluate_setup", lambda db, inputs, *a, **k: evaluated.append(inputs))
    vm, workspace, agent, _ = world.fleet
    for facet, agent_name in (("vm", None), ("user", None), ("user", agent.name), ("project", None)):
        readiness._applicable_evidence(
            world.db,
            world.registry,
            "shell",
            facet,  # type: ignore[arg-type]
            vm=vm,
            workspace=workspace,
            agent_name=agent_name,
            access=Mock(),
        )
    return _tables(*evaluated)


def _routing(world: World) -> Tables:
    inspected: list[SetupInputs] = []
    real = routing.inspect_owner_artifacts

    def inspect(db: Any, registry: Any, inputs: SetupInputs, *args: Any, **kwargs: Any) -> Any:
        inspected.append(inputs)
        return real(db, registry, inputs, *args, **kwargs)

    world.monkeypatch.setattr(routing, "inspect_owner_artifacts", inspect)
    vm, workspace, agent, _ = world.fleet
    for agent_name in (None, agent.name):
        routing.session_ancestor_views(world.db, world.registry, vm, workspace, agent_name, "shell")
    return _tables(*inspected)


def _inspection(world: World) -> Tables:
    vm, workspace, agent, session = world.fleet
    contexts = (
        inspection.ArtifactContext(vm, workspace, agent, session, False),
        inspection.ArtifactContext(vm, None, None, None, True),
    )
    return _tables(
        *(inputs for context in contexts for inputs in inspection._owner_inputs(world.db, world.registry, context))
    )


def _declares(*scopes: EnvScope, **replaced: dict[str, RecordedVar]) -> dict[str, Mapping[str, object]]:
    return {scope: {key: var.entry for key, var in (replaced.get(scope) or SCOPES[scope]).items()} for scope in scopes}


NEW_AGENT = {key: SCOPES["agent"][key] for key in ("SHARED", "HOME_TOOL")}
NEW_WORKSPACE = {**SCOPES["workspace"], "TEAM": recorded("workspace-template", "team", "blue")}
SETUP_OWNERS: Tables = {
    "vm": _declares("vm"),
    "admin": _declares("vm", "admin"),
    "agent": _declares("vm", "agent"),
    "workspace": _declares("vm", "workspace"),
}

SITES: dict[str, Site] = {
    "vm-exec": Site(_vm("exec", None), {**ADMIN, **AUTHORED_IDENTITY}),
    "vm-exec-workspace": Site(_vm("exec", "work"), {**ADMIN, **IN_WORKSPACE}),
    "vm-shell": Site(_vm("shell", None), {**ADMIN, **AUTHORED_IDENTITY}),
    "vm-shell-workspace": Site(_vm("shell", "work"), {**ADMIN, **IN_WORKSPACE}),
    "agent-exec": Site(_agent("exec", None), {**AGENT, **AUTHORED_IDENTITY}),
    "agent-exec-workspace": Site(_agent("exec", "work"), {**AGENT, **IN_WORKSPACE}),
    "agent-shell": Site(_agent("shell", None), {**AGENT, **AUTHORED_IDENTITY}),
    "agent-shell-workspace": Site(_agent("shell", "work"), {**AGENT, **IN_WORKSPACE}),
    "session-start": Site(
        _start, {**AGENT, **IN_WORKSPACE, **_in_session("run", "agent")}, applies=("session-template",)
    ),
    "session-create-agent": Site(
        _create(workspace="work", agent="builder"),
        {**AGENT, **IN_WORKSPACE, **_in_session("fresh", "agent")},
        applies=("session-template",),
    ),
    "session-create-admin": Site(
        _create(workspace="work", admin=True),
        {**ADMIN, **IN_WORKSPACE, **_in_session("fresh", "admin")},
        applies=("session-template",),
    ),
    "console-agent-pane": Site(_pane(False), {**AGENT, **IN_WORKSPACE}),
    "console-admin-pane": Site(_pane(True), {**ADMIN, **IN_WORKSPACE}),
    "console-admin-shell": Site(_console_admin_shell, {**ADMIN, **AUTHORED_IDENTITY}),
    "agent-create": Site(
        _setup(_create_agent, "prepare_agent_setup"),
        {"agent": _declares("vm", "agent", agent=NEW_AGENT)},
        applies=("agent-template",),
    ),
    "agent-reinit": Site(
        _setup(_reinit_agent, "prepare_agent_setup"),
        {"agent": _declares("vm", "agent")},
        applies=("agent-template", "agent"),
    ),
    "workspace-create": Site(
        _setup(_create_workspace, "prepare_workspace_setup"),
        {"workspace": _declares("vm", "workspace", workspace=NEW_WORKSPACE)},
        applies=("workspace-template",),
    ),
    "session-create-new-owners": Site(
        _setup(
            _create(
                new_workspace=True, workspace_template="team", new_agent=True, agent_template="coder", vm_name="box"
            ),
            "prepare_workspace_setup",
            "prepare_agent_setup",
        ),
        {
            "workspace": _declares("vm", "workspace", workspace=NEW_WORKSPACE),
            "agent": _declares("vm", "agent", agent=NEW_AGENT),
        },
        applies=("workspace-template", "agent-template", "session-template"),
    ),
    "setup-readiness": Site(_readiness, SETUP_OWNERS),
    "artifact-routing": Site(_routing, SETUP_OWNERS),
    "artifact-inspection": Site(
        _inspection, {**SETUP_OWNERS, "session": _declares("vm", "workspace", "agent", "session")}
    ),
    "env-show-vm": Site(_show(vm_name="box"), {**ADMIN, **AUTHORED_IDENTITY}),
    "env-show-agent": Site(_show(agent_name="builder", workspace_name="work"), {**AGENT, **IN_WORKSPACE}),
    "env-show-session": Site(
        _show(session_name="run"),
        {**AGENT, **IN_WORKSPACE, **_in_session("run", "agent")},
        applies=("session-template", "session"),
    ),
}


@pytest.mark.parametrize("name", SITES)
def test_a_site_reads_live_declarations_with_no_record(world: World, name: str) -> None:
    site = SITES[name]
    assert site.run(world) == site.expected


@pytest.mark.parametrize("name", SITES)
def test_a_site_reads_what_was_recorded_whatever_is_declared_since(
    world: World, make_config: Callable[..., Config], name: str
) -> None:
    site = SITES[name]
    assert site.run(apply_then_edit(world, make_config, site.applies)) == site.expected


@pytest.mark.parametrize("name", SITES)
def test_a_site_composes_what_features_emitted_and_fingerprints_only_what_is_declared(world: World, name: str) -> None:
    placeholder = "${agw:vm_name}"
    # Declared nowhere, like the secret of a retired declaration, and resolvable only where one wins.
    handed_on, unsupplied = SecretEnvEntry(secret="handed-on"), SecretEnvEntry(secret="unsupplied")
    emit(
        world.db,
        "vm",
        "box",
        vm={
            "cloud": {
                "FROM_FEATURE": placeholder,
                "FEATURE_TOKEN": handed_on,
                "VM_HOME": unsupplied,
                "USER_FEATURE": unsupplied,
            }
        },
        admin={"cloud": {"USER_FEATURE": "admin"}},
    )
    emit(world.db, "workspace", "work", workspace={"cloud": {"TEAM": unsupplied}})
    emit(world.db, "agent", "builder", agent={"cloud": {"USER_FEATURE": "agent"}})
    site = SITES[name]

    given = site.run(world)

    if "SHARED" not in site.expected:
        # Setup and artifact inputs, whose declarations no emission changes.
        assert given == site.expected
        return
    user = "agent" if "AGENT_TOKEN" in site.expected else "admin"
    assert given == {
        **site.expected,
        "FROM_FEATURE": placeholder,
        "FEATURE_TOKEN": "handed-on-value",
        "USER_FEATURE": user,
    }


def test_a_console_s_panes_park_the_recorded_env_and_record_nothing(
    world: World, make_config: Callable[..., Config], console_guest_factory: Callable[..., Any]
) -> None:
    apply_then_edit(world, make_config, ())
    create_console_record(world.db, name="con", vm_name="box", session_specs=["run+1"], add_admin_shell=True)
    guest = console_guest_factory(TmuxModel())
    before = [*world.applied_ancestors(), world.applied("session", "run")]

    consoles.start_console(world.db, world.config, name="con", interaction=REFUSE)

    assert [call.request.env for call in guest.parks()] == [
        SITES["console-admin-shell"].expected,
        SITES["console-agent-pane"].expected,
    ]
    assert [*world.applied_ancestors(), world.applied("session", "run")] == before


# A workspace whose binding does not resolve


def _without_template(world: World, make_config: Callable[..., Config]) -> None:
    world.db.instance_state.clear_desired_overlay("workspace", "work")
    world.drop_template(make_config, "team")


@pytest.mark.parametrize("name", ["vm-exec-workspace", "vm-shell-workspace", "env-show-agent"])
def test_a_tolerant_site_composes_without_an_unrecorded_workspace_that_does_not_resolve(
    world: World, make_config: Callable[..., Config], name: str
) -> None:
    _without_template(world, make_config)
    site = SITES[name]
    assert site.run(world) == {key: value for key, value in site.expected.items() if key != "TEAM"}


STRICT = [
    "agent-exec-workspace",
    "agent-shell-workspace",
    "session-start",
    "session-create-agent",
    "console-agent-pane",
    "console-admin-pane",
    "setup-readiness",
    "artifact-routing",
    "artifact-inspection",
]


@pytest.mark.parametrize("name", STRICT)
def test_a_strict_site_refuses_an_unrecorded_workspace_that_does_not_resolve(
    world: World, make_config: Callable[..., Config], name: str
) -> None:
    _without_template(world, make_config)
    with pytest.raises(AgentworksError):
        SITES[name].run(world)
    assert world.launched == []


def test_a_recorded_workspace_composes_after_its_template_is_gone(
    world: World, make_config: Callable[..., Config]
) -> None:
    write_env(world.db, "workspace", "work", EnvRecord({"workspace": SCOPES["workspace"]}), operation="fixture")
    _without_template(world, make_config)
    site = SITES["agent-exec-workspace"]
    assert site.run(world) == site.expected
