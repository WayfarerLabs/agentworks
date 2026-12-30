"""Read-only session launch and stop preparation for runtime composition."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import agentworks.sessions.manager as _mgr
from agentworks.capabilities.harness_integration import HarnessLaunchIntent
from agentworks.db import DesiredRuntimeState, SessionMode, SessionRuntimeSnapshot, SessionStatus
from agentworks.errors import BrokenStateError, NotFoundError, StateConflictError, StateError

from ._runtime_observation import (
    can_checkpoint_session,
    checkpoint_session_identity,
    require_unaddressed_session_absence,
)
from ._runtime_observation import observe_session_runtime as observe_session_runtime
from ._tmux_server import resolve_session_tmux_server

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.agents.nodes import LiveAgentNode
    from agentworks.capabilities.base import OperationScope
    from agentworks.config import Config
    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.env.applied import EnvScopes
    from agentworks.execution.access import VMAccess
    from agentworks.orchestration.node import Node
    from agentworks.resources import Registry
    from agentworks.secrets import SecretTarget
    from agentworks.sessions.nodes import LiveSessionNode
    from agentworks.sessions.templates import ResolvedSessionTemplate
    from agentworks.vms.initializer.phase_a import OperationLog
    from agentworks.vms.nodes import LiveVMNode
    from agentworks.workspaces.nodes import LiveWorkspaceNode


@dataclass(frozen=True, kw_only=True)
class SessionLaunchDefinition:
    """Local launch identity, graph, and policy; no resolved credentials."""

    db: Database
    config: Config
    registry: Registry
    session: SessionRow
    workspace: WorkspaceRow
    vm: VMRow
    agent: AgentRow | None
    template: ResolvedSessionTemplate
    vm_node: LiveVMNode
    workspace_node: LiveWorkspaceNode
    agent_node: LiveAgentNode | None
    session_node: LiveSessionNode
    nodes: tuple[Node, ...]
    scope: OperationScope
    env_scopes: EnvScopes
    """What the launch composes, validates and records: its ancestors' applied env and the session's planned table.

    What features emitted joins only once a launch is known to be needed
    (:func:`prepare_session_launch`).
    """
    replace_running: bool
    running_restart_authorized: bool
    force: bool
    intent: HarnessLaunchIntent
    inputs: tuple[object, ...]
    """What the definition was built from besides its session and VM rows: see :func:`launch_inputs`."""

    @property
    def env_target(self) -> SecretTarget:
        """The launch's declared env chain, for validating it and recording what the launch declares."""
        return self.env_scopes.target(label=f"session={self.session.name}")


def launch_inputs(
    db: Database, session: SessionRow, vm: VMRow | None, workspace: WorkspaceRow | None, agent: AgentRow | None
) -> tuple[object, ...]:
    """The rows and layers a launch composes from, beyond the session and VM rows its family compares.

    The session's template binding, its workspace's placement, its agent's
    account, and the layers of its VM, workspace and agent
    (:func:`agentworks.recheck.layer_inputs`). A runtime family builds its
    launch definitions before its final set, so it compares these again
    under the set (step (g)) and launches only from rows that still match.
    """
    from agentworks.recheck import agent_fields, layer_inputs, workspace_fields

    return (
        session.template,
        workspace_fields(workspace),
        agent_fields(agent),
        layer_inputs(db, vm, workspace, agent),
    )


def require_launch_inputs_unchanged(definition: SessionLaunchDefinition) -> None:
    """Under the final set: refuse a definition whose workspace, agent or layers changed since it was built."""
    from agentworks.recheck import require_unchanged

    db, session = definition.db, definition.session
    workspace = db.get_workspace(session.workspace_name)
    vm = None if workspace is None else db.get_vm(workspace.vm_name)
    agent = None if session.agent_name is None else db.get_agent(session.agent_name)
    require_unchanged("session", session.name, definition.inputs, launch_inputs(db, session, vm, workspace, agent))


