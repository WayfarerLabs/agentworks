"""Setup shares core ownership, eager inputs, and the owning row's commit."""

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from agentworks.agents.initializer import create_new_agent_user, passwd_lookup
from agentworks.agents.realize import realize_agent
from agentworks.agents.templates import ResolvedAgentTemplate
from agentworks.artifacts.application import ArtifactApplication
from agentworks.artifacts.declarations import ArtifactDefinitions, ArtifactsConfig, HintArtifactSpec
from agentworks.capabilities.harness_integration.kinds import HarnessIntegrationEntry
from agentworks.capabilities.harness_integration.shell import ShellIntegration
from agentworks.env.entry import EnvEntry
from agentworks.env.merge import EmittedEnv
from agentworks.errors import ExternalError, StateError
from agentworks.execution.errors import CommandFailed
from agentworks.execution.oplog import OperationLogFile as _RealOperationLogFile
from agentworks.execution.requests import Command, Script
from agentworks.execution.results import Completed, Result
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.model import NativeClaim, NativeSetupState, SetupRecord
from agentworks.harness_setup.state import read_native_setup, write_native_setup
from agentworks.native_locks import NativeLockBusyError, native_locks
from agentworks.native_locks.rows import vm_exclusive
from agentworks.origin import Origin
from agentworks.owner_setup.lifecycle import prepare_agent_setup, prepare_vm_setup, prepare_workspace_setup
from agentworks.owner_setup.outcomes import SetupFailure, raise_setup_failures
from agentworks.resources.registry import Registry
from agentworks.schema import CapabilityConfig
from agentworks.secrets.orchestration import SecretTarget
from agentworks.vms.admin import AdminConfig
from agentworks.vms.templates import resolve_from_dict as resolve_vm
from agentworks.workspaces.locks import workspace_create_request
from agentworks.workspaces.realize import realize_workspace
from agentworks.workspaces.templates import ResolvedTemplate
from tests.declared_files._apply_support import applying_no_files, no_files
from tests.nested_locks_support import holding_vm
from tests.owner_setup_support import harness_inputs, harness_plan
from tests.vm_access_support import answer_destination_identity

# Every access a command builds is the recording fake: these tests run no ssh.
pytestmark = pytest.mark.usefixtures("vm_access_recorder")


def _env(**values: str) -> dict[str, EnvEntry]:
    return {key: EnvEntry.model_validate(value) for key, value in values.items()}


@pytest.fixture
def registry():
    result = Registry.empty()
    origin = Origin.built_in(source="fixture")
    result.add("harness-integration", "shell", HarnessIntegrationEntry("shell", origin), origin)
    result.finalize()
    return result


@pytest.fixture
def vm(db):
    return db.insert_vm("box", site="fixture", hostname="box", admin_username="admin")


def test_empty_setup_does_not_resolve_ancestor_env(db, registry, vm, monkeypatch):
    monkeypatch.setattr("agentworks.vms.templates.resolve_live_template", lambda *a: pytest.fail("unused ancestor env"))
    assert prepare_agent_setup(db, registry, vm=vm, name="agent", template=ResolvedAgentTemplate("default")) is None
    assert prepare_workspace_setup(db, registry, vm=vm, name="project", template=ResolvedTemplate("default")) is None
    assert prepare_vm_setup(db, registry, name=vm.name, template=resolve_vm({}), admin=AdminConfig()) == ()


