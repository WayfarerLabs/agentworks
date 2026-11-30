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
    ExternalError,
    NotFoundError,
    StateConflictError,
    StateError,
    UserAbort,
)
from agentworks.harness_setup.outcomes import SetupFailure, raise_setup_failures
from agentworks.naming import validate_name
from agentworks.secrets.policy import require_exact_tty_interaction_policy
from agentworks.vms.manager import gated_vm_boundary

from ._common import MAX_AGENT_NAME_LENGTH, _require_vm, agent_is_unused, agent_scope

if TYPE_CHECKING:
    from pydantic import BaseModel

    from agentworks.agents.template import AgentTemplate
    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.execution.access import VMAccess
    from agentworks.instance_specs import InstanceOverlay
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
    # LLD b). Drift guard: tests/agents/test_recipe_gate_drift.py.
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

    from agentworks.harness_setup.lifecycle import prepare_agent_setup
    from agentworks.recheck import layer_inputs

    # The VM's layers the setup is prepared from, compared again under the set.
    layers = layer_inputs(db, vm)
    setup_inputs = prepare_agent_setup(db, registry, vm=vm, name=name, template=agent_tmpl)
    if setup_inputs is not None:
        setup_inputs.register(resolver, registry)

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

    import contextlib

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


def _reinit_declaration(db: Database, name: str) -> tuple[object, ...]:
    """What agent reinit saved and prepares its setup from: the template binding and the desired overlay."""
    agent = db.get_agent(name)
    return (None if agent is None else agent.template, db.instance_state.get_desired_overlay("agent", name))


