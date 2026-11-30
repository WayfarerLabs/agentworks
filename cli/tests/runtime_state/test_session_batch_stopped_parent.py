"""Stopped desired parents block launch without remote preparation or credential access."""

from __future__ import annotations

import pytest

from agentworks.db import PID_STOPPED, DesiredRuntimeState, SessionStatus
from agentworks.errors import StateError
from agentworks.sessions import manager
from tests.conftest import ManifestDoc
from tests.runtime_state.runtime_support import REFUSE, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


@pytest.mark.parametrize("verb", [manager.start_sessions, manager.restart_sessions])
@pytest.mark.parametrize("bulk", [False, True])
def test_stopped_parent_accepts_child_intent_without_remote_preparation(
    db, make_config, runtime, monkeypatch, resolve_counter, verb, bulk
):
    seed_vm(db, "off", target=DesiredRuntimeState.STOPPED)
    seed_session(db, "one", "off", target=DesiredRuntimeState.STOPPED)
    observed: list[str] = []
    prepared = []
    original_observe = manager.observe_session_statuses
    from agentworks.vms import manager as vms

    original_prepare = vms.prepare_vm_runtime

    def observe(rows, **kwargs):
        observed.extend(row.name for row in rows)
        return original_observe(rows, **kwargs)

    def prepare(*args, **kwargs):
        prepared.append(args[3].name)
        return original_prepare(*args, **kwargs)

    monkeypatch.setattr(manager, "observe_session_statuses", observe)
    monkeypatch.setattr(vms, "prepare_vm_runtime", prepare)
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._session_batch.render", lambda rows: rendered.extend(rows))
    selection = {"all_sessions": True} if bulk else {"names": ["one"]}
    with pytest.raises(StateError):
        verb(db, make_config(), jobs=1, yes=True, interaction=REFUSE, **selection)

    assert observed == prepared == resolve_counter == []
    assert runtime[2] == []
    assert db.get_vm("off").desired_runtime_state is DesiredRuntimeState.STOPPED
    current = db.get_session("one")
    assert current.desired_runtime_state is DesiredRuntimeState.RUNNING
    assert current.pid == PID_STOPPED
    assert [(result.name, result.status, result.log_path) for result in rendered] == [("one", "blocked", None)]
    assert rendered[0].restore_intent == ("agw", "session", "set-desired-state", "one", "stopped")


@pytest.mark.parametrize("verb", [manager.start_sessions, manager.restart_sessions])
@pytest.mark.parametrize("jobs", [1, 2])
def test_stopped_parent_does_not_probe_or_resolve_its_workload_and_eligible_peer_runs(
    db, make_config, runtime, monkeypatch, resolve_counter, verb, jobs
):
    seed_vm(db, "off", target=DesiredRuntimeState.STOPPED)
    seed_vm(db, "on")
    seed_session(db, "blocked", "off", template="blocked", target=DesiredRuntimeState.STOPPED)
    seed_session(db, "eligible", "on", target=DesiredRuntimeState.STOPPED)
    observed: list[str] = []
    prepared = []
    original_observe = manager.observe_session_statuses
    from agentworks.vms import manager as vms

    original_prepare = vms.prepare_vm_runtime

    def observe(rows, **kwargs):
        observed.extend(row.name for row in rows)
        return original_observe(rows, **kwargs)

    def prepare(*args, **kwargs):
        prepared.append(args[3].name)
        return original_prepare(*args, **kwargs)

    monkeypatch.setattr(manager, "observe_session_statuses", observe)
    monkeypatch.setattr(vms, "prepare_vm_runtime", prepare)
    monkeypatch.delenv("AW_SECRET_BLOCKED_ONLY", raising=False)
    config = make_config(
        manifests=[
            ManifestDoc(
                "session-template",
                "blocked",
                {"harness_integration": {"name": "shell"}, "env": {"PRIVATE": {"secret": "blocked-only"}}},
            )
        ]
    )
    rendered = []
    monkeypatch.setattr("agentworks.runtime_state._session_batch.render", lambda rows: rendered.extend(rows))
    with pytest.raises(StateError):
        verb(db, config, names=["blocked", "eligible"], jobs=jobs, yes=True, interaction=REFUSE)

    assert observed == ["eligible"]
    assert prepared and set(prepared) == {"on"}
    assert {name for call in resolve_counter for name in call} == {"proxmox-token"}
    assert [(result.name, result.status) for result in rendered] == [("blocked", "blocked"), ("eligible", "success")]
    assert rendered[0].log_path is None
    assert db.get_session("blocked").desired_runtime_state is DesiredRuntimeState.RUNNING
    assert db.get_session("blocked").pid == PID_STOPPED
    assert runtime[1]["eligible"] is SessionStatus.RUNNING
    assert db.get_vm("off").desired_runtime_state is DesiredRuntimeState.STOPPED


@pytest.mark.parametrize("verb", [manager.start_sessions, manager.restart_sessions])
@pytest.mark.parametrize("observed_status", [SessionStatus.STOPPED, SessionStatus.RUNNING])
def test_stopped_parent_spec_launch_accepts_declaration_without_guest_reobservation(
    db, make_config, runtime, monkeypatch, resolve_counter, verb, observed_status
):
    seed_vm(db, "off", target=DesiredRuntimeState.STOPPED)
    seed_session(db, "one", "off", target=DesiredRuntimeState.STOPPED)
    runtime[1]["one"] = observed_status
    observed: list[str] = []
    original = manager.observe_session_statuses

    def observe(rows, **kwargs):
        observed.extend(row.name for row in rows)
        return original(rows, **kwargs)

    monkeypatch.setattr(manager, "observe_session_statuses", observe)
    with pytest.raises(StateError):
        verb(
            db,
            make_config(),
            names=["one"],
            jobs=1,
            yes=True,
            spec='{"env":{"ACCEPTED":"value"}}',
            interaction=REFUSE,
        )

    assert observed == resolve_counter == []
    overlay = db.instance_state.get_desired_overlay("session", "one")
    assert overlay is not None and overlay.payload.value["env"] == {"ACCEPTED": {"value": "value"}}
    assert db.get_session("one").desired_runtime_state is DesiredRuntimeState.RUNNING
    assert db.get_session("one").pid == PID_STOPPED
    assert runtime[2] == []


def test_stopped_parent_change_during_consent_refuses_before_acceptance_or_remote_work(
    db, make_config, runtime, monkeypatch, resolve_counter
):
    from agentworks.secrets.policy import TtyInteractionPolicy

    seed_vm(db, "off", target=DesiredRuntimeState.STOPPED)
    seed_session(db, "one", "off", target=DesiredRuntimeState.STOPPED)
    before = db.get_session("one")
    observed: list[str] = []
    original = manager.observe_session_statuses

    def observe(rows, **kwargs):
        observed.extend(row.name for row in rows)
        return original(rows, **kwargs)

    def confirm(*args, **kwargs):
        vm = db.get_vm("off")
        db.set_vm_desired_runtime_state("off", DesiredRuntimeState.RUNNING, expected_vm_uuid=vm.vm_uuid)
        return True

    monkeypatch.setattr(manager, "observe_session_statuses", observe)
    monkeypatch.setattr("agentworks.output.confirm", confirm)
    with pytest.raises(StateError):
        manager.start_sessions(db, make_config(), names=["one"], jobs=1, interaction=TtyInteractionPolicy.ALLOW)

    assert db.get_session("one") == before
    assert observed == resolve_counter == runtime[2] == []
