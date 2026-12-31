"""A launch over a feature setup record that cannot be read: refused before it changes anything, and previewed so.

``run`` is a session of the agent ``builder``, whose record is damaged, and
``healthy`` a session of ``other``, whose is not.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from agentworks.db import (
    PID_STOPPED,
    AppliedStateKey,
    DesiredRuntimeState,
    SessionMode,
    SessionStatus,
    VersionedPayload,
    VMStatus,
)
from agentworks.errors import AgentworksError, StateError
from agentworks.runtime_state import reconcile_session, reconcile_vm
from agentworks.sessions import manager as sessions
from agentworks.sessions import tmux
from tests.env_world import World
from tests.env_world import runtime as runtime
from tests.env_world import world as world
from tests.runtime_state.runtime_support import REFUSE

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.db.instance_state import InstanceKind

RUNNING, STOPPED = DesiredRuntimeState.RUNNING, DesiredRuntimeState.STOPPED


@pytest.fixture
def damaged(world: World) -> World:
    """The fleet with ``healthy`` beside ``run``, both to stay stopped, and ``builder``'s record damaged."""
    db = world.db
    db.insert_agent("other", "box", "agt-other", template="coder")
    db.insert_agent_grant("other", "work", "explicit")
    socket_path = tmux.agent_socket_path("agt-other", "healthy")
    db.insert_session("healthy", "work", "task", SessionMode.AGENT, agent_name="other", socket_path=socket_path)
    db.update_session_runtime(
        "healthy", socket_path=socket_path, pid=PID_STOPPED, boot_id=None, tmux_server_start_ticks=None
    )
    world.monkeypatch.setattr(tmux, "startup_protection_enabled", lambda *a, **k: False)
    _want(world, STOPPED)
    _damage(world, "agent", "builder")
    return world


def _damage(world: World, kind: InstanceKind, name: str) -> None:
    payload = VersionedPayload(3, {"records": 7})
    world.db.instance_state.replace_applied_slices(kind, name, "fixture", {AppliedStateKey.FEATURE_SETUP: payload})


def _want(world: World, state: DesiredRuntimeState) -> None:
    with world.db.transaction():
        world.db._conn.execute("UPDATE sessions SET desired_runtime_state = ?", (state.value,))


def _wanted(world: World) -> dict[str, DesiredRuntimeState | None]:
    return {row.name: row.desired_runtime_state for row in world.db.list_sessions()}


def _batch(world: World, verb: str, **options: Any) -> None:
    command = sessions.start_sessions if verb == "start" else sessions.restart_sessions
    command(world.db, world.config, names=["run", "healthy"], jobs=2, yes=True, interaction=REFUSE, **options)


def _single(world: World, verb: str, **options: Any) -> None:
    if verb == "start":
        sessions.start_session(world.db, world.config, name="run", interaction=REFUSE, **options)
    else:
        sessions.restart_session(world.db, world.config, name="run", yes=True, interaction=REFUSE, **options)


@pytest.mark.parametrize("launch", [_batch, _single])
@pytest.mark.parametrize(
    ("verb", "status"),
    [("start", SessionStatus.STOPPED), ("restart", SessionStatus.STOPPED), ("restart", SessionStatus.RUNNING)],
)
@pytest.mark.parametrize("owner", [("vm", "box"), ("workspace", "work"), ("agent", "builder")])
def test_a_launch_refuses_before_it_records_or_starts_anything(
    damaged: World,
    runtime: Any,
    launch: Callable[..., None],
    verb: str,
    status: SessionStatus,
    owner: tuple[InstanceKind, str],
) -> None:
    powers, statuses, events = runtime
    if owner != ("agent", "builder"):
        damaged.db.instance_state.replace_applied_slices(
            "agent", "builder", "fixture", {AppliedStateKey.FEATURE_SETUP: VersionedPayload(3, {"records": []})}
        )
        _damage(damaged, *owner)
    powers["box"] = VMStatus.STOPPED if status is SessionStatus.STOPPED else VMStatus.RUNNING
    statuses["run"] = status

    with pytest.raises(StateError):
        launch(damaged, verb)

    assert _wanted(damaged) == {"run": STOPPED, "healthy": STOPPED}
    assert (damaged.launched, events) == ([], [])


def test_a_batch_refuses_before_it_asks_for_consent(damaged: World) -> None:
    from agentworks.sessions.manager import _batch as batch

    damaged.monkeypatch.setattr(batch, "_confirm", lambda *a, **k: pytest.fail("the operator was asked"))
    with pytest.raises(StateError):
        _batch(damaged, "start")


