"""Describe over the ``env`` records: pending changes, stale sessions, and scopes that never applied theirs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import manager as agents
from agentworks.db import PID_STOPPED, AppliedStateKey, SessionStatus, VersionedPayload
from agentworks.env.entry import EnvEntry
from agentworks.env.record import EnvRecord, env_reference, write_env
from agentworks.instance_description import (
    InstanceComparison,
    InstanceStateDescription,
    InstanceStateIssueCode,
    render_instance_state,
)
from agentworks.sessions import manager as sessions
from agentworks.terminal import TERMINAL_UNSAFE_CATEGORIES
from agentworks.vms import manager as vms
from agentworks.workspaces import manager as workspaces
from tests.env_support import recorded
from tests.env_world import SCOPES, SECRETS, World, apply_then_edit
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.record import RecordedVar
    from tests.conftest import CapturedOutput

VM_RECORD = EnvRecord({"vm": SCOPES["vm"], "admin": SCOPES["admin"]})
AGENT_RECORD = EnvRecord({"agent": SCOPES["agent"]})
UNREADABLE = VersionedPayload(1, {"components": {}})
FUTURE = VersionedPayload(99, {})


def _agent(world: World) -> InstanceStateDescription:
    return agents.agent_description(world.db, world.config, name="builder").instance_state


def _session(world: World) -> InstanceStateDescription:
    return sessions.session_description(world.db, world.config, name="run").instance_state


def _workspace(world: World) -> InstanceStateDescription:
    return workspaces.workspace_description(world.db, world.config, name="work").instance_state


def _vm(world: World) -> InstanceStateDescription:
    return vms.vm_description(world.db, world.config, "box", interaction=REFUSE).instance_state


def _start(world: World) -> None:
    sessions.start_session(world.db, world.config, name="run", interaction=REFUSE)


def _restart(world: World, runtime: Any) -> None:
    """Launch the fleet's running session again, its earlier server gone."""
    _, statuses, _ = runtime
    statuses["run"] = SessionStatus.STOPPED
    session = world.db.get_session("run")
    assert session is not None and session.socket_path is not None
    world.db.update_session_runtime(
        "run", socket_path=session.socket_path, pid=PID_STOPPED, boot_id=None, tmux_server_start_ticks=None
    )
    sessions.restart_session(world.db, world.config, name="run", interaction=REFUSE)


def _store(world: World, kind: InstanceKind, name: str, payload: VersionedPayload) -> None:
    world.db.instance_state.replace_applied_slices(kind, name, "fixture", {AppliedStateKey.ENV: payload})


def _comparison(state: InstanceStateDescription, key: str) -> InstanceComparison:
    [comparison] = [item for item in state.comparisons if item.key == key]
    return comparison


def _env(state: InstanceStateDescription) -> dict[str, str]:
    return {item.key: item.state for item in state.comparisons if item.key.endswith("env")}


def _reference(entry: object) -> object:
    return env_reference(EnvEntry.model_validate(entry)).data()


# Pending changes


def test_a_pending_scope_names_each_variable_by_reference_with_its_remedy(
    world: World, make_config: Callable[..., Config]
) -> None:
    write_env(world.db, "agent", "builder", AGENT_RECORD, operation="agent-create")
    world.edit(make_config, agent_template={"SHARED": {"secret": "vm-token"}, "ADDED": "new"})

    comparison = _comparison(_agent(world), "env")

    assert (comparison.state, comparison.remedy) == ("drift", "agw agent reinit builder")
    assert {item.field: (item.recorded, item.current) for item in comparison.differences} == {
        "ADDED": (None, _reference("new")),
        "HOME_TOOL": (_reference("${agw:user_home_dir}/.tool"), None),
        "SHARED": (_reference("agent"), {"secret": "vm-token"}),
    }


def test_the_vm_and_its_admin_compare_apart(world: World, make_config: Callable[..., Config]) -> None:
    write_env(world.db, "vm", "box", VM_RECORD, operation="vm-create")
    assert _env(_vm(world)) == {"vm-env": "match", "admin-env": "match"}
    world.edit(make_config, admin_template={"SHARED": "edited"})
    assert _env(_vm(world)) == {"vm-env": "match", "admin-env": "drift"}


def test_a_rotated_secret_and_a_changed_source_are_not_pending(world: World) -> None:
    write_env(world.db, "agent", "builder", AGENT_RECORD, operation="agent-create")
    world.monkeypatch.setenv("AW_SECRET_AGENT_TOKEN", "rotated")
    assert _env(_agent(world)) == {"env": "match"}
    world.monkeypatch.delenv("AW_SECRET_AGENT_TOKEN")
    assert _env(_agent(world)) == {"env": "match"}


