"""Emitted env through the owning operations: who sees it, where it is kept, and what it leaves untouched."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock, Mock

import pytest

from agentworks.agents.realize import realize_agent
from agentworks.agents.templates import ResolvedAgentTemplate
from agentworks.db import AppliedStateKey, SessionMode, VersionedPayload
from agentworks.env.entry import SecretEnvEntry
from agentworks.errors import StateError
from agentworks.execution.oplog import OperationLogFile as _RealOperationLogFile
from agentworks.feature_setup.model import FeatureRecord, FeatureSetupState
from agentworks.feature_setup.state import read_feature_setup, write_feature_setup
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.readiness import evaluate_setup
from agentworks.harness_setup.state import read_native_setup
from agentworks.owner_setup.lifecycle import prepare_agent_setup, prepare_vm_setup, prepare_workspace_setup
from agentworks.owner_setup.outcomes import SetupFailure
from agentworks.sessions.manager import _env
from agentworks.vms.admin import AdminConfig
from agentworks.vms.templates import resolve_from_dict as resolve_vm
from agentworks.workspaces.realize import realize_workspace
from agentworks.workspaces.templates import ResolvedTemplate
from tests.capabilities.test_feature_setup_lifecycle import (
    _SHELL,
    _features,
    harness_calls,
    parent,
    registry,
)
from tests.capabilities.test_feature_setup_lifecycle import (
    _env as _authored,
)
from tests.capabilities.test_native_setup_lifecycle import native, vm
from tests.declared_files._apply_support import no_files
from tests.feature_fixtures import DoubleFeature, doubles
from tests.nested_locks_support import holding_vm

__all__ = ["doubles", "harness_calls", "native", "parent", "registry", "vm"]

pytestmark = pytest.mark.usefixtures("vm_access_recorder", "doubles")


def _emitting(component: str, feature: str = "double", **env: str | SecretEnvEntry) -> FeatureRecord:
    return FeatureRecord(component=component, feature=feature, config={}, complete=True, emitted_env=env)  # type: ignore[arg-type]


def _write(db: Any, kind: str, name: str, *records: FeatureRecord) -> None:
    write_feature_setup(db, kind, name, FeatureSetupState(records=records), operation="fixture")  # type: ignore[arg-type]


def _environments() -> list[tuple[str, dict[str, str]]]:
    return [(item.feature, dict(cast("Any", item.invocation).environment)) for item in DoubleFeature.observed]


@pytest.mark.parametrize("kind", ["agent", "workspace"])
def test_a_fresh_owner_composes_the_vms_emission_and_its_own_and_reads_as_current(
    db, registry, vm, native, parent, harness_calls, monkeypatch, kind
):
    name = "agent" if kind == "agent" else "project"
    _write(db, "vm", vm.name, _emitting("vm", FROM_VM="vm", VM_ONLY="emitted", OWNER_ONLY="emitted-on-vm"))
    features = _features(double={"emit_env": {"FROM_OWNER": "owner", "VM_ONLY": "inner"}}, second={})
    authored = _authored(OWNER_ONLY="owner")
    failures: list[SetupFailure] = []
    with holding_vm(db, vm.name, new_workspace=name if kind == "workspace" else None) as held:
        if kind == "agent":
            plan = prepare_agent_setup(
                db,
                registry,
                vm=vm,
                name=name,
                template=ResolvedAgentTemplate("default", env=authored, features=features, harness_integrations=_SHELL),
            )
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
                setup_values={"vm-secret": "vm-private"},
                declared_files=no_files("agent"),
                held=held,
            )
        else:
            plan = prepare_workspace_setup(
                db,
                registry,
                vm=vm,
                name=name,
                template=ResolvedTemplate("default", env=authored, features=features, harness_integrations=_SHELL),
                root="/work/project",
            )
            realize_workspace(
                db,
                MagicMock(paths=MagicMock(vm_workspaces="/srv/workspaces")),
                registry,
                setup_failures=failures,
                name=name,
                vm=vm,
                template=ResolvedTemplate("default"),
                setup_plan=plan,
                setup_values={"vm-secret": "vm-private"},
                declared_files=no_files("workspace"),
                held=held,
            )
    assert failures == [] and plan is not None and plan.harness is not None

    (_, first), (_, second), (_, harness) = _environments()
    # The VM's emission reaches every operation; the VM's authored entry beats its own emission.
    for environment in (first, second, harness):
        assert environment["FROM_VM"] == "vm"
        assert environment["OWNER_ONLY"] == "owner"
    assert first["VM_ONLY"] == "system" and "FROM_OWNER" not in first
    # What the first feature emitted reaches the features after it and the harness integration,
    # and as an inner scope it replaces the VM's authored entry.
    for environment in (second, harness):
        assert environment["FROM_OWNER"] == "owner" and environment["VM_ONLY"] == "inner"

    # The buffered emission committed with the owner row.
    assert read_feature_setup(db, kind, name).emitted_env(kind) == {"FROM_OWNER": "owner", "VM_ONLY": "inner"}  # type: ignore[arg-type]

    # Emission is not a declaration: the owner's evidence is current, and stays so when the VM's emission changes.
    (record,) = read_native_setup(db, kind, name).records
    monkeypatch.setattr("agentworks.harness_setup.readiness.destination_id", lambda *a, **k: record.destination_id)

    def status() -> str:
        return evaluate_setup(db, plan.harness, "shell", vm=vm, access=Mock(), remediation="repair").status

    assert status() == "current"
    _write(db, "vm", vm.name, _emitting("vm", FROM_VM=SecretEnvEntry(secret="handed-on")))
    assert status() == "current"


def test_vm_initialization_hands_the_vm_facets_emission_to_the_admin_in_the_same_run(
    db, registry, vm, native, monkeypatch, harness_calls, vm_access_recorder
):
    from agentworks.debian import DebianRelease
    from agentworks.vms.initializer.driver import VMInitializationOperation, run_initialization
    from agentworks.vms.initializer.ssh_keys import AuthorizedKeysUnproven

    template = resolve_vm({})
    template.features = _features(double={"emit_env": {"FROM_VM": "vm"}})
    template.harness_integrations = _SHELL
    admin = AdminConfig(features=_features(double={"emit_env": {"FROM_ADMIN": "admin"}}), harness_integrations=_SHELL)
    plans = prepare_vm_setup(db, registry, name=vm.name, template=template, admin=admin)
    core = Mock(return_value=AuthorizedKeysUnproven())
    monkeypatch.setattr("agentworks.vms.initializer.driver._phase_b_setup", core)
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
    assert failures == []

    (_, vm_feature), (_, vm_harness), (_, admin_feature), (_, admin_harness) = _environments()
    assert "FROM_VM" not in vm_feature and "FROM_ADMIN" not in vm_feature
    assert vm_harness["FROM_VM"] == "vm" and "FROM_ADMIN" not in vm_harness
    assert admin_feature["FROM_VM"] == "vm" and "FROM_ADMIN" not in admin_feature
    assert (admin_harness["FROM_VM"], admin_harness["FROM_ADMIN"]) == ("vm", "admin")
    state = read_feature_setup(db, "vm", vm.name)
    assert (state.emitted_env("vm"), state.emitted_env("admin")) == ({"FROM_VM": "vm"}, {"FROM_ADMIN": "admin"})


def _session_templates(monkeypatch: pytest.MonkeyPatch, *, session: Any, vm: Any = None) -> Any:
    """Every live template a session's env chain reads: the VM's authors ``vm``, the others nothing."""
    for module, env in (("vms", vm or {}), ("vms.admin", {}), ("workspaces", {}), ("agents", {})):
        path = f"agentworks.{module}_templates" if module == "vms.admin" else f"agentworks.{module}.templates"
        monkeypatch.setattr(f"{path}.resolve_live_template", lambda *a, env=env, **k: Mock(env=env))
    monkeypatch.setattr("agentworks.declared_files.inspection.warn_if_pending", lambda *a, **k: None)
    monkeypatch.setattr("agentworks.declared_files.inspection.warn_if_workspace_pending", lambda *a, **k: None)
    return Mock(env=session)


@pytest.mark.parametrize("mode", [SessionMode.AGENT, SessionMode.ADMIN])
def test_a_session_launched_afterwards_receives_each_live_owners_emission(db, vm, monkeypatch, mode):
    db.insert_agent("agent", vm.name, "agt-agent")
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES ('project', ?, '/w', 'ws')",
        (vm.name,),
    )
    db._conn.commit()
    workspace = db.get_workspace("project")
    _write(db, "vm", vm.name, _emitting("vm", FROM_VM="vm"), _emitting("admin", WHO="admin"))
    _write(db, "workspace", "project", _emitting("workspace", FROM_WORKSPACE="workspace"))
    _write(db, "agent", "agent", _emitting("agent", WHO="agent"))
    for_agent = mode == SessionMode.AGENT
    session_template = _session_templates(monkeypatch, session=_authored(FROM_WORKSPACE="session"))
    monkeypatch.setattr("agentworks.vms.sites.site_platform_name", lambda *a: "fixture")

    env = _env._resolve_session_env(
        Mock(),
        values={},
        db=db,
        vm=vm,
        ws=workspace,
        session_name="s1",
        session_template=session_template,
        mode=mode,
        agent_name="agent" if for_agent else None,
        linux_user="agt-agent" if for_agent else vm.admin_username,
    )
    assert env["FROM_VM"] == "vm"
    assert env["WHO"] == ("agent" if for_agent else "admin")
    # The session's own authored entry beats any emission.
    assert env["FROM_WORKSPACE"] == "session"


def test_session_evidence_is_built_from_authored_env_whatever_its_ancestors_emit(db, vm, monkeypatch):
    db.insert_agent("agent", vm.name, "agt-agent")
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES ('project', ?, '/w', 'ws')",
        (vm.name,),
    )
    db._conn.commit()
    workspace = db.get_workspace("project")
    session_template = _session_templates(
        monkeypatch, vm=_authored(NAME="authored-on-vm"), session=_authored(OWN="session")
    )
    monkeypatch.setattr("agentworks.vms.sites.site_platform_name", lambda *a: "fixture")
    common: dict[str, Any] = {
        "db": db,
        "vm": vm,
        "ws": workspace,
        "session_name": "s1",
        "session_template": session_template,
        "mode": SessionMode.AGENT,
        "agent_name": "agent",
    }

    def observed() -> tuple[Any, str]:
        """The declaration a session's setup record would hold, and the value its launch would receive."""
        target = _env._session_secret_target(Mock(), **common)
        inputs = SetupInputs("session", "s1", "session", _SHELL, target)
        launched = _env._resolve_session_env(Mock(), values={"handed-on": "value"}, linux_user="agt-agent", **common)
        return inputs.declaration("shell", _SHELL["shell"]), launched["NAME"]

    before, value_before = observed()
    _write(db, "agent", "agent", _emitting("agent", NAME="emitted", NEW=SecretEnvEntry(secret="handed-on")))
    after, value_after = observed()
    # The launch env moved with the emission; the evidence a session is judged stale by did not.
    assert (value_before, value_after) == ("authored-on-vm", "emitted")
    assert before == after


