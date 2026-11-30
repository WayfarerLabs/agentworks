"""Selected authored dependencies stay bound across session execution checkpoints."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from threading import Event, Thread
from uuid import uuid4

import pytest

from agentworks.db import SessionRuntimeSnapshot
from agentworks.errors import StateError
from agentworks.orchestration.batch import dispatch as real_dispatch
from agentworks.runtime_state import _session_batch as batch
from agentworks.sessions import manager, tmux
from agentworks.sessions.manager import _teardown
from agentworks.vms.nodes import LiveVMNode
from tests.conftest import ManifestDoc, write_manifests
from tests.orchestrated_fixtures import proxmox_site
from tests.runtime_state.runtime_support import REFUSE, running_session, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime
from tests.sessions.test_pid_repair_reconciliation import _observations


def _docs(change: str | None = None) -> list[ManifestDoc]:
    site = proxmox_site()
    admin = ManifestDoc("admin-template", "default", {"git_force_safe_directory": False})
    parent = ManifestDoc("session-template", "base", {"harness_integration": {"name": "shell"}})
    child = ManifestDoc("session-template", "child", {"inherits": ["base"]})
    unrelated = ManifestDoc("session-template", "unrelated", {"harness_integration": {"name": "shell"}})
    if change == "admin":
        admin = replace(admin, spec={"git_force_safe_directory": True})
    elif change in {"tls", "endpoint"}:
        value = site.spec["platform"]
        assert isinstance(value, dict)
        platform = dict(value)
        platform["verify_ssl" if change == "tls" else "api_url"] = False if change == "tls" else "https://new:8006"
        site = replace(site, spec={"platform": platform})
    elif change == "parent":
        parent = replace(parent, spec={**parent.spec, "env": {"VALUE": "changed"}})
    elif change == "dependency":
        child = replace(child, spec={**child.spec, "env": {"VALUE": {"secret": "not-in-union"}}})
    elif change == "unrelated":
        unrelated = replace(unrelated, spec={**unrelated.spec, "env": {"VALUE": "changed"}})
    elif change == "metadata":
        parent = replace(parent, description="Different description, same authored behavior")
    return [site, admin, parent, child, unrelated]


@pytest.mark.parametrize("stop", [False, True])
@pytest.mark.parametrize("change", ["admin", "tls", "endpoint", "parent", "dependency", "unrelated", "metadata"])
def test_selected_dependency_changes_refuse_before_target_io(
    db, make_config, runtime, monkeypatch, resolve_counter, change, stop
):
    seed_vm(db, "box")
    if stop:
        running_session(db, runtime[1], "work", "box")
        db._conn.execute("UPDATE sessions SET template='child' WHERE name='work'")
        db._conn.commit()
    else:
        seed_session(db, "work", "box", template="child")
    config = make_config(manifests=_docs()[1:])
    attempts = []
    provider_attempts = []
    from agentworks.runtime_state import _session_batch_stop as stopping
    from agentworks.vms.manager import prepare_vm_runtime

    original = stopping.dispatch_stops if stop else real_dispatch

    def dispatch(*args, **kwargs):
        write_manifests(config.source_path.parent, *_docs(change))
        return original(*args, **kwargs)

    def provider(*args, **kwargs):
        provider_attempts.append(True)
        return prepare_vm_runtime(*args, **kwargs)

    if stop:
        monkeypatch.setattr(stopping, "dispatch_stops", dispatch)
        monkeypatch.setattr(_teardown, "execute_dedicated_teardown", lambda plan: attempts.append(plan.session_name))
    else:
        monkeypatch.setattr(batch, "dispatch", dispatch)
        original_execute = manager.execute_session_start

        def execute(prepared, **kwargs):
            attempts.append(prepared.definition.session.name)
            return original_execute(prepared, **kwargs)

        monkeypatch.setattr(manager, "execute_session_start", execute)
    monkeypatch.setattr("agentworks.vms.manager.prepare_vm_runtime", provider)
    rendered = []
    monkeypatch.setattr(batch, "render", lambda rows: rendered.extend(rows))
    if change in {"unrelated", "metadata"}:
        (manager.stop_sessions if stop else manager.start_sessions)(
            db, config, names=["work"], jobs=1, yes=True, interaction=REFUSE
        )
        assert rendered[0].status == "success" and attempts == ["work"]
    else:
        with pytest.raises(StateError):
            (manager.stop_sessions if stop else manager.start_sessions)(
                db, config, names=["work"], jobs=1, yes=True, interaction=REFUSE
            )
        assert rendered[0].status == "failed" and not attempts
        assert provider_attempts == [True]  # common preparation only
    assert all("not-in-union" not in call for call in resolve_counter)


@pytest.mark.parametrize("checkpoint", ["held", "terminal"])
def test_declaration_drift_at_native_boundary_or_after_effect(db, make_config, runtime, monkeypatch, checkpoint):
    seed_vm(db, "box")
    seed_session(db, "work", "box", template="child")
    config = make_config(manifests=_docs()[1:])
    attempts = []
    original_locked = LiveVMNode.locked
    waiting, changed = Event(), Event()
    editor_errors = []

    def edit():
        try:
            assert waiting.wait(timeout=10)
            write_manifests(config.source_path.parent, *_docs("tls"))
        except BaseException as error:
            editor_errors.append(error)
        finally:
            changed.set()

    editor = Thread(target=edit)

    @contextmanager
    def locked(node, request, **kwargs):
        if checkpoint == "held":
            waiting.set()
            assert changed.wait(timeout=10)
        with original_locked(node, request, **kwargs) as held:
            yield held

    original_execute = manager.execute_session_start

    def execute(prepared, **kwargs):
        attempts.append(prepared.definition.session.name)
        result = original_execute(prepared, **kwargs)
        if checkpoint == "terminal":
            write_manifests(config.source_path.parent, *_docs("tls"))
        return result

    original_dispatch = real_dispatch

    def dispatch(*args, **kwargs):
        monkeypatch.setattr(LiveVMNode, "locked", locked)
        if checkpoint == "held":
            editor.start()
        try:
            return original_dispatch(*args, **kwargs)
        finally:
            if checkpoint == "held":
                editor.join(timeout=10)

    monkeypatch.setattr(batch, "dispatch", dispatch)
    monkeypatch.setattr(manager, "execute_session_start", execute)
    rendered = []
    monkeypatch.setattr(batch, "render", lambda rows: rendered.extend(rows))
    with pytest.raises(StateError):
        manager.start_sessions(db, config, names=["work"], jobs=1, yes=True, interaction=REFUSE)
    assert attempts == (["work"] if checkpoint == "terminal" else [])
    assert rendered[0].status == "failed"
    assert bool(rendered[0].log_path) is (checkpoint == "terminal")
    assert (("session-start", "work") in runtime[2]) is (checkpoint == "terminal")
    assert not editor_errors and not editor.is_alive()
    assert waiting.is_set() is changed.is_set() is (checkpoint == "held")


@pytest.mark.parametrize("parallel", [False, True])
@pytest.mark.parametrize("change_at", [2, 3])
def test_spec_candidate_and_common_registry_share_exact_manifests(
    db, make_config, runtime, monkeypatch, resolve_counter, parallel, change_at
):
    from agentworks.bootstrap import load_request_registry

    seed_vm(db, "box")
    seed_session(db, "work", "box", template="child")
    initial = ManifestDoc(
        "session-template",
        "child",
        {"harness_integration": {"name": "shell"}, "env": {"TOKEN": {"secret": "old-token"}}},
    )
    config = make_config(manifests=[initial])
    monkeypatch.setenv("AW_SECRET_OLD_TOKEN", "old-value")
    monkeypatch.setenv("AW_SECRET_NEW_TOKEN", "new-value")
    loaded, launches = [], []
    original = manager.execute_session_start

    def load(config, manifests=None, **kwargs):
        loaded.append(manifests)
        if len(loaded) == change_at:
            write_manifests(
                config.source_path.parent,
                proxmox_site(),
                replace(initial, spec={**initial.spec, "env": {"TOKEN": {"secret": "new-token"}}}),
            )
        return load_request_registry(config, manifests, **kwargs)

    def execute(prepared, **kwargs):
        launches.append(dict(kwargs["secret_values"]))
        return original(prepared, **kwargs)

    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", load)
    monkeypatch.setattr(manager, "execute_session_start", execute)
    if parallel:
        with pytest.raises(StateError):
            manager.start_sessions(
                db, config, names=["work"], spec='{"env":{"EXTRA":"approved"}}', yes=True, interaction=REFUSE, jobs=1
            )
        assert not launches
    else:
        manager.start_sessions(
            db, config, names=["work"], spec='{"env":{"EXTRA":"approved"}}', yes=True, interaction=REFUSE
        )
        assert launches and launches[0]["old-token"] == "old-value" and "new-token" not in launches[0]
    assert len(loaded) >= 3 and loaded[0] is not None and loaded[0] is loaded[1] is loaded[2]
    assert all("new-token" not in call for call in resolve_counter)


@pytest.mark.parametrize("bulk", [False, True])
def test_stop_preparation_checks_authored_inputs_before_access_or_pid_repair(
    db, make_config, runtime, monkeypatch, resolve_counter, bulk
):
    from agentworks.runtime_state import _session_batch_stop as stopping
    from agentworks.vms import manager as vms

    seed_vm(db, "box")
    running_session(db, runtime[1], "work", "box")
    db.set_session_run_id("work", str(uuid4()))
    db._conn.execute("UPDATE sessions SET tmux_server_start_ticks=NULL WHERE name='work'")
    db._conn.commit()
    before = SessionRuntimeSnapshot.from_session(db.get_session("work"))
    config = make_config(manifests=_docs()[1:])
    attempts, repairs, logs, rendered, prepared = [], [], [], [], []
    _observations(monkeypatch, "recovered", lambda: attempts.append("launch-proof"))
    original_prepare = stopping.prepare_stops
    original_access = manager._identity_access
    original_repair = db.compare_and_set_session_runtime_repair
    original_log = vms.operation_log
    original_probe = tmux.capture_tmux_server_fingerprint

    def prepare(*args, **kwargs):
        prepared.append(True)
        write_manifests(config.source_path.parent, *_docs("tls"))
        return original_prepare(*args, **kwargs)

    def access(*args, **kwargs):
        attempts.append("target-access")
        return original_access(*args, **kwargs)

    def probe(*args, **kwargs):
        attempts.append("guest-fingerprint")
        return original_probe(*args, **kwargs)

    def repair(*args, **kwargs):
        repairs.append(True)
        return original_repair(*args, **kwargs)

    def log(*args, **kwargs):
        logs.append(True)
        return original_log(*args, **kwargs)

    monkeypatch.setattr(stopping, "prepare_stops", prepare)
    monkeypatch.setattr(manager, "_identity_access", access)
    monkeypatch.setattr(tmux, "capture_tmux_server_fingerprint", probe)
    monkeypatch.setattr(db, "compare_and_set_session_runtime_repair", repair)
    monkeypatch.setattr(vms, "operation_log", log)
    monkeypatch.setattr(batch, "render", lambda rows: rendered.extend(rows))
    with pytest.raises(StateError):
        manager.stop_sessions(
            db, config, names=None if bulk else ["work"], all_sessions=bulk, jobs=1, yes=True, interaction=REFUSE
        )
    # These unconditional counters are outside the common catch-all boundary:
    # swallowed test assertions cannot turn an attempted access into a pass.
    assert prepared == [True] and resolve_counter == [["proxmox-token"]]
    assert {"io": len(attempts), "repair_writes": len(repairs), "logs": len(logs)} == {
        "io": 0,
        "repair_writes": 0,
        "logs": 0,
    }
    assert SessionRuntimeSnapshot.from_session(db.get_session("work")) == before
    assert rendered and all(result.status != "success" and result.log_path is None for result in rendered)