@pytest.mark.parametrize("batch", [False, True])
def test_a_refused_launch_keeps_the_spec_it_was_to_replace(damaged: World, batch: bool) -> None:
    before = damaged.db.instance_state.get_desired_overlay("session", "run")
    spec = '{"env":{"EDITOR":"nano"}}'
    with pytest.raises(StateError):
        if batch:
            sessions.start_sessions(
                damaged.db, damaged.config, names=["run"], jobs=1, yes=True, spec=spec, interaction=REFUSE
            )
        else:
            _single(damaged, "start", spec=spec)
    assert damaged.db.instance_state.get_desired_overlay("session", "run") == before
    assert _wanted(damaged)["run"] is STOPPED and damaged.launched == []


def test_a_batch_that_leaves_the_session_running_launches_the_rest(damaged: World, runtime: Any) -> None:
    _, statuses, _ = runtime
    statuses["run"] = SessionStatus.RUNNING

    _batch(damaged, "start")

    assert _wanted(damaged) == {"run": RUNNING, "healthy": RUNNING}
    assert len(damaged.launched) == 1


def test_a_start_on_a_vm_kept_stopped_records_its_target_and_reads_no_record(damaged: World) -> None:
    """Nothing launches there, whatever the record holds, so the start is refused for the VM alone."""
    with damaged.db.transaction():
        damaged.db._conn.execute("UPDATE vms SET desired_runtime_state = ?", (STOPPED.value,))

    with pytest.raises(AgentworksError):
        _single(damaged, "start")

    assert _wanted(damaged)["run"] is RUNNING and damaged.launched == []


def _reconcile_run(world: World, *, dry_run: bool) -> None:
    reconcile_session(world.db, world.config, name="run", dry_run=dry_run, interaction=REFUSE)


def _reconcile_box(world: World, *, dry_run: bool) -> None:
    reconcile_vm(world.db, world.config, name="box", dry_run=dry_run, interaction=REFUSE)


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("power", [VMStatus.RUNNING, VMStatus.STOPPED])
def test_a_reconcile_that_cannot_launch_is_blocked_and_starts_no_vm(
    damaged: World, runtime: Any, power: VMStatus, dry_run: bool
) -> None:
    powers, _, events = runtime
    powers["box"] = power
    _want(damaged, RUNNING)

    with pytest.raises(StateError):
        _reconcile_run(damaged, dry_run=dry_run)

    assert damaged.launched == [] and ("vm-start", "box") not in events


@pytest.mark.parametrize("power", [VMStatus.RUNNING, VMStatus.STOPPED])
def test_a_vm_s_reconcile_launches_its_other_sessions(damaged: World, runtime: Any, power: VMStatus) -> None:
    powers, statuses, events = runtime
    powers["box"] = power
    _want(damaged, RUNNING)

    with pytest.raises(StateError):
        _reconcile_box(damaged, dry_run=False)

    assert len(damaged.launched) == 1 and statuses["healthy"] is SessionStatus.RUNNING
    assert (("vm-start", "box") in events) is (power is VMStatus.STOPPED)


def test_a_session_deleted_during_a_vm_s_reconcile_fails_alone(damaged: World, runtime: Any) -> None:
    from agentworks.vms import manager as vms

    powers, statuses, _ = runtime
    powers["box"] = VMStatus.STOPPED
    db = damaged.db
    db.insert_workspace("gone", "/srv/gone", "box", "ws-gone")
    with db.transaction():
        db._conn.execute("UPDATE sessions SET workspace_name = 'gone' WHERE name = 'run'")
    _want(damaged, RUNNING)
    prepare = vms.prepare_vm_runtime

    def deleting(*args: Any, **kwargs: Any) -> Any:
        if db.get_workspace("gone") is not None:
            db.delete_workspace("gone")
        return prepare(*args, **kwargs)

    damaged.monkeypatch.setattr(vms, "prepare_vm_runtime", deleting)
    with pytest.raises(StateError):
        _reconcile_box(damaged, dry_run=False)

    assert len(damaged.launched) == 1 and statuses["healthy"] is SessionStatus.RUNNING


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_reconcile_of_a_running_session_needs_no_record(damaged: World, runtime: Any, dry_run: bool) -> None:
    _, statuses, _ = runtime
    statuses["run"] = SessionStatus.RUNNING
    _want(damaged, RUNNING)
    _reconcile_run(damaged, dry_run=dry_run)
    assert damaged.launched == []
