"""Readiness selects actual owners and applies integration-chosen severity."""

import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from agentworks.capabilities.harness_integration.setup import (
    SetupEvidence,
    SetupGap,
    SetupReadiness,
)
from agentworks.capabilities.harness_integration.shell import ShellIntegration
from agentworks.db import Database
from agentworks.env import EnvEntry
from agentworks.errors import StateError
from agentworks.execution.results import Completed, Result
from agentworks.harness_setup.identity import destination_id
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.model import NativeSetupState, SetupRecord
from agentworks.harness_setup.readiness import (
    RequiredSetupMissingError,
    enforce_setup_gaps,
    evaluate_setup,
    require_setup_ready,
)
from agentworks.harness_setup.state import write_native_setup
from agentworks.schema import CapabilityConfig
from tests.secret_target_support import authored_target
from tests.vm_access_support import Admin, Call, RecordingVMAccess


def test_default_session_setup_check_reads_no_ancestor_state():
    integration = ShellIntegration(
        "default",
        {},
        session_name="s",
        vm_name="vm",
        workspace_name="w",
        workspace_path="/w",
        target=None,
        admin=True,
        state={},
    )
    db = Mock()
    require_setup_ready(db, Mock(), integration, vm=Mock(), workspace=Mock(), agent_name=None, access=Mock())
    assert db.mock_calls == []


def test_evidence_is_loaded_once_per_invocation():
    evidence = SetupEvidence("absent", "agent", "one", "repair")
    lookup = Mock(return_value=evidence)
    readiness = SetupReadiness(lookup)
    assert readiness.user is readiness.user is evidence
    lookup.assert_called_once_with("user")
    next_operation = SetupReadiness(lookup)
    assert next_operation.user is evidence
    assert lookup.call_count == 2


def test_integration_severity_controls_refusal(captured_output):
    evidence = SetupEvidence("absent", "agent", "one", "fixture remediation")
    enforce_setup_gaps((SetupGap(evidence, "recommended", "fixture reason"),))
    assert len(captured_output.warnings) == 1
    with pytest.raises(RequiredSetupMissingError) as caught:
        enforce_setup_gaps((SetupGap(evidence, "required", "fixture reason"),))
    assert caught.value.entity_kind == "agent"
    assert caught.value.entity_name == "one"
    assert caught.value.hint == evidence.remediation


def test_only_actual_user_current_applied_state_satisfies_evidence(tmp_path, monkeypatch):
    db = Database(tmp_path / "state.db")
    try:
        vm = db.insert_vm("vm", site="local", hostname="vm")
        inputs = SetupInputs(
            kind="agent",
            name="one",
            component="agent",
            activations={"shell": CapabilityConfig.model_validate({})},
            target=authored_target(vm={}, agent={}),
        )
        access = Mock()
        record = SetupRecord(
            component="agent",
            integration="shell",
            destination_id="a" * 64,
            declaration=inputs.declaration("shell", inputs.activations["shell"]),
            complete=True,
        )
        write_native_setup(db, "agent", "one", NativeSetupState(records=(record,)), operation="agent-reinit")
        monkeypatch.setattr("agentworks.harness_setup.readiness.destination_id", lambda *args, **kwargs: "a" * 64)
        assert evaluate_setup(
            db, inputs, "shell", vm=vm, access=access, location="/home/user", username="user", remediation="repair"
        ).current
        other = evaluate_setup(
            db,
            replace(inputs, name="two"),
            "shell",
            vm=vm,
            access=access,
            location="/home/user",
            username="user",
            remediation="repair",
        )
        assert other.status == "absent"
        for update, expected in (({"complete": False}, "incomplete"), ({"destination_id": "b" * 64}, "stale")):
            changed = record.model_copy(update=update)
            write_native_setup(db, "agent", "one", NativeSetupState(records=(changed,)), operation="agent-reinit")
            assert (
                evaluate_setup(
                    db,
                    inputs,
                    "shell",
                    vm=vm,
                    access=access,
                    location="/home/user",
                    username="user",
                    remediation="repair",
                ).status
                == expected
            )
    finally:
        db.close()