def test_direct_only_declarations_prepare_every_owning_setup_without_activations(db, registry, vm, monkeypatch):
    config = ArtifactsConfig(declare=ArtifactDefinitions(hints={"note": HintArtifactSpec(text="direct context")}))
    parent = resolve_vm({})
    parent.artifacts = config
    monkeypatch.setattr("agentworks.vms.templates.resolve_live_template", lambda *a: parent)
    system, admin = prepare_vm_setup(db, registry, name=vm.name, template=parent, admin=AdminConfig(artifacts=config))
    agent = prepare_agent_setup(
        db, registry, vm=vm, name="worker", template=ResolvedAgentTemplate("default", artifacts=config)
    )
    workspace = prepare_workspace_setup(
        db, registry, vm=vm, name="project", template=ResolvedTemplate("default", artifacts=config)
    )
    assert agent is not None and workspace is not None
    owners = (system, admin, agent, workspace)
    assert [owner.component for owner in owners] == ["vm", "admin", "agent", "workspace"]
    items = []
    for owner in owners:
        harness = harness_inputs(owner)
        assert harness.activations == {} and harness.artifact_snapshot is not None
        item = harness.artifact_snapshot.inputs.hints["note"]
        assert item.origin.component == owner.component and item.origin.bundle == ""
        items.append(item)
    assert len({item.origin_identity for item in items}) == 4


def test_component_inputs_keep_only_ancestors_and_retirement(db, registry, vm, monkeypatch):
    parent = resolve_vm({})
    parent.env = _env(VM="vm")
    monkeypatch.setattr("agentworks.vms.templates.resolve_live_template", lambda *a: parent)
    selected = {"shell": CapabilityConfig.model_validate({})}
    agent = harness_inputs(
        prepare_agent_setup(
            db,
            registry,
            vm=vm,
            name="agent",
            template=ResolvedAgentTemplate("default", env=_env(USER="agent"), harness_integrations=selected),
        )
    )
    project = harness_inputs(
        prepare_workspace_setup(
            db,
            registry,
            vm=vm,
            name="project",
            template=ResolvedTemplate("default", env=_env(PROJECT="project"), harness_integrations=selected),
        )
    )
    assert agent.target.vm == parent.env and agent.target.agent == _env(USER="agent")
    assert agent.target.admin is None and agent.target.workspace is None
    assert project.target.vm == parent.env and project.target.workspace == _env(PROJECT="project")
    assert project.target.admin is None and project.target.agent is None
    parent.harness_integrations = selected
    admin = AdminConfig(env=_env(USER="admin"), harness_integrations=selected)
    system, user = map(harness_inputs, prepare_vm_setup(db, registry, name=vm.name, template=parent, admin=admin))
    assert system.target.admin is None and user.target.admin == admin.env
    assert system.kind == user.kind == "vm" and system.name == user.name == vm.name
    assert user.component == "admin"
    write_native_setup(
        db,
        "agent",
        "agent",
        NativeSetupState(
            records=(SetupRecord(component="agent", integration="shell", destination_id="a" * 64, declaration={}),)
        ),
        operation="agent-create",
    )
    retired = prepare_agent_setup(db, registry, vm=vm, name="agent", template=ResolvedAgentTemplate("default"))
    assert harness_inputs(retired).activations == {}


@pytest.fixture
def native(monkeypatch, tmp_path, vm_access_recorder):
    vm_access_recorder.answer = answer_destination_identity
    monkeypatch.setattr("agentworks.owner_setup.lifecycle.site_platform_name", lambda *a: "fixture")
    monkeypatch.setattr("agentworks.agents.initializer.create_new_agent_user", lambda *a, **k: None)
    monkeypatch.setattr("agentworks.agents.initializer.create_agent_on_vm", applying_no_files(lambda *a, **k: None))
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: None)
    monkeypatch.setattr("agentworks.workspaces.backends.vm.create_vm_workspace", lambda *a, **k: "/work/project")
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.generate_vscode_workspace",
        lambda *a, **k: tmp_path / "project.code-workspace",
    )
    monkeypatch.setattr("agentworks.agents.grants.materialize_grant_all_agents", lambda *a, **k: None)
    removed_agent = Mock()
    removed_project = Mock()
    monkeypatch.setattr("agentworks.agents.initializer.delete_agent_on_vm", removed_agent)
    monkeypatch.setattr("agentworks.workspaces.backends.vm.delete_vm_workspace", removed_project)
    loggers = []

    class Logger:
        display_path = "fixture.log"
        closed = False

        def __init__(self, *args, redactions=(), path=None):
            self.redactions = redactions
            loggers.append(self)

        def sanitize(self, text):
            for value in self.redactions:
                text = text.replace(value, "[REDACTED]")
            return text

        def warning(self, text):
            pass

        def close(self):
            self.closed = True

        def record(self, request, result):
            pass

    monkeypatch.setattr("agentworks.execution.oplog.OperationLogFile", Logger)
    return SimpleNamespace(loggers=loggers, removed_agent=removed_agent, removed_project=removed_project)


