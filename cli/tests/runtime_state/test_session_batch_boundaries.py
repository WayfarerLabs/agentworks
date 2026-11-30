"""Secret, identity and completion boundaries for explicit SESSION batches."""

from __future__ import annotations

import threading
from collections import Counter
from concurrent.futures import wait

import pytest

from agentworks.db import PID_STOPPED, DesiredRuntimeState
from agentworks.errors import AgentworksError, StateError, UserAbort
from agentworks.secrets.resolver import Resolver
from agentworks.sessions import manager
from agentworks.sessions.manager import _teardown
from tests.conftest import ManifestDoc
from tests.runtime_state.runtime_support import REFUSE, running_session, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


def _templates() -> list[ManifestDoc]:
    return [
        ManifestDoc(
            "session-template",
            name,
            {
                "harness_integration": {"name": "shell"},
                "env": {
                    "SHARED": {"secret": "shared"},
                    "PRIVATE": {"secret": name},
                },
            },
        )
        for name in ["one", "two"]
    ]


def test_one_union_and_declared_target_projections(db, make_config, runtime, monkeypatch, resolve_counter):
    seed_vm(db, "box")
    for name in ["one", "two"]:
        seed_session(db, name, "box", template=name)
        monkeypatch.setenv(f"AW_SECRET_{name.upper()}", f"canary-{name}")
    monkeypatch.setenv("AW_SECRET_SHARED", "canary-shared")
    received = {}
    original = manager.execute_session_start

    def execute(prepared, **kwargs):
        name = prepared.definition.session.name
        values = kwargs["secret_values"]
        assert values[name] == f"canary-{name}"
        assert ("two" if name == "one" else "one") not in values
        received[name] = values
        return original(prepared, **kwargs)

    monkeypatch.setattr(manager, "execute_session_start", execute)
    manager.start_sessions(
        db, make_config(manifests=_templates()), names=["one", "two"], jobs=2, yes=True, interaction=REFUSE
    )
    assert Counter(name for call in resolve_counter for name in call) == {
        "proxmox-token": 1,
        "shared": 1,
        "one": 1,
        "two": 1,
    }
    assert set(received) == {"one", "two"}
    assert all(not values for values in received.values())


def test_failed_common_secret_aborts_every_target_and_closes_resolver(
    db, make_config, runtime, monkeypatch, resolve_counter
):
    seed_vm(db, "box")
    for name in ["one", "two"]:
        seed_session(db, name, "box", template=name, target=DesiredRuntimeState.STOPPED)
    monkeypatch.setenv("AW_SECRET_SHARED", "canary-shared")
    monkeypatch.setenv("AW_SECRET_ONE", "canary-one")
    monkeypatch.delenv("AW_SECRET_TWO", raising=False)
    monkeypatch.setattr(
        manager, "execute_session_start", lambda *a, **k: pytest.fail("dispatched before common success")
    )
    closed = []
    original = Resolver.close

    def close(resolver):
        original(resolver)
        with pytest.raises(StateError):
            resolver.get("shared")
        closed.append(resolver)

    monkeypatch.setattr(Resolver, "close", close)
    with pytest.raises(AgentworksError):
        manager.start_sessions(
            db, make_config(manifests=_templates()), names=["one", "two"], yes=True, interaction=REFUSE
        )
    assert len(closed) == 1
    assert Counter(name for call in resolve_counter for name in call)["two"] == 1
    assert all(
        row.desired_runtime_state is DesiredRuntimeState.RUNNING and row.pid == PID_STOPPED
        for row in db.list_sessions()
    )