def test_incomplete_prerequisite_retains_recorded_upstream_repair(db):
    vm = db.insert_vm("producer-vm", site="local", hostname="producer-vm")
    inputs = SetupInputs(
        kind="agent",
        name="consumer-agent",
        component="agent",
        activations={"shell": CapabilityConfig()},
        target=authored_target(vm={}, agent={}),
    )
    upstream = f"agw vm reinit {vm.name}"
    own = f"agw agent reinit {inputs.name}"
    record = SetupRecord(
        component="agent",
        integration="shell",
        destination_id="a" * 64,
        declaration=inputs.declaration("shell", inputs.activations["shell"]),
        complete=False,
        incomplete_reasons=("\x1b[31m" + upstream + "\x1b[0m\n",),
    )
    write_native_setup(db, "agent", inputs.name, NativeSetupState(records=(record,)), operation="agent-reinit")
    evidence = evaluate_setup(db, inputs, "shell", vm=vm, access=Mock(), remediation=own)
    with pytest.raises(RequiredSetupMissingError) as caught:
        enforce_setup_gaps((SetupGap(evidence, "required", "fixture prerequisite"),))
    assert caught.value.entity_kind == "agent" and caught.value.entity_name == inputs.name
    assert caught.value.hint is not None
    assert upstream in caught.value.hint and own in caught.value.hint
    assert caught.value.hint.index(upstream) < caught.value.hint.index(own)
    assert "\x1b" not in caught.value.hint and "\n" not in caught.value.hint


@pytest.mark.parametrize(
    "malformed_gap", [object(), SetupGap(SetupEvidence("absent", "agent", "one", "repair"), "misspelled", "invalid")]
)
def test_invalid_plugin_prerequisite_never_permits_launch(malformed_gap, captured_output, monkeypatch):
    integration = ShellIntegration(
        "default",
        {},
        session_name="s",
        vm_name="vm",
        workspace_name="w",
        workspace_path="/w",
        target=None,
        admin=True,
        state={},
    )
    monkeypatch.setattr(integration, "check_setup", Mock(return_value=(malformed_gap,)))
    with pytest.raises(StateError):
        require_setup_ready(Mock(), Mock(), integration, vm=Mock(), workspace=Mock(), agent_name=None, access=Mock())
    assert captured_output.warnings == []


@pytest.mark.parametrize(
    ("location", "username", "recorded"),
    [
        (None, None, "47722e928296ee2a77034faecef2937ab49068c9b2ee6e4fbd9bf6a3abdbb655"),
        ("/home/alice", "alice", "8c2ae87c0e6661337de37bc6ee57132aa93410a083b40401752459b4be41fa85"),
        ("/work/project", None, "1a4d8d9b6541c3cfc2f6a550d0257aa906988dea5a1e846950833b1412ac6b02"),
    ],
)
def test_destination_probe_preserves_previously_recorded_identities(db, location, username, recorded):
    # Applied-state record identities captured from the prior invocation-based API.
    vm = replace(db.insert_vm("fixture", site="local", hostname="fixture"), created_at="2026-01-01T00:00:00Z")
    access = RecordingVMAccess([], Admin())

    def answer(call: Call) -> Result:
        argv = call.request.argv  # type: ignore[union-attr]
        return Result(Completed(0), b"machine-fixture\n" if argv == ("cat", "/etc/machine-id") else b"1:2:1000\n")

    access.answer = answer
    assert destination_id(vm, access, location=location, username=username) == recorded


