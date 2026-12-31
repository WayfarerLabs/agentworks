"""Features through the owning operations: order, inherited env, isolation, and the owner row's commit."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock, Mock

import pytest

from agentworks.agents.realize import realize_agent
from agentworks.agents.templates import ResolvedAgentTemplate
from agentworks.artifacts.application import ArtifactApplication
from agentworks.artifacts.state import read_captures
from agentworks.capabilities.feature.setup import FeatureInvocation, UserFeatureInvocation
from agentworks.capabilities.harness_integration.kinds import HarnessIntegrationEntry
from agentworks.capabilities.harness_integration.shell import ShellIntegration
from agentworks.env.applied import ScopeTable
from agentworks.env.entry import EnvEntry
from agentworks.env.record import EnvRecord, write_env
from agentworks.errors import AgentworksError, StateError
from agentworks.execution.oplog import OperationLogFile as _RealOperationLogFile
from agentworks.feature_setup.model import FeatureRecord, FeatureSetupState
from agentworks.feature_setup.state import read_feature_setup, write_feature_setup
from agentworks.harness_setup.state import read_native_setup
from agentworks.origin import Origin
from agentworks.owner_setup.lifecycle import (
    apply_agent_setup,
    prepare_vm_setup,
    read_applied_setup,
)
from agentworks.owner_setup.outcomes import SetupFailure, raise_setup_failures, setup_completion_suffix
from agentworks.resources.registry import Registry
from agentworks.schema import CapabilityConfig
from agentworks.secrets.base import SecretDecl
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.secrets.resolver import Resolver
from agentworks.vms.admin import AdminConfig
from agentworks.vms.templates import resolve_from_dict as resolve_vm
from agentworks.workspaces.realize import realize_workspace
from agentworks.workspaces.templates import ResolvedTemplate
from tests.capabilities.test_native_setup_lifecycle import native, vm
from tests.declared_files._apply_support import no_files
from tests.env_support import prepare_agent, prepare_workspace, table
from tests.feature_fixtures import DoubleFeature, doubles, operations
from tests.nested_locks_support import holding_vm
from tests.owner_setup_support import harness_inputs

__all__ = ["doubles", "native", "vm"]

# Every access a command builds is the recording fake: these tests run no ssh.
pytestmark = pytest.mark.usefixtures("vm_access_recorder", "doubles")

_SHELL = {"shell": CapabilityConfig.model_validate({})}
_VALUES = {"vm-secret": "vm-private", "feature-secret": "feature-private", "token-secret": "token-private"}


def _env(**values: Any) -> dict[str, EnvEntry]:
    return {key: EnvEntry.model_validate(value) for key, value in values.items()}


def _features(**configs: dict[str, Any]) -> dict[str, CapabilityConfig]:
    return {name: CapabilityConfig.model_validate(config) for name, config in configs.items()}


@pytest.fixture
def registry():
    """The shell integration and the one secret the VM's env declares; the doubles' secrets are undeclared."""
    result = Registry.empty()
    origin = Origin.built_in(source="fixture")
    result.add("harness-integration", "shell", HarnessIntegrationEntry("shell", origin), origin)
    result.add("secret", "vm-secret", SecretDecl(name="vm-secret", description="The VM's env secret"), origin)
    result.finalize()
    return result


@pytest.fixture
def parent(db, vm):
    """The VM's applied env, which an agent and a workspace inherit."""
    applied = table(_env(VM_ONLY="system", VM_TOKEN={"secret": "vm-secret"})).entries
    write_env(db, "vm", vm.name, EnvRecord({"vm": applied, "admin": {}}), operation="vm-create")


@pytest.fixture
def harness_calls(monkeypatch):
    """Record the shell integration's setup invocations in the doubles' order of events."""
    calls: list[Any] = []

    def record(operation: str):
        def setup(self, invocation):
            DoubleFeature.observed.append(
                cast("Any", Mock(feature="shell", operation=operation, invocation=invocation))
            )
            calls.append(invocation)
            return ArtifactApplication()

        return setup

    for operation in ("vm_init", "user_init", "workspace_init"):
        monkeypatch.setattr(ShellIntegration, operation, record(operation))
    return calls


