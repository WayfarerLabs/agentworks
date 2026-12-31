"""A command that composes a scope warns once of what that scope has not applied, before it resolves its secrets."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import manager as agents
from agentworks.agents.manager._common import _resolve_agent_direct_env_scopes
from agentworks.env.record import EnvRecord, write_env
from agentworks.errors import AgentworksError
from agentworks.pending_changes import warn_if_pending
from agentworks.secrets import resolve
from agentworks.sessions import manager as sessions
from agentworks.sessions import multi_console as consoles
from agentworks.vms import manager as vms
from agentworks.workspaces import manager as workspaces
from tests._tmux_model import TmuxModel
from tests.console_helpers import create_console_record
from tests.env_support import recorded
from tests.env_world import SCOPES, World, apply_then_edit
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from tests.conftest import CapturedOutput


@pytest.fixture
def pending(world: World, make_config: Callable[..., Config], captured_output: CapturedOutput) -> World:
    """The fleet recorded, with every declaration edited since."""
    apply_then_edit(world, make_config, ())
    captured_output.warnings.clear()
    return world


def _count(captured_output: CapturedOutput, *remedies: str) -> list[int]:
    """How many warnings name each command that applies a scope."""
    return [sum(remedy in line for line in captured_output.warnings) for remedy in remedies]


VM, WORKSPACE, AGENT = "agw vm reinit box", "agw workspace repair work", "agw agent reinit builder"


def test_two_compositions_warn_once_for_each_scope_and_kind(
    world: World, make_config: Callable[..., Config], captured_output: CapturedOutput
) -> None:
    write_env(world.db, "agent", "builder", EnvRecord({"agent": SCOPES["agent"]}), operation="agent-create")
    write_env(world.db, "vm", "box", EnvRecord({"vm": SCOPES["vm"], "admin": {}}), operation="vm-create")
    # A first declared file is pending over an owner that has recorded no files.
    world.edit(
        make_config,
        agent_template={"SHARED": "edited"},
        vm_template={"SHARED": "edited"},
        files={".config/tool": {"text": "new\n"}},
    )
    captured_output.warnings.clear()
    vm, _, agent, _ = world.fleet

    for _ in range(2):
        _resolve_agent_direct_env_scopes(world.db, world.registry, vm, agent)

    assert _count(captured_output, VM, AGENT) == [1, 2]


def test_a_scope_that_never_applied_its_env_does_not_warn(
    world: World, make_config: Callable[..., Config], captured_output: CapturedOutput
) -> None:
    world.edit(make_config, vm_template={"SHARED": "edited"}, agent_template={"SHARED": "edited"})
    captured_output.warnings.clear()
    vm, workspace, agent, _ = world.fleet
    warn_if_pending(world.db, world.registry, vm, workspace=workspace, agent=agent, admin=True)
    assert captured_output.warnings == []


def _exec(world: World) -> None:
    vms.exec_vm(world.db, world.config, "box", ["true"], workspace_name="work", interaction=REFUSE)


def _agent_exec(world: World) -> None:
    agents.exec_agent(
        world.db, world.config, name="builder", command=["true"], workspace_name="work", interaction=REFUSE
    )


def _start(world: World) -> None:
    sessions.start_session(world.db, world.config, name="run", interaction=REFUSE)


def _add_shell(world: World) -> None:
    consoles.add_shell(world.db, world.config, console_name="con", session_name="run", interaction=REFUSE)


@pytest.mark.parametrize(
    ("command", "expected"),
    [(_exec, [2, 1, 0]), (_agent_exec, [1, 1, 1]), (_start, [1, 1, 1]), (_add_shell, [1, 1, 1])],
)
def test_a_command_warns_of_each_scope_it_composes_before_it_resolves(
    pending: World,
    captured_output: CapturedOutput,
    console_guest_factory: Callable[..., object],
    command: Callable[[World], None],
    expected: list[int],
) -> None:
    """The VM's count covers its admin's own scope where the admin is composed."""
    if command is _add_shell:
        create_console_record(pending.db, name="con", vm_name="box", session_specs=["run"])
        live = TmuxModel()
        live.seed_session("aw-console-con", "run")
        console_guest_factory(live)
    resolve_batch = resolve.resolve_batch
    at_resolve: list[list[int]] = []

    def recording(*args: Any, **kwargs: Any) -> Any:
        at_resolve.append(_count(captured_output, VM, WORKSPACE, AGENT))
        return resolve_batch(*args, **kwargs)

    pending.monkeypatch.setattr(resolve, "resolve_batch", recording)
    command(pending)

    assert at_resolve and at_resolve[-1] == expected
    assert _count(captured_output, VM, WORKSPACE, AGENT) == expected


@pytest.mark.parametrize("setup", [True, False])
def test_a_create_warns_of_the_vm_s_changes_only_when_its_setup_takes_them(
    pending: World, make_config: Callable[..., Config], captured_output: CapturedOutput, setup: bool
) -> None:
    pending.setups()
    if not setup:
        pending.drop_setup(make_config)
    captured_output.warnings.clear()
    agents.create_agent(pending.db, pending.config, name="new", vm_name="box", template="coder", interaction=REFUSE)
    assert _count(captured_output, VM) == [int(setup)]
    workspaces.create_workspace(
        pending.db, pending.config, name="fresh", vm_name="box", template_name="team", interaction=REFUSE
    )
    # One warning a request, and both commands ran in this one.
    assert _count(captured_output, VM) == [int(setup)]


def test_a_batch_warns_once_from_its_coordinator(pending: World, captured_output: CapturedOutput) -> None:
    pending.add_session("second")
    sessions.start_sessions(pending.db, pending.config, names=["run", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert _count(captured_output, VM, WORKSPACE, AGENT) == [1, 1, 1]


def test_a_batch_reinit_warns_once_of_the_vm(pending: World, captured_output: CapturedOutput) -> None:
    pending.setups()
    pending.db.insert_agent("other", "box", "agt-other", template="coder")
    agents.reinit_agents(pending.db, pending.config, names=["builder", "other"], jobs=2, yes=True, interaction=REFUSE)
    # Each agent applies its own changes, so only the VM's are left waiting.
    assert _count(captured_output, VM, AGENT) == [1, 0]


def test_a_corrected_reference_is_reported_as_pending_before_the_recorded_one_refuses(
    world: World, captured_output: CapturedOutput
) -> None:
    """The record still holds the bad reference, so only the warning says that applying the VM fixes it."""
    bad = {**SCOPES["vm"], "EDITOR": recorded("vm-template", "base", "${agw:session_name}")}
    write_env(world.db, "vm", "box", EnvRecord({"vm": bad, "admin": SCOPES["admin"]}), operation="fixture")

    with pytest.raises(AgentworksError):
        vms.exec_vm(world.db, world.config, "box", ["true"], interaction=REFUSE)

    assert [line for line in captured_output.warnings if "agw vm reinit box" in line]
    assert world.recorder.requests("stream") == []