def reinit_agent(
    db: Database,
    config: Config,
    *,
    name: str,
    update_template: str | None = None,
    spec: str | None = None,
    interaction: TtyInteractionPolicy,
) -> None:
    """Re-run agent setup using the stored template.

    `update_template` re-points the agent to a different declared template
    before reinit. It is validated against the registry and persisted
    pre-boundary (alongside the not-found check), so a bad name costs zero
    prompts and leaves the row untouched; the resolve below then uses the
    NEW template.

    Orchestrated: the graph derives from the agent's row and its stored
    template (the live agent node, the template node whose declared
    credentials become edges, the VM chain); the activation gate
    replaces this command's ``keep_active``, opening BEFORE the
    preflight sweep with its just-in-time values seeding the boundary
    resolver; tokens are delivered scoped to each node's declared
    names. Nothing here is created, so there is no realization log and
    nothing to unwind; a failed reinit leaves the agent re-runnable, as
    before.

    ``interaction`` is checked first, ahead of the re-point persist: the
    boundary resolver below would reject it too, but only after the row
    already points at the new template, which is the state the re-point
    ordering exists to prevent.
    """

    from agentworks.agents.templates import resolve_template_with_provenance
    from agentworks.bootstrap import load_request_registry

    require_exact_tty_interaction_policy(interaction)

    # Resolve the candidate from declarations before publishing durable live
    # rows. A supplied replacement (notably an empty spec that clears state)
    # must remain able to supersede an unsupported stored overlay; the second
    # prospective build below publishes that candidate before reading the DB.
    registry = load_request_registry(config, include_live_resources=False)

    agent = db.get_agent(name)
    if agent is None:
        raise NotFoundError(
            f"agent '{name}' not found",
            entity_kind="agent",
            entity_name=name,
        )

    from agentworks.agents.locks import agent_reinit_request
    from agentworks.native_locks import LockRequest, native_locks, probe_locks
    from agentworks.native_locks.rows import agent_account_entity
    from agentworks.recheck import (
        agent_fields,
        require_layers_unchanged,
        require_request_unchanged,
        require_unchanged,
        require_vm_unchanged,
    )

    request = agent_reinit_request(db, agent)
    probe_locks(db.path, request)
    # The declaration is accepted under a brief account exclusive of its own,
    # before the gate and any secret, so it remains if setup fails; the final
    # set compares it again at step 7.
    with native_locks(db.path, LockRequest(exclusive=(agent_account_entity(agent),))):
        current_agent = db.get_agent(name)
        require_unchanged("agent", name, agent_fields(agent), agent_fields(current_agent))
        assert current_agent is not None
        agent = current_agent
        vm = _require_vm(db, agent.vm_name)

        # Validate both declaration inputs before persisting either one. They
        # form one candidate effective declaration and one retry state.
        from agentworks.instance_specs import decode_stored_overlay, parse_instance_spec
        from agentworks.resources.access import ensure_recipe_enabled

        supplied_overlay = spec is not None
        normalized_spec = "{}" if spec == "" else spec
        parsed_overlay = None if normalized_spec is None else parse_instance_spec("agent", normalized_spec)
        candidate_template = agent.template if update_template is None else update_template
        base = resolve_template_with_provenance(registry, candidate_template).value.harness_integrations
        original_overlay = db.instance_state.get_desired_overlay("agent", name) if parsed_overlay is None else None
        candidate_overlay = parsed_overlay
        if original_overlay is not None:
            candidate_overlay = cast(
                "InstanceOverlay[BaseModel]", decode_stored_overlay(original_overlay, legacy_user_base=base)
            )
        if parsed_overlay is not None and not parsed_overlay.payload.value:
            candidate_overlay = None

        if update_template is not None:
            # An undeclared re-point already failed resolving its base above. Refuse
            # one to a disabled-recipe template BEFORE persisting it too, so a
            # refused reinit never leaves the DB row pointing at the refused
            # template (mirrors create's "gate before any DB / VM / realize work").
            ensure_recipe_enabled(registry, "agent-template", update_template)
        layered_agent_tmpl = resolve_template_with_provenance(
            registry,
            candidate_template,
            overlay=None if candidate_overlay is None else cast("AgentTemplate", candidate_overlay.declaration),
            instance_name=name,
        )
        agent_tmpl = layered_agent_tmpl.value
        from agentworks.resources.live_publish import project_agent_live_resource

        pending = project_agent_live_resource(
            name=name,
            vm_name=agent.vm_name,
            template_name="default" if candidate_template is None else candidate_template,
            layered=layered_agent_tmpl,
        )
        registry = load_request_registry(
            config,
            live_database=db,
            pending_publishers=(lambda target: target.add_live(pending),),
        )
        from agentworks.instance_specs import ensure_effective_references_enabled

        ensure_effective_references_enabled(registry, pending.outbound)

        # Refuse a recipe drawing on a disabled plugin's declarable resource before
        # the reinit realize (Phase 7, LLD b). A repoint already gated above
        # (pre-persist); this is the sole gate on the no-repoint path and a cheap
        # idempotent re-check after a repoint. Drift guard:
        # tests/agents/test_recipe_gate_drift.py.
        ensure_recipe_enabled(registry, "agent-template", agent_tmpl.name)

        from agentworks.instance_specs import replace_agent_overlay, report_overlay_outcome

        previous_template = "default" if agent.template is None else agent.template
        with db.transaction():
            if update_template is not None:
                db.update_agent_template(name, update_template)
                agent.template = update_template
            overlay_outcome = replace_agent_overlay(
                db,
                name,
                parsed_overlay,
                supplied=supplied_overlay,
            )
        selected_template = "default" if agent.template is None else agent.template
        if selected_template != previous_template:
            output.info(
                f"Agent '{name}' template binding saved as {selected_template!r} (previously {previous_template!r}). "
                "The binding remains if setup fails; use --update-template to choose a different template."
            )
        saved_declaration = _reinit_declaration(db, name)

    try:
        # BUILD: the live agent from its row, plus the resolved template
        # whose declared credentials become edges (the template is a
        # planned-ops participant at reinit: the materials rewrite needs
        # its tokens, so they must join the boundary union). The live
        # agent's row carries no template edge, so the walk is multi-root.
        from agentworks.agents.nodes import (
            agent_template_node,
            live_agent_node,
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
        agent_node = live_agent_node(agent, vm_node)
        tmpl_node = agent_template_node(registry, agent_tmpl)
        nodes = walk(agent_node, tmpl_node)
        for secret_name in secret_union(nodes):
            resolver.register_name(secret_name)

        from agentworks.harness_setup.lifecycle import prepare_agent_setup
        from agentworks.recheck import layer_inputs

        # The VM's and agent's layers the setup is prepared from, compared again under the set.
        layers = layer_inputs(db, vm, agent=db.get_agent(name))
        setup_inputs = prepare_agent_setup(db, registry, vm=vm, name=name, template=agent_tmpl)
        if setup_inputs is not None:
            setup_inputs.register(resolver, registry)

        scope = OperationScope(
            level=ScopeLevel.AGENT,
            system_slug=db.get_setting(SYSTEM_SLUG_KEY) or None,
            vm=agent.vm_name,
            agent=name,
        )
    except BaseException:
        from agentworks.instance_specs import render_overlay_outcome

        render_overlay_outcome(overlay_outcome)
        raise

    from agentworks.vms.manager import require_vm_ssh_boundary

    with contextlib.ExitStack() as stack:
        stack.enter_context(report_overlay_outcome(overlay_outcome))
        require_vm_ssh_boundary(db, config, vm)
        stack.enter_context(
            activation_gate(
                vm_node,
                gate_secret_resolver(config, registry, resolver),
            )
        )
        # Git tokens, site config, and active setup inputs resolve in one pass.
        # Setup env is delivered only to integration methods; install commands
        # retain their existing hermetic runners.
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

        # Every prompt is answered: the final set is held from here, and what
        # the setup was prepared from is read again under it.
        held = stack.enter_context(vm_node.locked(request))
        # The body runs on the row the gate admitted, the one compared here.
        vm = vm_node.row
        require_vm_unchanged(db, vm)
        require_unchanged("agent", name, agent_fields(agent), agent_fields(db.get_agent(name)))
        require_unchanged("agent", name, saved_declaration, _reinit_declaration(db, name))
        require_layers_unchanged(db, "agent", name, layers, vm_name=vm.name, agent_name=name)
        require_request_unchanged("agent", name, request, agent_reinit_request(db, agent))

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

        from agentworks.harness_setup.lifecycle import require_prepared_setup

        require_prepared_setup(db, "agent", name, ("agent",), () if setup_inputs is None else (setup_inputs,))
        setup_failures: list[SetupFailure] = []
        native_setup = None
        with output.section("Agent Initialization"):
            from agentworks.agents.initializer import create_agent_on_vm
            from agentworks.execution.oplog import OperationLogFile

            log = OperationLogFile(
                vm.name,
                "agent-reinit",
                redactions=tuple(dict.fromkeys((*git_redactions, *(resolver.values.values() if setup_inputs else ())))),
            )
            try:
                try:
                    from agentworks.vms.admin_templates import resolve_live_template as resolve_admin_template
                    from agentworks.vms.templates import resolve_live_template as resolve_vm_template

                    create_agent_on_vm(
                        vm,
                        config,
                        registry,
                        agent_tmpl,
                        agent.linux_user,
                        agent_name=agent.name,
                        credential_requests=credential_ops,
                        logger=log,
                        admin_git_force_safe_directory=resolve_admin_template(
                            db,
                            registry,
                            vm.name,
                            vm.admin_template,
                        ).git_force_safe_directory,
                        mise_enabled=resolve_vm_template(db, registry, vm.name, vm.template).mise_enabled,
                    )

                    if setup_inputs is not None:
                        from agentworks.harness_setup.lifecycle import apply_agent_setup

                        native_setup = apply_agent_setup(
                            db,
                            config,
                            registry,
                            inputs=setup_inputs,
                            failures=setup_failures,
                            vm=vm,
                            username=agent.linux_user,
                            values=resolver.values,
                            logger=log,
                            held=held,
                            operation="agent-reinit",
                        )

                    # Reconcile the agent's recorded workspace grants onto the
                    # VM. reinit shares create_agent_on_vm with the create path
                    # but not realize's grant pass, so when the user step
                    # recreates a truly-gone Linux user (issue #252) the fresh
                    # user lands with no workspace group memberships while the
                    # DB grant rows survive untouched. The agent would then hold
                    # grants in the DB but no on-VM access (issue #280); this
                    # repairs that.
                    #
                    # We reconcile from the recorded grant ROWS
                    # (list_granted_workspaces), not from the live workspace set.
                    # This one query is uniform across grant types: explicit,
                    # grant_all, and implicit (session-tied) grants all
                    # materialize rows, so it covers every kind with no per-type
                    # branching. grant_all needs no special case: enabling it
                    # materializes an explicit row per workspace, and the create
                    # and workspace-create paths keep that in sync, so for a
                    # grant_all agent the rows normally equal the live workspace
                    # set. That sync is a maintained convention, not an
                    # unbreakable invariant (e.g. copy_workspace does not
                    # materialize grant_all rows today, issue #321), so the two
                    # can legitimately diverge. reinit deliberately reconciles the
                    # recorded ledger rather than re-deriving membership from the
                    # grant_all flag: a missing row means the agent is not granted
                    # that workspace yet, and reinit reflecting that (no access) is
                    # more honest than papering over a materialization gap by
                    # self-healing from the flag. The gap is fixed at its source
                    # (issue #321), not masked here.
                    #
                    # join_workspace_group is idempotent (usermod -aG, after
                    # groupadd -f for a workspace the set holds), so running it
                    # unconditionally is a no-op on the already-member branch
                    # and a repair on the recreate branch. A grant row the
                    # set does not cover was written after the set was taken,
                    # by a workspace create's grant-all pass, and that
                    # workspace can be deleted meanwhile, so its group is only
                    # joined, never created: a group already gone means the
                    # workspace is being deleted, and it is skipped. This
                    # reconciles ON-VM state only: the grant rows already
                    # exist, so we do NOT re-insert them.
                    from agentworks.agents.grants import join_workspace_group
                    from agentworks.workspaces.backends.vm import admin_access

                    reconciled = 0
                    for ws_name in db.list_granted_workspaces(name):
                        granted_ws = db.get_workspace(ws_name)
                        if granted_ws is None:
                            # list_granted_workspaces returned this name, so
                            # the agent (and its grant row) exist, but the
                            # workspace row is gone. workspace deletion is
                            # supposed to sweep an agent's grants
                            # (revoke_workspace_grants), so a grant row
                            # pointing at a deleted workspace is an invariant
                            # violation, a bookkeeping bug elsewhere.
                            #
                            # We deliberately do NOT delete the stale row here.
                            # reinit's job is to reconcile ON-VM state to the
                            # recorded grants, not to mutate the grant ledger;
                            # silently sweeping the row would hide the upstream
                            # bug, so warning and skipping is the conservative
                            # repair. It is also non-fatal: reinit must not crash
                            # on stale DB state, so we skip this workspace and
                            # reconcile the rest. Any other failure (SSH / sudo)
                            # propagates through the wrapper below, exactly like
                            # create_agent_on_vm.
                            output.warn(
                                f"agent '{name}': skipping stale grant for workspace "
                                f"'{ws_name}' (workspace no longer exists)"
                            )
                        elif join_workspace_group(
                            admin_access(vm, config, log), held, granted_ws, name, agent.linux_user
                        ):
                            reconciled += 1
                        else:
                            output.detail(
                                f"agent '{name}': skipped workspace '{ws_name}': its group is gone, "
                                "so it is being deleted"
                            )

                    from agentworks.legacy_claude import checkpoint_conversion, legacy_component

                    # Only a stored legacy overlay has a conversion to commit;
                    # skip the write transaction, and its lock wait, otherwise.
                    if (
                        candidate_overlay is not None
                        and not setup_failures
                        and original_overlay is not None
                        and legacy_component(original_overlay) is not None
                    ):
                        with db.transaction():
                            checkpoint_conversion(db, original_overlay, candidate_overlay.payload)

                    # Confirm the repair to an operator recovering a truly-gone
                    # user. reconciled counts the grants whose group add ran;
                    # some may have been idempotent no-ops (add_to_workspace_group
                    # cannot report whether membership actually changed), hence
                    # "Reconciled", not "Repaired". Stay silent when there was
                    # nothing to reconcile.
                    if reconciled:
                        output.info(f"Reconciled {output.count(reconciled, 'workspace grant')}")
                except KeyboardInterrupt:
                    output.warn(
                        f"Cancelling agent reinit '{name}'. The agent may be in a partial state. "
                        f"Re-run 'agent reinit {name}' to retry. Operation log: {log.display_path}"
                    )
                    raise
                except AgentworksError as error:
                    if error.entity_kind is None and error.entity_name is None:
                        error.entity_kind = "agent"
                        error.entity_name = name
                    raise
                except Exception as e:
                    raise ExternalError(
                        f"reinitializing agent: {e}",
                        entity_kind="agent",
                        entity_name=name,
                        hint=f"Operation log: {log.display_path}",
                    ) from e
            finally:
                log.close()

            # Refresh operator SSH config (declarative rebuild; picks up any
            # config changes that affect the per-agent block).
            from agentworks.ssh_config import sync_ssh_config

            sync_ssh_config(config, db)

        # The section is closed: the terminal outcome line renders at
        # column 0 via result(), matching the reference create/restart
        # flows.
        raise_setup_failures(setup_failures)
        from agentworks.harness_setup.outcomes import setup_completion_suffix

        output.result(f"Agent '{name}' reinitialized{setup_completion_suffix(native_setup)}")