@pytest.mark.parametrize("kind", ["agent", "workspace"])
@pytest.mark.parametrize("fail_feature", [False, True])
def test_a_fresh_owner_runs_features_before_harness_setup_and_commits_with_its_row(
    db, registry, vm, native, parent, harness_calls, kind, fail_feature
):
    name = "agent" if kind == "agent" else "project"
    features = _features(
        double={
            "token": "token-secret",
            "env": {"PRIVATE": {"secret": "feature-secret"}, "LITERAL": "${agw:vm_name}"},
            **({"fail": "sign-in refused"} if fail_feature else {}),
        },
        second={},
    )
    if kind == "agent":
        plan = prepare_agent(
            db,
            registry,
            vm=vm,
            name=name,
            template=ResolvedAgentTemplate(
                "default", env=_env(OWNER_ONLY="owner"), features=features, harness_integrations=_SHELL
            ),
        )
    else:
        plan = prepare_workspace(
            db,
            registry,
            vm=vm,
            name=name,
            template=ResolvedTemplate(
                "default", env=_env(OWNER_ONLY="owner"), features=features, harness_integrations=_SHELL
            ),
            root="/work/project",
        )
    assert plan is not None
    assert {decl.name for decl in plan.secret_declarations(registry)} == {"vm-secret", "token-secret", "feature-secret"}
    failures: list[SetupFailure] = []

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
                setup_plan=plan,
                setup_values=_VALUES,
                declared_files=no_files("agent"),
                env=ScopeTable({}),
                held=held,
            )
        else:
            realize_workspace(
                db,
                MagicMock(paths=MagicMock(vm_workspaces="/srv/workspaces")),
                registry,
                setup_failures=failures,
                name=name,
                vm=vm,
                template=ResolvedTemplate("default"),
                setup_plan=plan,
                setup_values=_VALUES,
                declared_files=no_files("workspace"),
                env=ScopeTable({}),
                held=held,
            )
        raise_setup_failures(failures)

    with holding_vm(db, vm.name, new_workspace=name if kind == "workspace" else None) as held:
        if fail_feature:
            with pytest.raises(StateError):
                create()
        else:
            create()

    facet = "user" if kind == "agent" else "workspace"
    # Features in declaration order, then the harness integration, even after a feature failed.
    assert operations() == [("double", f"{facet}_init"), ("second", f"{facet}_init"), ("shell", f"{facet}_init")]
    first, second = (cast("FeatureInvocation", item.invocation) for item in DoubleFeature.observed[:2])
    (harness,) = harness_calls

    # Every facet operation inherits the VM's and its owner's env.
    for invocation in (first, second, harness):
        assert invocation.environment["VM_ONLY"] == "system"
        assert invocation.environment["VM_TOKEN"] == "vm-private"
        assert invocation.environment["OWNER_ONLY"] == "owner"
    # Private env reaches its own activation only.
    assert first.private_environment == {"PRIVATE": "feature-private", "LITERAL": vm.name}
    assert second.private_environment == {} and second.secrets == {}
    assert "PRIVATE" not in first.environment and "PRIVATE" not in harness.environment
    assert "feature-private" not in harness.environment.values()
    assert "feature-private" not in harness.secrets.values()

    # The operation's log redacts every resolved value, and applied state holds none.
    assert set(_VALUES.values()) <= set(native.loggers[0].redactions)
    stored = "".join(str(item.payload.value) for item in db.instance_state.get_applied_slices(kind, name))
    assert not any(value in stored for value in _VALUES.values())

    # The buffered records committed with the owner row, feature and harness alike.
    assert (db.get_agent(name) if kind == "agent" else db.get_workspace(name)) is not None
    records = read_feature_setup(db, kind, name).records
    assert [(record.feature, record.complete) for record in records] == [("double", not fail_feature), ("second", True)]
    assert [record.complete for record in read_native_setup(db, kind, name).records] == [True]
    assert [(failure.kind, failure.entry) for failure in failures] == ([("feature", "double")] if fail_feature else [])
    assert bool(setup_completion_suffix(read_applied_setup(db, kind, name))) is fail_feature


