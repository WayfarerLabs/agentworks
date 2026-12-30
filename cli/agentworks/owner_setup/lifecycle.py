"""Owning-lifecycle composition of an owner's setup: its features, then its harness integrations.

Prepare before the command's single secret-resolution boundary. Execute only
with that prepared plan and those values, under the core mutation's held lock
set. Install commands run without this setup environment.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, Protocol, TypedDict

import agentworks.execution as execution
from agentworks.artifacts.state import capture_owner, read_captures
from agentworks.capabilities.feature.setup import (
    FeatureInvocation,
    UserFeatureInvocation,
    VMFeatureInvocation,
    WorkspaceFeatureInvocation,
)
from agentworks.capabilities.harness_integration.setup import (
    SetupInvocation,
    UserSetupInvocation,
    VMSetupInvocation,
    WorkspaceSetupInvocation,
)
from agentworks.env import ResourceContext
from agentworks.env.merge import EmittedEnv
from agentworks.errors import StateError
from agentworks.execution.access import Admin, Agent
from agentworks.feature_setup.dispatch import run_feature_setup
from agentworks.feature_setup.hints import capture_with_emitted_hints
from agentworks.feature_setup.inputs import FeatureInputs
from agentworks.feature_setup.model import EMITTED_SCOPE, FeatureSetupState
from agentworks.feature_setup.scope_files import scope_files_changed
from agentworks.feature_setup.state import read_feature_setup, write_feature_setup
from agentworks.harness_setup.dispatch import run_setup
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.state import read_native_setup, write_native_setup
from agentworks.linux_users import managed_home
from agentworks.owner_setup.outcomes import AppliedSetup, Redactor
from agentworks.owner_setup.scope_env import setup_environment_target
from agentworks.package_sources import PackageCapture
from agentworks.secrets.orchestration import SecretTarget, require_targets_resolved
from agentworks.vms.sites import site_platform_name

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.artifacts.declarations import ArtifactsConfig
    from agentworks.config import Config
    from agentworks.db import Database, VMRow
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.applied import EnvScopes
    from agentworks.execution.access import VMAccess
    from agentworks.execution.files import Files
    from agentworks.execution.requests import RunRequest
    from agentworks.execution.results import Result
    from agentworks.feature_setup.model import FeatureComponent, FeatureRecord
    from agentworks.native_locks import NativeLockSet
    from agentworks.owner_setup.outcomes import SetupFailure
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig
    from agentworks.secrets.base import SecretDecl
    from agentworks.secrets.resolver import Resolver
    from agentworks.vms.admin import AdminConfig
    from agentworks.vms.templates import ResolvedVMTemplate
    from agentworks.workspaces.templates import ResolvedTemplate


class SetupLog(Protocol):
    """What setup reads of the owning operation's log (``OperationLogFile`` satisfies it)."""

    @property
    def redactions(self) -> tuple[str, ...]: ...

    def warning(self, msg: str) -> None: ...

    def record(self, request: RunRequest, result: Result) -> None: ...


@dataclass(frozen=True)
class OwnerSetupPlan:
    """What one owner component's setup runs, prepared before the secret boundary.

    A part is absent when its engine has nothing to do for the component:
    no activation, no declared artifact and no prior record. A component
    with a feature part always has a harness part, whose capture the
    features' emitted hints join.

    ``scopes`` is what an agent's or a workspace's parts were prepared from:
    the VM's applied env, with what the VM's features had emitted, and the
    table the owner is applying. A VM's own plans have none.
    """

    kind: InstanceKind
    name: str
    component: FeatureComponent
    features: FeatureInputs | None
    harness: SetupInputs | None
    scopes: EnvScopes | None = None

    def secret_declarations(self, registry: Registry) -> tuple[SecretDecl, ...]:
        """Validate both parts' authored inputs and collect their source-free footprint, each secret once."""
        found = (
            *(() if self.features is None else self.features.secret_declarations(registry)),
            *(() if self.harness is None else self.harness.secret_declarations(registry)),
        )
        by_name: dict[str, SecretDecl] = {}
        for decl in found:
            by_name.setdefault(decl.name, decl)
        return tuple(by_name.values())

    def register(self, resolver: Resolver, registry: Registry) -> None:
        """Join the operation's eager resolution before mutation or log creation."""
        resolver.register(self.secret_declarations(registry))

    def declared(self) -> OwnerSetupPlan:
        """This plan without its ancestors' emission, for comparing what the operator declared.

        Emission is no declaration, and setup composes with what the records
        hold when it runs (:func:`require_setup_secrets_resolved`).
        """

        def authored(target: SecretTarget) -> SecretTarget:
            return replace(target, handed_on=())

        return replace(
            self,
            features=None if self.features is None else replace(self.features, target=authored(self.features.target)),
            harness=None if self.harness is None else replace(self.harness, target=authored(self.harness.target)),
            scopes=None,
        )

    def validate_context(self, registry: Registry, values: Mapping[str, str]) -> None:
        """Check every authored plaintext env this plan renders before any secret resolves."""
        if self.features is not None:
            self.features.validate_context(registry, values)
        if self.harness is not None:
            self.harness.environment_target.validate_context(values)