@pytest.mark.parametrize("kind", ["agent", "workspace"])
@pytest.mark.parametrize("payload", [VersionedPayload(99, {"records": []}), VersionedPayload(2, {"records": 7})])
@pytest.mark.parametrize("activations", [{}, {"double": {}}], ids=["no-setup", "with-setup"])
def test_preparation_refuses_a_vm_record_it_cannot_read_before_the_owner_is_created(
    db, registry, vm, parent, kind, payload, activations
):
    db.instance_state.replace_applied_slices("vm", vm.name, "fixture", {AppliedStateKey.FEATURE_SETUP: payload})
    features = _features(**activations)
    with pytest.raises(StateError) as refused:
        if kind == "agent":
            prepare_agent_setup(
                db, registry, vm=vm, name="agent", template=ResolvedAgentTemplate("default", features=features)
            )
        else:
            prepare_workspace_setup(
                db, registry, vm=vm, name="project", template=ResolvedTemplate("default", features=features)
            )
    assert (refused.value.entity_kind, refused.value.entity_name) == ("vm", vm.name)


def test_retiring_an_activation_removes_its_env_at_the_next_owning_operation(db, registry, vm, native, parent):
    from agentworks.env.scopes import emitted_env
    from agentworks.owner_setup.lifecycle import apply_agent_setup

    db.insert_agent("agent", vm.name, "agt-agent")

    def reinit(features: dict[str, Any]) -> None:
        plan = prepare_agent_setup(
            db, registry, vm=vm, name="agent", template=ResolvedAgentTemplate("default", features=features)
        )
        assert plan is not None
        with holding_vm(db, vm.name) as held:
            apply_agent_setup(
                db,
                MagicMock(),
                registry,
                plan=plan,
                vm=vm,
                username="agt-agent",
                values={"vm-secret": "vm-private"},
                logger=Mock(redactions=()),
                held=held,
                operation="agent-reinit",
                failures=[],
            )

    reinit(_features(double={"emit_env": {"NAME": "value"}}))
    assert emitted_env(db, vm=vm.name, agent="agent").user == {"NAME": "value"}
    reinit({})
    assert emitted_env(db, vm=vm.name, agent="agent").user == {}