@dataclass(frozen=True, kw_only=True)
class PreparedSessionLaunch:
    """One eligible workload with its own SESSION scope and its owner's access.

    Both accesses keep no log: preparation precedes secret resolution, and
    the launch opens its own log once the redactions are known.
    """

    definition: SessionLaunchDefinition
    admin_access: VMAccess
    session_access: VMAccess
    observed_status: SessionStatus
    legacy: bool
    recovered_startup: bool
    noop: bool
    checkpoint_only: bool = False

    @property
    def secret_targets(self) -> tuple[SecretTarget, ...]:
        """The launch's env chain with what its ancestors' features emitted, for collecting the secrets it needs."""
        if not self.requires_launch:
            return ()
        return (self.definition.env_scopes.collection_target(label=f"session={self.definition.session.name}"),)

    @property
    def requires_launch(self) -> bool:
        return (
            not self.noop
            and not self.checkpoint_only
            and not (self.recovered_startup and not self.definition.replace_running)
        )

    @property
    def secret_nodes(self) -> tuple[Node, ...]:
        return self.definition.nodes if self.requires_launch else ()


@dataclass(frozen=True, kw_only=True)
class PreparedSessionStop:
    """Exact observed teardown authority, without workload secret requirements."""

    db: Database
    config: Config
    session: SessionRow
    workspace: WorkspaceRow
    vm: VMRow
    admin_access: VMAccess | None
    session_access: VMAccess | None
    observed_status: SessionStatus
    parent_off: bool
    force: bool
    checkpoint_only: bool = False


def prepare_session_definition(
    db: Database,
    config: Config,
    registry: Registry,
    session: SessionRow,
    *,
    vm_node: LiveVMNode,
    replace_running: bool = False,
    running_restart_authorized: bool = False,
    force: bool = False,
    intent: HarnessLaunchIntent = HarnessLaunchIntent.RESUME_OR_NEW,
) -> SessionLaunchDefinition:
    """Resolve the local definition and graph before infrastructure activation."""
    from agentworks.agents.nodes import live_agent_node
    from agentworks.capabilities.harness_integration import ensure_harness_integration_enabled, harness_integration_for
    from agentworks.env.applied import applied_scopes, planned_table
    from agentworks.feature_setup.session import bind_session_features, validate_session_feature_context
    from agentworks.orchestration.walk import walk
    from agentworks.resources.access import ensure_recipe_enabled
    from agentworks.sessions.nodes import live_session_node
    from agentworks.workspaces.nodes import live_workspace_node

    workspace = _mgr._require_workspace(db, session.workspace_name)
    agent = db.get_agent(session.agent_name) if session.agent_name is not None else None
    vm = _mgr._require_vm_for_workspace(db, workspace)
    mode = SessionMode(session.mode)
    with db.snapshot():
        inputs = launch_inputs(db, session, vm, workspace, agent)
        # What features emitted waits for :func:`prepare_session_launch`, which knows whether anything launches.
        ancestors = applied_scopes(
            db,
            registry,
            vm,
            workspace=workspace,
            agent=agent,
            admin=mode is SessionMode.ADMIN,
            emission=False,
        )
    if vm.vm_uuid != vm_node.row.vm_uuid:
        raise StateError("session parent changed during selection", entity_kind="session", entity_name=session.name)
    from agentworks.vms.manager import require_vm_ssh_boundary

    require_vm_ssh_boundary(db, config, vm)
    layered = _mgr._resolve_layered_template(registry, session.template, db=db, instance_name=session.name)
    template = layered.value
    env_scopes = replace(ancestors, session=planned_table(layered))
    from agentworks.instance_specs import ensure_effective_references_enabled
    from agentworks.sessions.template import effective_references, validate_effective_harness

    if db.instance_state.get_desired_overlay("session", session.name) is not None:
        ensure_effective_references_enabled(
            registry, effective_references(template, ("session", session.name), layered.provenance)
        )
        validate_effective_harness(template, ("session", session.name), layered.provenance)
    ensure_harness_integration_enabled(registry, template.harness_integration)
    harness_integration_for(template.harness_integration).validate_launch_config(
        template.harness_integration_config, intent=intent
    )
    ensure_recipe_enabled(registry, "session-template", template.name)
    workspace_node = live_workspace_node(workspace, vm_node)
    if session.agent_name is not None and agent is None:
        raise NotFoundError("session agent not found", entity_kind="agent", entity_name=session.agent_name)
    agent_node = live_agent_node(agent, vm_node) if agent is not None else None
    session_node = live_session_node(
        session,
        template,
        agent=agent_node,
        workspace=workspace_node,
        vm=vm_node,
        # Binding gates each feature's plugin, validates its config and refuses a feature
        # without a session facet, all before the secret boundary.
        features=bind_session_features(registry, session.name, template.features),
    )
    context = _mgr._session_context_values(db, vm, workspace, session.name, mode, session.agent_name)
    session_node.harness_integration.prepare_context(context, intent=intent)
    validate_session_feature_context(session_node.features, context)
    nodes = tuple(walk(session_node))
    _mgr._check_session_env(
        db, registry, env_scopes, session_name=session.name, context=context, vm=vm, workspace=workspace, agent=agent
    )
    return SessionLaunchDefinition(
        db=db,
        config=config,
        registry=registry,
        session=session,
        workspace=workspace,
        vm=vm,
        agent=agent,
        template=template,
        vm_node=vm_node,
        workspace_node=workspace_node,
        agent_node=agent_node,
        session_node=session_node,
        nodes=nodes,
        scope=_mgr._session_scope(db, session, workspace, vm),
        env_scopes=env_scopes,
        replace_running=replace_running,
        running_restart_authorized=running_restart_authorized,
        force=force,
        intent=intent,
        inputs=inputs,
    )