@pytest.mark.windows
@pytest.mark.parametrize("kind", ["agent", "workspace"])
@pytest.mark.parametrize("fail_insert", [False, True])
@pytest.mark.parametrize("fail_setup", [False, True])
def test_fresh_owner_buffers_setup_until_atomic_row_commit(
    db, registry, vm, native, monkeypatch, kind, fail_insert, fail_setup
):
    name = "agent" if kind == "agent" else "project"
    env = _env(TOKEN={"secret": "setup-token"}, AGENTWORKS_SESSION="forged")
    inputs = SetupInputs(
        kind,
        name,
        kind,
        {"shell": CapabilityConfig.model_validate({})},
        SecretTarget(
            vm=_env(VM="parent"), agent=env if kind == "agent" else None, workspace=env if kind == "workspace" else None
        ),
    )
    calls = []

    def initialize(self, invocation):
        assert db.get_agent(name) is None and db.get_workspace(name) is None
        assert read_native_setup(db, kind, name).records == ()
        with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive(vm.name)):
            pass
        assert invocation.environment["TOKEN"] == "private-value"
        assert invocation.environment["VM"] == "parent"
        assert "AGENTWORKS_SESSION" not in invocation.environment
        assert invocation.environment["AGENTWORKS_VM"] == vm.name
        assert "private-value" in native.loggers[0].redactions
        assert invocation.secrets == {}  # Shell declares no config secrets.
        claim = NativeClaim(role="fixture", identifier="installed", destination="/fixture")
        invocation.checkpoint((claim,))
        assert read_native_setup(db, kind, name).records == ()
        calls.append(claim)
        if fail_setup:
            raise ExternalError("fixture setup interruption: private-value")
        return ArtifactApplication()

    monkeypatch.setattr(ShellIntegration, "user_init" if kind == "agent" else "workspace_init", initialize)
    if fail_insert:

        def fail(*args, **kwargs):
            raise RuntimeError("local insertion failed")

        monkeypatch.setattr(db, "insert_agent" if kind == "agent" else "insert_workspace", fail)

    failures: list[SetupFailure] = []
    config = MagicMock(paths=MagicMock(vm_workspaces="/srv/workspaces"))

    def create() -> None:
        if kind == "agent":
            realize_agent(
                db,
                MagicMock(),
                registry,
                setup_failures=failures,
                name=name,
                vm=vm,
                template=ResolvedAgentTemplate("default"),
                credential_requests=(),
                credential_redactions=(),
                setup_plan=harness_plan(inputs),
                setup_values={"setup-token": "private-value"},
                declared_files=no_files("agent"),
                held=held,
            )
        else:
            realize_workspace(
                db,
                config,
                registry,
                setup_failures=failures,
                name=name,
                vm=vm,
                template=ResolvedTemplate("default"),
                setup_plan=harness_plan(inputs),
                setup_values={"setup-token": "private-value"},
                declared_files=no_files("workspace"),
                held=held,
            )

        raise_setup_failures(failures)

    locks = (
        holding_vm(db, vm.name)
        if kind == "agent"
        else native_locks(db.path, workspace_create_request(config, vm, name))
    )
    with locks as held:
        if fail_insert:
            with pytest.raises(ExternalError):
                create()
            assert read_native_setup(db, kind, name).records == ()
            (native.removed_agent if kind == "agent" else native.removed_project).assert_called_once()
        else:
            if fail_setup:
                with pytest.raises(StateError):
                    create()
            else:
                create()
            (record,) = read_native_setup(db, kind, name).records
            assert record.complete is not fail_setup and record.claims == tuple(calls)
            assert "private-value" not in record.model_dump_json()
            assert (db.get_agent(name) if kind == "agent" else db.get_workspace(name)) is not None
            (native.removed_agent if kind == "agent" else native.removed_project).assert_not_called()
        assert calls and native.loggers[0].closed