def _parts(
    db: Database,
    kind: InstanceKind,
    name: str,
    component: FeatureComponent,
    *,
    features: Mapping[str, CapabilityConfig],
    harness_integrations: Mapping[str, CapabilityConfig],
    artifacts: ArtifactsConfig,
) -> tuple[bool, bool]:
    """Whether the feature engine, and whether the harness engine, has work for one component."""
    with_features = bool(features) or bool(read_feature_setup(db, kind, name).of(component))
    # An owner with features has a capture even with nothing else to set up: a hint its
    # features emit joins that capture and is routed from it.
    with_harness = (
        with_features
        or bool(harness_integrations)
        or bool(artifacts)
        or component in read_captures(db, kind, name)
        or any(item.component == component for item in read_native_setup(db, kind, name).records)
    )
    return with_features, with_harness


def needs_setup(
    db: Database, kind: Literal["agent", "workspace"], name: str, template: ResolvedAgentTemplate | ResolvedTemplate
) -> bool:
    """Whether applying ``template`` to this agent or workspace runs setup, which composes the VM's ``env``.

    A caller asks before it reads the VM's scope, so an owner without setup
    can be applied over a VM whose ``env`` cannot be read.
    """
    return any(
        _parts(
            db,
            kind,
            name,
            kind,
            features=template.features,
            harness_integrations=template.harness_integrations,
            artifacts=template.artifacts,
        )
    )


def _plan(
    db: Database,
    registry: Registry,
    kind: InstanceKind,
    name: str,
    component: FeatureComponent,
    *,
    features: Mapping[str, CapabilityConfig],
    harness_integrations: Mapping[str, CapabilityConfig],
    scope: SecretTarget | EnvScopes,
    artifacts: ArtifactsConfig,
    operation: PackageCapture | None = None,
) -> OwnerSetupPlan | None:
    """Prepare each engine's inputs for one component, or nothing when neither has work."""
    with_features, with_harness = _parts(
        db,
        kind,
        name,
        component,
        features=features,
        harness_integrations=harness_integrations,
        artifacts=artifacts,
    )
    if not with_features and not with_harness:
        return None
    scopes = None if isinstance(scope, SecretTarget) else scope
    target = scope if isinstance(scope, SecretTarget) else scope.collection_target()
    feature_inputs = FeatureInputs(kind, name, component, features, target) if with_features else None
    harness_inputs = None
    if with_harness:
        capture = (
            capture_owner(registry, kind, name, component, artifacts)
            if operation is None
            else capture_owner(registry, kind, name, component, artifacts, operation=operation)
        )
        harness_inputs = SetupInputs(kind, name, component, harness_integrations, target, artifacts, capture)
    return OwnerSetupPlan(kind, name, component, feature_inputs, harness_inputs, scopes)