def test_the_record_is_evidence_that_names_secrets_and_no_text(world: World) -> None:
    _start(world)
    write_env(world.db, "agent", "builder", AGENT_RECORD, operation="agent-create")

    [agent] = [fact for fact in _agent(world).lifecycle_evidence if fact.key == "env"]
    assert (agent.status, agent.operation) == ("recorded", "agent-create")
    assert agent.value == {
        "agent": [
            {"key": "AGENT_TOKEN", "declared_by": "agent/builder", "kind": "secret", "secret": "agent-token"},
            {"key": "HOME_TOOL", "declared_by": "agent-template/coder", "kind": "plaintext"},
            {"key": "SHARED", "declared_by": "agent-template/coder", "kind": "plaintext"},
        ]
    }
    [session] = [fact for fact in _session(world).lifecycle_evidence if fact.key == "env"]
    assert session.value is not None
    ancestors: Any = session.value["ancestors"]
    assert {item["key"]: item["scope"] for item in ancestors} == {
        "VM_HOME": "vm",
        "VM_TOKEN": "vm",
        "TEAM": "workspace",
        "AGENT_TOKEN": "agent",
        "HOME_TOOL": "agent",
    }


# Scopes that never applied, and records that cannot be read


@pytest.mark.parametrize("resolves", [True, False])
def test_an_owner_with_no_record_is_never_drift(
    world: World, make_config: Callable[..., Config], captured_output: CapturedOutput, resolves: bool
) -> None:
    if not resolves:
        world.db.instance_state.clear_desired_overlay("workspace", "work")
        world.drop_template(make_config, "team")
    comparison = _comparison(_workspace(world), "env")
    assert (comparison.state, comparison.remedy) == ("not-recorded", "agw workspace repair work")
    assert _env(_vm(world)) == {"vm-env": "not-recorded", "admin-env": "not-recorded"}
    assert _env(_session(world)) == {"env": "not-recorded"}


def test_a_recorded_workspace_whose_declaration_does_not_resolve_is_unverifiable(
    world: World, make_config: Callable[..., Config]
) -> None:
    write_env(world.db, "workspace", "work", EnvRecord({"workspace": SCOPES["workspace"]}), operation="fixture")
    world.drop_template(make_config, "team")
    assert _env(_workspace(world)) == {"env": "unverifiable"}


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (UNREADABLE, InstanceStateIssueCode.APPLIED_RECORD_MALFORMED),
        (FUTURE, InstanceStateIssueCode.APPLIED_RECORD_UNSUPPORTED),
    ],
    ids=["malformed", "future"],
)
def test_a_record_that_does_not_decode_is_unverifiable_wherever_it_is_compared(
    world: World, payload: VersionedPayload, code: InstanceStateIssueCode
) -> None:
    _start(world)
    _store(world, "agent", "builder", payload)
    assert _env(_agent(world)) == {"env": "unverifiable"}
    assert [issue.code for issue in _agent(world).issues] == [code]
    over_an_ancestor = _session(world)
    assert _env(over_an_ancestor) == {"env": "match", "launch-env": "unverifiable"}
    assert [(issue.code, issue.slot) for issue in over_an_ancestor.issues] == [(code, "agent")]

    write_env(world.db, "agent", "builder", AGENT_RECORD, operation="agent-reinit")
    _store(world, "session", "run", payload)
    of_its_own = _session(world)
    assert _env(of_its_own) == {"env": "unverifiable", "launch-env": "unverifiable"}
    assert [issue.code for issue in of_its_own.issues] == [code]


# A running session and its ancestors


def _applied_vm(world: World, **changed: RecordedVar) -> None:
    write_env(world.db, "vm", "box", EnvRecord({"vm": {**SCOPES["vm"], **changed}, "admin": {}}), operation="vm-reinit")


def test_a_running_session_goes_stale_when_an_ancestor_applies_a_change_and_a_restart_clears_it(
    world: World, runtime: Any, make_config: Callable[..., Config]
) -> None:
    _applied_vm(world)
    _start(world)
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}

    # An unapplied edit, an unchanged apply and a key the session wins are none of them a change it lacks.
    world.edit(make_config, vm_template={"VM_HOME": "/edited"})
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}
    _applied_vm(world, SHARED=recorded("vm-template", "dev", "edited"))
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}

    _applied_vm(world, VM_HOME=recorded("vm-template", "dev", "/edited"))
    stale = _comparison(_session(world), "launch-env")
    assert (stale.state, stale.remedy) == ("drift", "agw session restart run")
    assert [(item.field, item.recorded, item.current) for item in stale.differences] == [
        ("VM_HOME", _reference("/dev"), _reference("/edited"))
    ]
    assert _env(_session(world))["env"] == "match"

    _restart(world, runtime)
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}