def validate_session_observed_policy(
    session: SessionRow,
    status: SessionStatus,
    *,
    replace_running: bool,
    force: bool,
    intent: HarnessLaunchIntent,
    running_restart_authorized: bool,
) -> None:
    """Refuse policy conflicts proved by an available pre-accept observation."""
    if status is SessionStatus.BROKEN and not force:
        raise BrokenStateError(
            "session runtime requires explicit force recovery",
            entity_kind="session",
            entity_name=session.name,
        )
    if status is SessionStatus.RUNNING:
        if not replace_running and intent is HarnessLaunchIntent.FORCE_NEW:
            raise StateError("session is already running", entity_kind="session", entity_name=session.name)
        if replace_running and not running_restart_authorized:
            raise StateError(
                "session became running without restart authorization",
                entity_kind="session",
                entity_name=session.name,
            )


def require_session_launch_identity(definition: SessionLaunchDefinition) -> SessionRow:
    """Reload selected identity, parent, and target before a consequential action."""
    from agentworks.sessions.manager._lifecycle import _require_selected_session

    session = _require_selected_session(definition.db, definition.session.name, definition.session.session_uuid)
    workspace = _mgr._require_workspace(definition.db, session.workspace_name)
    vm = _mgr._require_vm_for_workspace(definition.db, workspace)
    if (
        workspace.name != definition.workspace.name
        or workspace.vm_name != definition.vm.name
        or vm.vm_uuid != definition.vm.vm_uuid
    ):
        raise StateError("session parent changed during preparation", entity_kind="session", entity_name=session.name)
    if session.desired_runtime_state != definition.session.desired_runtime_state:
        raise StateError("session target changed during preparation", entity_kind="session", entity_name=session.name)
    if vm.desired_runtime_state is DesiredRuntimeState.STOPPED:
        raise StateError("session parent has stopped desired state", entity_kind="vm", entity_name=vm.name)
    return session


def require_launch_emission_readable(
    db: Database, session: SessionRow, vm: VMRow, status: SessionStatus, *, replace_running: bool
) -> None:
    """Refuse a launch that a feature setup record of its VM, workspace or agent would stop, before it changes anything.

    ``status`` is the session's as last observed. A session that is running
    and stays so, or whose VM is to stay stopped, launches nothing and needs
    no such record. This only finds the refusal early: the launch composes
    what :func:`prepare_session_launch` reads.
    """
    from agentworks.feature_setup.state import read_feature_setup

    if vm.desired_runtime_state is DesiredRuntimeState.STOPPED:
        return
    if status is SessionStatus.RUNNING and not replace_running:
        return
    read_feature_setup(db, "vm", vm.name)
    read_feature_setup(db, "workspace", session.workspace_name)
    if session.agent_name is not None:
        read_feature_setup(db, "agent", session.agent_name)


