"""Each verb records the ``env`` it applies, in its own step, and nothing else does."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import manager as agents
from agentworks.db import AppliedStateKey, SessionStatus, VersionedPayload
from agentworks.env.record import EnvRecord, RecordedVar, read_env, write_env
from agentworks.errors import AgentworksError, ExternalError
from agentworks.execution import oplog
from agentworks.execution.access import Agent as AgentUser
from agentworks.harness_setup import readiness
from agentworks.runtime_state import reconcile_session, reconcile_vm
from agentworks.sessions import manager as sessions
from agentworks.sessions import tmux
from agentworks.vms import manager as vms
from agentworks.workspaces import manager as workspaces
from tests.env_support import recorded
from tests.env_world import SCOPES, SECRETS, World, apply_then_edit, manifests
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.record import EnvScope
    from tests.conftest import CapturedOutput

NEW_AGENT = {key: SCOPES["agent"][key] for key in ("SHARED", "HOME_TOOL")}
NEW_WORKSPACE = {**SCOPES["workspace"], "TEAM": recorded("workspace-template", "team", "blue")}


def _won(scope: EnvScope, *keys: str, table: dict[str, RecordedVar] | None = None) -> dict[str, Any]:
    return {key: (scope, (table or SCOPES[scope])[key]) for key in keys}


# What each launch of the fleet's session wins from its ancestors; the session wins EDITOR, SHARED and NAME.
RUN = EnvRecord(
    {"session": SCOPES["session"]},
    {
        **_won("vm", "VM_HOME", "VM_TOKEN"),
        **_won("workspace", "TEAM"),
        **_won("agent", "HOME_TOOL", "AGENT_TOKEN"),
    },
)


# Agents and workspaces


def test_a_create_records_its_owner_s_table(world: World) -> None:
    world.setups()
    agents.create_agent(world.db, world.config, name="new", vm_name="box", template="coder", interaction=REFUSE)
    workspaces.create_workspace(
        world.db, world.config, name="fresh", vm_name="box", template_name="team", interaction=REFUSE
    )

    assert read_env(world.db, "agent", "new") == EnvRecord({"agent": NEW_AGENT})
    assert read_env(world.db, "workspace", "fresh") == EnvRecord({"workspace": NEW_WORKSPACE})
    # An ancestor is applied by its own verbs alone.
    assert world.applied("vm", "box") is None


def test_a_rolled_back_create_records_nothing(world: World) -> None:
    world.setups(fails=ExternalError("no account"))
    with pytest.raises(ExternalError):
        agents.create_agent(world.db, world.config, name="new", vm_name="box", template="coder", interaction=REFUSE)
    world.monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.generate_vscode_workspace",
        lambda *a: (_ for _ in ()).throw(ExternalError("no stub")),
    )
    with pytest.raises(ExternalError):
        workspaces.create_workspace(
            world.db, world.config, name="fresh", vm_name="box", template_name="team", interaction=REFUSE
        )

    assert (world.db.get_agent("new"), world.applied("agent", "new")) == (None, None)
    assert (world.db.get_workspace("fresh"), world.applied("workspace", "fresh")) == (None, None)


def test_a_reinit_records_the_edited_table_before_the_account_s_setup(
    world: World, make_config: Callable[..., Config]
) -> None:
    """Over its own earlier record, which moves beneath the completion check that compares it."""
    world.setups()
    agents.reinit_agent(world.db, world.config, name="builder", interaction=REFUSE)
    assert read_env(world.db, "agent", "builder") == EnvRecord({"agent": SCOPES["agent"]})

    edited = {
        "ONLY": recorded("agent-template", "coder", "this"),
        "AGENT_TOKEN": SCOPES["agent"]["AGENT_TOKEN"],
    }
    world.edit(make_config, agent_template={"ONLY": "this"})
    agents.reinit_agent(world.db, world.config, name="builder", interaction=REFUSE)
    assert read_env(world.db, "agent", "builder") == EnvRecord({"agent": edited})

    world.edit(make_config)
    world.setups(fails=ExternalError("no account"))
    with pytest.raises(AgentworksError):
        agents.reinit_agent(world.db, world.config, name="builder", interaction=REFUSE)
    assert read_env(world.db, "agent", "builder") == EnvRecord({"agent": SCOPES["agent"]})


def test_each_batch_worker_records_only_its_own_agent(world: World, make_config: Callable[..., Config]) -> None:
    """Twice, so the second batch's workers compare a record the coordinator read with the one they find."""
    world.setups()
    world.db.insert_agent("other", "box", "agt-other", template="coder")
    for spec in ({"SHARED": "one"}, {"SHARED": "two"}):
        world.edit(make_config, agent_template=spec)
        agents.reinit_agents(world.db, world.config, names=["builder", "other"], jobs=2, yes=True, interaction=REFUSE)
        shared = {"SHARED": recorded("agent-template", "coder", spec["SHARED"])}
        assert read_env(world.db, "agent", "other") == EnvRecord({"agent": shared})
        assert read_env(world.db, "agent", "builder") == EnvRecord(
            {"agent": {**shared, "AGENT_TOKEN": SCOPES["agent"]["AGENT_TOKEN"]}}
        )
    assert world.applied("vm", "box") is None


