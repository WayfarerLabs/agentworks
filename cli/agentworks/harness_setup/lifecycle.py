"""Owning-lifecycle composition of native setup inputs and invocations.

Prepare before the command's single secret-resolution boundary. Execute only
with those prepared inputs and values, under the core mutation's held lock set.
Install commands run without this setup environment.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Protocol

import agentworks.execution as execution
from agentworks.artifacts.state import capture_owner, read_captures
from agentworks.capabilities.harness_integration.setup import (
    SetupInvocation,
    UserSetupInvocation,
    VMSetupInvocation,
    WorkspaceSetupInvocation,
)
from agentworks.env import ResourceContext
from agentworks.errors import StateError
from agentworks.execution.access import Admin, Agent
from agentworks.harness_setup.dispatch import run_setup
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.outcomes import Redactor
from agentworks.harness_setup.state import read_native_setup
from agentworks.linux_users import managed_home
from agentworks.package_sources import PackageCapture
from agentworks.secrets.orchestration import SecretTarget
from agentworks.vms.sites import site_platform_name

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.artifacts.declarations import ArtifactsConfig
    from agentworks.config import Config
    from agentworks.db import Database, VMRow
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.applied import EnvScopes
    from agentworks.execution.files import Files
    from agentworks.execution.requests import RunRequest
    from agentworks.execution.results import Result
    from agentworks.harness_setup.model import NativeSetupState, SetupComponent
    from agentworks.harness_setup.outcomes import SetupFailure
    from agentworks.native_locks import NativeLockSet
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig
    from agentworks.vms.admin import AdminConfig
    from agentworks.vms.templates import ResolvedVMTemplate
    from agentworks.workspaces.templates import ResolvedTemplate


class SetupLog(Protocol):
    """What native setup reads of the owning operation's log (``OperationLogFile`` satisfies it)."""

    @property
    def redactions(self) -> tuple[str, ...]: ...

    def warning(self, msg: str) -> None: ...

    def record(self, request: RunRequest, result: Result) -> None: ...


def _needed(
    db: Database,
    kind: InstanceKind,
    name: str,
    component: SetupComponent,
    activations: Mapping[str, CapabilityConfig],
    artifacts: ArtifactsConfig,
) -> bool:
    return (
        bool(activations)
        or bool(artifacts)
        or component in read_captures(db, kind, name)
        or any(item.component == component for item in read_native_setup(db, kind, name).records)
    )


def needs_setup(
    db: Database,
    kind: Literal["agent", "workspace"],
    name: str,
    template: ResolvedAgentTemplate | ResolvedTemplate,
) -> bool:
    """Whether applying ``template`` to this agent or workspace runs setup, which composes the VM's ``env``.

    A caller asks before it reads the VM's scope, so an owner without setup
    can be applied over a VM whose ``env`` cannot be read.
    """
    return _needed(db, kind, name, kind, template.harness_integrations, template.artifacts)


def require_prepared_setup(
    db: Database,
    kind: InstanceKind,
    name: str,
    components: tuple[SetupComponent, ...],
    inputs: tuple[SetupInputs, ...],
) -> None:
    """Under the held lock set, refuse applied-state records added after an unused plan.

    Active plans can read newer prior claims in dispatch. A previously skipped
    component has no prepared env, so it must retry at the eager boundary.
    """
    prepared = {item.component for item in inputs}
    if any(
        record.component in components and record.component not in prepared
        for record in read_native_setup(db, kind, name).records
    ):
        raise StateError(
            "native setup changed while this operation was preparing",
            entity_kind=kind,
            entity_name=name,
            hint="Retry the operation to prepare its current setup inputs.",
        )


def prepare_vm_setup(
    db: Database, registry: Registry, *, name: str, template: ResolvedVMTemplate, admin: AdminConfig
) -> tuple[SetupInputs, ...]:
    """Capture VM and actual-admin inputs at one revision, retaining separate owners."""
    result = []
    with PackageCapture() as operation:
        if _needed(db, "vm", name, "vm", template.harness_integrations, template.artifacts):
            result.append(
                SetupInputs(
                    "vm",
                    name,
                    "vm",
                    template.harness_integrations,
                    SecretTarget(vm=template.env),
                    template.artifacts,
                    capture_owner(registry, "vm", name, "vm", template.artifacts, operation=operation),
                )
            )
        if _needed(db, "vm", name, "admin", admin.active_harness_integrations, admin.artifacts):
            result.append(
                SetupInputs(
                    "vm",
                    name,
                    "admin",
                    admin.active_harness_integrations,
                    SecretTarget(vm=template.env, admin=admin.env),
                    admin.artifacts,
                    capture_owner(registry, "vm", name, "admin", admin.artifacts, operation=operation),
                )
            )
    from agentworks.interpolation import context_values

    row = db.get_vm(name)
    values = context_values(vm_name=name, user=row.admin_username if row else admin.username)
    for inputs in result:
        inputs.environment_target.validate_context(values)
    return tuple(result)