def prepare_session_launch(definition: SessionLaunchDefinition) -> PreparedSessionLaunch:
    """Classify eligibility and preflight this session without writing evidence.

    The caller holds the session's lock set, and launches what this returns
    under it or prepares again under the set it launches from. A session that needs a
    launch takes what its ancestors' features emitted here, in the one read
    the launch composes and records. A record of it that cannot be read
    refuses that launch before its secrets are collected, and never a session
    that needs none.
    """
    from agentworks.capabilities.base import RunContext
    from agentworks.harness_setup.readiness import require_setup_ready
    from agentworks.sessions.tmux import startup_protection_enabled

    db, config, session = definition.db, definition.config, definition.session

    current = require_session_launch_identity(definition)
    if current.workspace_name != definition.workspace.name:
        raise StateError(
            "session workspace changed during preparation", entity_kind="session", entity_name=session.name
        )
    server = resolve_session_tmux_server(db, current)
    from agentworks.vms.manager import require_vm_ssh_boundary

    require_vm_ssh_boundary(db, config, definition.vm)
    # Preflight precedes secret resolution, so its accesses log nothing.
    admin = _mgr._identity_access(definition.vm, config, None, logger=None)
    try:
        status = observe_session_runtime(current, admin=admin, server=server)
    except StateError:
        if not can_checkpoint_session(current, vm=definition.vm, admin=admin, server=server):
            raise
        status = SessionStatus.UNKNOWN
    if status is SessionStatus.UNKNOWN and can_checkpoint_session(
        current, vm=definition.vm, admin=admin, server=server
    ):
        return PreparedSessionLaunch(
            definition=definition,
            admin_access=admin,
            session_access=admin,
            observed_status=status,
            legacy=current.socket_path is None,
            recovered_startup=False,
            noop=False,
            checkpoint_only=True,
        )
    if status is SessionStatus.UNKNOWN:
        raise StateError("session runtime state is unknown", entity_kind="session", entity_name=session.name)
    if status is SessionStatus.BROKEN and not definition.force:
        raise BrokenStateError(
            "session runtime requires explicit force recovery", entity_kind="session", entity_name=session.name
        )
    recovered_startup = False
    if status is SessionStatus.RUNNING:
        if not definition.replace_running:
            if definition.intent is HarnessLaunchIntent.FORCE_NEW:
                raise StateError("session is already running", entity_kind="session", entity_name=session.name)
            if server is not None:
                if _mgr._needs_repair(current):
                    recovered_startup = True  # status proved the interrupted launch's ownership
                else:
                    protection = startup_protection_enabled(
                        current.name,
                        socket_path=server.socket_path,
                        run_command=_mgr.owner_run_command(admin, server),
                    )
                    if protection is None:
                        raise StateError(
                            "could not verify session startup completion",
                            entity_kind="session",
                            entity_name=session.name,
                        )
                    recovered_startup = protection
            if not recovered_startup:
                return PreparedSessionLaunch(
                    definition=definition,
                    admin_access=admin,
                    session_access=admin,
                    observed_status=status,
                    legacy=current.socket_path is None,
                    recovered_startup=False,
                    noop=True,
                )
        elif not definition.running_restart_authorized:
            raise StateError(
                "session became running without restart authorization", entity_kind="session", entity_name=session.name
            )
    require_unaddressed_session_absence(current, vm=definition.vm, admin=admin)
    session_access = _mgr._verified_session_access(
        current, vm=definition.vm, config=config, db=db, admin=admin, logger=None
    )
    if not recovered_startup or definition.replace_running:
        definition = replace(
            definition,
            env_scopes=definition.env_scopes.with_current_emission(
                db, vm=definition.vm.name, workspace=definition.workspace.name, agent=current.agent_name
            ),
        )
        context = RunContext(
            config=config,
            operation_scope=definition.scope,
            admin_access=admin,
            agent_access=None if current.agent_name is None else session_access,
        )
        for node in definition.nodes:
            node.preflight(context)
        require_setup_ready(
            db,
            definition.registry,
            definition.session_node.harness_integration,
            vm=definition.vm,
            workspace=definition.workspace,
            agent_name=current.agent_name,
            access=session_access,
        )
    return PreparedSessionLaunch(
        definition=definition,
        admin_access=admin,
        session_access=session_access,
        observed_status=status,
        legacy=current.socket_path is None,
        recovered_startup=recovered_startup,
        noop=False,
    )


