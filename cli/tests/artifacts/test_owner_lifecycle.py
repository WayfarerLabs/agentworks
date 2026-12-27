"""Owning setup capture, buffering and cleanup through real pipeline operations."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from agentworks.agents.realize import realize_agent
from agentworks.agents.template import AgentTemplate
from agentworks.agents.templates import ResolvedAgentTemplate
from agentworks.artifacts.bundle import ArtifactBundle
from agentworks.artifacts.declarations import ArtifactsConfig, HintArtifactSpec
from agentworks.artifacts.model import ArtifactGroup, ArtifactInputs, ArtifactOwner
from agentworks.artifacts.routing import inspect_owner_artifacts, session_artifacts
from agentworks.artifacts.state import read_captures, write_capture
from agentworks.capabilities.harness_integration.setup import UserSetupInvocation, VMSetupInvocation
from agentworks.env.applied import ScopeTable
from agentworks.errors import ExternalError, StateError
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.state import read_native_setup
from agentworks.native_locks import native_locks
from agentworks.owner_setup.lifecycle import prepare_vm_setup
from agentworks.resources.registry import Registry
from agentworks.schema import CapabilityConfig
from agentworks.vms.admin import AdminConfig
from agentworks.vms.templates import ResolvedVMTemplate
from agentworks.workspaces.locks import workspace_create_request
from agentworks.workspaces.realize import realize_workspace
from agentworks.workspaces.templates import ResolvedTemplate
from tests.conftest import _StubRegistry
from tests.declared_files._apply_support import applying_no_files, no_files
from tests.env_support import prepare_agent, prepare_workspace
from tests.native_setup_fixtures import LocalFixtureAccount
from tests.nested_locks_support import holding_vm, run_setup_held
from tests.owner_setup_support import harness_inputs
from tests.vm_access_support import RecordingVMAccess

# Every access a command builds is the recording fake: these tests run no ssh.
pytestmark = [
    pytest.mark.skipif(sys.platform != "linux", reason="local Linux guest filesystem execution"),
    pytest.mark.usefixtures("vm_access_recorder"),
]


@pytest.fixture
def owner(db, tmp_path):
    source = tmp_path / "hint.md"
    source.write_text("first capture\n")
    bundle = ArtifactBundle(name="team", hints={"setup": HintArtifactSpec(source=str(source))})
    config = SimpleNamespace(
        artifact_bundles={"team": bundle}, agent_templates={}, paths=SimpleNamespace(vm_workspaces="/srv/workspaces")
    )
    registry = cast(Registry, _StubRegistry(config))
    vm = db.insert_vm("vm", "lima", "vm")
    target = LocalFixtureAccount(tmp_path / "native")
    return SimpleNamespace(
        db=db,
        vm=vm,
        source=source,
        target=target,
        config=config,
        registry=registry,
        artifacts=ArtifactsConfig(bundles=["team"]),
    )


def user_call(owner: SimpleNamespace) -> UserSetupInvocation:
    return UserSetupInvocation(
        vm=owner.vm,
        access=(recorded := owner.target.access()),
        files=recorded.files(),
        prior=None,
        checkpoint=lambda claims: None,
        username="worker",
        home=str(owner.target.home),
    )


def test_common_capture_without_activation_and_vm_admin_separation(owner):
    prepared = prepare_vm_setup(
        owner.db,
        owner.registry,
        name="vm",
        template=ResolvedVMTemplate("default", artifacts=owner.artifacts),
        admin=AdminConfig(artifacts=owner.artifacts),
    )
    assert [item.component for item in prepared] == ["vm", "admin"]
    assert not read_captures(owner.db, "vm", "vm")
    invocations = []
    for inputs in map(harness_inputs, prepared):
        invocation = (
            VMSetupInvocation(
                vm=owner.vm,
                access=(recorded := owner.target.access()),
                files=recorded.files(),
                prior=None,
                checkpoint=lambda claims: None,
            )
            if inputs.component == "vm"
            else user_call(owner)
        )
        invocations.append(invocation)
        run_setup_held(owner.db, owner.registry, inputs, invocation, failures=[], operation="vm-init")
    captured = read_captures(owner.db, "vm", "vm")
    assert set(captured) == {"vm", "admin"}
    vm_item = tuple(captured["vm"].inputs.items())[0]
    admin_item = tuple(captured["admin"].inputs.items())[0]
    assert vm_item.content.digest == admin_item.content.digest
    assert vm_item.identity != admin_item.identity
    assert not read_native_setup(owner.db, "vm", "vm").records
    assert all(cast(RecordingVMAccess, invocation.access).requests() == [] for invocation in invocations)


def test_vm_admin_capture_shares_revision_and_refreshes_next_operation(owner, monkeypatch, tmp_path):
    from agentworks.package_sources import PackageCapture

    repository = tmp_path / "repository"
    repository.mkdir()

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repository), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-q")
    git("config", "user.email", "fixture@example.test")
    git("config", "user.name", "Fixture")
    source = repository / "hint.md"
    source.write_text("first capture\n")
    git("add", ".")
    git("commit", "-qm", "first")
    first = git("rev-parse", "HEAD")
    original_popen = subprocess.Popen

    def local_transport(command, *args, **kwargs):
        command = [str(repository) if value == "https://fixture.invalid/repo.git" else value for value in command]
        command = ["protocol.file.allow=always" if value == "protocol.file.allow=never" else value for value in command]
        return original_popen(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", local_transport)
    owner.config.artifact_bundles["team"] = ArtifactBundle(
        name="team", hints={"setup": HintArtifactSpec(source="git::https://fixture.invalid/repo.git//hint.md")}
    )
    original_capture = PackageCapture.capture
    advanced = False

    def capture_then_advance(self, reference):
        nonlocal advanced
        captured = original_capture(self, reference)
        if not advanced:
            source.write_text("second capture\n")
            git("add", ".")
            git("commit", "-qm", "second")
            advanced = True
        return captured

    monkeypatch.setattr(PackageCapture, "capture", capture_then_advance)

    def prepare() -> tuple[SetupInputs, ...]:
        return tuple(
            harness_inputs(plan)
            for plan in prepare_vm_setup(
                owner.db,
                owner.registry,
                name="vm",
                template=ResolvedVMTemplate("default", artifacts=owner.artifacts),
                admin=AdminConfig(artifacts=owner.artifacts),
            )
        )

    captured = [item.artifact_snapshot for item in prepare()]
    assert all(snapshot is not None for snapshot in captured)
    inputs = [tuple(snapshot.inputs.items())[0] for snapshot in captured if snapshot is not None]
    assert [item.provenance.commit for item in inputs] == [first, first]
    assert [item.content.text for item in inputs] == ["first capture\n", "first capture\n"]
    assert [item.origin.component for item in inputs] == ["vm", "admin"]
    assert inputs[0].identity != inputs[1].identity
    refreshed = [item.artifact_snapshot for item in prepare()]
    assert [tuple(snapshot.inputs.items())[0].provenance.commit for snapshot in refreshed if snapshot is not None] == [
        git("rev-parse", "HEAD"),
        git("rev-parse", "HEAD"),
    ]


@pytest.mark.parametrize("component", ["agent", "workspace"])
@pytest.mark.parametrize("fail_commit", [False, True])
def test_buffered_capture_commits_atomically_with_realized_owner(owner, monkeypatch, tmp_path, component, fail_commit):
    import agentworks.artifacts.state as captures

    monkeypatch.setattr("agentworks.agents.initializer.create_new_agent_user", lambda *a, **k: None)
    monkeypatch.setattr("agentworks.agents.initializer.create_agent_on_vm", applying_no_files(lambda *a, **k: None))
    monkeypatch.setattr("agentworks.agents.initializer.delete_agent_on_vm", lambda *a, **k: None)
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: None)
    project = owner.target.root / "project"
    project.mkdir()
    monkeypatch.setattr("agentworks.workspaces.backends.vm.create_vm_workspace", lambda *a, **k: str(project))
    monkeypatch.setattr("agentworks.workspaces.backends.vm.delete_vm_workspace", lambda *a, **k: None)
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.generate_vscode_workspace", lambda *a, **k: tmp_path / "stub.code-workspace"
    )
    original = captures.write_capture
    observations = []

    def commit(db, kind, name, part, snapshot, **kwargs):
        assert db._conn.in_transaction
        row = db.get_agent(name) if component == "agent" else db.get_workspace(name)
        assert row is not None
        observations.append((kind, name, part))
        original(db, kind, name, part, snapshot, **kwargs)
        if fail_commit:
            raise StateError("fixture transaction failure")

    monkeypatch.setattr(captures, "write_capture", commit)
    if component == "agent":
        template = ResolvedAgentTemplate("default", artifacts=owner.artifacts)
        plan = prepare_agent(owner.db, owner.registry, vm=owner.vm, name="new", template=template)

        def realize() -> object:
            return realize_agent(
                owner.db,
                owner.config,
                owner.registry,
                setup_failures=[],
                name="new",
                vm=owner.vm,
                template=template,
                credential_requests=(),
                setup_plan=plan,
                setup_values={},
                declared_files=no_files("agent"),
                env=ScopeTable({}),
                held=held,
            )
    else:
        workspace_template = ResolvedTemplate("default", artifacts=owner.artifacts)
        plan = prepare_workspace(owner.db, owner.registry, vm=owner.vm, name="new", template=workspace_template)

        def realize() -> object:
            return realize_workspace(
                owner.db,
                owner.config,
                owner.registry,
                setup_failures=[],
                name="new",
                vm=owner.vm,
                template=workspace_template,
                setup_plan=plan,
                setup_values={},
                declared_files=no_files("workspace"),
                env=ScopeTable({}),
                held=held,
            )

    inputs = harness_inputs(plan)
    assert inputs.artifact_snapshot is not None
    assert not read_captures(owner.db, component, "new")
    locks = (
        holding_vm(owner.db, owner.vm.name)
        if component == "agent"
        else native_locks(owner.db.path, workspace_create_request(owner.config, owner.vm, "new"))
    )
    if fail_commit:
        with locks as held, pytest.raises((StateError, ExternalError)):
            realize()
        assert not read_captures(owner.db, component, "new")
        assert not read_native_setup(owner.db, component, "new").records
        assert (owner.db.get_agent("new") if component == "agent" else owner.db.get_workspace("new")) is None
    else:
        with locks as held:
            realize()
        snapshot = read_captures(owner.db, component, "new")[component]
        assert snapshot == inputs.artifact_snapshot
        assert not read_native_setup(owner.db, component, "new").records
    assert observations == [(component, "new", component)]


def test_reinit_refreshes_source_and_failed_capture_cannot_publish_old_success(owner):
    owner.db.insert_agent("agent", "vm", "worker")
    template = ResolvedAgentTemplate("default", artifacts=owner.artifacts)
    first = harness_inputs(prepare_agent(owner.db, owner.registry, vm=owner.vm, name="agent", template=template))
    run_setup_held(owner.db, owner.registry, first, user_call(owner), failures=[], operation="agent-init")
    old = read_captures(owner.db, "agent", "agent")["agent"]
    owner.source.write_text("changed source\n")
    second = harness_inputs(prepare_agent(owner.db, owner.registry, vm=owner.vm, name="agent", template=template))
    assert read_captures(owner.db, "agent", "agent")["agent"] == old
    run_setup_held(owner.db, owner.registry, second, user_call(owner), failures=[], operation="agent-reinit")
    current = read_captures(owner.db, "agent", "agent")["agent"]
    assert tuple(current.inputs.items())[0].content.text == "changed source\n"
    assert tuple(current.inputs.items())[0].identity != tuple(old.inputs.items())[0].identity
    owner.source.unlink()
    with pytest.raises(StateError):
        prepare_agent(owner.db, owner.registry, vm=owner.vm, name="agent", template=template)
    assert read_captures(owner.db, "agent", "agent")["agent"] == current
    assert not read_native_setup(owner.db, "agent", "agent").records


@pytest.mark.parametrize("modified", [False, True])
@pytest.mark.parametrize("remove_activation", [False, True])
def test_owned_effect_removal_retains_pending_cleanup_without_blocking_descendants(owner, modified, remove_activation):
    owner.db.insert_agent("agent", "vm", "worker", template="configured")
    workspace = owner.db.insert_workspace("project", str(owner.target.root / "project"), "vm", "project")
    template = ResolvedAgentTemplate(
        "configured", artifacts=owner.artifacts, harness_integrations={"shell": CapabilityConfig.model_validate({})}
    )
    owner.config.agent_templates["configured"] = AgentTemplate(
        name="configured",
        artifacts=owner.artifacts,
        harness_integrations={"shell": CapabilityConfig.model_validate({})},
    )
    inputs = harness_inputs(prepare_agent(owner.db, owner.registry, vm=owner.vm, name="agent", template=template))
    run_setup_held(owner.db, owner.registry, inputs, user_call(owner), failures=[], operation="agent-init")
    previous = read_native_setup(owner.db, "agent", "agent").records[0]
    assert previous.complete and len(previous.artifact_files) == 2
    managed = Path(previous.artifact_files[0].path)
    if modified:
        managed.write_text("operator change")
    updated = replace(
        template,
        artifacts=ArtifactsConfig(),
        harness_integrations={} if remove_activation else template.harness_integrations,
    )
    owner.config.agent_templates["configured"] = AgentTemplate(
        name="configured", artifacts=updated.artifacts, harness_integrations=updated.harness_integrations
    )
    removal = harness_inputs(prepare_agent(owner.db, owner.registry, vm=owner.vm, name="agent", template=updated))
    run_setup_held(owner.db, owner.registry, removal, user_call(owner), failures=[], operation="agent-reinit")
    state = read_native_setup(owner.db, "agent", "agent")
    view = inspect_owner_artifacts(owner.db, owner.registry, replace(removal, artifact_snapshot=None), "shell")
    if modified:
        assert managed.exists()
        assert state.records[0].pending_cleanup and not state.records[0].complete
        assert len(state.records[0].artifact_files) == 1
        assert view.status == ("retirement" if remove_activation else "incomplete")
        routed = session_artifacts(
            owner.db,
            owner.registry,
            owner.vm,
            workspace,
            "agent",
            "shell",
            ArtifactGroup(ArtifactOwner("session", "session", "s1")),
        )
        assert routed.ancestor_files == state.records[0].artifact_files
    else:
        assert not managed.exists()
        assert not state.records if remove_activation else state.records[0].complete
        assert view.status == ("inactive" if remove_activation else "current")
        assert not session_artifacts(
            owner.db,
            owner.registry,
            owner.vm,
            workspace,
            "agent",
            "shell",
            ArtifactGroup(ArtifactOwner("session", "session", "s1")),
        ).inputs


def test_repeated_owner_setup_does_not_rewrite_unchanged_native_files(owner, monkeypatch):
    from agentworks.execution.files import Files

    owner.db.insert_agent("agent", "vm", "worker")
    template = ResolvedAgentTemplate(
        "default", artifacts=owner.artifacts, harness_integrations={"shell": CapabilityConfig.model_validate({})}
    )
    first = harness_inputs(prepare_agent(owner.db, owner.registry, vm=owner.vm, name="agent", template=template))
    run_setup_held(owner.db, owner.registry, first, user_call(owner), failures=[], operation="agent-init")
    previous = read_native_setup(owner.db, "agent", "agent").records[0]

    def unexpected_write(*args, **kwargs):
        raise AssertionError("unchanged native files must not be republished")

    monkeypatch.setattr(Files, "write_if", unexpected_write)
    second = harness_inputs(prepare_agent(owner.db, owner.registry, vm=owner.vm, name="agent", template=template))
    run_setup_held(owner.db, owner.registry, second, user_call(owner), failures=[], operation="agent-reinit")
    current = read_native_setup(owner.db, "agent", "agent").records[0]
    assert current.complete and current.artifact_files == previous.artifact_files
    assert current.artifact_inputs == previous.artifact_inputs


@pytest.mark.parametrize("scenario", ["unchanged", "checkpoint-failure", "modified-old", "foreign-new"])
def test_same_declaration_reinit_migrates_recorded_guidance_packages(owner, monkeypatch, scenario):
    import hashlib
    import json
    from unittest.mock import Mock

    from agentworks.artifacts.declarations import ArtifactDefinitions, RuleArtifactSpec
    from agentworks.artifacts.native.guidance import guidance_skills
    from agentworks.artifacts.publication import publish_artifacts
    from agentworks.execution.files import Files
    from agentworks.harness_setup.identity import destination_id
    from agentworks.harness_setup.model import NativeSetupState, SetupRecord
    from agentworks.harness_setup.state import write_native_setup
    from agentworks.owner_setup.outcomes import SetupFailure

    owner.db.insert_agent("agent", "vm", "worker")
    declaration = CapabilityConfig()
    config = owner.artifacts.model_copy(
        update={"declare": ArtifactDefinitions(rules={"review": RuleArtifactSpec(text="Read before review.")})}
    )
    template = ResolvedAgentTemplate("default", artifacts=config, harness_integrations={"codex": declaration})
    inputs = harness_inputs(prepare_agent(owner.db, owner.registry, vm=owner.vm, name="agent", template=template))
    assert inputs.artifact_snapshot is not None
    call = user_call(owner)
    binary = owner.target.root / "bin/codex"
    binary.parent.mkdir()
    binary.write_text("#!/bin/sh\nexit 97\n")
    binary.chmod(0o700)
    skill_root = owner.target.home / ".agents/skills"
    new_names = {"agentworks-hints", "agentworks-rule-review"}
    captured = inputs.artifact_snapshot.inputs
    placements = guidance_skills(str(skill_root), ArtifactInputs(local=captured))
    old_labels = {}
    for label, identity in (
        ("hints", ["hint"]),
        ("rule-review", ["rule", "review"]),
    ):
        address = ["agent", "agent", "agent", *identity]
        suffix = hashlib.sha256(json.dumps(address).encode()).hexdigest()[:10]
        old_labels[f"agentworks-{label}"] = f"agentworks-{label}-{suffix}"
    old_files = []
    for file in placements:
        assert file.package_root is not None
        native = Path(file.package_root).name
        old_name = old_labels[native]
        package = str(skill_root / old_name)
        old_files.append(
            replace(
                file,
                path=file.path.replace(file.package_root, package, 1),
                data=file.data.replace(f"name: {native}\n".encode(), f"name: {old_name}\n".encode()),
                native_identity=f"skill:{old_name}",
                package_root=package,
            )
        )
    previous = SetupRecord(
        component="agent",
        integration="codex",
        destination_id=destination_id(call.vm, call.access, location=call.home, username=call.username),
        declaration=inputs.declaration("codex", declaration),
        complete=True,
        artifact_inputs=tuple(item.identity for item in captured.items()),
        artifact_files=publish_artifacts(call.files, old_files, (), lambda _: None, roots=(call.home,)).files,
    )
    write_native_setup(owner.db, "agent", "agent", NativeSetupState(records=(previous,)), operation="fixture-baseline")
    write_capture(owner.db, "agent", "agent", "agent", inputs.artifact_snapshot, operation="fixture-baseline")
    old_package = skill_root / old_labels["agentworks-rule-review"]
    foreign = skill_root / "agentworks-rule-review/SKILL.md"
    if scenario == "modified-old":
        (old_package / "guidance.md").write_text("Operator edit.")
    if scenario == "foreign-new":
        foreign.parent.mkdir()
        foreign.write_text("---\nname: agentworks-rule-review\n---\nOperator instructions.\n")

    def reinit() -> SetupRecord:
        failures: list[SetupFailure] = []
        state = run_setup_held(owner.db, owner.registry, inputs, call, failures=failures, operation="agent-reinit")
        assert not failures
        return state.records[0]

    if scenario == "checkpoint-failure":
        from agentworks.harness_setup import dispatch

        def fail_first_install_checkpoint(db, kind, name, state, **kwargs):
            if any(Path(file.path).parent.name in new_names for file in state.records[0].artifact_files):
                raise StateError("fixture checkpoint failure")
            return write_native_setup(db, kind, name, state, **kwargs)

        with monkeypatch.context() as interrupt:
            interrupt.setattr(dispatch, "write_native_setup", fail_first_install_checkpoint)
            with pytest.raises(StateError, match="fixture checkpoint failure"):
                reinit()
        saved = read_native_setup(owner.db, "agent", "agent").records[0]
        assert not saved.complete and not saved.artifact_files
        assert len(list(skill_root.glob("*/SKILL.md"))) == 1
        assert not any((skill_root / name).exists() for name in old_labels.values())

    after = reinit()
    assert after.declaration == previous.declaration
    assert after.artifact_inputs == previous.artifact_inputs
    if scenario in {"modified-old", "foreign-new"}:
        assert not after.complete and after.skipped
        assert old_package.exists()
        assert (skill_root / "agentworks-hints/SKILL.md").is_file()
        if scenario == "modified-old":
            assert (old_package / "guidance.md").read_text() == "Operator edit."
            assert not foreign.exists()
        else:
            assert foreign.read_text().endswith("Operator instructions.\n")
        return

    assert after.complete and not after.skipped
    assert {path.name for path in skill_root.iterdir()} == new_names
    assert {file.origins for file in after.artifact_files} == {file.origins for file in previous.artifact_files}
    no_mutation = Mock(side_effect=AssertionError("converged reinit must not change native files"))
    monkeypatch.setattr(Files, "write_if", no_mutation)
    monkeypatch.setattr(Files, "remove_if", no_mutation)
    assert reinit().artifact_files == after.artifact_files
    no_mutation.assert_not_called()


def test_user_setup_publishes_vm_inputs_without_vm_activation(db, tmp_path):
    from agentworks.capabilities.harness_integration.kinds import HarnessIntegrationEntry
    from agentworks.origin import Origin
    from tests.artifacts.test_routing import graph

    fixture = graph(db, active=("agent",))
    fixture.registry.add(
        "harness-integration", "shell", HarnessIntegrationEntry(name="shell"), Origin.built_in(source="test")
    )
    fixture.registry.finalize(probe_host_readiness=False)
    target = LocalFixtureAccount(tmp_path / "native")
    invocation = UserSetupInvocation(
        vm=fixture.vm,
        access=(recorded := target.access()),
        files=recorded.files(),
        prior=None,
        checkpoint=lambda claims: None,
        username="worker",
        home=str(target.home),
    )
    run_setup_held(db, fixture.registry, fixture.owners["agent"], invocation, failures=[], operation="agent-init")
    record = read_native_setup(db, "agent", "agent").records[0]
    expected = (*fixture.captures["vm"].inputs.items(), *fixture.captures["agent"].inputs.items())
    assert record.complete
    assert record.artifact_inputs == tuple(item.identity for item in expected)
    for item in expected:
        assert any(
            item.origin_identity in file.origins and Path(file.path).read_bytes() == item.content.text.encode()
            for file in record.artifact_files
        )
    assert all(Path(file.path).is_relative_to(target.home) for file in record.artifact_files)
    assert not read_native_setup(db, "vm", "vm").records
    assert [item.origin.component for item in fixture.route().inputs.items()] == ["workspace"]


def test_unsupported_capture_does_not_force_an_inactive_setup(owner):
    from agentworks.artifacts.state import UnsupportedArtifactCaptureVersionError
    from agentworks.db import AppliedStateKey, VersionedPayload

    owner.db.insert_agent("agent", "vm", "worker", template="configured")
    payload = VersionedPayload(1, {"unknown": "uninterpreted"})
    owner.db.instance_state.replace_applied_slices(
        "agent", "agent", "fixture", {AppliedStateKey.ARTIFACT_INPUTS: payload}
    )
    with pytest.raises(UnsupportedArtifactCaptureVersionError):
        prepare_agent(owner.db, owner.registry, vm=owner.vm, name="agent", template=ResolvedAgentTemplate("configured"))
    assert owner.db.instance_state.get_applied_slices("agent", "agent")[0].payload == payload