# What setup persisted before its env projection was shared with the ``env`` record. An existing
# VM holds records of this form, which must stay current rather than read as changed setup.
PERSISTED_SETUP = (
    '{"records":[{"artifact_files":[],"artifact_inputs":null,"claims":[],"complete":true,"component":"session",'
    '"declaration":{"config":{"command":"","name":"shell","required_commands":[],"resume_command":""},'
    '"env":{"agent":{"GREETING":{"sha256":"28e86ad89c14d1298f1961e890fc980ac80a0288e949e02557b3bfd04a5efc02"},'
    '"TOOL_HOME":{"sha256":"5d3a48cbbf9fc0ff7dac906c9db87b1b043f38d5f71b3a4f8d1b26215bf9615f"}},'
    '"session":{"AGENTWORKS_SESSION":{"sha256":"3fd30542fe3f61b14bd4a4b2dc0b6fb30fa6f63ebce52dd1778aaa8c4dc02cff"},'
    '"NPM_TOKEN":{"secret":"npm-token"}},'
    '"vm":{"EDITOR":{"sha256":"0f2ed9e33d29ff4f3b0f664ca1e1dc3df1f8b9b315b2af284c6e0e3dc52be290"},'
    '"EMPTY":{"sha256":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"}},'
    '"workspace":{"TOKEN":{"secret":"team-token"}}}},"deferred":[],'
    '"destination_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","incomplete_reasons":[],'
    '"integration":"shell","pending_cleanup":false,"skipped":[]}]}'
)


def test_a_persisted_setup_declaration_encodes_unchanged_and_reads_as_current(db, monkeypatch):
    entry = EnvEntry.model_validate
    inputs = SetupInputs(
        kind="session",
        name="run",
        component="session",
        activations={"shell": CapabilityConfig()},
        target=SecretTarget(
            vm={"EDITOR": entry("vim"), "EMPTY": entry("")},
            workspace={"TOKEN": entry({"secret": "team-token"})},
            agent={"TOOL_HOME": entry("${agw:user_home_dir}/.tool"), "GREETING": entry("na\u00efve caf\u00e9")},
            session={"AGENTWORKS_SESSION": entry("mine"), "NPM_TOKEN": entry({"secret": "npm-token"})},
        ),
    )

    record = SetupRecord(
        component="session",
        integration="shell",
        destination_id="a" * 64,
        declaration=inputs.declaration("shell", inputs.activations["shell"]),
        complete=True,
    )
    write_native_setup(db, "session", "run", NativeSetupState(records=(record,)), operation="session-start")
    stored = db._conn.execute("SELECT value_json FROM instance_records").fetchone()[0]
    assert json.loads(stored) == json.loads(PERSISTED_SETUP)

    vm = db.insert_vm("vm", site="local", hostname="vm")
    monkeypatch.setattr("agentworks.harness_setup.readiness.destination_id", lambda *args, **kwargs: "a" * 64)
    assert evaluate_setup(db, inputs, "shell", vm=vm, access=Mock(), remediation="repair").current


def test_a_setup_declaration_stored_before_the_env_records_still_reads_as_current(db, monkeypatch):
    """The stored form is a workspace's only evidence of its setup, which nothing but a recreate can redo."""
    stored = {
        "config": {"name": "shell"},
        "env": {
            "vm": {
                "EDITOR": {"sha256": "0f2ed9e33d29ff4f3b0f664ca1e1dc3df1f8b9b315b2af284c6e0e3dc52be290"},
                "TOKEN": {"secret": "vm-token"},
            },
            "agent": {"HOME_TOOL": {"sha256": "5d3a48cbbf9fc0ff7dac906c9db87b1b043f38d5f71b3a4f8d1b26215bf9615f"}},
        },
    }
    vm = db.insert_vm("vm", site="local", hostname="vm")
    entry = EnvEntry.model_validate
    inputs = SetupInputs(
        kind="agent",
        name="one",
        component="agent",
        activations={"shell": CapabilityConfig.model_validate({})},
        target=SecretTarget(
            vm={"EDITOR": entry("vim"), "TOKEN": entry({"secret": "vm-token"})},
            agent={"HOME_TOOL": entry("${agw:user_home_dir}/.tool")},
        ),
    )
    record = SetupRecord(
        component="agent", integration="shell", destination_id="a" * 64, declaration=stored, complete=True
    )
    write_native_setup(db, "agent", "one", NativeSetupState(records=(record,)), operation="agent-create")
    monkeypatch.setattr("agentworks.harness_setup.readiness.destination_id", lambda *args, **kwargs: "a" * 64)

    assert inputs.declaration("shell", inputs.activations["shell"]) == stored
    assert evaluate_setup(db, inputs, "shell", vm=vm, access=Mock(), remediation="repair").current