@pytest.mark.parametrize("error_type", [StateError, RuntimeError])
def test_early_gate_failure_diagnostic_is_redacted_before_workload_boundary(
    db, make_config, runtime, monkeypatch, error_type
):
    seed_vm(db, "box")
    seed_session(db, "one", "box")
    config = make_config()
    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "gate-canary-private")
    failure = error_type("gate-canary-private")
    monkeypatch.setattr("agentworks.vms.manager.activate_vm_runtime", lambda *a: (_ for _ in ()).throw(failure))
    import agentworks.runtime_state._session_batch as batch

    rendered = []
    monkeypatch.setattr(batch, "render", lambda results: rendered.extend(results))
    with pytest.raises(StateError) as caught:
        manager.start_sessions(db, config, names=["one"], jobs=1, yes=True, interaction=REFUSE)
    assert "gate-canary-private" not in str(caught.value)
    assert rendered and "gate-canary-private" not in repr(rendered)
    assert caught.value.__context__ is None
    if error_type is StateError:
        assert caught.value is failure
    else:
        assert caught.value.__cause__ is None and caught.value.__suppress_context__
    traceback = caught.value.__traceback__
    owned_redactions = []
    while traceback is not None:
        if traceback.tb_frame.f_code is batch.run_parallel_session_batch.__code__:
            owned_redactions.append(traceback.tb_frame.f_locals["redactions"])
        traceback = traceback.tb_next
    assert owned_redactions and not any(owned_redactions)


def test_replacement_after_common_boundary_is_refused_without_launch(db, make_config, runtime, monkeypatch):
    seed_vm(db, "box")
    seed_session(db, "one", "box")
    selected = db.get_session("one").session_uuid
    import agentworks.runtime_state._session_batch as batch
    from agentworks.orchestration.batch import dispatch as original

    def dispatch(*args, **kwargs):
        db.delete_session("one")
        seed_session(db, "one", "box")
        return original(*args, **kwargs)

    monkeypatch.setattr(batch, "dispatch", dispatch)
    monkeypatch.setattr(manager, "execute_session_start", lambda *a, **k: pytest.fail("replacement launched"))
    with pytest.raises(StateError):
        manager.start_sessions(db, make_config(), names=["one"], jobs=1, yes=True, interaction=REFUSE)
    assert db.get_session("one").session_uuid != selected
    assert db.get_session("one").pid == PID_STOPPED


def test_duplicate_native_authority_is_refused_before_first_wave(db, make_config, runtime, monkeypatch):
    _, statuses, _ = runtime
    seed_vm(db, "box")
    for name in ["one", "two"]:
        running_session(db, statuses, name, "box")
        row = db.get_session(name)
        db.update_session_runtime(
            name,
            socket_path=row.socket_path,
            pid=100,
            boot_id=row.boot_id,
            tmux_server_start_ticks=row.tmux_server_start_ticks,
        )
    monkeypatch.setattr(
        _teardown, "execute_dedicated_teardown", lambda *a: pytest.fail("duplicate authority dispatched")
    )
    with pytest.raises(StateError):
        manager.stop_sessions(db, make_config(), all_sessions=True, jobs=1, yes=True, interaction=REFUSE)
    assert all(row.pid == 100 for row in db.list_sessions())


@pytest.mark.parametrize("failure", [StateError, KeyboardInterrupt, UserAbort])
def test_worker_failure_never_cancels_a_peer(db, make_config, runtime, monkeypatch, failure):
    _, statuses, _ = runtime
    seed_vm(db, "box")
    for name in ["one", "two"]:
        running_session(db, statuses, name, "box")
    attempted = []

    def execute(plan):
        attempted.append(plan.session_name)
        if plan.session_name == "one":
            raise failure("worker failure")

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute)
    with pytest.raises(StateError):
        manager.stop_sessions(db, make_config(), all_sessions=True, jobs=1, yes=True, interaction=REFUSE)
    assert attempted == ["one", "two"]
    assert db.get_session("one").pid != PID_STOPPED
    assert db.get_session("two").pid == PID_STOPPED


def test_interrupted_receipt_retries_cas_not_remote_work(db, make_config, runtime, monkeypatch):
    _, statuses, _ = runtime
    seed_vm(db, "box")
    running_session(db, statuses, "one", "box")
    remote = []
    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", lambda plan: remote.append(plan.session_name))
    cas = db.compare_and_set_session_stopped
    calls = []

    def persist(snapshot):
        cas(snapshot)
        calls.append(threading.get_ident())
        if len(calls) == 1:
            raise KeyboardInterrupt

    monkeypatch.setattr(db, "compare_and_set_session_stopped", persist)
    with pytest.raises(KeyboardInterrupt):
        manager.stop_sessions(db, make_config(), names=["one"], jobs=1, yes=True, interaction=REFUSE)
    assert remote == ["one"]
    assert calls == [threading.get_ident(), threading.get_ident()]
    assert db.get_session("one").pid == PID_STOPPED