def require_prepared_setup(
    db: Database,
    kind: InstanceKind,
    name: str,
    components: tuple[FeatureComponent, ...],
    plans: tuple[OwnerSetupPlan, ...],
) -> None:
    """Under the held lock set, refuse applied-state records added after an unused plan.

    A prepared part can read newer prior records in dispatch. A part that was
    skipped has no prepared env, so it must retry at the eager boundary.
    """
    with_features = {plan.component for plan in plans if plan.features is not None}
    with_harness = {plan.component for plan in plans if plan.harness is not None}
    if any(
        record.component in components and record.component not in with_features
        for record in read_feature_setup(db, kind, name).records
    ) or any(
        record.component in components and record.component not in with_harness
        for record in read_native_setup(db, kind, name).records
    ):
        raise StateError(
            "setup changed while this operation was preparing",
            entity_kind=kind,
            entity_name=name,
            hint="Retry the operation to prepare its current setup inputs.",
        )


def require_setup_secrets_resolved(
    db: Database, vm: VMRow, plan: OwnerSetupPlan | None, values: Mapping[str, str]
) -> None:
    """Under the held lock set and before the first change, refuse a plan whose env now needs an unresolved secret.

    For an agent's or a workspace's plan. The VM's record may have been
    rewritten since the plan was prepared, and setup composes with what it
    holds now. The owner's own record does not count: its features replace
    it, and can name only secrets the plan registered. This refreshes only
    the emitted layer; the command's comparison of
    :func:`agentworks.recheck.layer_inputs` guards the authored ones.
    """
    if plan is None:
        return
    assert plan.scopes is not None  # a VM's own plans never come here
    current = plan.scopes.with_current_emission(db, vm=vm.name)
    require_targets_resolved(
        [setup_environment_target(current.collection_target())],
        values,
        entity_kind=plan.kind,
        entity_name=plan.name,
        message=f"setup of {plan.kind} '{plan.name}' now needs a secret this command did not resolve",
    )


def withdraw_outdated_emissions(
    db: Database, registry: Registry, plans: tuple[OwnerSetupPlan, ...], *, operation: str
) -> None:
    """Under the held lock set and before the first change, end each recorded emission the operation will outdate.

    The files step runs before any feature does, so an operation that stops
    in between would otherwise leave a record that emits an identity or a
    path whose file is replaced or gone. A dropped activation's emission
    ends here, and so does that of a feature that keeps scope files under a
    changed config (:func:`scope_files_changed`). The record is incomplete
    until its feature's next init or retirement settles it.
    """
    for plan in plans:
        inputs = plan.features
        if inputs is None:
            continue
        state = read_feature_setup(db, inputs.kind, inputs.name)
        bound = inputs.bind(registry)
        records: list[FeatureRecord] = []
        for record in state.records:
            if record.component == inputs.component:
                feature = bound.get(record.feature)
                if feature is None or scope_files_changed(inputs, feature, record):
                    record = record.model_copy(update={"complete": False, "emitted_env": {}, "emitted_hints": {}})
            records.append(record)
        withdrawn = FeatureSetupState(records=tuple(records))
        if withdrawn != state:
            write_feature_setup(db, inputs.kind, inputs.name, withdrawn, operation=operation)


def read_applied_setup(db: Database, kind: InstanceKind, name: str) -> AppliedSetup:
    """An existing owner's recorded setup, from both engines' slices."""
    return AppliedSetup(read_feature_setup(db, kind, name), read_native_setup(db, kind, name))


def persist_buffered_setup(
    db: Database, plan: OwnerSetupPlan | None, applied: AppliedSetup | None, *, operation: str
) -> None:
    """Write a fresh owner's buffered setup records, in the transaction that inserts its row."""
    from agentworks.artifacts.state import write_capture

    if plan is None or applied is None:
        return
    if applied.features is not None:
        write_feature_setup(db, plan.kind, plan.name, applied.features, operation=operation)
    if applied.harness is not None:
        write_native_setup(db, plan.kind, plan.name, applied.harness, operation=operation)
        if applied.capture is not None:
            write_capture(db, plan.kind, plan.name, plan.component, applied.capture, operation=operation)