def test_an_edit_to_the_session_s_own_declaration_is_pending_and_not_stale(
    world: World, runtime: Any, make_config: Callable[..., Config]
) -> None:
    _start(world)
    world.edit(make_config, session_template={"SHARED": "edited", "VM_HOME": "/session"})
    assert _env(_session(world)) == {"env": "drift", "launch-env": "match"}
    _restart(world, runtime)
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}


def test_a_stopped_session_has_no_launch_env_to_be_stale(world: World, runtime: Any) -> None:
    _start(world)
    _, statuses, _ = runtime
    statuses["run"] = SessionStatus.STOPPED
    _applied_vm(world, VM_HOME=recorded("vm-template", "dev", "/edited"))
    assert _env(_session(world)) == {"env": "match"}


def test_a_running_session_from_before_the_records_is_not_recorded(world: World, runtime: Any) -> None:
    _, statuses, _ = runtime
    statuses["run"] = SessionStatus.RUNNING
    comparison = _comparison(_session(world), "launch-env")
    assert (comparison.state, comparison.remedy) == ("not-recorded", "agw session restart run")


def test_a_damaged_row_leaves_launch_env_unverifiable_only_when_it_is_an_env_record(world: World) -> None:
    _start(world)
    write_env(world.db, "agent", "builder", AGENT_RECORD, operation="agent-reinit")
    for kind, name in (("agent", "builder"), ("session", "run")):
        world.truncate(kind, name, AppliedStateKey.HARNESS_NATIVE_SETUP)
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}

    world.truncate("session", "run", AppliedStateKey.ENV)
    assert _env(_session(world)) == {"env": "unverifiable", "launch-env": "unverifiable"}


def test_an_ignored_identity_key_a_session_declares_is_not_a_difference(
    world: World, make_config: Callable[..., Config]
) -> None:
    world.edit(make_config, session_template={"AGENTWORKS_SESSION": "ignored"})
    _start(world)
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}


def test_a_reference_that_now_renders_differently_is_not_a_difference(world: World) -> None:
    _applied_vm(world, HERE=recorded("vm-template", "dev", "${agw:workspace_dir}"))
    _start(world)
    world.db.update_workspace_path("work", "/srv/moved")
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}


def test_an_unrecorded_ancestor_compares_by_the_declaration_a_restart_would_take(
    world: World, make_config: Callable[..., Config]
) -> None:
    _start(world)
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}
    # Its first apply, which changes nothing, leaves the session as current as it was.
    write_env(world.db, "agent", "builder", AGENT_RECORD, operation="agent-reinit")
    assert _env(_session(world)) == {"env": "match", "launch-env": "match"}

    world.edit(make_config, workspace_template={"EXTRA": "edited"})
    stale = _comparison(_session(world), "launch-env")
    assert (stale.state, [item.field for item in stale.differences]) == ("drift", ["EXTRA"])

    world.db.instance_state.clear_desired_overlay("workspace", "work")
    world.drop_template(make_config, "team")
    assert _comparison(_session(world), "launch-env").state == "unverifiable"


# What describing costs and prints


def test_describing_and_warning_resolve_no_secret_and_connect_to_nothing(
    world: World, make_config: Callable[..., Config]
) -> None:
    from agentworks.pending_changes import warn_if_pending

    apply_then_edit(world, make_config, ())
    world.recorder.calls.clear()
    world.monkeypatch.setattr(
        "agentworks.secrets.resolve.resolve_batch", lambda *a, **k: pytest.fail("a secret was resolved")
    )
    _agent(world)
    _workspace(world)
    _session(world)
    vm, workspace, agent, _ = world.fleet
    warn_if_pending(world.db, world.registry, vm, workspace=workspace, agent=agent, admin=True)
    assert world.recorder.calls == []


def test_describe_prints_no_secret_value_or_plaintext_and_escapes_what_a_record_holds(
    world: World, captured_output: CapturedOutput
) -> None:
    import unicodedata

    forged = recorded("agent-template\nIssues:", "\x1b[2Jcoder\u202e", "plain-text-sentinel")
    write_env(world.db, "agent", "builder", EnvRecord({"agent": {"X": forged}}), operation="agent-create")

    render_instance_state(_agent(world))

    lines = [line.message for line in captured_output.emissions]
    assert not [
        c for line in lines for c in line if c != "\n" and unicodedata.category(c) in TERMINAL_UNSAFE_CATEGORIES
    ]
    assert not [line for line in lines if line.strip().startswith("Issues:")]
    text = "\n".join(lines)
    assert "plain-text-sentinel" not in text
    assert not [value for name, value in SECRETS.items() if name.endswith("token") and value in text]