def prepare_session_stop(
    db: Database,
    config: Config,
    session: SessionRow,
    *,
    parent_off: bool = False,
    force: bool = False,
    logger: OperationLog | None = None,
) -> PreparedSessionStop:
    """Prepare direct teardown, never activating or holding the parent VM.

    Its accesses log to ``logger``, the stop operation's own log, or to none.
    """
    workspace = _mgr._require_workspace(db, session.workspace_name)
    vm = _mgr._require_vm_for_workspace(db, workspace)
    # A parent that is off runs no tmux client, so only live preparation
    # needs the row's server.
    server = None if parent_off else resolve_session_tmux_server(db, session)
    if not parent_off:
        from agentworks.vms.manager import require_vm_ssh_boundary

        require_vm_ssh_boundary(db, config, vm)
    admin = None if parent_off else _mgr._identity_access(vm, config, None, logger=logger)
    checkpoint_only = False
    if admin is None:
        status = SessionStatus.STOPPED
    else:
        try:
            status = observe_session_runtime(session, admin=admin, server=server)
        except StateError:
            if not can_checkpoint_session(session, vm=vm, admin=admin, server=server):
                raise
            status = SessionStatus.UNKNOWN
        checkpoint_only = status is SessionStatus.UNKNOWN and can_checkpoint_session(
            session, vm=vm, admin=admin, server=server
        )
    if status is SessionStatus.UNKNOWN and not checkpoint_only:
        raise StateError("session runtime state is unknown", entity_kind="session", entity_name=session.name)
    if status is SessionStatus.BROKEN and not force:
        raise BrokenStateError(
            "session runtime requires explicit force recovery", entity_kind="session", entity_name=session.name
        )
    if admin is not None and not checkpoint_only:
        require_unaddressed_session_absence(session, vm=vm, admin=admin)
    owner = None
    if status is not SessionStatus.STOPPED and not checkpoint_only:
        assert admin is not None
        owner = _mgr._verified_session_access(session, vm=vm, config=config, db=db, admin=admin, logger=logger)
    return PreparedSessionStop(
        db=db,
        config=config,
        session=session,
        workspace=workspace,
        vm=vm,
        admin_access=admin,
        session_access=owner,
        observed_status=status,
        parent_off=parent_off,
        force=force,
        checkpoint_only=checkpoint_only,
    )


def execute_session_stop(prepared: PreparedSessionStop) -> bool:
    """Apply a prepared stop without changing accepted intent or resolving values."""
    from agentworks.sessions.manager._lifecycle import _require_selected_session

    session = _require_selected_session(prepared.db, prepared.session.name, prepared.session.session_uuid)
    workspace = _mgr._require_workspace(prepared.db, session.workspace_name)
    vm = _mgr._require_vm_for_workspace(prepared.db, workspace)
    if (
        vm.vm_uuid != prepared.vm.vm_uuid
        or vm.name != prepared.vm.name
        or workspace.name != prepared.workspace.name
        or workspace.vm_name != prepared.workspace.vm_name
    ):
        raise StateError("session parent changed before teardown", entity_kind="session", entity_name=session.name)
    if session.desired_runtime_state != prepared.session.desired_runtime_state:
        raise StateError("session target changed before teardown", entity_kind="session", entity_name=session.name)
    if SessionRuntimeSnapshot.from_session(session) != SessionRuntimeSnapshot.from_session(prepared.session):
        raise StateConflictError(
            "session runtime changed before teardown", entity_kind="session", entity_name=session.name
        )
    if prepared.parent_off:
        # Inactive power is not proof of process death: suspended memory may resume.
        return False
    if prepared.checkpoint_only:
        assert prepared.admin_access is not None
        checkpoint_session_identity(
            prepared.db,
            session,
            vm=vm,
            admin=prepared.admin_access,
            server=resolve_session_tmux_server(prepared.db, session),
        )
    if prepared.observed_status is SessionStatus.STOPPED:
        assert prepared.admin_access is not None
        if _mgr._needs_repair(session) or session.socket_path is None:
            repaired = _mgr._ensure_pid(session, admin=prepared.admin_access, db=prepared.db)
            return repaired != session
        return False
    assert prepared.admin_access is not None and prepared.session_access is not None
    session = (
        _mgr._ensure_pid(session, admin=prepared.admin_access, db=prepared.db)
        if session.socket_path is not None
        else session
    )
    _mgr._teardown_session(
        session,
        access=prepared.session_access,
        target_owns_session=True,
        db=prepared.db,
        force=prepared.force,
        legacy_running_authorized=True,
    )
    return True


def validate_session_values(prepared: PreparedSessionLaunch, values: Mapping[str, str]) -> None:
    """Validate the complete rendered environment before any deferred mutation."""
    if not prepared.requires_launch:
        return
    definition = prepared.definition
    _mgr._compose_session_env(
        definition.registry,
        definition.env_scopes,
        values=values,
        vm=definition.vm,
        ws=definition.workspace,
        session_name=definition.session.name,
        mode=SessionMode(definition.session.mode),
        agent_name=definition.session.agent_name,
        linux_user=_mgr._resolve_session_linux_user(definition.db, definition.session, definition.vm),
    )