def prepare_vm_setup(
    db: Database, registry: Registry, *, name: str, template: ResolvedVMTemplate, admin: AdminConfig
) -> tuple[OwnerSetupPlan, ...]:
    """Capture VM and actual-admin inputs at one revision, retaining separate owners."""
    with PackageCapture() as operation:
        plans = (
            _plan(
                db,
                registry,
                "vm",
                name,
                "vm",
                features=template.features,
                harness_integrations=template.harness_integrations,
                scope=SecretTarget(vm=template.env),
                artifacts=template.artifacts,
                operation=operation,
            ),
            _plan(
                db,
                registry,
                "vm",
                name,
                "admin",
                features=admin.active_features,
                harness_integrations=admin.active_harness_integrations,
                # The VM's recorded emission is not collected: this operation replaces it before the
                # admin's setup reads it, and what it holds then names secrets the VM's plan registers.
                scope=SecretTarget(vm=template.env, admin=admin.env),
                artifacts=admin.artifacts,
                operation=operation,
            ),
        )
    from agentworks.interpolation import context_values

    row = db.get_vm(name)
    values = context_values(vm_name=name, user=row.admin_username if row else admin.username)
    result = tuple(plan for plan in plans if plan is not None)
    for plan in result:
        plan.validate_context(registry, values)
    return result


def prepare_agent_setup(
    db: Database, registry: Registry, *, vm: VMRow, name: str, template: ResolvedAgentTemplate, scopes: EnvScopes | None
) -> OwnerSetupPlan | None:
    """Prepare this agent's VM + user chain, without admin or workspace env.

    Warns when the VM, whose applied ``env`` this setup takes, has declared
    changes it has not applied.

    Its secrets include those the VM's features emitted by name. The agent's
    own record does not count: the operation is about to replace it, so a
    secret it still names must not stop the operation.

    ``scopes`` holds the VM's applied table and the one the agent is
    applying, or is ``None`` when it needs no setup (:func:`needs_setup`).
    The caller reads both with the layers it re-checks, since the artifact
    capture here is too slow to hold a snapshot over.
    """
    from agentworks.pending_changes import warn_if_pending

    # Refuse a VM record this release cannot read before the operation changes the VM, even with
    # no setup to run: nothing this owner runs could compose its env.
    _vm_emitted(db, vm)
    if scopes is None:
        return None
    warn_if_pending(db, registry, vm)
    plan = _plan(
        db,
        registry,
        "agent",
        name,
        "agent",
        features=template.features,
        harness_integrations=template.harness_integrations,
        scope=scopes,
        artifacts=template.artifacts,
    )
    if plan is None:
        return None
    from agentworks.agents.manager import derive_linux_user
    from agentworks.interpolation import context_values

    row = db.get_agent(name)
    plan.validate_context(
        registry,
        context_values(
            vm_name=vm.name,
            user=row.linux_user if row else derive_linux_user(name),
            agent_name=name,
        ),
    )
    return plan


def prepare_workspace_setup(
    db: Database,
    registry: Registry,
    *,
    vm: VMRow,
    name: str,
    template: ResolvedTemplate,
    scopes: EnvScopes | None,
    root: str | None = None,
) -> OwnerSetupPlan | None:
    """Prepare this project's VM + workspace chain, without either user env.

    Warns and collects secrets as :func:`prepare_agent_setup` does, and takes
    ``scopes``, the VM's applied table and the one the workspace is applying,
    as it does.
    """
    from agentworks.pending_changes import warn_if_pending

    # Refuse a VM record this release cannot read before the operation changes the VM, even with
    # no setup to run: nothing this owner runs could compose its env.
    _vm_emitted(db, vm)
    if scopes is None:
        return None
    warn_if_pending(db, registry, vm)
    plan = _plan(
        db,
        registry,
        "workspace",
        name,
        "workspace",
        features=template.features,
        harness_integrations=template.harness_integrations,
        scope=scopes,
        artifacts=template.artifacts,
    )
    if plan is None:
        return None
    from agentworks.interpolation import context_values

    plan.validate_context(
        registry,
        context_values(
            vm_name=vm.name,
            user=vm.admin_username,
            workspace_name=name,
            workspace_dir=root,
        ),
    )
    return plan


class _Execution(TypedDict):
    """What every facet invocation of one component shares, whichever kind runs it."""

    vm: VMRow
    access: VMAccess
    files: Files
    environment: Mapping[str, str]
    redactor: Redactor
    reserved: frozenset[str]


class _UserIdentity(TypedDict):
    username: str
    home: str


class _WorkspaceIdentity(TypedDict):
    workspace_name: str
    root: str
    linux_group: str