@pytest.mark.parametrize("existing", ["user", "home", "race", "absent"])
def test_exclusive_agent_user_refuses_native_residue_and_races(vm, existing, vm_access_recorder):
    useradd = Command(("useradd", "-m", "-U", "-s", "/bin/bash", "agt-a"), elevated=True)

    def answer(call):
        request = call.request
        if isinstance(request, Command) and request.argv[:2] == ("getent", "passwd"):
            return Result(Completed(0 if existing == "user" else 2))
        if isinstance(request, Script):
            return Result(Completed(0 if existing == "home" else 1))
        if request == useradd and existing == "race":
            return CommandFailed(vm.name, 9, Result(Completed(9)), streams_logged=True)
        return None

    vm_access_recorder.answer = answer
    if existing in {"user", "home"}:
        with pytest.raises(StateError):
            create_new_agent_user(vm, MagicMock(), "agt-a", shell="bash", logger=Mock())
        assert useradd not in vm_access_recorder.requests("run")
    elif existing == "race":
        with pytest.raises(CommandFailed):
            create_new_agent_user(vm, MagicMock(), "agt-a", shell="bash", logger=Mock())
    else:
        create_new_agent_user(vm, MagicMock(), "agt-a", shell="bash", logger=Mock())
        assert vm_access_recorder.requests("run")[-1] == useradd
    requests = vm_access_recorder.requests("run")
    assert passwd_lookup("agt-a") in requests and not passwd_lookup("agt-a").elevated
    assert all(request.elevated for request in requests if request != passwd_lookup("agt-a"))
    assert not any(
        isinstance(request, Command) and request.argv[0] == "userdel" for request in vm_access_recorder.requests("run")
    )


def test_failed_exclusive_creation_never_arms_realizer_rollback(db, registry, vm, native, monkeypatch):
    def race(*args, **kwargs):
        raise RuntimeError("competing useradd")

    monkeypatch.setattr("agentworks.agents.initializer.create_new_agent_user", race)
    with holding_vm(db, vm.name) as held, pytest.raises(RuntimeError):
        realize_agent(
            db,
            MagicMock(),
            registry,
            setup_failures=[],
            name="a",
            vm=vm,
            template=ResolvedAgentTemplate("default"),
            credential_requests=(),
            credential_redactions=(),
            declared_files=no_files("agent"),
            held=held,
        )
    native.removed_agent.assert_not_called()
    assert db.get_agent("a") is None and native.loggers[0].closed