@pytest.mark.parametrize("failed", [(), ("vm",), ("admin",)])
def test_vm_initialization_runs_each_components_features_before_its_harness_setup(
    db, registry, vm, native, monkeypatch, harness_calls, vm_access_recorder, failed
):
    from agentworks.debian import DebianRelease
    from agentworks.vms.initializer.driver import VMInitializationOperation, run_initialization
    from agentworks.vms.initializer.ssh_keys import AuthorizedKeysUnproven

    def features(component: str) -> dict[str, CapabilityConfig]:
        return _features(double={"label": component, **({"fail": "refused"} if component in failed else {})})

    template = resolve_vm({})
    template.env = _env(VM_ONLY="system")
    template.features = features("vm")
    template.harness_integrations = _SHELL
    admin = AdminConfig(env=_env(ADMIN_ONLY="admin"), features=features("admin"), harness_integrations=_SHELL)
    plans = prepare_vm_setup(db, registry, name=vm.name, template=template, admin=admin)
    core = Mock(return_value=AuthorizedKeysUnproven())
    declared = frozenset({"/etc/declared.conf", "/home/admin/.declared"})
    ran_before_files: list[list[tuple[str, str]]] = []

    def phase_b(*args: Any, **kwargs: Any) -> frozenset[str]:
        # Phase B applies the VM's and the admin's declared files, a feature's among them.
        ran_before_files.append(operations())
        return declared

    monkeypatch.setattr("agentworks.vms.initializer.driver._phase_b_setup", phase_b)
    monkeypatch.setattr("agentworks.vms.initializer.driver._reconcile_authorized_keys", core)
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", db.path.parent / "logs")
    logger = _RealOperationLogFile(vm.name, "setup-fixture", redactions=())
    failures: list[SetupFailure] = []
    with holding_vm(db, vm.name) as held:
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
            setup_plans=plans,
            declared_vm_files=no_files("vm"),
            declared_admin_files=no_files("admin"),
            setup_values={},
            setup_failures=failures,
            held=held,
        )
    logger.close()
    # The files step has run, and every facet of either kind is told which paths it holds.
    assert all(item.invocation.reserved == declared for item in DoubleFeature.observed)

    assert ran_before_files == [[]]
    assert operations() == [
        ("double", "vm_init"),
        ("shell", "vm_init"),
        ("double", "user_init"),
        ("shell", "user_init"),
    ]
    vm_feature, _, admin_feature, _ = (item.invocation for item in DoubleFeature.observed)
    assert "ADMIN_ONLY" not in vm_feature.environment and vm_feature.environment["VM_ONLY"] == "system"
    assert admin_feature.environment["ADMIN_ONLY"] == "admin" and admin_feature.environment["VM_ONLY"] == "system"
    assert isinstance(admin_feature, UserFeatureInvocation) and admin_feature.username == vm.admin_username
    records = read_feature_setup(db, "vm", vm.name).records
    assert [(record.component, record.complete) for record in records] == [
        ("vm", "vm" not in failed),
        ("admin", "admin" not in failed),
    ]
    assert [(failure.kind, failure.facet) for failure in failures] == [
        ("feature", "vm" if component == "vm" else "user") for component in failed
    ]


def test_a_vm_initialization_that_stops_at_its_files_leaves_no_outdated_emission(
    db, registry, vm, native, monkeypatch, vm_access_recorder
):
    from agentworks.debian import DebianRelease
    from agentworks.vms.initializer.driver import VMInitializationOperation, run_initialization

    # The VM's feature kept a file it no longer does; the admin's was dropped.
    config = {"keep": {"/etc/kept.conf": {"text": "x"}}}
    recorded = (
        FeatureRecord(component="vm", feature="double", config=config, complete=True, emitted_env={"A": "vm"}),
        FeatureRecord(component="admin", feature="double", config={}, complete=True, emitted_env={"B": "admin"}),
    )
    write_feature_setup(db, "vm", vm.name, FeatureSetupState(records=recorded), operation="vm-create")
    template = resolve_vm({})
    template.features = _features(double={})
    admin = AdminConfig()
    plans = prepare_vm_setup(db, registry, name=vm.name, template=template, admin=admin)
    refused = Mock(side_effect=StateError("the files step refused"))
    monkeypatch.setattr("agentworks.vms.initializer.driver._phase_b_setup", refused)
    with holding_vm(db, vm.name) as held, pytest.raises(StateError):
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
            Mock(sanitize=str),
            debian_release=DebianRelease.TRIXIE,
            operation=VMInitializationOperation.VM_REINIT,
            setup_plans=plans,
            declared_vm_files=no_files("vm"),
            declared_admin_files=no_files("admin"),
            setup_values={},
            setup_failures=[],
            held=held,
        )

    refused.assert_called_once()
    records = read_feature_setup(db, "vm", vm.name).records
    assert [(record.component, record.complete, record.emitted_env) for record in records] == [
        ("vm", False, {}),
        ("admin", False, {}),
    ]