def _apply(
    db: Database,
    registry: Registry,
    plan: OwnerSetupPlan,
    *,
    vm: VMRow,
    access: VMAccess,
    files: Files,
    admin_files: Files,
    context: ResourceContext,
    ancestors: EmittedEnv,
    feature: Callable[[_Execution], FeatureInvocation],
    harness: Callable[[_Execution], SetupInvocation],
    values: Mapping[str, str],
    logger: SetupLog,
    held: NativeLockSet,
    operation: str,
    failures: list[SetupFailure],
    buffered: bool,
    reserved: frozenset[str],
) -> AppliedSetup:
    """Run one component's features, then its harness integrations, as one identity.

    ``feature`` and ``harness`` build the facet's invocation of each kind
    from what the two share. A failed feature is collected and does not stop
    the harness integrations: facets are independent.

    ``ancestors`` is the env features emitted at the scopes outside this
    component's. The harness integrations also receive what this
    component's own features emitted, in this run or as their records keep it.

    ``admin_files`` is the VM admin's access, for what a feature's private
    files need created as root; no invocation carries it.

    ``reserved`` holds the absolute paths of the owner's declared files,
    which setup leaves alone.
    """
    redactor = Redactor(logger.redactions)
    feature_state = None
    if plan.features is not None:
        feature_state = run_feature_setup(
            db,
            registry,
            plan.features,
            # The feature engine composes each entry's own environment.
            feature(
                _Execution(vm=vm, access=access, files=files, environment={}, redactor=redactor, reserved=reserved)
            ),
            admin_files=admin_files,
            values=values,
            context=context,
            ancestors=ancestors,
            operation=operation,
            failures=failures,
            buffered=buffered,
            held=held,
            log_warning=logger.warning,
        )
    harness_state = None
    harness_inputs = plan.harness
    if harness_inputs is not None and feature_state is not None and harness_inputs.artifact_snapshot is not None:
        # Hints come from the records as this run left them, so a feature that failed contributes
        # the hint it kept. This capture, not the prepared one, is persisted and routed from.
        extended = capture_with_emitted_hints(
            harness_inputs.artifact_snapshot, feature_state.emitted_hints(plan.component)
        )
        harness_inputs = replace(harness_inputs, artifact_snapshot=extended)
    if harness_inputs is not None:
        # A component without feature inputs has no feature records, so nothing emitted of its own.
        own = {} if feature_state is None else feature_state.emitted_env(plan.component)
        emitted = ancestors.with_scope(EMITTED_SCOPE[plan.component], own)
        harness_state = run_setup(
            db,
            registry,
            harness_inputs,
            # The harness engine narrows ``secrets`` to each entry's own.
            replace(
                harness(
                    _Execution(
                        vm=vm,
                        access=access,
                        files=files,
                        environment=harness_inputs.environment(values, context, emitted),
                        redactor=redactor,
                        reserved=reserved,
                    )
                ),
                secrets=values,
            ),
            operation=operation,
            failures=failures,
            buffered=buffered,
            held=held,
            log_warning=logger.warning,
        )
    return AppliedSetup(
        feature_state, harness_state, None if harness_inputs is None else harness_inputs.artifact_snapshot
    )


def _vm_emitted(db: Database, vm: VMRow) -> EmittedEnv:
    """What the VM's own features emitted, the layer outside every other owner on it."""
    return EmittedEnv(vm=read_feature_setup(db, "vm", vm.name).emitted_env("vm"))


def _vm_feature(shared: _Execution) -> FeatureInvocation:
    return VMFeatureInvocation(**shared)


def _vm_harness(shared: _Execution) -> SetupInvocation:
    return VMSetupInvocation(**shared)