def test_config_secret_registration_and_delivery_share_actual_owner(db, vm, native):
    from typing import Annotated

    from agentworks.capabilities.descriptor import Facet
    from agentworks.owner_setup.lifecycle import apply_agent_setup
    from agentworks.plugins import Plugin, seated_plugin
    from agentworks.schema import AgwModel, NonEmptyStr, SecretRef
    from agentworks.secrets.base import SecretDecl
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.secrets.resolver import Resolver
    from tests.plugins._fixtures import ConformingHarnessIntegration

    class Config(AgwModel):
        token: Annotated[NonEmptyStr, SecretRef(usage="fixture credential")]

    observed = []

    class Harness(ConformingHarnessIntegration):
        name = "lifecycle-token"
        description = "Lifecycle secret delivery fixture"

        @classmethod
        def config_for(cls, facet: Facet | None = None):
            return Config if facet == "user" else super().config_for(facet)

        def user_init(self, invocation):
            assert self.owner_kind == "agent" and self.owner_name == "a"
            assert invocation.secrets == {"config-secret": "config-private"}
            assert invocation.environment["ENV_TOKEN"] == "env-private"
            observed.append(invocation)
            from agentworks.artifacts.application import ArtifactApplication

            return ArtifactApplication()

    with seated_plugin(Plugin(name="lifecycle-token", capabilities={"harness-integration": (Harness,)})):
        from tests.conftest import registry_with_shell

        registry = registry_with_shell()
        origin = Origin.built_in(source="fixture")
        registry.add("harness-integration", Harness.name, HarnessIntegrationEntry(Harness.name, origin), origin)
        registry.add("secret", "env-secret", SecretDecl(name="env-secret", description="Setup environment"), origin)
        registry.finalize()
        inputs = SetupInputs(
            "agent",
            "a",
            "agent",
            {Harness.name: CapabilityConfig.model_validate({"token": "config-secret"})},
            SecretTarget(vm={}, agent=_env(ENV_TOKEN={"secret": "env-secret"})),
        )
        resolver = Resolver(MagicMock(), registry, interaction=TtyInteractionPolicy.REFUSE)
        try:
            for secret_name in inputs.secret_names(registry):
                resolver.register_name(secret_name)
            assert tuple(resolver._decls) == ("env-secret", "config-secret")
            assert resolver._decls["env-secret"] is registry.lookup("secret", "env-secret")
            assert not resolver.resolved
        finally:
            resolver.close()
        with holding_vm(db, vm.name) as held:
            apply_agent_setup(
                db,
                MagicMock(),
                registry,
                plan=harness_plan(inputs),
                vm=vm,
                username="agt-a",
                values={
                    "config-secret": "config-private",
                    "env-secret": "env-private",
                    "other-secret": "other-private",
                },
                logger=Mock(redactions=()),
                held=held,
                operation="agent-create",
                failures=[],
                buffered=True,
            )
        assert len(observed) == 1


def test_applied_state_appearing_after_empty_preparation_refuses_before_core(db, registry, vm, native, monkeypatch):
    template = ResolvedAgentTemplate("default")
    prepared = prepare_agent_setup(db, registry, vm=vm, name="a", template=template)
    assert prepared is None
    later = NativeSetupState(
        records=(SetupRecord(component="agent", integration="shell", destination_id="a" * 64, declaration={}),)
    )
    write_native_setup(db, "agent", "a", later, operation="agent-create")
    exclusive = Mock()
    monkeypatch.setattr("agentworks.agents.initializer.create_new_agent_user", exclusive)
    with holding_vm(db, vm.name) as held, pytest.raises(StateError):
        realize_agent(
            db,
            MagicMock(),
            registry,
            setup_failures=[],
            name="a",
            vm=vm,
            template=template,
            credential_requests=(),
            credential_redactions=(),
            setup_plan=prepared,
            declared_files=no_files("agent"),
            held=held,
        )
    exclusive.assert_not_called()
    native.removed_agent.assert_not_called()
    assert read_native_setup(db, "agent", "a") == later