def test_agent_reinit_converges_then_retires_a_dropped_activation(db, registry, vm, native, parent):
    db.insert_agent("agent", vm.name, "agt-agent")

    def reinit(features: dict[str, CapabilityConfig]) -> list[SetupFailure]:
        plan = prepare_agent(
            db, registry, vm=vm, name="agent", template=ResolvedAgentTemplate("default", features=features)
        )
        failures: list[SetupFailure] = []
        if plan is None:
            return failures
        with holding_vm(db, vm.name) as held:
            apply_agent_setup(
                db,
                MagicMock(),
                registry,
                plan=plan,
                vm=vm,
                username="agt-agent",
                values=_VALUES,
                logger=Mock(redactions=()),
                held=held,
                operation="agent-reinit",
                failures=failures,
            )
        return failures

    assert reinit(_features(double={"label": "one"})) == []
    first = read_feature_setup(db, "agent", "agent")
    assert reinit(_features(double={"label": "one"})) == []
    assert read_feature_setup(db, "agent", "agent") == first
    # Dropping the activation still prepares a plan, from the record alone, and retires it.
    assert reinit({}) == []
    assert operations() == [("double", "user_init"), ("double", "user_init"), ("double", "user_retire")]
    assert read_feature_setup(db, "agent", "agent").records == ()
    # What is left is the owner's capture, now empty, as after any owner's last declared artifact is removed.
    after = prepare_agent(db, registry, vm=vm, name="agent", template=ResolvedAgentTemplate("default"))
    assert after is not None and after.features is None
    assert not harness_inputs(after).activations and not read_captures(db, "agent", "agent")["agent"].inputs


def test_an_owner_with_only_features_captures_for_their_hints_and_resolves_only_what_it_runs(db, registry, vm, parent):
    def names(features: dict[str, CapabilityConfig]) -> set[str]:
        plan = prepare_agent(
            db, registry, vm=vm, name="agent", template=ResolvedAgentTemplate("default", features=features)
        )
        assert plan is not None and plan.features is not None
        # The harness part exists for its capture alone, which the features' hints join.
        assert not harness_inputs(plan).activations and harness_inputs(plan).artifact_snapshot is not None
        resolver = Resolver(MagicMock(), registry, interaction=TtyInteractionPolicy.REFUSE)
        try:
            plan.register(resolver, registry)
            return set(resolver._decls)
        finally:
            resolver.close()

    assert names(_features(double={})) == {"vm-secret"}
    private = _features(double={"token": "token-secret", "env": {"PRIVATE": {"secret": "feature-secret"}}})
    assert names(private) == {"vm-secret", "token-secret", "feature-secret"}


@pytest.mark.parametrize("problem", ["placeholder", "unknown-field", "unimplemented"])
def test_preparation_refuses_a_bad_activation_before_the_secret_boundary(
    db, registry, vm, parent, problem, monkeypatch
):
    configs: dict[str, dict[str, Any]] = {
        "placeholder": {"env": {"BAD": "${agw:session_name}"}},
        "unknown-field": {"unknown": 1},
        "unimplemented": {},
    }
    config = configs[problem]
    if problem == "unimplemented":
        monkeypatch.setattr(DoubleFeature, "implements", classmethod(lambda cls, facet: False))
    with pytest.raises(AgentworksError):
        plan = prepare_agent(
            db,
            registry,
            vm=vm,
            name="agent",
            template=ResolvedAgentTemplate("default", features=_features(double=config)),
        )
        assert plan is not None
        plan.secret_declarations(registry)
    assert DoubleFeature.observed == []


def test_a_feature_record_appearing_after_an_empty_preparation_refuses_before_core(
    db, registry, vm, native, monkeypatch
):
    template = ResolvedAgentTemplate("default")
    assert prepare_agent(db, registry, vm=vm, name="a", template=template) is None
    later = FeatureSetupState(records=(FeatureRecord(component="agent", feature="double", config={}),))
    write_feature_setup(db, "agent", "a", later, operation="agent-create")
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
            setup_plan=None,
            setup_values={},
            declared_files=no_files("agent"),
            env=ScopeTable({}),
            held=held,
        )
    exclusive.assert_not_called()
    assert read_feature_setup(db, "agent", "a") == later