def test_a_repair_records_its_workspace_s_declared_table(world: World) -> None:
    workspaces.repair_workspace(world.db, world.config, "work", interaction=REFUSE)
    assert read_env(world.db, "workspace", "work") == EnvRecord({"workspace": SCOPES["workspace"]})


def _no_setup(world: World, make_config: Callable[..., Config], *, without: str = "") -> None:
    """Drop every template's setup, and the template named ``without``."""
    world.config = make_config(
        manifests=[
            replace(doc, spec={key: value for key, value in doc.spec.items() if key != "harness_integrations"})
            for doc in manifests()
            if doc.name != without
        ]
    )


UNREADABLE = VersionedPayload(1, {"components": {}})


def _damage(world: World, kind: InstanceKind, name: str) -> None:
    world.db.instance_state.replace_applied_slices(kind, name, "fixture", {AppliedStateKey.ENV: UNREADABLE})


def test_an_owner_without_setup_is_applied_over_a_vm_whose_env_cannot_be_read(
    world: World, make_config: Callable[..., Config]
) -> None:
    """It composes nothing of the VM's, so nothing of the VM's can stop it."""
    world.setups()
    _no_setup(world, make_config)
    _damage(world, "vm", "box")

    workspaces.create_workspace(
        world.db, world.config, name="fresh", vm_name="box", template_name="team", interaction=REFUSE
    )
    agents.create_agent(world.db, world.config, name="new", vm_name="box", template="coder", interaction=REFUSE)
    agents.reinit_agent(world.db, world.config, name="builder", interaction=REFUSE)

    assert read_env(world.db, "workspace", "fresh") == EnvRecord({"workspace": NEW_WORKSPACE})
    assert read_env(world.db, "agent", "new") == EnvRecord({"agent": NEW_AGENT})
    assert read_env(world.db, "agent", "builder") == EnvRecord({"agent": SCOPES["agent"]})


def test_a_workspace_without_setup_is_created_on_a_vm_whose_template_is_gone(
    world: World, make_config: Callable[..., Config]
) -> None:
    world.setups()
    _no_setup(world, make_config, without="dev")
    workspaces.create_workspace(
        world.db, world.config, name="fresh", vm_name="box", template_name="team", interaction=REFUSE
    )
    assert read_env(world.db, "workspace", "fresh") == EnvRecord({"workspace": NEW_WORKSPACE})