@pytest.mark.parametrize("failed_components", [(), ("vm",), ("admin",), ("vm", "admin")])
def test_vm_and_admin_setup_follow_core_before_terminal_checkpoint(
    db, registry, vm, native, monkeypatch, failed_components, vm_access_recorder
):
    from agentworks.db import InitStatus
    from agentworks.debian import DebianRelease
    from agentworks.vms.initializer.driver import VMInitializationOperation, run_initialization
    from agentworks.vms.initializer.ssh_keys import AuthorizedKeysUnproven

    template = resolve_vm({})
    template.harness_integrations = {"shell": CapabilityConfig.model_validate({})}
    template.env = _env(VM_ONLY="system", TOKEN={"secret": "vm-token"})
    admin = AdminConfig(
        env=_env(ADMIN_ONLY="admin"), harness_integrations={"shell": CapabilityConfig.model_validate({})}
    )
    inputs = prepare_vm_setup(db, registry, name=vm.name, template=template, admin=admin)
    events = []

    def core(*args, **kwargs):
        with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive(vm.name)):
            pass
        events.append("core")
        # The paths of the VM's and the admin's declared files, which both setups leave alone.
        return frozenset({"/etc/tool/config", "/home/admin/.config/tool"})

    def vm_setup(self, invocation):
        assert events == ["core"]
        # Setup runs on Phase B's own access and bound.
        assert invocation.access is vm_access_recorder.access(vm_name=vm.name)
        assert invocation.files.deadline == 60
        assert invocation.reserved == {"/etc/tool/config", "/home/admin/.config/tool"}
        assert invocation.environment["TOKEN"] == "vm-private"
        assert "ADMIN_ONLY" not in invocation.environment
        assert "AGENTWORKS_AGENT" not in invocation.environment
        events.append("vm")
        if "vm" in failed_components:
            raise ExternalError("VM setup failed: vm-private")
        return ArtifactApplication()

    def user_setup(self, invocation):
        assert events == ["core", "vm"]
        assert invocation.username == vm.admin_username
        assert invocation.reserved == {"/etc/tool/config", "/home/admin/.config/tool"}
        assert invocation.environment["ADMIN_ONLY"] == "admin"
        assert self.owner_kind == "vm" and self.owner_name == vm.name
        assert db.get_vm(vm.name).init_status != InitStatus.COMPLETE.value
        events.append("admin")
        if "admin" in failed_components:
            raise ExternalError("admin setup failed: vm-private")
        return ArtifactApplication()

    def final_keys(*args, **kwargs):
        assert events == ["core", "vm", "admin"]
        events.append("keys")
        return AuthorizedKeysUnproven()

    monkeypatch.setattr("agentworks.vms.initializer.driver._phase_b_setup", core)
    monkeypatch.setattr("agentworks.vms.initializer.driver._reconcile_authorized_keys", final_keys)
    monkeypatch.setattr(ShellIntegration, "vm_init", vm_setup)
    monkeypatch.setattr(ShellIntegration, "user_init", user_setup)
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", db.path.parent / "logs")
    logger = _RealOperationLogFile(vm.name, "setup-fixture", redactions=("vm-private",))

    failures: list[SetupFailure] = []

    def run() -> None:
        run_initialization(
            db,
            MagicMock(),
            registry,
            template,
            admin,
            vm.name,
            vm_access_recorder.access(vm_name=vm.name),
            (),
            "/home/admin",
            "admin",
            logger,
            debian_release=DebianRelease.TRIXIE,
            operation=VMInitializationOperation.VM_REINIT,
            setup_plans=inputs,
            declared_vm_files=no_files("vm"),
            declared_admin_files=no_files("admin"),
            setup_values={"vm-token": "vm-private"},
            setup_failures=failures,
            held=held,
        )

    with holding_vm(db, vm.name) as held:
        run()
    assert len(failures) == len(failed_components)
    assert events == ["core", "vm", "admin", "keys"]
    logger.close()
    assert all("vm-private" not in (event.detail or "") for event in db.list_vm_events(vm.name))
    records = read_native_setup(db, "vm", vm.name).records
    assert records[0].component == "vm" and records[0].complete == ("vm" not in failed_components)
    assert records[1].component == "admin" and records[1].complete == ("admin" not in failed_components)
    assert db.get_vm(vm.name).init_status == (InitStatus.PARTIAL if failed_components else InitStatus.COMPLETE).value


