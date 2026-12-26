"""Native teardown proofs and target-owned lifecycle stop dispatch."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor as PythonThreadPoolExecutor
from contextlib import nullcontext
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest

from agentworks import output
from agentworks.db import PID_STOPPED, ProvisioningStatus, SessionMode, SessionRuntimeSnapshot, SessionStatus
from agentworks.errors import ExternalError, StateError
from agentworks.execution import oplog
from agentworks.orchestration import batch as batch_core
from agentworks.path_rendering import format_host_path
from agentworks.runtime_state import _session_batch as batch_mod
from agentworks.runtime_state import _session_batch_stop as stop_mod
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions import manager as session_manager
from agentworks.sessions.manager import _lifecycle as lifecycle_mod
from agentworks.sessions.manager import _teardown as teardown_mod
from agentworks.sessions.manager._teardown import (
    DEDICATED_TEARDOWN_TIMEOUT_SECONDS,
    DedicatedTeardownPlan,
)
from agentworks.sessions.tmux import ProbeStatus
from tests.runtime_state.runtime_support import HANG_GUARD_SECONDS
from tests.sessions.teardown_support import seeded_stop_states
from tests.vm_access_support import Admin, Call, RecordingVMAccess, install_access_recorder

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from agentworks.db import Database, SessionRow
    from agentworks.execution.access import VMAccess
    from agentworks.execution.results import Result


BOOT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
SESSION_UUID = "11111111-1111-4111-8111-111111111111"


def _access(label: str) -> RecordingVMAccess:
    """An admin access on which any request fails the test, naming ``label``."""
    access = RecordingVMAccess([], Admin())

    def unexpected(call: Call) -> Result:
        raise AssertionError(f"unexpected request on {label}: {call.request}")

    access.answer = unexpected
    return access


def _plan(
    name: str,
    *,
    vm_name: str = "box",
    socket_path: str | None = None,
    pid: int | None = None,
    start_ticks: int | None = None,
    access: VMAccess | None = None,
) -> DedicatedTeardownPlan:
    ordinal = int(name.rsplit("-", 1)[-1]) if name.rsplit("-", 1)[-1].isdigit() else 1
    return DedicatedTeardownPlan(
        session_name=name,
        session_uuid=SESSION_UUID,
        run_id=None,
        vm_name=vm_name,
        socket_path=socket_path or f"/run/agentworks/admin-tmux-sockets/agentworks/{name}.sock",
        owner="agentworks",
        stored_pid=pid or 1000 + ordinal,
        stored_boot_id=BOOT_ID,
        stored_start_ticks=start_ticks or 2000 + ordinal,
        access=access or _access(name),
        switch_user=False,
        deadline=None,
        force=False,
    )


def _seed_session(
    db: Database,
    name: str,
    *,
    socket_path: str | None,
    pid: int,
    start_ticks: int | None,
) -> SessionRow:
    if db.get_vm("box") is None:
        db.insert_vm("box", site="test", hostname="box")
        db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
        db.update_vm_tailscale("box", "100.64.0.10")
        db.insert_workspace("work", "/srv/work", "box", "ws-work")
    db.insert_session(name, "work", "default", SessionMode.ADMIN, socket_path=socket_path)
    db._conn.execute(
        "UPDATE sessions SET pid = ?, boot_id = ?, tmux_server_start_ticks = ? WHERE name = ?",
        (pid, BOOT_ID, start_ticks, name),
    )
    db._conn.commit()
    session = db.get_session(name)
    assert session is not None
    return session


def _prepared_stop_config(db: Database, make_config: Callable[[], Config], monkeypatch: pytest.MonkeyPatch) -> Config:
    from agentworks.db import InitStatus, VMStatus
    from agentworks.plugins.proxmox.platform import ProxmoxPlatform
    from tests.conftest import seed_vm_trust, stub_vm_ssh_identity

    db._conn.execute("UPDATE vms SET site = 'proxmox'")
    db._conn.commit()
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    seed_vm_trust("box")
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *args: VMStatus.RUNNING)
    return make_config()


def test_database_compare_and_set_is_atomic_conflict_safe_and_retry_safe(db: Database) -> None:
    socket_path = "/run/agentworks/admin-tmux-sockets/agentworks/session.sock"
    _seed_session(db, "session", socket_path=socket_path, pid=101, start_ticks=201)
    db.set_session_run_id("session", str(uuid4()))
    session = db.get_session("session")
    assert session is not None

    expected = SessionRuntimeSnapshot.from_session(session)
    db.compare_and_set_session_stopped(expected)
    stopped = db.get_session("session")
    assert stopped is not None and stopped.pid == PID_STOPPED

    db.compare_and_set_session_stopped(expected)

    db.update_session_runtime(
        "session",
        socket_path=socket_path,
        pid=102,
        boot_id=BOOT_ID,
        tmux_server_start_ticks=202,
    )
    with pytest.raises(StateError):
        db.compare_and_set_session_stopped(expected)
    current = db.get_session("session")
    assert current is not None and current.pid == 102


def test_database_compare_and_set_rejects_advanced_run(db: Database) -> None:
    socket_path = "/run/agentworks/admin-tmux-sockets/agentworks/session.sock"
    original = _seed_session(db, "session", socket_path=socket_path, pid=101, start_ticks=201)

    db.set_session_run_id("session", str(uuid4()))
    with pytest.raises(StateError):
        db.compare_and_set_session_stopped(SessionRuntimeSnapshot.from_session(original))


def test_database_compare_and_set_rejects_reused_name(db: Database) -> None:
    socket_path = "/run/agentworks/admin-tmux-sockets/agentworks/session.sock"
    original = _seed_session(db, "session", socket_path=socket_path, pid=101, start_ticks=201)

    db.delete_session("session")
    replacement = db.insert_session(
        "session",
        "work",
        "default",
        SessionMode.ADMIN,
        socket_path=socket_path,
    )
    db.update_session_runtime(
        "session",
        socket_path=socket_path,
        pid=PID_STOPPED,
        boot_id=None,
        tmux_server_start_ticks=None,
    )
    assert replacement.session_uuid != original.session_uuid
    with pytest.raises(StateError):
        db.compare_and_set_session_stopped(SessionRuntimeSnapshot.from_session(original))


@pytest.mark.parametrize("last_presence", list(ProbeStatus))
def test_absence_proof_rechecks_process_after_unreadable_start_time(
    monkeypatch: pytest.MonkeyPatch,
    last_presence: ProbeStatus,
) -> None:
    from agentworks.sessions import tmux as tmux_mod
    from agentworks.sessions.manager._pids import _prove_runtime_absent

    observations = iter((tmux_mod.ProbeStatus.PRESENT, last_presence))
    run_command = object()
    readers: list[object] = []

    def presence(pid: int, *, run_command: object) -> tmux_mod.ProbeStatus:
        assert pid == 101
        readers.append(run_command)
        return next(observations)

    monkeypatch.setattr(session_manager, "_get_boot_id", lambda run_command: BOOT_ID)
    monkeypatch.setattr(session_manager, "_pid_presence", presence)
    monkeypatch.setattr(
        tmux_mod,
        "probe_process_start_ticks",
        lambda *args, **kwargs: tmux_mod.IntegerProbe(tmux_mod.ProbeStatus.UNKNOWN),
    )
    arguments: dict[str, Any] = {
        "session_name": "session",
        "stored_pid": 101,
        "stored_boot_id": BOOT_ID,
        "stored_start_ticks": 201,
        "run_command": run_command,
    }
    if last_presence is tmux_mod.ProbeStatus.ABSENT:
        assert _prove_runtime_absent(**arguments) is True
    else:
        with pytest.raises(StateError):
            _prove_runtime_absent(**arguments)
    assert readers == [run_command, run_command]


@pytest.mark.parametrize("observation", ["exits", "survives", "unknown"])
def test_post_kill_observation_grace_never_repeats_mutation(
    monkeypatch: pytest.MonkeyPatch,
    observation: str,
) -> None:
    from agentworks.sessions import tmux as tmux_mod

    plan = _plan("session")
    now = [0.0]
    events: list[str] = []

    def sleep_for(seconds: float) -> None:
        assert 0 < seconds <= teardown_mod.DEDICATED_TEARDOWN_EXIT_POLL_SECONDS
        now[0] += seconds
        events.append("sleep")

    def prove(candidate: DedicatedTeardownPlan) -> bool:
        assert candidate is plan
        events.append("observe")
        if observation == "unknown":
            raise StateError("unavailable observation")
        return observation == "exits" and events.count("observe") > 1

    monkeypatch.setattr(teardown_mod, "monotonic", lambda: now[0])
    monkeypatch.setattr(teardown_mod, "sleep", sleep_for)
    monkeypatch.setattr(teardown_mod, "_prove_plan_runtime_absent", prove)
    monkeypatch.setattr(tmux_mod, "kill_server", lambda **kwargs: events.append("kill"))
    monkeypatch.setattr(teardown_mod, "_remove_stale_socket", lambda **kwargs: events.append("cleanup"))

    def execute() -> None:
        return teardown_mod._execute_reachable_dedicated_teardown(
            plan,
            observed_pid=plan.stored_pid,
            observed_boot_id=plan.stored_boot_id,
            observed_start_ticks=plan.stored_start_ticks,
        )

    if observation == "exits":
        assert execute() is None
        assert events == ["kill", "observe", "sleep", "observe", "cleanup"]
    elif observation == "survives":
        with pytest.raises(ExternalError):
            execute()
        assert now[0] == pytest.approx(teardown_mod.DEDICATED_TEARDOWN_EXIT_GRACE_SECONDS)
        assert "cleanup" not in events
    else:
        with pytest.raises(StateError):
            execute()
        assert events == ["kill", "observe"]
    assert events.count("kill") == 1


def test_invalid_complete_fingerprint_fails_preparation_closed(db: Database) -> None:
    socket_path = "/run/agentworks/admin-tmux-sockets/agentworks/session.sock"
    session = _seed_session(db, "session", socket_path=socket_path, pid=-2, start_ticks=201)

    with pytest.raises(StateError):
        teardown_mod.prepare_dedicated_teardown(
            db,
            session,
            vm_name="box",
            access=_access("bounded"),
            target_owns_session=True,
            force=False,
        )


def test_incomplete_synchronous_teardown_persists_fingerprint_before_kill(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions import tmux as tmux_mod
    from agentworks.sessions.tmux import FingerprintProbe, ProbeStatus, TmuxServerFingerprint

    socket_path = "/run/agentworks/admin-tmux-sockets/agentworks/session.sock"
    session = _seed_session(db, "session", socket_path=socket_path, pid=101, start_ticks=None)
    events: list[str] = []
    monkeypatch.setattr(tmux_mod, "require_socket_path", lambda *args, **kwargs: None)
    monkeypatch.setattr(tmux_mod, "_matches_launch_attempt", lambda **kwargs: True)
    monkeypatch.setattr(
        tmux_mod,
        "capture_tmux_server_fingerprint",
        lambda **kwargs: FingerprintProbe(
            ProbeStatus.PRESENT,
            TmuxServerFingerprint(pid=101, boot_id=BOOT_ID, start_ticks=201),
        ),
    )

    def execute(plan: DedicatedTeardownPlan, **kwargs: object) -> None:
        assert plan.vm_name == "box"
        persisted = db.get_session(session.name)
        assert persisted is not None
        assert (persisted.pid, persisted.boot_id, persisted.tmux_server_start_ticks) == (101, BOOT_ID, 201)
        events.append("kill")

    monkeypatch.setattr(teardown_mod, "_execute_reachable_dedicated_teardown", execute)

    lifecycle_mod._teardown_session(
        session,
        access=_access("serial"),
        target_owns_session=True,
        db=db,
        force=False,
        legacy_running_authorized=True,
    )

    assert events == ["kill"]
    stopped = db.get_session(session.name)
    assert stopped is not None
    assert (stopped.pid, stopped.boot_id, stopped.tmux_server_start_ticks) == (PID_STOPPED, None, None)


@pytest.mark.windows
def test_stop_dispatch_overlaps_under_one_job_budget_and_reconciles_on_caller(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states = seeded_stop_states(db, [f"session-{index}" for index in range(12)])
    jobs = 3
    active = maximum_active = 0
    active_lock = threading.Lock()
    first_wave_ready = threading.Event()
    worker_threads: set[int] = set()
    persisted: list[tuple[int, str]] = []
    pools: list[int] = []
    original_cas = db.compare_and_set_session_stopped
    caller = threading.get_ident()

    class Pool(PythonThreadPoolExecutor):
        def __init__(self, *, max_workers: int) -> None:
            pools.append(max_workers)
            super().__init__(max_workers=max_workers)

    def execute(plan: DedicatedTeardownPlan) -> None:
        nonlocal active, maximum_active
        with active_lock:
            active += 1
            maximum_active = max(maximum_active, active)
            worker_threads.add(threading.get_ident())
            if active == jobs:
                first_wave_ready.set()
        try:
            assert first_wave_ready.wait(HANG_GUARD_SECONDS)
        finally:
            with active_lock:
                active -= 1

    def persist(snapshot: SessionRuntimeSnapshot) -> None:
        persisted.append((threading.get_ident(), snapshot.name))
        original_cas(snapshot)

    monkeypatch.setattr(batch_core, "ThreadPoolExecutor", Pool)
    monkeypatch.setattr(teardown_mod, "execute_dedicated_teardown", execute)
    monkeypatch.setattr(db, "compare_and_set_session_stopped", persist)

    result = stop_mod.dispatch_stops(db, states, jobs=jobs, contexts={})

    assert not result.interrupted and not result.coordinator_errors
    assert maximum_active == jobs
    assert pools == [jobs]
    assert worker_threads and caller not in worker_threads
    assert {thread for thread, _ in persisted} == {caller}
    assert {name for _, name in persisted} == {state.work.target.name for state in states}
    assert all(row.pid == PID_STOPPED for row in db.list_sessions())
    assert all(state.receipt is not None and state.receipt.status == "success" for state in states)
    assert all(state.held is None for state in states)


@pytest.mark.parametrize("collision", ["socket", "process"])
def test_duplicate_native_authority_is_refused_by_complete_set_validation(collision: str) -> None:
    first = _plan("first")
    if collision == "socket":
        second = _plan("second", socket_path=first.socket_path, pid=9002)
    else:
        second = _plan("second", pid=first.stored_pid, start_ticks=first.stored_start_ticks + 1)

    with pytest.raises(StateError):
        teardown_mod.validate_concurrent_dedicated_teardown_plans([first, second])


@pytest.mark.windows
@pytest.mark.parametrize("fail_release", [False, True])
def test_bulk_stop_repairs_dedicated_identity_then_drains_before_exact_legacy_work(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    make_config,
    captured_output,
    fail_release: bool,
) -> None:
    for name, pid, ticks in (("complete-a", 101, 201), ("complete-b", 102, 202), ("incomplete", 103, None)):
        _seed_session(
            db,
            name,
            socket_path=f"/run/agentworks/admin-tmux-sockets/agentworks/{name}.sock",
            pid=pid,
            start_ticks=ticks,
        )
    legacy_name = "complete-aa-legacy"
    _seed_session(db, legacy_name, socket_path=None, pid=104, start_ticks=None)
    config = _prepared_stop_config(db, make_config, monkeypatch)
    monkeypatch.setattr(
        session_manager,
        "observe_session_statuses",
        lambda sessions, **kwargs: {session.name: SessionStatus.RUNNING for session in sessions},
    )
    monkeypatch.setattr(
        session_manager, "_verified_session_access", lambda *args, **kwargs: pytest.fail("bulk used direct owner route")
    )
    created = []
    repaired = []
    persisted: list[str] = []
    dedicated = []
    legacy = []
    caller = threading.get_ident()
    original_cas = db.compare_and_set_session_stopped
    ready = threading.Barrier(2)

    def admin_access(vm, config, agent, *, logger):
        assert agent is None and logger is not None
        access = SimpleNamespace(identity=Admin(), log=logger)
        created.append(access)
        return access

    def repair(session, *, db, **kwargs):
        assert threading.get_ident() == caller
        if session.name == "incomplete":
            db.update_session_runtime(
                session.name,
                socket_path=session.socket_path,
                pid=session.pid,
                boot_id=session.boot_id,
                tmux_server_start_ticks=203,
            )
            repaired.append(session.name)
            output.info("repair-sentinel")
        return db.get_session(session.name)

    def execute(plan: DedicatedTeardownPlan) -> None:
        assert threading.get_ident() != caller
        assert repaired == ["incomplete"]
        assert plan.access.identity == Admin()
        assert plan.deadline == DEDICATED_TEARDOWN_TIMEOUT_SECONDS
        if plan.session_name.startswith("complete"):
            ready.wait(HANG_GUARD_SECONDS)
        output.info(f"worker-sentinel:{plan.session_name}")
        dedicated.append(plan)

    def execute_legacy(name, *, access, running_authorized):
        assert threading.get_ident() != caller
        assert set(persisted) == {"complete-a", "complete-b", "incomplete"}
        assert running_authorized
        assert access.identity == Admin()
        output.info(f"worker-sentinel:{name}")
        legacy.append((name, access))

    def persist(snapshot: SessionRuntimeSnapshot) -> None:
        assert threading.get_ident() == caller
        original_cas(snapshot)
        persisted.append(snapshot.name)

    original_release = stop_mod.release

    def release(state):
        original_release(state)
        if fail_release and state.work.target.name == legacy_name:
            raise OSError("legacy-release-sentinel")

    monkeypatch.setattr(session_manager, "_identity_access", admin_access)
    monkeypatch.setattr(session_manager, "_repair_session_pid", repair)
    monkeypatch.setattr(teardown_mod, "execute_dedicated_teardown", execute)
    monkeypatch.setattr(lifecycle_mod, "execute_legacy_teardown", execute_legacy)
    monkeypatch.setattr(db, "compare_and_set_session_stopped", persist)
    monkeypatch.setattr(stop_mod, "release", release)

    with pytest.raises(StateError) if fail_release else nullcontext():
        session_manager.stop_all_sessions(db, config, jobs=2, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert {plan.session_name for plan in dedicated} == {"complete-a", "complete-b", "incomplete"}
    assert [name for name, _ in legacy] == [legacy_name]
    assert {id(plan.access) for plan in dedicated} | {id(access) for _, access in legacy} == {
        id(access) for access in created
    }
    assert len(created) == len({id(access.log) for access in created}) == 4
    assert all(row.pid == PID_STOPPED for row in db.list_sessions())
    identities = [
        output.Target(index, 4, f"session:{name}")
        for index, name in enumerate(("complete-a", legacy_name, "complete-b", "incomplete"), start=1)
    ]
    [repair_line] = [line for line in captured_output.emissions if line.message == "repair-sentinel"]
    assert repair_line.target == identities[3]
    worker_lines = [line for line in captured_output.emissions if line.message.startswith("worker-sentinel:")]
    assert {line.target for line in worker_lines} == set(identities)
    assert worker_lines[-1].target == identities[1]
    summary = [line for line in captured_output.emissions if line.target is not None][-4:]
    warned = [identities[1]] if fail_release else []
    assert [(line.target, line.role) for line in summary] == [
        (identity, output.Role.WARNING if identity in warned else output.Role.RESULT) for identity in identities
    ]
    diagnostics = [line for line in captured_output.emissions if "legacy-release-sentinel" in line.message]
    assert [line.target for line in diagnostics] == warned


@pytest.mark.windows
def test_live_observation_for_stopped_sentinel_is_a_labeled_typed_failure(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    make_config,
) -> None:
    session = _seed_session(db, "inconsistent", socket_path=None, pid=PID_STOPPED, start_ticks=None)
    before = SessionRuntimeSnapshot.from_session(session)
    config = _prepared_stop_config(db, make_config, monkeypatch)
    monkeypatch.setattr(
        session_manager,
        "observe_session_statuses",
        lambda sessions, **kwargs: {session.name: SessionStatus.RUNNING},
    )
    install_access_recorder(monkeypatch).answer = lambda call: pytest.fail(f"unexpected request {call.request}")
    monkeypatch.setattr(
        teardown_mod, "execute_dedicated_teardown", lambda *args: pytest.fail("inconsistent runtime stopped")
    )
    rendered = []
    monkeypatch.setattr(batch_mod, "render", lambda results: rendered.extend(results))
    existing_logs = set(oplog.LOG_DIR.iterdir())

    with pytest.raises(StateError):
        session_manager.stop_all_sessions(db, config, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert [(result.name, result.status) for result in rendered] == [(session.name, "skipped")]
    created_logs = set(oplog.LOG_DIR.iterdir()) - existing_logs
    assert len(created_logs) == 1
    [log_path] = created_logs
    assert log_path.is_file()
    assert rendered[0].log_path == format_host_path(log_path)
    assert rendered[0].missing_log is None
    current = db.get_session(session.name)
    assert current is not None and SessionRuntimeSnapshot.from_session(current) == before


@pytest.mark.windows
def test_failed_stop_receipt_does_not_suppress_peer_persistence(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states = seeded_stop_states(db, ["good-1", "bad-2", "good-3"])
    attempted = []

    def execute(plan: DedicatedTeardownPlan) -> None:
        attempted.append(plan.session_name)
        if plan.session_name == "bad-2":
            raise ExternalError("remote failure")

    monkeypatch.setattr(teardown_mod, "execute_dedicated_teardown", execute)
    result = stop_mod.dispatch_stops(db, states, jobs=1, contexts={})

    assert not result.interrupted and not result.coordinator_errors
    assert attempted == ["good-1", "bad-2", "good-3"]
    assert [state.receipt.status if state.receipt else None for state in states] == ["success", "failed", "success"]
    rows = {row.name: row for row in db.list_sessions()}
    assert rows["good-1"].pid == rows["good-3"].pid == PID_STOPPED
    assert rows["bad-2"].pid != PID_STOPPED
    assert all(state.held is None for state in states)