def test_applying_a_scope_replaces_its_unreadable_record(world: World) -> None:
    world.setups()
    _damage(world, "workspace", "work")
    _damage(world, "agent", "builder")
    _damage(world, "session", "run")

    workspaces.repair_workspace(world.db, world.config, "work", interaction=REFUSE)
    agents.reinit_agent(world.db, world.config, name="builder", interaction=REFUSE)
    _start(world)

    assert read_env(world.db, "workspace", "work") == EnvRecord({"workspace": SCOPES["workspace"]})
    assert read_env(world.db, "agent", "builder") == EnvRecord({"agent": SCOPES["agent"]})
    assert read_env(world.db, "session", "run") == RUN


@pytest.mark.parametrize("applied_before", [False, True])
def test_a_repair_records_nothing_and_warns_until_its_workspace_s_template_is_declared(
    world: World, make_config: Callable[..., Config], captured_output: CapturedOutput, applied_before: bool
) -> None:
    if applied_before:
        write_env(world.db, "workspace", "work", EnvRecord({"workspace": NEW_WORKSPACE}), operation="workspace-create")
    before = world.applied("workspace", "work")
    world.config = make_config(manifests=[doc for doc in manifests() if doc.name != "team"])

    workspaces.repair_workspace(world.db, world.config, "work", interaction=REFUSE)
    assert world.applied("workspace", "work") == before
    assert len([line for line in captured_output.warnings if "'team'" in line]) == 1

    captured_output.warnings.clear()
    world.edit(make_config)
    workspaces.repair_workspace(world.db, world.config, "work", interaction=REFUSE)
    assert read_env(world.db, "workspace", "work") == EnvRecord({"workspace": SCOPES["workspace"]})
    assert [line for line in captured_output.warnings if "'team'" in line] == []


# Setup readiness, which compares setup's recorded declaration with the applied env


def test_setup_stays_current_over_an_unapplied_edit_and_goes_stale_when_an_ancestor_applies_one(
    world: World, make_config: Callable[..., Config]
) -> None:
    write_env(world.db, "vm", "box", EnvRecord({"vm": SCOPES["vm"], "admin": {}}), operation="fixture")
    world.setups()
    agents.create_agent(world.db, world.config, name="new", vm_name="box", template="coder", interaction=REFUSE)
    vm, workspace, _, _ = world.fleet

    def status() -> str:
        access = world.recorder.vm_access(vm, world.config, AgentUser("new", "agt-new"))
        return readiness._applicable_evidence(
            world.db, world.registry, "shell", "user", vm=vm, workspace=workspace, agent_name="new", access=access
        ).status

    assert status() == "current"
    world.edit(make_config, vm_template={"SHARED": "edited"}, agent_template={"SHARED": "edited"})
    assert status() == "current"
    edited = {**SCOPES["vm"], "SHARED": recorded("vm-template", "dev", "edited")}
    write_env(world.db, "vm", "box", EnvRecord({"vm": edited, "admin": {}}), operation="fixture")
    assert status() == "stale"


# Sessions


def _start(world: World) -> None:
    sessions.start_session(world.db, world.config, name="run", interaction=REFUSE)


def _restart(world: World) -> None:
    sessions.restart_session(world.db, world.config, name="run", yes=True, interaction=REFUSE)


def _reconcile(world: World) -> None:
    reconcile_session(world.db, world.config, name="run", interaction=REFUSE)


def _reconcile_vm(world: World) -> None:
    reconcile_vm(world.db, world.config, name="box", interaction=REFUSE)


@pytest.mark.parametrize("launch", [_start, _restart, _reconcile, _reconcile_vm])
def test_a_launch_records_the_session_s_table_and_what_its_ancestors_won(
    world: World, launch: Callable[[World], None]
) -> None:
    launch(world)

    assert len(world.launched) == 1
    assert read_env(world.db, "session", "run") == RUN
    assert world.applied_ancestors() == [None, None, None]


