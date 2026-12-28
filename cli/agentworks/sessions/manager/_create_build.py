"""``_build_session_graph``: the pre-gate build phase of ``create_session``.

Section S9: resolve the session template, construct the derived node
graph (VM, workspace, agent, session), assemble the boundary secret
union onto the resolver (the walk union plus the pre-create session
target), and build the operation scope. All of this is cheap and pure:
no SSH, no DB writes, no secret resolution (that happens later, inside
the activation gate).

The body is the original ``create_session`` build block moved verbatim;
the plan is unpacked into the same local names the block used, so no
construction call was reordered.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import agentworks.sessions.manager as _mgr
from agentworks import output

from ._create_types import SessionGraph

if TYPE_CHECKING:
    from pydantic import BaseModel

    from agentworks.agents.nodes import (
        AgentTemplateNode,
        LiveAgentNode,
        PendingAgentNode,
    )
    from agentworks.agents.template import AgentTemplate
    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.config import Config
    from agentworks.db import AgentRow, Database, VMRow, WorkspaceRow
    from agentworks.declared_files.prepare import FilesPlan
    from agentworks.instance_specs import InstanceOverlay
    from agentworks.resources.registry import Registry
    from agentworks.secrets import SecretTarget
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.sessions.template import SessionTemplate
    from agentworks.workspaces.nodes import (
        LiveWorkspaceNode,
        PendingWorkspaceNode,
    )
    from agentworks.workspaces.template import WorkspaceTemplate
    from agentworks.workspaces.templates import (
        ResolvedTemplate as ResolvedWorkspaceTemplate,
    )

    from ._create_types import SessionPlan


def _build_session_graph(
    db: Database,
    config: Config,
    *,
    registry: Registry,
    plan: SessionPlan,
    template_name: str | None,
    session_overlay: InstanceOverlay[BaseModel] | None,
    workspace_overlay: InstanceOverlay[BaseModel] | None,
    agent_overlay: InstanceOverlay[BaseModel] | None,
    interaction: TtyInteractionPolicy,
) -> SessionGraph:
    """Resolve the template and build the node graph, resolver union, and
    scope into a :class:`SessionGraph` (section S9)."""
    name = plan.name
    workspace_name = plan.workspace_name
    new_workspace = plan.new_workspace
    workspace_template = plan.workspace_template
    agent_name = plan.agent_name
    new_agent = plan.new_agent
    agent_template = plan.agent_template
    existing_ws = plan.existing_ws
    existing_agent = plan.existing_agent
    vm = plan.vm
    target_vm_name = plan.target_vm_name

    # ===== Template resolution (no SSH, no mutations) =======================

    from typing import cast

    template = _mgr._resolve_template(
        registry,
        template_name,
        overlay=None if session_overlay is None else cast("SessionTemplate", session_overlay.declaration),
        instance_name=name,
    )
    if session_overlay is not None:
        from agentworks.instance_specs import ensure_effective_references_enabled
        from agentworks.sessions.template import effective_references as session_effective_references
        from agentworks.sessions.template import validate_effective_harness
        from agentworks.sessions.templates import resolve_template_with_provenance as resolve_session_with_provenance

        layered_session = resolve_session_with_provenance(
            registry,
            template_name,
            overlay=cast("SessionTemplate", session_overlay.declaration),
            instance_name=name,
        )
        template = layered_session.value
        ensure_effective_references_enabled(
            registry,
            session_effective_references(template, ("session", name), layered_session.provenance),
        )
        validate_effective_harness(
            template,
            ("session", name),
            layered_session.provenance,
        )

    # ===== Build: the derived node graph ====================================
    #
    # The orchestrated composition: the command names only its direct
    # resources (this VM, the chosen workspace/agent, the session
    # template) and constructs each node ONCE; everything else enters
    # through declared edges (the VM row's site field, an ephemeral
    # agent template's git_credentials), and every edge holder shares
    # the same object (the walk enforces one-object-per-key loudly).
    # Construction is cheap and touches no secret machinery; the
    # walk union below is the boundary's source. Nothing resolves
    # yet.
    from agentworks.agents.nodes import (
        agent_template_node,
        live_agent_node,
        pending_agent_node,
    )
    from agentworks.capabilities.base import (
        OperationScope,
        ScopeLevel,
    )
    from agentworks.db import SYSTEM_SLUG_KEY
    from agentworks.orchestration.secrets import secret_union
    from agentworks.orchestration.walk import walk
    from agentworks.secrets.resolver import Resolver
    from agentworks.sessions.nodes import pending_session_node
    from agentworks.vms.nodes import live_vm_node
    from agentworks.workspaces.nodes import (
        live_workspace_node,
        pending_workspace_node,
    )

    resolver = Resolver(config, registry, interaction=interaction)

    vm_node = live_vm_node(db, config, registry, vm)

    workspace_node: LiveWorkspaceNode | PendingWorkspaceNode
    pending_workspace: PendingWorkspaceNode | None = None
    workspace_tmpl: ResolvedWorkspaceTemplate | None = None
    workspace_files_plan: FilesPlan | None = None
    if new_workspace:
        # Cheap validation now, before the gate and before any secret
        # is touched: template resolution, the repo advisories
        # (config-only, no tokens), and the VM init-status guard fail
        # with zero prompts and zero VM starts, the bail-early
        # precedence every migrated command keeps.
        from agentworks.declared_files.prepare import files_plan
        from agentworks.workspaces.manager import _guard_vm_status
        from agentworks.workspaces.templates import (
            resolve_template_with_provenance as resolve_workspace_with_provenance,
        )

        layered_workspace = resolve_workspace_with_provenance(
            registry,
            workspace_template,
            overlay=None if workspace_overlay is None else cast("WorkspaceTemplate", workspace_overlay.declaration),
            instance_name=workspace_name,
        )
        workspace_tmpl = layered_workspace.value
        # Declared files that cannot all be applied refuse before anything prompts or resolves.
        workspace_files_plan = files_plan(registry, "workspace", workspace_name, layered_workspace)
        if workspace_overlay is not None:
            from agentworks.instance_specs import ensure_effective_references_enabled
            from agentworks.workspaces.template import effective_references as workspace_effective_references

            ensure_effective_references_enabled(
                registry,
                workspace_effective_references(
                    workspace_tmpl,
                    ("workspace", workspace_name),
                    layered_workspace.provenance,
                ),
            )
        if workspace_tmpl.repo:
            from agentworks.git_credentials import remote_advisories

            for advisory in remote_advisories(registry, workspace_tmpl.repo):
                output.warn(advisory)
        _guard_vm_status(vm)
        pending_workspace = pending_workspace_node(
            db,
            config,
            workspace_name,
            vm_node,
            workspace_template,
            interaction=interaction,
        )
        workspace_node = pending_workspace
    else:
        assert existing_ws is not None  # loaded by the existing-workspace block
        workspace_node = live_workspace_node(existing_ws, vm_node)

    # The agent node: live (existing agent), pending (ephemeral), or
    # none (admin mode). A pending agent's declared git credentials
    # become edges through its template node: the graph replaces the
    # hand-rolled ephemeral provider fold, and the SAME agent object is
    # both the session's dep and the required-commands check's target
    # (the one-object contract), so the realization flip below is
    # observed without rewiring.
    agent_node: LiveAgentNode | PendingAgentNode | None = None
    pending_agent: PendingAgentNode | None = None
    agent_tmpl: ResolvedAgentTemplate | None = None
    agent_files_plan: FilesPlan | None = None
    agent_tmpl_node: AgentTemplateNode | None = None
    if new_agent:
        from agentworks.agents.templates import (
            resolve_template_with_provenance as resolve_agent_with_provenance,
        )
        from agentworks.declared_files.prepare import files_plan

        assert agent_name is not None  # defaulted to ``name`` above
        layered_agent = resolve_agent_with_provenance(
            registry,
            agent_template,
            overlay=None if agent_overlay is None else cast("AgentTemplate", agent_overlay.declaration),
            instance_name=agent_name,
        )
        agent_tmpl = layered_agent.value
        # Declared files that cannot all be applied refuse before anything prompts or resolves.
        agent_files_plan = files_plan(registry, "agent", agent_name, layered_agent)
        if agent_overlay is not None:
            from agentworks.agents.template import effective_references as agent_effective_references
            from agentworks.instance_specs import ensure_effective_references_enabled

            ensure_effective_references_enabled(
                registry,
                agent_effective_references(agent_tmpl, ("agent", agent_name), layered_agent.provenance),
            )
        agent_tmpl_node = agent_template_node(registry, agent_tmpl)
        pending_agent = pending_agent_node(
            db,
            config,
            agent_name,
            agent_tmpl_node,
            vm_node,
            interaction=interaction,
        )
        agent_node = pending_agent
    elif agent_name is not None:
        assert existing_agent is not None  # loaded by the anchor / prompt blocks
        agent_node = live_agent_node(existing_agent, vm_node)

    # Gate a disabled plugin harness_integration at USE (R14, the secret model): the
    # session-template lists ready, but constructing a session on a disabled
    # harness_integration is a typed error naming the plugin to enable. The gate lives at
    # this call site (not inside ``pending_session_node``, which threads no
    # registry); a drift guard pins that every caller of the node factory gates.
    from agentworks.capabilities.harness_integration import ensure_harness_integration_enabled
    from agentworks.feature_setup.session import bind_session_features, validate_session_feature_context
    from agentworks.resources.access import ensure_recipe_enabled

    ensure_harness_integration_enabled(registry, template.harness_integration)
    # Refuse a session-template recipe that draws on a disabled plugin's
    # declarable resource, and (on the --new-agent path) the ephemeral
    # agent-template's recipe too, before any transport work (Phase 7, LLD b).
    # The --new-agent gate is BLOCKING 2: without it a disabled plugin's
    # user-install-command (or an inherited disabled agent-template) would run
    # ungated on the ephemeral-agent realize path.
    ensure_recipe_enabled(registry, "session-template", template.name)
    if new_agent:
        assert agent_tmpl is not None  # set on the new_agent branch above
        ensure_recipe_enabled(registry, "agent-template", agent_tmpl.name)
    session_node = pending_session_node(
        db,
        config,
        name,
        template,
        agent=agent_node,
        admin=plan.is_admin_mode,
        workspace=workspace_node,
        vm=vm_node,
        # Binding gates each feature's plugin, validates its config and refuses a feature
        # without a session facet, all before the secret boundary.
        features=bind_session_features(registry, name, template.features),
    )
    from agentworks.agents.manager import derive_linux_user
    from agentworks.capabilities.harness_integration import HarnessLaunchIntent
    from agentworks.interpolation import context_values

    if plan.is_admin_mode:
        user = vm.admin_username
    elif existing_agent is not None:
        user = existing_agent.linux_user
    else:
        assert agent_name is not None
        user = derive_linux_user(agent_name)
    template_values = context_values(
        vm_name=vm.name,
        user=user,
        workspace_name=workspace_name,
        workspace_dir=workspace_node.workspace_path,
        agent_name=agent_name,
        session_name=name,
    )
    session_node.harness_integration.prepare_context(template_values, intent=HarnessLaunchIntent.CREATE)
    validate_session_feature_context(session_node.features, template_values)
    nodes = walk(session_node)

    # The walk supplies the boundary union, and the session's
    # runtime env chain joins the SAME pass through the pre-create
    # SecretTarget seam, so the env-chain secrets and the graph's
    # config/token secrets stay ONE prompt session. Hermeticity is
    # unchanged: exactly what the target's env references prompts here,
    # and what rides the shells' own composition roots still does.
    for secret_name in secret_union(nodes):
        resolver.register_name(secret_name)

    def session_secret_target(
        current_vm: VMRow, current_ws: WorkspaceRow | None, current_agent: AgentRow | None
    ) -> SecretTarget:
        """The session's env chain as these rows bind it; the create's lock set builds it again from fresh rows."""
        return _mgr._session_secret_target_pre_create(
            db,
            registry,
            name=name,
            context=template_values,
            vm=current_vm,
            session_template=template,
            new_workspace=new_workspace,
            resolved_workspace_template=workspace_tmpl,
            existing_workspace=current_ws,
            new_agent=new_agent,
            resolved_agent_template=agent_tmpl,
            existing_agent=current_agent,
            is_admin_mode=plan.is_admin_mode,
        )

    resolver.register_targets(
        [session_secret_target(vm, existing_ws, existing_agent)],
        allow_transient_auto_declare=True,
    )

    from agentworks.owner_setup.lifecycle import prepare_agent_setup, prepare_workspace_setup

    if pending_workspace is not None:
        assert workspace_tmpl is not None
        pending_workspace.setup_plan = prepare_workspace_setup(
            db,
            registry,
            vm=vm,
            name=workspace_name,
            template=workspace_tmpl,
            root=pending_workspace.workspace_path,
        )
        if pending_workspace.setup_plan is not None:
            pending_workspace.setup_plan.register(resolver, registry)
    if pending_agent is not None:
        assert agent_tmpl is not None and agent_name is not None
        pending_agent.setup_plan = prepare_agent_setup(
            db,
            registry,
            vm=vm,
            name=agent_name,
            template=agent_tmpl,
        )
        if pending_agent.setup_plan is not None:
            pending_agent.setup_plan.register(resolver, registry)
    from agentworks.declared_files.prepare import prepare_files

    # A workspace's files hold no secret, so they join neither the prompt nor the log's redactions.
    workspace_files = None if workspace_files_plan is None else prepare_files(workspace_files_plan)
    agent_files = None
    if agent_files_plan is not None:
        agent_files = prepare_files(agent_files_plan)
        agent_files.plan.register_secrets(resolver)

    scope = OperationScope(
        level=ScopeLevel.SESSION,
        system_slug=db.get_setting(SYSTEM_SLUG_KEY) or None,
        vm=target_vm_name,
        workspace=workspace_name,
        session=name,
        agent=agent_name,
        admin=plan.is_admin_mode,
    )

    return SessionGraph(
        vm_node=vm_node,
        agent_node=agent_node,
        session_node=session_node,
        pending_workspace=pending_workspace,
        pending_agent=pending_agent,
        agent_tmpl_node=agent_tmpl_node,
        workspace_tmpl=workspace_tmpl,
        agent_tmpl=agent_tmpl,
        workspace_files=workspace_files,
        agent_files=agent_files,
        resolver=resolver,
        registry=registry,
        scope=scope,
        template=template,
        nodes=nodes,
        session_overlay=session_overlay,
        workspace_overlay=workspace_overlay,
        agent_overlay=agent_overlay,
        session_secret_target=session_secret_target,
    )