def apply_vm_setup(
    db: Database,
    files: Files,
    registry: Registry,
    *,
    plans: tuple[OwnerSetupPlan, ...],
    vm: VMRow,
    values: Mapping[str, str],
    logger: SetupLog,
    held: NativeLockSet,
    operation: str,
    failures: list[SetupFailure],
    reserved: frozenset[str] = frozenset(),
) -> None:
    """Apply VM then admin setup as the admin, on Phase B's ``files`` and its access.

    ``files`` carries Phase B's bound, so every setup request has the one
    create and reinit give each of their own. ``reserved`` holds the absolute
    paths of the VM's and the admin's declared files, which both setups
    leave to the files step.
    """
    context = ResourceContext(
        vm_name=vm.name, platform=site_platform_name(vm.site, registry), site=vm.site, user=vm.admin_username
    )
    admin = _UserIdentity(username=vm.admin_username, home=managed_home(vm.admin_username))
    for plan in plans:
        for_vm = plan.component == "vm"
        _apply(
            db,
            registry,
            plan,
            vm=vm,
            access=files.access,
            files=files,
            admin_files=files,
            context=context,
            # The admin's VM layer is what the VM facet's features emitted, in this run included.
            ancestors=EmittedEnv() if for_vm else _vm_emitted(db, vm),
            feature=_vm_feature if for_vm else lambda shared: UserFeatureInvocation(**shared, **admin),
            harness=_vm_harness if for_vm else lambda shared: UserSetupInvocation(**shared, **admin),
            values=values,
            logger=logger,
            held=held,
            operation=operation,
            failures=failures,
            buffered=False,
            reserved=reserved,
        )


def apply_agent_setup(
    db: Database,
    config: Config,
    registry: Registry,
    *,
    plan: OwnerSetupPlan,
    vm: VMRow,
    username: str,
    values: Mapping[str, str],
    logger: SetupLog,
    held: NativeLockSet,
    operation: str,
    failures: list[SetupFailure],
    buffered: bool = False,
    reserved: frozenset[str] = frozenset(),
) -> AppliedSetup:
    """Execute as the actual agent, after core establishes its SSH access.

    ``reserved`` holds the absolute paths of the agent's declared files,
    which setup leaves to the files step.
    """
    context = ResourceContext(
        vm_name=vm.name,
        platform=site_platform_name(vm.site, registry),
        site=vm.site,
        user=username,
        agent_name=plan.name,
    )
    access = execution.vm_access(vm, config, Agent(plan.name, username), log=logger.record)
    user = _UserIdentity(username=username, home=managed_home(username))
    return _apply(
        db,
        registry,
        plan,
        vm=vm,
        access=access,
        files=access.files(),
        admin_files=execution.vm_access(vm, config, Admin(), log=logger.record).files(),
        context=context,
        ancestors=_vm_emitted(db, vm),
        feature=lambda shared: UserFeatureInvocation(**shared, **user),
        harness=lambda shared: UserSetupInvocation(**shared, **user),
        values=values,
        logger=logger,
        held=held,
        reserved=reserved,
        operation=operation,
        failures=failures,
        buffered=buffered,
    )


def apply_workspace_setup(
    db: Database,
    config: Config,
    registry: Registry,
    *,
    plan: OwnerSetupPlan,
    vm: VMRow,
    root: str,
    linux_group: str,
    values: Mapping[str, str],
    logger: SetupLog,
    held: NativeLockSet,
    operation: str,
    failures: list[SetupFailure],
    buffered: bool = True,
    reserved: frozenset[str] = frozenset(),
) -> AppliedSetup:
    """Execute project setup as admin before publishing the new workspace row.

    ``reserved`` holds the absolute paths of the workspace's declared files,
    which setup leaves to the files step.
    """
    context = ResourceContext(
        vm_name=vm.name,
        platform=site_platform_name(vm.site, registry),
        site=vm.site,
        user=vm.admin_username,
        workspace_name=plan.name,
        workspace_dir=root,
    )
    access = execution.vm_access(vm, config, Admin(), log=logger.record)
    files = access.files()
    workspace = _WorkspaceIdentity(workspace_name=plan.name, root=root, linux_group=linux_group)
    return _apply(
        db,
        registry,
        plan,
        vm=vm,
        access=access,
        files=files,
        admin_files=files,
        context=context,
        ancestors=_vm_emitted(db, vm),
        feature=lambda shared: WorkspaceFeatureInvocation(**shared, **workspace),
        harness=lambda shared: WorkspaceSetupInvocation(**shared, **workspace),
        values=values,
        logger=logger,
        held=held,
        reserved=reserved,
        operation=operation,
        failures=failures,
        buffered=buffered,
    )