@pytest.mark.parametrize("launch", [sessions.start_sessions, sessions.restart_sessions])
def test_a_batch_records_each_session_it_launches(world: World, launch: Callable[..., None]) -> None:
    world.add_session("second")
    launch(world.db, world.config, names=["run", "second"], jobs=2, yes=True, interaction=REFUSE)

    assert len(world.launched) == 2
    assert read_env(world.db, "session", "run") == RUN
    second = {key: SCOPES["session"][key] for key in ("SHARED", "NAME")}
    assert read_env(world.db, "session", "second") == EnvRecord(
        {"session": second}, {**(RUN.ancestors or {}), **_won("vm", "EDITOR")}
    )


def test_a_session_create_records_its_new_owners_before_it_composes_and_then_its_launch(world: World) -> None:
    world.setups()
    composing: list[tuple[EnvRecord | None, EnvRecord | None]] = []
    compose = sessions._compose_session_env

    def recording(*args: Any, **kwargs: Any) -> dict[str, str]:
        composing.append((read_env(world.db, "workspace", "nest"), read_env(world.db, "agent", "helper")))
        return compose(*args, **kwargs)

    world.monkeypatch.setattr(sessions, "_compose_session_env", recording)
    sessions.create_session(
        world.db,
        world.config,
        name="fresh",
        template_name="task",
        new_workspace=True,
        workspace_name="nest",
        workspace_template="team",
        new_agent=True,
        agent_name="helper",
        agent_template="coder",
        vm_name="box",
        interaction=REFUSE,
    )

    owners = (EnvRecord({"workspace": NEW_WORKSPACE}), EnvRecord({"agent": NEW_AGENT}))
    assert composing and all(seen == owners for seen in composing)
    assert read_env(world.db, "session", "fresh") == EnvRecord(
        {"session": {key: SCOPES["session"][key] for key in ("SHARED", "NAME")}},
        {
            **_won("vm", "EDITOR", "VM_HOME", "VM_TOKEN"),
            **_won("workspace", "TEAM", table=NEW_WORKSPACE),
            **_won("agent", "HOME_TOOL", table=NEW_AGENT),
        },
    )
    [launched] = world.launched
    assert {key: launched[key] for key in ("TEAM", "HOME_TOOL", "AGENTWORKS_WORKSPACE")} == {
        "TEAM": "blue",
        "HOME_TOOL": "/home/agt-helper/.tool",
        "AGENTWORKS_WORKSPACE": "nest",
    }


@pytest.mark.parametrize("dispatched", [False, True])
def test_a_spawn_that_fails_leaves_the_record_of_the_attempt_it_dispatched(
    world: World, make_config: Callable[..., Config], dispatched: bool
) -> None:
    _start(world)
    world.db.update_session_runtime(
        "run", socket_path=world.fleet.session.socket_path, pid=-1, boot_id=None, tmux_server_start_ticks=None
    )

    def spawn(*args: Any, **kwargs: Any) -> Any:
        if dispatched:
            kwargs["before_spawn"]()
        raise ExternalError("no server")

    world.monkeypatch.setattr(sessions, "check_session_status", lambda *a, **k: SessionStatus.STOPPED)
    world.monkeypatch.setattr(
        sessions, "observe_session_statuses", lambda rows, **k: {row.name: SessionStatus.STOPPED for row in rows}
    )
    world.monkeypatch.setattr(tmux, "create_session", spawn)
    world.edit(make_config, session_template={"SHARED": "attempted"})
    with pytest.raises(AgentworksError):
        _start(world)

    record = read_env(world.db, "session", "run")
    assert record is not None
    assert record.components["session"]["SHARED"].entry.value == ("attempted" if dispatched else "session")


def test_a_recovered_startup_keeps_the_record_of_the_attempt_it_finalizes(
    world: World, make_config: Callable[..., Config]
) -> None:
    def interrupted(*args: Any, **kwargs: Any) -> None:
        raise ExternalError("the client left before startup finished")

    finalized: list[str] = []
    world.monkeypatch.setattr(tmux, "finalize_session_start", interrupted)
    with pytest.raises(AgentworksError):
        _start(world)
    record = world.applied("session", "run")

    world.monkeypatch.setattr(tmux, "startup_protection_enabled", lambda *a, **k: True)
    world.monkeypatch.setattr(tmux, "finalize_session_start", lambda name, **k: finalized.append(name))
    world.edit(make_config, session_template={"SHARED": "edited"})
    _start(world)

    assert finalized == ["run"] and len(world.launched) == 1
    assert read_env(world.db, "session", "run") == RUN
    assert world.applied("session", "run") == record