def prepare_agent_setup(
    db: Database, registry: Registry, *, vm: VMRow, name: str, template: ResolvedAgentTemplate, scopes: EnvScopes | None
) -> SetupInputs | None:
    """Prepare this agent's VM + user chain, without admin or workspace env.

    Warns when the VM, whose applied ``env`` this setup takes, has declared
    changes it has not applied.

    ``scopes`` holds the VM's applied table and the one the agent is
    applying, or is ``None`` when it needs no setup (:func:`needs_setup`).
    The caller reads both with the layers it re-checks, since the artifact
    capture here is too slow to hold a snapshot over.
    """
    if scopes is None:
        return None
    from agentworks.pending_changes import warn_if_pending

    warn_if_pending(db, registry, vm)
    inputs = SetupInputs(
        "agent",
        name,
        "agent",
        template.harness_integrations,
        scopes.target(),
        template.artifacts,
        capture_owner(registry, "agent", name, "agent", template.artifacts),
    )
    from agentworks.agents.manager import derive_linux_user
    from agentworks.interpolation import context_values

    row = db.get_agent(name)
    inputs.environment_target.validate_context(
        context_values(
            vm_name=vm.name,
            user=row.linux_user if row else derive_linux_user(name),
            agent_name=name,
        )
    )
    return inputs


def prepare_workspace_setup(
    db: Database,
    registry: Registry,
    *,
    vm: VMRow,
    name: str,
    template: ResolvedTemplate,
    scopes: EnvScopes | None,
    root: str | None = None,
) -> SetupInputs | None:
    """Prepare this project's VM + workspace chain, without either user env.

    Warns as :func:`prepare_agent_setup` does.

    ``scopes`` holds the VM's applied table and the one the workspace is
    applying, read as :func:`prepare_agent_setup`'s are.
    """
    if scopes is None:
        return None
    from agentworks.pending_changes import warn_if_pending

    warn_if_pending(db, registry, vm)
    inputs = SetupInputs(
        "workspace",
        name,
        "workspace",
        template.harness_integrations,
        scopes.target(),
        template.artifacts,
        capture_owner(registry, "workspace", name, "workspace", template.artifacts),
    )
    from agentworks.interpolation import context_values

    inputs.environment_target.validate_context(
        context_values(
            vm_name=vm.name,
            user=vm.admin_username,
            workspace_name=name,
            workspace_dir=root,
        )
    )
    return inputs


def apply_vm_setup(
    db: Database,
    files: Files,
    registry: Registry,
    *,
    inputs: tuple[SetupInputs, ...],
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
    access = files.access
    for item in inputs:
        context = ResourceContext(
            vm_name=vm.name, platform=site_platform_name(vm.site, registry), site=vm.site, user=vm.admin_username
        )
        environment = item.environment(values, context)
        if item.component == "vm":
            invocation: SetupInvocation = VMSetupInvocation(
                vm=vm,
                access=access,
                files=files,
                environment=environment,
                secrets=values,
                redactor=Redactor(logger.redactions),
                prior=None,
                checkpoint=lambda claims: None,
                reserved=reserved,
            )
        else:
            invocation = UserSetupInvocation(
                vm=vm,
                access=access,
                files=files,
                environment=environment,
                secrets=values,
                redactor=Redactor(logger.redactions),
                prior=None,
                checkpoint=lambda claims: None,
                reserved=reserved,
                username=vm.admin_username,
                home=managed_home(vm.admin_username),
            )
        run_setup(
            db,
            registry,
            item,
            invocation,
            operation=operation,
            failures=failures,
            held=held,
            log_warning=logger.warning,
        )


def apply_agent_setup(
    db: Database,
    config: Config,
    registry: Registry,
    *,
    inputs: SetupInputs,
    vm: VMRow,
    username: str,
    values: Mapping[str, str],
    logger: SetupLog,
    held: NativeLockSet,
    operation: str,
    failures: list[SetupFailure],
    buffered: bool = False,
    reserved: frozenset[str] = frozenset(),
) -> NativeSetupState:
    """Execute as the actual agent, after core establishes its SSH access.

    ``reserved`` holds the absolute paths of the agent's declared files,
    which setup leaves to the files step.
    """
    context = ResourceContext(
        vm_name=vm.name,
        platform=site_platform_name(vm.site, registry),
        site=vm.site,
        user=username,
        agent_name=inputs.name,
    )
    environment = inputs.environment(values, context)
    access = execution.vm_access(vm, config, Agent(inputs.name, username), log=logger.record)
    invocation = UserSetupInvocation(
        vm=vm,
        access=access,
        files=access.files(),
        environment=environment,
        secrets=values,
        redactor=Redactor(logger.redactions),
        prior=None,
        checkpoint=lambda claims: None,
        reserved=reserved,
        username=username,
        home=managed_home(username),
    )
    return run_setup(
        db,
        registry,
        inputs,
        invocation,
        operation=operation,
        failures=failures,
        buffered=buffered,
        held=held,
        log_warning=logger.warning,
    )


def apply_workspace_setup(
    db: Database,
    config: Config,
    registry: Registry,
    *,
    inputs: SetupInputs,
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
) -> NativeSetupState:
    """Execute project setup as admin before publishing the new workspace row.

    ``reserved`` holds the absolute paths of the workspace's declared files,
    which setup leaves to the files step.
    """
    context = ResourceContext(
        vm_name=vm.name,
        platform=site_platform_name(vm.site, registry),
        site=vm.site,
        user=vm.admin_username,
        workspace_name=inputs.name,
        workspace_dir=root,
    )
    environment = inputs.environment(values, context)
    access = execution.vm_access(vm, config, Admin(), log=logger.record)
    invocation = WorkspaceSetupInvocation(
        vm=vm,
        access=access,
        files=access.files(),
        environment=environment,
        secrets=values,
        redactor=Redactor(logger.redactions),
        prior=None,
        checkpoint=lambda claims: None,
        reserved=reserved,
        workspace_name=inputs.name,
        root=root,
        linux_group=linux_group,
    )
    return run_setup(
        db,
        registry,
        inputs,
        invocation,
        operation=operation,
        failures=failures,
        buffered=buffered,
        held=held,
        log_warning=logger.warning,
    )