@pytest.mark.parametrize("component", ["vm", "admin", "agent", "workspace", "session"])
@pytest.mark.parametrize("key", ["AGENTWORKS_VM", "AGENTWORKS_SESSION", "AGENTWORKS_CUSTOM"])
@pytest.mark.parametrize("entry", [EnvEntry("${agw:session_name}"), EnvEntry({"secret": "ignored"})])
def test_setup_identity_filter_precedes_validation_resolution_and_rendering(
    tmp_path, registry, monkeypatch, component, key, entry
):
    import hashlib

    from agentworks.config import Config, DefaultsConfig, OperatorConfig, PathsConfig, SessionConfig
    from agentworks.env.identity import ResourceContext, agentworks_identity_env
    from agentworks.interpolation import runtime_values
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.secrets.resolver import Resolver

    scope = {key: entry, "CONFIG": EnvEntry("${agw:user_home_dir}/config")}
    target = SecretTarget(
        vm=scope if component == "vm" else {},
        admin=scope if component == "admin" else None,
        agent=scope if component == "agent" else None,
        workspace=scope if component == "workspace" else None,
        session=scope if component == "session" else None,
    )
    inputs = SetupInputs("vm", "box", "vm", {}, target)
    context = ResourceContext(vm_name="box", platform="lima", site="local", user="admin")
    inputs.environment_target.validate_context(runtime_values(context))

    def unexpected_resolution(*args, **kwargs):
        pytest.fail("Ignored setup identity must not reach a provider or prompt")

    monkeypatch.setattr("agentworks.secrets.resolve.resolve_batch", unexpected_resolution)
    config = Config(
        operator=OperatorConfig(tmp_path / "id.pub", tmp_path / "id"),
        paths=PathsConfig(),
        defaults=DefaultsConfig(),
        source_path=tmp_path / "config.toml",
        session=SessionConfig(),
    )
    resolver = Resolver(config, registry, interaction=TtyInteractionPolicy.REFUSE)
    for secret_name in inputs.secret_names(registry):
        resolver.register_name(secret_name)
    resolver.resolve()
    assert resolver.values == {}
    assert inputs.environment(resolver.values, context, EmittedEnv()) == {
        "CONFIG": "/home/admin/config",
        **agentworks_identity_env(context),
    }
    assert inputs.target is target
    assert scope[key] is entry
    declaration = inputs.declaration("shell", CapabilityConfig())
    captured_entry = (
        {"secret": entry.secret} if entry.secret else {"sha256": hashlib.sha256(entry.value.encode()).hexdigest()}
    )
    captured_env = declaration["env"]
    assert isinstance(captured_env, dict)
    captured_scope = captured_env[component]
    assert isinstance(captured_scope, dict)
    assert captured_scope[key] == captured_entry


def test_setup_projection_preserves_winning_plaintext_and_validation():
    from agentworks.env.identity import ResourceContext
    from agentworks.errors import ValidationError
    from agentworks.interpolation import runtime_values

    context = ResourceContext(vm_name="box", platform="lima", site="local", user="admin")
    target = SecretTarget(vm={"CONFIG": EnvEntry("${agw:session_name}")})
    inputs = SetupInputs("vm", "box", "vm", {}, target)
    with pytest.raises(ValidationError):
        inputs.environment_target.validate_context(runtime_values(context))
    with pytest.raises(ValidationError):
        inputs.environment({}, context, EmittedEnv())
    inputs = SetupInputs("vm", "box", "vm", {}, SecretTarget(vm=target.vm, admin={"CONFIG": EnvEntry("winner")}))
    inputs.environment_target.validate_context(runtime_values(context))
    assert inputs.environment({}, context, EmittedEnv())["CONFIG"] == "winner"


def test_lifecycle_early_validation_uses_setup_identity_policy(db, registry, vm, monkeypatch):
    selected = {"shell": CapabilityConfig()}
    parent = resolve_vm({})
    parent.env = {"AGENTWORKS_VM": EnvEntry("${agw:session_name}")}
    parent.harness_integrations = selected
    monkeypatch.setattr("agentworks.vms.templates.resolve_live_template", lambda *args: parent)
    user_env = {"AGENTWORKS_CUSTOM": EnvEntry({"secret": "ignored"})}
    system_plan, admin_plan = prepare_vm_setup(
        db, registry, name=vm.name, template=parent, admin=AdminConfig(env=user_env, harness_integrations=selected)
    )
    agent_plan = prepare_agent_setup(
        db,
        registry,
        vm=vm,
        name="agent",
        template=ResolvedAgentTemplate("default", env=user_env, harness_integrations=selected),
    )
    project_plan = prepare_workspace_setup(
        db,
        registry,
        vm=vm,
        name="project",
        template=ResolvedTemplate("default", env=user_env, harness_integrations=selected),
        root="/work/project",
    )
    system, admin, agent, project = map(harness_inputs, (system_plan, admin_plan, agent_plan, project_plan))
    assert all(inputs.environment_target.vm == {} for inputs in (system, admin, agent, project))
    assert system.target.vm == parent.env
    assert admin.target.admin == user_env and agent.target.agent == user_env and project.target.workspace == user_env
