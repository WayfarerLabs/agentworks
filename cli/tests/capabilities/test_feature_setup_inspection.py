"""Feature setup records on describe, doctor and VM backup: visible, value-free, and never fatal."""

from __future__ import annotations

import json

import pytest

from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.doctor import Status
from agentworks.doctor_state import check_database
from agentworks.env.entry import SecretEnvEntry
from agentworks.feature_setup.model import FeatureRecord, FeatureSetupState
from agentworks.feature_setup.state import encode_feature_setup, write_feature_setup
from agentworks.instance_description import instance_state_data
from agentworks.vms.backup import canonicalize_applied_slice

_KEY = AppliedStateKey.FEATURE_SETUP


def _write(db, kind: str, name: str, mode: str) -> None:
    component = "admin" if kind == "vm" else kind
    if mode in ("complete", "incomplete", "retiring"):
        record = FeatureRecord(
            component=component,  # type: ignore[arg-type]
            feature="double",
            config={"label": "config-value-sentinel"},
            complete=mode == "complete",
            pending_retirement=mode == "retiring",
            incomplete_reasons=("reason-sentinel",) if mode == "incomplete" else (),
        )
        write_feature_setup(db, kind, name, FeatureSetupState(records=(record,)), operation="fixture")  # type: ignore[arg-type]
    else:
        payload = VersionedPayload(99 if mode == "future" else 1, {"invalid": True})
        db.instance_state.replace_applied_slices(kind, name, "fixture", {_KEY: payload})


@pytest.mark.parametrize("kind", ["vm", "agent", "workspace"])
@pytest.mark.parametrize("mode", ["complete", "incomplete", "retiring", "future", "malformed"])
def test_feature_setup_is_described_and_checked_without_payload_values(db, make_config, monkeypatch, kind, mode):
    from agentworks.agents.manager import agent_description
    from agentworks.instance_description import load_instance_description_registry
    from agentworks.vms.manager.inspect import _vm_instance_state
    from agentworks.workspaces.manager import workspace_description

    db.insert_vm("box", site="lima-local", hostname="box")
    db.insert_agent("dev", "box", "agt-dev")
    db.insert_workspace("work", "/srv/work", "box", "ws-work")
    name = {"vm": "box", "agent": "dev", "workspace": "work"}[kind]
    _write(db, kind, name, mode)
    original = db.instance_state.get_applied_slices(kind, name)
    monkeypatch.setattr("agentworks.db.DB_PATH", db.path)
    config = make_config()
    if kind == "vm":
        registry = load_instance_description_registry(db, config, "vm", "box")
        state, _ = _vm_instance_state(registry, db.get_vm("box"), db.instance_state.inspect_owner_state("vm", "box"))
    elif kind == "agent":
        state = agent_description(db, config, name="dev").instance_state
    else:
        state = workspace_description(db, config, "work").instance_state

    fact = next(item for item in state.lifecycle_evidence if item.key == _KEY.value)
    data = json.dumps(instance_state_data(state))
    assert "config-value-sentinel" not in data and "reason-sentinel" not in data
    recorded = mode in ("complete", "incomplete", "retiring")
    assert fact.status == ("recorded" if recorded else "unavailable")
    if recorded:
        assert fact.value is not None
        summaries = fact.value["features"]
        assert isinstance(summaries, list) and len(summaries) == 1
        summary = summaries[0]
        assert isinstance(summary, dict)
        assert summary["feature"] == "double" and summary["complete"] is (mode == "complete")
        assert summary["pending_retirement"] is (mode == "retiring")
        assert summary["incomplete_reason_count"] == (1 if mode == "incomplete" else 0)
    if mode == "future":
        assert state.unconsumed_records

    outcome = next(
        check
        for check in check_database(config).checks
        if check.instance_state is not None and check.instance_state.record_key == _KEY.value
    )
    expected = {"complete": Status.OK, "incomplete": Status.WARN, "retiring": Status.WARN}
    assert outcome.status == {**expected, "future": Status.INFO, "malformed": Status.FAIL}[mode]
    assert db.instance_state.get_applied_slices(kind, name) == original


def test_vm_backup_canonicalizes_every_applied_key_a_vm_tree_can_hold(db):
    db.insert_vm("box", site="lima-local", hostname="box")
    db.insert_agent("dev", "box", "agt-dev")
    env = {"LITERAL": "x", "TOKEN": SecretEnvEntry(secret="handed-on")}
    record = FeatureRecord(component="agent", feature="double", config={}, complete=True, emitted_env=env)
    state = FeatureSetupState(records=(record,))
    write_feature_setup(db, "agent", "dev", state, operation="fixture")
    (saved,) = (record for record in db.snapshot_vm_backup_data("box")[-1] if record.key is _KEY)
    assert canonicalize_applied_slice(saved) == encode_feature_setup(state)


def test_vm_backup_keeps_a_newer_feature_payload_and_refuses_a_malformed_one(db):
    from agentworks.errors import StateError

    db.insert_vm("box", site="lima-local", hostname="box")
    newer = VersionedPayload(99, {"records": []})
    db.instance_state.replace_applied_slices("vm", "box", "fixture", {_KEY: newer})
    (saved,) = (record for record in db.snapshot_vm_backup_data("box")[-1] if record.key is _KEY)
    assert canonicalize_applied_slice(saved) == newer
    db.instance_state.replace_applied_slices("vm", "box", "fixture", {_KEY: VersionedPayload(1, {"invalid": True})})
    (saved,) = (record for record in db.snapshot_vm_backup_data("box")[-1] if record.key is _KEY)
    with pytest.raises(StateError):
        canonicalize_applied_slice(saved)
