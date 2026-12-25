"""``env show`` over the ``env`` records: applied values, pending marks, each scope's status, and ``--declared``."""

from __future__ import annotations

import unicodedata
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.applied_set import SetComparison
from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.env.record import EnvRecord, write_env
from agentworks.env.show import show_env
from agentworks.errors import StateError
from agentworks.sessions import manager as sessions
from agentworks.terminal import TERMINAL_UNSAFE_CATEGORIES
from tests.env_support import recorded
from tests.env_world import SCOPES, World, apply_then_edit
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from agentworks.env.view import EnvView, ResolvedEnvRow
    from tests.conftest import CapturedOutput


def _show(world: World, **options: Any) -> EnvView:
    return show_env(world.db, world.config, interaction=REFUSE, **options)


def _rows(view: EnvView) -> dict[str, ResolvedEnvRow]:
    return {row.key: row for row in view.rows if row.scope != "identity"}


def _states(view: EnvView) -> dict[str, str]:
    return {status.scope: status.state for status in view.scopes}


@pytest.fixture
def applied(world: World) -> World:
    write_env(world.db, "vm", "box", EnvRecord({"vm": SCOPES["vm"], "admin": SCOPES["admin"]}), operation="fixture")
    write_env(world.db, "workspace", "work", EnvRecord({"workspace": SCOPES["workspace"]}), operation="fixture")
    write_env(world.db, "agent", "builder", EnvRecord({"agent": SCOPES["agent"]}), operation="fixture")
    return world


def test_a_row_is_the_applied_value_with_its_declarer_and_pending_mark(
    applied: World, make_config: Callable[..., Config]
) -> None:
    applied.edit(make_config, agent_template={"SHARED": "edited", "ADDED": "new"})
    view = _show(applied, agent_name="builder")
    rows = _rows(view)

    assert (rows["SHARED"].rendered_value, rows["SHARED"].pending) == ("agent", "changed")
    assert (rows["HOME_TOOL"].rendered_value, rows["HOME_TOOL"].pending) == ("/home/agt-builder/.tool", "removed")
    assert (rows["AGENT_TOKEN"].declared_by, rows["AGENT_TOKEN"].pending) == (("agent", "builder"), None)
    assert not any(row.never_applied for row in rows.values())
    # An added variable reaches no launch yet, so only its scope's status has it.
    assert "ADDED" not in rows
    [agent] = [status for status in view.scopes if status.scope == "agent"]
    assert (agent.state, agent.remedy) == ("pending", "agw agent reinit builder")
    assert agent.changes == SetComparison(added=("ADDED",), changed=("SHARED",), removed=("HOME_TOOL",))
    assert _states(view)["vm"] == "current"


def test_a_change_another_scope_overrides_shows_only_in_its_scope_s_status(
    applied: World, make_config: Callable[..., Config]
) -> None:
    applied.edit(make_config, vm_template={"EDITOR": "vim", "SHARED": "edited", "VM_HOME": "/dev"})
    view = _show(applied, vm_name="box")
    assert (_rows(view)["SHARED"].scope, _rows(view)["SHARED"].pending) == ("admin", None)
    vm = view.scopes[0]
    assert vm.changes.changed == ("SHARED",)
    assert vm.remedy == "agw vm reinit box"


def test_declared_shows_the_edit_with_no_marks(applied: World, make_config: Callable[..., Config]) -> None:
    applied.edit(make_config, agent_template={"SHARED": "edited", "ADDED": "new"})
    view = _show(applied, agent_name="builder", declared=True)
    rows = _rows(view)
    assert (rows["SHARED"].rendered_value, rows["ADDED"].rendered_value) == ("edited", "new")
    assert "HOME_TOOL" not in rows
    assert not any(row.pending or row.never_applied for row in rows.values())
    assert _states(view)["agent"] == "pending"


def test_a_scope_that_never_applied_is_labelled_even_when_it_declares_nothing(
    world: World, make_config: Callable[..., Config]
) -> None:
    write_env(world.db, "agent", "builder", EnvRecord({"agent": SCOPES["agent"]}), operation="fixture")
    world.db.instance_state.clear_desired_overlay("workspace", "work")
    world.edit(make_config, workspace_template={})
    view = _show(world, agent_name="builder", workspace_name="work")
    assert _states(view) == {"vm": "never-applied", "workspace": "never-applied", "agent": "current"}
    rows = _rows(view)
    assert rows["VM_HOME"].never_applied and not rows["HOME_TOOL"].never_applied