def test_failed_cas_retains_changed_runtime_and_attempts_later_targets(db, make_config, runtime, monkeypatch):
    _, statuses, _ = runtime
    seed_vm(db, "box")
    for name in ["one", "two"]:
        running_session(db, statuses, name, "box")
    original = db.compare_and_set_session_stopped
    remote = []
    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", lambda plan: remote.append(plan.session_name))

    def persist(snapshot):
        if snapshot.name == "one":
            before = db.get_session("one")
            db.update_session_runtime(
                "one", socket_path=before.socket_path, pid=999, boot_id=before.boot_id, tmux_server_start_ticks=999
            )
        original(snapshot)

    monkeypatch.setattr(db, "compare_and_set_session_stopped", persist)
    with pytest.raises(StateError):
        manager.stop_sessions(db, make_config(), all_sessions=True, jobs=1, yes=True, interaction=REFUSE)
    assert remote == ["one", "two"]
    assert db.get_session("one").pid == 999
    assert db.get_session("two").pid == PID_STOPPED


def test_mixed_stop_keeps_exact_legacy_lane_serial_after_parallel_drain(db, make_config, runtime, monkeypatch):
    from contextlib import closing

    import agentworks.orchestration.batch as core
    import agentworks.runtime_state._session_batch as batch
    from agentworks.db import Database
    from agentworks.native_locks import NativeLockBusyError, probe_locks
    from agentworks.sessions.manager._intent import session_request
    from agentworks.sessions.tmux import ProbeStatus

    _, statuses, _ = runtime
    seed_vm(db, "box")
    names = ["legacy-a", "dedicated-a", "legacy-b", "dedicated-b"]
    for name in names:
        running_session(db, statuses, name, "box")
        if name.startswith("legacy"):
            row = db.get_session(name)
            db.update_session_runtime(
                name,
                socket_path=None,
                pid=row.pid,
                boot_id=row.boot_id,
                tmux_server_start_ticks=row.tmux_server_start_ticks,
            )
    dedicated = threading.Barrier(2)
    legacy_started = threading.Event()
    caller_waiting = threading.Event()
    release_first = threading.Event()
    executed = []
    failures = []

    def execute_dedicated(plan):
        dedicated.wait(timeout=30)
        executed.append(plan.session_name)

    def execute_legacy(name, **kwargs):
        assert set(executed) >= {"dedicated-a", "dedicated-b"}
        executed.append(name)
        if name == "legacy-a":
            legacy_started.set()
            assert release_first.wait(timeout=30)

    def waiting(*args, **kwargs):
        if legacy_started.is_set():
            caller_waiting.set()
        return wait(*args, **kwargs)

    def inspect():
        try:
            assert legacy_started.wait(timeout=30) and caller_waiting.wait(timeout=30)
            assert "legacy-b" not in executed
            with closing(Database(db.path)) as other:
                probe_locks(other.path, session_request(other, other.get_session("legacy-b")))
                with pytest.raises(NativeLockBusyError):
                    probe_locks(other.path, session_request(other, other.get_session("legacy-a")))
        except BaseException as error:
            failures.append(error)
        finally:
            release_first.set()

    monkeypatch.setattr(_teardown, "execute_dedicated_teardown", execute_dedicated)
    monkeypatch.setattr("agentworks.sessions.tmux.probe_tmux_session", lambda *a, **k: ProbeStatus.PRESENT)
    monkeypatch.setattr("agentworks.sessions.manager._lifecycle.execute_legacy_teardown", execute_legacy)
    monkeypatch.setattr(core, "wait", waiting)
    rendered = []
    monkeypatch.setattr(batch, "render", lambda results: rendered.extend(results))
    inspector = threading.Thread(target=inspect)
    inspector.start()
    try:
        manager.stop_sessions(db, make_config(), names=names, jobs=4, yes=True, interaction=REFUSE)
    finally:
        release_first.set()
        legacy_started.set()
        caller_waiting.set()
        inspector.join(timeout=30)
    assert not inspector.is_alive() and not failures
    assert executed[-2:] == ["legacy-a", "legacy-b"]
    assert [result.name for result in rendered] == names
    assert all(row.pid == PID_STOPPED for row in db.list_sessions())