# Commands that compose without applying


@pytest.mark.parametrize("recorded_first", [False, True])
def test_an_access_command_records_nothing(
    world: World, make_config: Callable[..., Config], recorded_first: bool
) -> None:
    if recorded_first:
        apply_then_edit(world, make_config, ())
    before = [*world.applied_ancestors(), world.applied("session", "run")]

    vms.shell_vm(world.db, world.config, "box", workspace_name="work", interaction=REFUSE)
    vms.exec_vm(world.db, world.config, "box", ["true"], workspace_name="work", interaction=REFUSE)
    agents.shell_agent(world.db, world.config, name="builder", workspace_name="work", interaction=REFUSE)
    agents.exec_agent(world.db, world.config, name="builder", command=["true"], interaction=REFUSE)

    assert [*world.applied_ancestors(), world.applied("session", "run")] == before


# What a record holds


def test_a_rotated_secret_reaches_the_next_launch_with_nothing_to_apply(
    world: World, make_config: Callable[..., Config]
) -> None:
    apply_then_edit(world, make_config, ())
    before = world.applied("vm", "box")
    for value in ("vm-token-value", "rotated"):
        world.monkeypatch.setenv("AW_SECRET_VM_TOKEN", value)
        vms.exec_vm(world.db, world.config, "box", ["true"], interaction=REFUSE)

    assert [request.env["VM_TOKEN"] for request in world.recorder.requests("stream")] == ["vm-token-value", "rotated"]
    assert world.applied("vm", "box") == before


def test_a_recorded_reference_renders_for_each_session(world: World) -> None:
    named = {**SCOPES["vm"], "PER_SESSION": recorded("vm-template", "dev", "at-${agw:session_name}")}
    write_env(world.db, "vm", "box", EnvRecord({"vm": named, "admin": {}}), operation="fixture")
    _start(world)
    sessions.create_session(
        world.db,
        world.config,
        name="fresh",
        template_name="task",
        workspace="work",
        agent="builder",
        interaction=REFUSE,
    )
    assert [env["PER_SESSION"] for env in world.launched] == ["at-run", "at-fresh"]


def test_no_record_or_operation_log_holds_a_resolved_value(world: World, tmp_path: Path) -> None:
    world.monkeypatch.setattr(oplog, "LOG_DIR", tmp_path / "logs")
    world.setups()
    logged: list[str] = []

    def configure(*args: Any, logger: Any, values: dict[str, str], **kwargs: Any) -> Any:
        from agentworks.declared_files.apply import AppliedComponent

        logged.extend(values.values())
        logger.step(" ".join(values.values()))
        return AppliedComponent.nothing()

    world.monkeypatch.setattr("agentworks.agents.initializer.create_agent_on_vm", configure)
    agents.create_agent(world.db, world.config, name="new", vm_name="box", template="coder", interaction=REFUSE)
    agents.reinit_agent(world.db, world.config, name="builder", interaction=REFUSE)
    workspaces.create_workspace(
        world.db, world.config, name="fresh", vm_name="box", template_name="team", interaction=REFUSE
    )
    _start(world)

    secrets = [value for name, value in SECRETS.items() if name.endswith("token")]
    assert set(secrets) <= set(logged) and secrets[0] in world.launched[0].values()
    stored = "\n".join(world.db._conn.iterdump())
    logs = "\n".join(path.read_text() for path in (tmp_path / "logs").rglob("*") if path.is_file())
    assert logs != "" and "vm-token" in stored
    assert [value for value in secrets if value in stored + logs] == []