def test_a_workspace_that_does_not_resolve_is_reported_rather_than_shown_empty(
    applied: World, make_config: Callable[..., Config]
) -> None:
    applied.drop_template(make_config, "team")
    options = {"vm_name": "box", "workspace_name": "work"}
    assert _rows(_show(applied, **options))["TEAM"].rendered_value == "green"
    declared = _show(applied, **options, declared=True)
    assert "TEAM" not in _rows(declared)
    assert _states(declared)["workspace"] == "unresolved"

    applied.db.instance_state.clear_applied_slice("workspace", "work", AppliedStateKey.ENV)
    [workspace] = [status for status in _show(applied, **options).scopes if status.scope == "workspace"]
    assert (workspace.state, workspace.resolves) == ("never-applied", False)


def test_the_session_preview_is_its_current_declaration_over_what_its_ancestors_applied(
    applied: World, make_config: Callable[..., Config]
) -> None:
    applied.edit(make_config, session_template={"SHARED": "next"}, agent_template={"HOME_TOOL": "edited"})
    before = _show(applied, session_name="run")
    assert _states(before)["session"] == "never-applied"

    applied.edit(make_config)
    sessions.start_session(applied.db, applied.config, name="run", interaction=REFUSE)
    applied.edit(make_config, session_template={"SHARED": "next"}, agent_template={"HOME_TOOL": "edited"})
    view = _show(applied, session_name="run")
    rows = _rows(view)

    assert (rows["SHARED"].rendered_value, rows["SHARED"].scope, rows["SHARED"].pending) == ("next", "session", None)
    assert (rows["HOME_TOOL"].rendered_value, rows["HOME_TOOL"].pending) == ("/home/agt-builder/.tool", "changed")
    session = view.scopes[-1]
    assert (session.state, session.remedy) == ("pending", "agw session restart run")
    assert session.changes == SetComparison(added=(), changed=("SHARED",), removed=("NAME",))


def test_only_resolve_resolves_and_it_reaches_a_recorded_secret_config_no_longer_declares(
    world: World, make_config: Callable[..., Config], resolve_counter: list[list[str]]
) -> None:
    apply_then_edit(world, make_config, ())
    assert _rows(_show(world, agent_name="builder"))["VM_TOKEN"].rendered_value != "vm-token-value"
    assert resolve_counter == []
    assert _rows(_show(world, agent_name="builder", reveal_secrets=True))["VM_TOKEN"].rendered_value == "vm-token-value"


@pytest.mark.parametrize(("version", "state"), [(1, "unreadable"), (99, "newer")])
def test_a_record_that_does_not_decode_refuses_the_table_and_is_reported_beside_the_declared_one(
    applied: World, captured_output: CapturedOutput, version: int, state: str
) -> None:
    applied.db.instance_state.replace_applied_slices(
        "agent", "builder", "fixture", {AppliedStateKey.ENV: VersionedPayload(version, {"components": {}})}
    )
    with pytest.raises(StateError) as refused:
        _show(applied, agent_name="builder")
    assert (refused.value.entity_kind, refused.value.entity_name) == ("agent", "builder")
    assert _states(_show(applied, agent_name="builder", declared=True))["agent"] == state
    # A newer release's record is kept, so no command is offered to replace it.
    offers = [line.message for line in captured_output.emissions if "agw agent reinit builder" in line.message]
    assert bool(offers) is (state == "unreadable")


def test_a_recorded_declarer_cannot_forge_a_line_or_reach_the_terminal(
    world: World, captured_output: CapturedOutput
) -> None:
    forged = recorded("vm-template\nFORGED  vm", "\x1b[2Jdev\u202e", "x")
    write_env(world.db, "vm", "box", EnvRecord({"vm": {"X": forged}, "admin": {}}), operation="fixture")
    _show(world, vm_name="box")
    lines = [line.message for line in captured_output.emissions]
    assert not [line for line in lines if line.startswith("FORGED")]
    printed = "".join(line for line in lines if line.startswith("X "))
    assert printed and not [c for c in printed if unicodedata.category(c) in TERMINAL_UNSAFE_CATEGORIES]
