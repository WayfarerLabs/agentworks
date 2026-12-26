"""Agent create / delete / reinit.

The mutating half of the agents command layer. The on-VM provisioning
bodies live in ``agents/initializer.py``; the realization body shared
with the session orchestrator lives in ``agents/realize.py``.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, cast

from agentworks import output
from agentworks.errors import (
    AgentworksError,
    AlreadyExistsError,
    NotFoundError,
    StateConflictError,
    StateError,
    UserAbort,
)
from agentworks.harness_setup.outcomes import SetupFailure, raise_setup_failures
from agentworks.naming import validate_name
from agentworks.vms.manager import gated_vm_boundary

from ._common import MAX_AGENT_NAME_LENGTH, _require_vm, agent_is_unused, agent_scope

if TYPE_CHECKING:
    from agentworks.agents.template import AgentTemplate
    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.execution.access import VMAccess
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.vms.nodes import LiveVMNode


def create_agent(
    db: Database,
    config: Config,
    *,
    name: str,
    vm_name: str,
    template: str | None = None,
    spec: str | None = None,
    grant_all_workspaces: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    """Create an agent on a VM.

    Orchestrated: the graph derives from the resolved agent template
    (its declared git credentials become edges to the credential nodes)
    and the VM's row (its site field is the edge to the vm-site node);
    the activation gate replaces this command's ``keep_active``,
    opening BEFORE the preflight sweep with its just-in-time values
    seeding the boundary resolver; tokens are delivered scoped to each
    node's declared names and handed, pre-resolved, to the phase-free
    realization body. The completed agent is never rollback-tracked
    (the body cleans its own partial state, and a failure after the row
    exists keeps the agent, exactly the imperative shape), so no
    realization log exists here.
    """

    from agentworks.agents.templates import resolve_template_with_provenance
    from agentworks.bootstrap import load_request_registry

    # A declaration-only registry runs first so framework miss-policies (e.g.
    # GitCredentialKind's error policy on agent template's
    # git_credentials list, future TemplateReference typos on
    # inherits) fire before any template / DB / VM business logic
    # surfaces its own NotFoundError. The pending-plus-durable registry
    # built below is the authoritative graph for mutation.
    registry = load_request_registry(config, include_live_resources=False)

    from agentworks.instance_specs import parse_instance_spec

    overlay = None if spec is None else parse_instance_spec("agent", spec)
    layered_agent_tmpl = resolve_template_with_provenance(
        registry,
        template,
        overlay=None if overlay is None else cast("AgentTemplate", overlay.declaration),
        instance_name=name,
    )
    agent_tmpl = layered_agent_tmpl.value
    from agentworks.declared_files.prepare import files_plan
    from agentworks.env.applied import applied_scopes, planned_table

    # Declared files that cannot all be applied refuse before anything prompts or resolves.
    agent_files_plan = files_plan("agent", layered_agent_tmpl)
    agent_env = planned_table(layered_agent_tmpl)
    vm = _require_vm(db, vm_name)
    from agentworks.resources.live_publish import project_agent_live_resource

    pending = project_agent_live_resource(
        name=name,
        vm_name=vm_name,
        template_name="default" if template is None else template,
        layered=layered_agent_tmpl,
    )
    if db.get_agent(name) is None:
        registry = load_request_registry(
            config,
            live_database=db,
            pending_publishers=(lambda target: target.add_live(pending),),
        )
        from agentworks.instance_specs import ensure_effective_references_enabled

        ensure_effective_references_enabled(registry, pending.outbound)

    # Refuse a recipe that draws on a disabled plugin's declarable resource
    # (an install-command / inherited template a not-enabled plugin bundled)
    # BEFORE any DB / VM / realize work, with the enable-plugin hint (Phase 7,
    # LLD b).
    from agentworks.resources.access import ensure_recipe_enabled

    ensure_recipe_enabled(registry, "agent-template", agent_tmpl.name)

    validate_name(name, max_length=MAX_AGENT_NAME_LENGTH)

    if db.get_agent(name) is not None:
        raise AlreadyExistsError(
            f"agent '{name}' already exists",
            entity_kind="agent",
            entity_name=name,
        )
    from agentworks.instance_specs import refuse_orphan_creation_state

    refuse_orphan_creation_state(db, "agent", name)

    # BUILD: the command names its direct resources (the resolved
    # template, this VM) and constructs the pending agent node with its
    # edges attached; the walk assembles the graph. Construction is
    # cheap and touches no secret machinery; the walk union below is
    # the boundary's source. Nothing resolves yet. A stranded site
    # fails here, before any prompt.
    from agentworks.agents.nodes import (
        agent_template_node,
        pending_agent_node,
    )
    from agentworks.capabilities.base import (
        OperationScope,
        RunContext,
        ScopeLevel,
    )
    from agentworks.db import SYSTEM_SLUG_KEY
    from agentworks.git_credentials import announce_git_credentials
    from agentworks.orchestration.activation import (
        activation_gate,
        gate_secret_resolver,
    )
    from agentworks.orchestration.readiness import preflight_all
    from agentworks.orchestration.secrets import ScopedSecrets, secret_union
    from agentworks.orchestration.walk import walk
    from agentworks.secrets.resolver import Resolver
    from agentworks.vms.nodes import live_vm_node

    resolver = Resolver(config, registry, interaction=interaction)

    vm_node = live_vm_node(db, config, registry, vm)
    tmpl_node = agent_template_node(registry, agent_tmpl)

    pending_agent = pending_agent_node(
        db,
        config,
        name,
        tmpl_node,
        vm_node,
        interaction=interaction,
    )
    nodes = walk(pending_agent)
    # The walk supplies the boundary union (the credential tokens plus
    # the site's config secrets). Setup adds its env separately below;
    # install commands retain their existing hermetic execution.
    for secret_name in secret_union(nodes):
        resolver.register_name(secret_name)

    from agentworks.harness_setup.lifecycle import needs_setup, prepare_agent_setup
    from agentworks.recheck import layer_inputs

    # The VM's layers the setup is prepared from, compared again under the set.
    with db.snapshot():
        layers = layer_inputs(db, vm)
        scopes = (
            applied_scopes(db, registry, vm, applying={"agent": agent_env})
            if needs_setup(db, "agent", name, agent_tmpl)
            else None
        )
    setup_inputs = prepare_agent_setup(db, registry, vm=vm, name=name, template=agent_tmpl, scopes=scopes)
    if setup_inputs is not None:
        setup_inputs.register(resolver, registry)
    from agentworks.declared_files.prepare import prepare_files

    declared_files = prepare_files(agent_files_plan)
    declared_files.plan.register_secrets(resolver)

    scope = OperationScope(
        level=ScopeLevel.AGENT,
        system_slug=db.get_setting(SYSTEM_SLUG_KEY) or None,
        vm=vm_name,
        agent=name,
    )

    from agentworks.agents.locks import agent_create_request
    from agentworks.native_locks import probe_locks
    from agentworks.vms.manager import require_vm_ssh_boundary

    request = agent_create_request(db, vm, name, grant_all=grant_all_workspaces)
    probe_locks(db.path, request)
    require_vm_ssh_boundary(db, config, vm)
    with activation_gate(vm_node, gate_secret_resolver(config, registry, resolver)):
        # The preflight boundary: an unresolvable token fails before
        # any prompt, then git tokens and any site config secret
        # (proxmox's API token) resolve in one prompt session.
        with output.section("Preflight"):
            output.info(f"Checking agent-template/{agent_tmpl.name}...")
            announce_git_credentials(tmpl_node.credentials)
            preflight_all(
                nodes,
                RunContext(config=config, operation_scope=scope),
                registry=registry,
                interaction=interaction,
            )

        with output.section("Resolving Secrets"):
            resolver.resolve()

        def scoped_ctx(
            secret_names: tuple[str, ...],
            *,
            admin_access: VMAccess | None = None,
            agent_access: VMAccess | None = None,
        ) -> RunContext:
            return RunContext(
                config=config,
                operation_scope=scope,
                admin_access=admin_access,
                agent_access=agent_access,
                secrets=ScopedSecrets(resolver.values, secret_names),
            )

        from agentworks.git_credentials import (
            credential_redactions,
            credential_requests,
        )

        credential_ops = credential_requests(tmpl_node.credentials, scoped_ctx)
        git_redactions = credential_redactions(tmpl_node.credentials, resolver.values)

        setup_failures: list[SetupFailure] = []
        with vm_node.locked(request) as held, output.section("Agent Initialization"):
            from agentworks.agents.realize import realize_agent
            from agentworks.recheck import require_layers_unchanged, require_vm_unchanged

            # The body runs on the row the gate admitted, the one compared here.
            vm = vm_node.row
            require_vm_unchanged(db, vm)
            require_layers_unchanged(db, "agent", name, layers, vm_name=vm.name)

            # realize_agent emits its own "Agent '<name>' created ..."
            # line (shared with the session-create ephemeral path), so it
            # stays the command's closing line inside this section rather
            # than being echoed again through result(); mirrors the
            # standalone workspace-create path (see realize_workspace).
            realize_agent(
                db,
                config,
                registry,
                name=name,
                vm=vm,
                template=agent_tmpl,
                credential_requests=credential_ops,
                credential_redactions=git_redactions,
                setup_failures=setup_failures,
                setup_inputs=setup_inputs,
                declared_files=declared_files.with_selected_identifiers(resolver.selected_identifiers),
                env=agent_env,
                setup_values=resolver.values,
                grant_all_workspaces=grant_all_workspaces,
                overlay=overlay,
                held=held,
            )
            # Bookkeeping only, deliberately not via a realization log:
            # this command never unwinds a realized agent (a failure after
            # the row exists keeps the agent, as the imperative command
            # did), and the body already cleaned up its own partial state
            # before re-raising.
            pending_agent.mark_realized()

        raise_setup_failures(setup_failures)


def _require_still_unused(db: Database, name: str, only_if_unused: bool) -> None:
    """Refuse, for a cleanup offer, an agent that gained a session or a standing grant since it was offered."""
    if only_if_unused and not agent_is_unused(db, name):
        raise StateConflictError(
            f"agent '{name}' gained a session or a standing grant since it was offered for deletion",
            entity_kind="agent",
            entity_name=name,
        )


def delete_agent(
    db: Database,
    config: Config,
    *,
    name: str,
    force: bool = False,
    yes: bool = False,
    only_if_unused: bool = False,
    vm_node: LiveVMNode | None = None,
    interaction: TtyInteractionPolicy,
) -> None:
    """Delete an agent from a VM.

    With ``only_if_unused`` it refuses an agent that is no longer unused
    (``agent_is_unused``: no session and no standing grant), for the offer
    to delete an agent a session delete left unused. It checks when it reads
    its rows and again under its lock set, since its lock set names no
    grant.

    Orchestrated on the standalone path (``vm_node=None``, the command
    root and ``delete_session``'s agent-cleanup call):
    ``vms.manager.gated_vm_boundary`` composes the live-VM graph (no
    env-chain targets; this command composes no runtime env), the
    activation gate opens BEFORE the preflight sweep with its
    just-in-time values seeding the boundary resolver, and the
    held-active span covers the session-kill and user-removal SSH work.
    The sessions guard, the confirm gate, and the not-found check stay
    pre-boundary: a refusal costs zero prompts, zero resolves, and zero
    gate events.

    ``vm_node`` is the nested-teardown path (session create's ephemeral
    ROLLBACK, where ``PendingAgentNode.teardown`` runs INSIDE the
    caller's held activation gate). That gate already converged the VM
    and holds it active across the whole unwind, so this path composes
    NO second boundary and resolves NOTHING: it trusts the caller's
    gate and re-enters only the keepalive hold, reaching the platform
    through the node's own site edge. Passing the node (never a bare
    platform) is what keeps a teardown from silently falling into the
    boundary-building standalone branch.
    """
    agent = db.get_agent(name)
    if agent is None:
        raise NotFoundError(
            f"agent '{name}' not found",
            entity_kind="agent",
            entity_name=name,
        )

    _require_still_unused(db, name, only_if_unused)

    # Check for sessions using this agent
    all_sessions = db.list_sessions()
    agent_sessions = [s for s in all_sessions if s.agent_name == name]
    if agent_sessions and not force:
        output.info(f"Agent '{name}' has {output.count(len(agent_sessions), 'session')}:")
        for s in agent_sessions:
            output.detail(f"{s.name}")
        raise StateError(
            f"agent '{name}' has {len(agent_sessions)} session(s).",
            entity_kind="agent",
            entity_name=name,
            hint="Delete the sessions first, or pass --force to also stop them.",
        )

    from agentworks.agents.locks import agent_delete_request
    from agentworks.native_locks import probe_locks

    request = agent_delete_request(db, agent, agent_sessions)
    if vm_node is None:
        # A conflict refuses before the confirmation; a nested teardown's caller holds the set.
        probe_locks(db.path, request)

    if not yes:
        msg = f"Delete agent '{name}'?"
        if agent_sessions:
            msg += f" ({len(agent_sessions)} session(s) will also be stopped)"
        if not output.confirm(msg):
            raise UserAbort("delete cancelled")

    vm = _require_vm(db, agent.vm_name)

    from agentworks.recheck import agent_fields, require_request_unchanged, require_unchanged, require_vm_unchanged

    with contextlib.ExitStack() as held:
        # Refuse a session row the owner rule rejects before any VM work.
        from agentworks.sessions.manager import resolve_session_tmux_server

        for session in agent_sessions:
            resolve_session_tmux_server(db, session)
        if vm_node is None:
            # The standalone composition root: build the boundary here. Its
            # secrets resolve before the lock set below.
            from agentworks.bootstrap import load_request_registry

            registry = load_request_registry(config, live_database=db)
            admitted, _resolver, _ctx = held.enter_context(
                gated_vm_boundary(
                    db,
                    config,
                    registry,
                    vm,
                    scope=agent_scope(db, vm.name, name),
                    interaction=interaction,
                )
            )
            node = admitted
        else:
            # The nested-teardown path: the caller's composition already
            # converged the VM and holds its activation gate open across
            # this unwind, so we compose no second boundary and resolve
            # nothing; we re-enter only the keepalive hold, reaching the
            # platform through the node's own site edge.
            #
            # That hold keeps the NODE's VM active, but the delete body
            # issues its SSH + DB work against the agent's own VM (``vm``,
            # the agent row's ``vm_name``). Enforce that they are the same
            # VM: a mismatched node would silently hold one VM active while
            # operating on another. Unreachable today (the pending nodes
            # always pass their own ``self._vm``), so this is a loud guard
            # on a teardown-wiring bug, not a runtime branch we expect to
            # take.
            if vm_node.row.name != vm.name:
                raise StateError(
                    f"nested teardown of agent '{name}' was handed a VM "
                    f"node for '{vm_node.row.name}', but the agent is on "
                    f"'{vm.name}'; the node handed to a teardown must be the "
                    f"entity's own VM node (teardown-wiring bug).",
                    entity_kind="agent",
                    entity_name=name,
                )
            held.enter_context(vm_node.hold_active())
            node = vm_node
        held.enter_context(node.locked(request))
        # The body runs on the row the gate admitted, the one compared here.
        vm = node.row
        # What the confirmation showed: the agent and the sessions it named,
        # and the lock set as those rows and their consoles build it now.
        require_vm_unchanged(db, vm)
        require_unchanged("agent", name, agent_fields(agent), agent_fields(db.get_agent(name)))
        require_request_unchanged("agent", name, request, agent_delete_request(db, agent, agent_sessions))
        require_unchanged(
            "agent",
            name,
            [s.name for s in agent_sessions],
            [s.name for s in db.list_sessions() if s.agent_name == name],
        )
        _require_still_unused(db, name, only_if_unused)
        # The sessions torn down below, as their rows are now; their names are the ones confirmed.
        agent_sessions = [s for s in db.list_sessions() if s.agent_name == name]

        from agentworks.execution.oplog import OperationLogFile

        log = OperationLogFile(vm.name, "agent-delete")
        try:
            output.info(f"Deleting agent '{name}' on VM '{vm.name}'...")
            # Kill running sessions for this agent (status-aware)
            if agent_sessions:
                import agentworks.execution as execution
                from agentworks.execution.access import Admin
                from agentworks.sessions.manager import _teardown_session, ensure_pids_batch

                # The admin tears the agent's sessions down as the agent and owns the console windows.
                admin = execution.vm_access(vm, config, Admin(), log=log.record)
                agent_sessions = ensure_pids_batch(agent_sessions, db=db, config=config)
                # Snapshot console memberships before db.delete_session cascades them.
                console_pairs = [(c.name, s.name) for s in agent_sessions for c in db.list_consoles_for_session(s.name)]
                unstoppable: list[str] = []
                for session in agent_sessions:
                    try:
                        _teardown_session(
                            session,
                            access=admin,
                            target_owns_session=False,
                            db=db,
                            force=True,
                            legacy_running_authorized=True,
                        )
                    except Exception:
                        unstoppable.append(session.name)
                if unstoppable:
                    raise StateError(
                        f"cannot delete agent '{name}': {len(unstoppable)} session(s) could not be stopped "
                        f"({', '.join(unstoppable)}).",
                        entity_kind="agent",
                        entity_name=name,
                        hint="Resolve the stuck sessions manually before retrying.",
                    )
                for session in agent_sessions:
                    db.delete_session(session.name)
                output.detail(f"Deleted {len(agent_sessions)} session(s)")

                # Best-effort: take down dangling 'Waiting for session...' windows in
                # any console that listed one of these sessions.
                if console_pairs:
                    from agentworks.sessions.multi_console import kill_session_windows

                    kill_session_windows(admin, pairs=console_pairs)

            # Remove from all workspace groups
            from agentworks.agents.grants import remove_from_workspace_group
            from agentworks.agents.initializer import delete_agent_on_vm

            try:
                for ws_name in db.list_granted_workspaces(name):
                    remove_from_workspace_group(vm, config, db, agent.linux_user, ws_name, logger=log)
                delete_agent_on_vm(vm, config, agent.linux_user, agent_name=name, logger=log)
            except AgentworksError as error:
                error.add_hint(f"The agent's row was kept; run 'agw agent delete {name}' again.")
                raise

            db.delete_agent(name)

            # Refresh operator SSH config so the per-agent block disappears.
            from agentworks.ssh_config import sync_ssh_config_or_warn

            sync_ssh_config_or_warn(config, db)

            output.info(f"Agent '{name}' deleted")

        finally:
            log.close()


def reinit_agent(
    db: Database,
    config: Config,
    *,
    name: str,
    update_template: str | None = None,
    spec: str | None = None,
    interaction: TtyInteractionPolicy,
) -> None:
    """Re-run one agent's setup, retaining accepted declaration intent on failure."""
    from ._reinit_single import reinit_one

    reinit_one(db, config, name=name, update_template=update_template, spec=spec, interaction=interaction)
