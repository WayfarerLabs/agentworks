"""Session-domain node implementations.

The session node HOLDS its harness integration capability instance and composes it;
the harness integration is ``Readiness``-only, never walked. The headline
construction contract: the factory passes the SAME agent-node object as
both the session's dependency edge and the harness integration's ``target``, one
object per node, so when the orchestrator flips the agent realized, the
harness integration sees it. Two constructions of "the same" agent would leave the
harness integration watching an object nobody flips, deferring forever.

The harness integration owns the four-way readiness fork the operation scope's LEVEL
makes explicit (``capabilities/harness_integration/base.py``):

- out of scope for the level (a system-scoped doctor scan reaching a
  session): SKIP, legitimately, a no-op;
- in scope, target pending: DEFER to runup (the probe needs a real
  user on a real VM);
- in scope, target realized: PROBE now (the earlier-failure win for
  existing agents);
- in scope, target absent: a LOUD error (a selection bug, never a
  silent skip).

The node is the rich consuming resource of ``capabilities/README.md``:
its ``preflight`` / ``runup`` fan into the held harness integration's, and the
harness integration's declared config-secret references surface through the node's
``config_secret_refs`` (the preflight sweep's prediction input), with
the bare-name ``secret_refs`` union derived from them (empty for the
built-ins, plumbing present).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.errors import StateError

if TYPE_CHECKING:
    from agentworks.capabilities.base import RunContext
    from agentworks.capabilities.feature import Feature
    from agentworks.capabilities.harness_integration import HarnessIntegration
    from agentworks.config import Config
    from agentworks.db import Database, SessionRow
    from agentworks.orchestration.node import Node
    from agentworks.owner_setup.outcomes import Redactor
    from agentworks.resources.reference import ResourceReference
    from agentworks.vms.nodes import LiveVMNode
    from agentworks.workspaces.nodes import LiveWorkspaceNode, PendingWorkspaceNode

    from ..agents.nodes import LiveAgentNode, PendingAgentNode
    from .templates import ResolvedSessionTemplate

    type AgentNode = LiveAgentNode | PendingAgentNode
    type WorkspaceNode = LiveWorkspaceNode | PendingWorkspaceNode


class LiveSessionNode:
    """An existing session, from its DB row: edges to its agent (or
    none in admin mode), workspace, and VM nodes; composes its held
    harness_integration (whose target, an existing agent, is realized, so the probe
    fires at preflight: the earlier-failure win)."""

    def __init__(
        self,
        row: SessionRow,
        harness_integration: HarnessIntegration,
        agent: AgentNode | None,
        workspace: WorkspaceNode,
        vm: LiveVMNode,
        *,
        harness_integration_state: dict[str, object],
        features: tuple[Feature, ...],
    ) -> None:
        self._row = row
        self._harness_integration = harness_integration
        self._agent = agent
        self._workspace = workspace
        self._vm = vm
        self._harness_integration_state = harness_integration_state
        self._features = features

    @property
    def key(self) -> str:
        return f"session/{self._row.name}"

    @property
    def row(self) -> SessionRow:
        return self._row

    @property
    def harness_integration(self) -> HarnessIntegration:
        """The held harness_integration instance, for the ``start`` call site.
        Readiness is composed through :meth:`preflight` /
        :meth:`runup`; the op surface is driven directly by the
        service-layer operation."""
        return self._harness_integration

    @property
    def harness_integration_state(self) -> dict[str, object]:
        """The session's FULL ``harness_integration_state`` blob, namespaced by
        harness integration name. The held harness integration's ``state`` is a shared sub-object
        of this dict (``_harness_integration_for_template`` wires them), so harness integration
        mutations during an op are visible here; the manager persists
        THIS after the op, keeping foreign harness integrations' namespaces intact
        across a template's harness_integration switch."""
        return self._harness_integration_state

    def deps(self) -> tuple[Node, ...]:
        deps: tuple[Node, ...] = (self._workspace, self._vm)
        if self._agent is not None:
            deps = (self._agent, *deps)
        return deps

    @property
    def features(self) -> tuple[Feature, ...]:
        """The session's bound feature instances, in declaration order, for the launch to run."""
        return self._features

    def secret_refs(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(ref.name for ref in self.config_secret_refs()))

    def config_secret_refs(self) -> tuple[ResourceReference, ...]:
        # The harness_integration_config secrets, as the harness_integration's declared full
        # references (owner/usage-bearing, sourced to the session
        # template), then each activated feature's, its private inputs' among
        # them. The preflight sweep predicts resolvability over
        # these; the session itself does not, because how a secret gets
        # a value is the operation's concern and not the session's.
        return (
            *self._harness_integration.config_secret_refs(),
            *(ref for feature in self._features for ref in feature.config_secret_refs()),
        )

    def preflight(self, ctx: RunContext) -> None:
        """Fan into the held harness_integration's readiness fork.

        Deliberately NO ``require_declared_refs`` intactness check over
        the harness_integration refs, unlike the vm-site and git-credential nodes.
        The dangling-declaration case that check guards (a disabled
        plugin's session-template, whose referenced secrets the R12
        materialization pass leaves unmaterialized) is refused at every
        factory call site by the drift-guard-pinned
        ``ensure_recipe_enabled`` gate, before a node exists; the
        sibling ``ensure_harness_integration_enabled`` gate at the same sites
        refuses the OTHER disabled state (a disabled harness_integration under a
        still-ready template, whose secrets stay materialized and so
        never dangle). The session nodes also thread no registry
        (the R14 gate comments lean on that fact), so the check would
        add a registry edge to guard a state the call-site gates
        already make unreachable.
        """
        self._harness_integration.preflight(ctx)

    def runup(self, ctx: RunContext) -> None:
        self._harness_integration.runup(ctx)


class PendingSessionNode:
    """The session a create command will make: name chosen up front,
    edges attached at construction, holding its harness_integration whose ``target``
    IS the same agent object as the dependency edge (the one-object
    contract this module's docstring pins)."""

    def __init__(
        self,
        db: Database,
        config: Config,
        name: str,
        harness_integration: HarnessIntegration,
        agent: AgentNode | None,
        workspace: WorkspaceNode,
        vm: LiveVMNode,
        *,
        harness_integration_state: dict[str, object],
        features: tuple[Feature, ...],
    ) -> None:
        self._db = db
        self._config = config
        self._name = name
        self._harness_integration = harness_integration
        self._agent = agent
        self._workspace = workspace
        self._vm = vm
        self._harness_integration_state = harness_integration_state
        self._features = features
        self._realized = False

    @property
    def key(self) -> str:
        return f"session/{self._name}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def harness_integration(self) -> HarnessIntegration:
        """The held harness_integration instance, for the ``start`` call site.
        Readiness is composed through :meth:`preflight` /
        :meth:`runup`; the op surface is driven directly by the
        service-layer operation."""
        return self._harness_integration

    @property
    def harness_integration_state(self) -> dict[str, object]:
        """The session's FULL ``harness_integration_state`` blob, namespaced by
        harness integration name. The held harness integration's ``state`` is a shared sub-object
        of this dict (``_harness_integration_for_template`` wires them), so harness integration
        mutations during an op are visible here; the manager persists
        THIS after the op, keeping foreign harness integrations' namespaces intact
        across a template's harness_integration switch."""
        return self._harness_integration_state

    def deps(self) -> tuple[Node, ...]:
        deps: tuple[Node, ...] = (self._workspace, self._vm)
        if self._agent is not None:
            deps = (self._agent, *deps)
        return deps

    @property
    def features(self) -> tuple[Feature, ...]:
        """The session's bound feature instances, in declaration order, for the launch to run."""
        return self._features

    def secret_refs(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(ref.name for ref in self.config_secret_refs()))

    def config_secret_refs(self) -> tuple[ResourceReference, ...]:
        # The harness_integration_config secrets, as the harness_integration's declared full
        # references (owner/usage-bearing, sourced to the session
        # template), then each activated feature's, its private inputs' among
        # them. The preflight sweep predicts resolvability over
        # these; the session itself does not, because how a secret gets
        # a value is the operation's concern and not the session's.
        return (
            *self._harness_integration.config_secret_refs(),
            *(ref for feature in self._features for ref in feature.config_secret_refs()),
        )

    def preflight(self, ctx: RunContext) -> None:
        """Fan into the held harness_integration's readiness fork.

        Deliberately NO ``require_declared_refs`` intactness check over
        the harness_integration refs, unlike the vm-site and git-credential nodes.
        The dangling-declaration case that check guards (a disabled
        plugin's session-template, whose referenced secrets the R12
        materialization pass leaves unmaterialized) is refused at every
        factory call site by the drift-guard-pinned
        ``ensure_recipe_enabled`` gate, before a node exists; the
        sibling ``ensure_harness_integration_enabled`` gate at the same sites
        refuses the OTHER disabled state (a disabled harness_integration under a
        still-ready template, whose secrets stay materialized and so
        never dangle). The session nodes also thread no registry
        (the R14 gate comments lean on that fact), so the check would
        add a registry edge to guard a state the call-site gates
        already make unreachable.
        """
        self._harness_integration.preflight(ctx)

    def runup(self, ctx: RunContext) -> None:
        self._harness_integration.runup(ctx)

    @property
    def realized(self) -> bool:
        return self._realized

    def mark_realized(self) -> None:
        if self._realized:
            raise StateError(
                f"{self.key} was already marked realized; the pending-to-realized flip is one-way and once."
            )
        self._realized = True

    def clean_partial_state(self, redactor: Redactor) -> None:
        """Clean up the session's PARTIAL realization artifacts: the
        agent's workspace-group membership (when no other grant
        remains), then the DB row and the implicit workspace grant.

        This is a partial-state cleaner by parity with the imperative
        session-internal rollback: it runs when the realizing slice
        fails mid-way (any of its artifacts may or may not exist yet),
        so every step is best-effort, warns on failure, and never
        raises; a raise here would mask the original error the caller
        is unwinding for. A COMPLETED session (tmux server up) is
        never torn down at all: session create's completed-session
        window is deliberately non-rollbackable, matching the
        imperative shape, so this method is only ever driven against
        partial state. ``redactor`` covers the command's resolved
        secrets, which an error a warning quotes may hold.
        """
        from agentworks import output

        if self._agent is not None and not self._remove_last_membership(self._agent, redactor):
            return
        try:
            self._db.delete_session(self._name)
        except Exception as e:
            output.warn(f"rollback: failed to delete session row '{self._name}': {redactor.sanitize(str(e))}")
        if self._agent is None:
            return
        try:
            self._db.delete_agent_grant(self._agent.name, self._workspace.name, "implicit", session_name=self._name)
        except Exception as e:
            output.warn(
                f"rollback: failed to revoke implicit grant for agent "
                f"'{self._agent.name}' on workspace '{self._workspace.name}': {redactor.sanitize(str(e))}"
            )

    def _remove_last_membership(self, agent: AgentNode, redactor: Redactor) -> bool:
        """Remove the agent's workspace-group membership when this session's grant is its last there.

        Returns whether the rows may go: a removal that failed keeps the
        session and grant rows, so ``agw session delete`` retries it.
        """
        from agentworks import output
        from agentworks.agents.grants import holds_other_grant, remove_from_workspace_group

        agent_name = agent.name
        workspace_name = self._workspace.name
        try:
            if holds_other_grant(self._db, agent_name, workspace_name, grant_type="implicit", session_name=self._name):
                return True
            # Re-read the VM row: the activation gate may have
            # updated its Tailscale address since node construction.
            vm_row = self._db.get_vm(self._vm.row.name) or self._vm.row
            remove_from_workspace_group(
                vm_row,
                self._config,
                self._db,
                agent.linux_user,
                workspace_name,
                logger=None,
            )
        except Exception as e:
            output.warn(
                f"rollback: failed to remove agent '{agent_name}' from workspace '{workspace_name}' group: "
                f"{redactor.sanitize(str(e))}. "
                f"Session '{self._name}' and its grant are kept; remove them with 'agw session delete {self._name}'."
            )
            return False
        return True


def _harness_integration_for_template(
    template: ResolvedSessionTemplate,
    *,
    session_name: str,
    target: AgentNode | None,
    admin: bool,
    vm: LiveVMNode,
    workspace: WorkspaceNode,
    state: dict[str, object],
    last_started_at: str | None = None,
) -> HarnessIntegration:
    """Build the harness integration the session node holds, from the resolved
    template's ``(harness_integration, harness_integration_config)`` pair.

    The resolver has already required an explicit effective selection and
    merged the config, so this reads
    ``resolved.harness_integration`` / ``resolved.harness_integration_config`` directly; the
    session-template name is the config owner (error framing), and the
    session's captured identity (``session_name``, ancestors, and the
    one-object ``target``) is the harness integration's own, distinct from the
    operation scope it later reads a LEVEL off of.

    ``state`` is the session's FULL ``harness_integration_state`` blob, namespaced by
    harness integration name (``{"claude-code": {...}}``): ``{}`` for a fresh create
    (no row yet), or the stored blob on a live session, so a value minted
    on create (``claude-code``'s session id) survives to later starts. This
    seam is the ONE place the namespacing happens: the harness integration is
    constructed with only its own namespace, the SAME dict object that
    sits in the full blob, so the harness integration's in-place mutation keeps the
    blob current and the manager persists the caller-held full blob (the
    node's ``harness_integration_state``) after the op. A harness integration never sees another
    integration's keys, so re-pointing a session's template at a different harness integration
    cannot leak one integration's state into another, and the old integration's namespace survives
    a switch away and back. A stored
    namespace value that is not a dict degrades to empty with a warning,
    mirroring ``db/converters._parse_harness_integration_state``'s malformed-blob
    philosophy (this seam only runs on the create/start/restart paths, so
    the warning lands in op output).
    """
    from agentworks.capabilities.harness_integration import harness_integration_for

    harness_integration_cls = harness_integration_for(template.harness_integration)
    # Compatibility (pre-namespacing harness_integration_state): DELETE on the next
    # major release. Rows written before the blob was namespaced carry
    # ``claude-code``'s keys at the top level; the hook adopts them into
    # that harness integration's namespace ahead of the split below.
    harness_integration_cls.hoist_legacy_state(state)
    raw_namespace = state.get(harness_integration_cls.name)
    if harness_integration_cls.name in state and not isinstance(raw_namespace, dict):
        from agentworks import output

        output.warn(
            f"session '{session_name}': ignoring malformed harness_integration_state "
            f"namespace {harness_integration_cls.name!r} (expected a JSON object, got "
            f"{type(raw_namespace).__name__}); treating it as empty."
        )
    namespace: dict[str, object] = raw_namespace if isinstance(raw_namespace, dict) else {}
    state[harness_integration_cls.name] = namespace
    return harness_integration_cls(
        template.name,
        template.harness_integration_config,
        session_name=session_name,
        vm_name=vm.row.name,
        workspace_name=workspace.name,
        workspace_path=workspace.workspace_path,
        target=target,
        admin=admin,
        state=namespace,
        last_started_at=last_started_at,
    )


def pending_session_node(
    db: Database,
    config: Config,
    name: str,
    template: ResolvedSessionTemplate,
    *,
    agent: AgentNode | None,
    admin: bool,
    workspace: WorkspaceNode,
    vm: LiveVMNode,
    features: tuple[Feature, ...],
) -> PendingSessionNode:
    """Build the pending ``session/<name>`` node.

    ``agent`` (or ``admin=True``) is the launch identity: the SAME
    object is wired as the session's dependency edge AND as the held
    harness integration's ``target``, by construction, so the harness integration observes the
    orchestrator's ``mark_realized`` flip. Exactly one of ``agent`` /
    ``admin`` must be given (the session-scope invariant).

    HARNESS INTEGRATION ENABLEMENT GATE: this factory threads no registry, so it
    cannot check whether the template's harness integration is a disabled plugin. Every
    caller MUST call ``ensure_harness_integration_enabled(registry, template.harness_integration)``
    first; the drift guard ``test_every_session_factory_caller_gates_the_harness_integration``
    pins that a future caller cannot silently bypass it.

    ``features`` are the template's activations as the caller bound them
    (``bind_session_features``, which needs the registry this factory does
    not thread). They are required, so no caller builds a session node
    without deciding them."""
    if (agent is not None) == admin:
        raise StateError(
            f"session '{name}': exactly one of an agent node or "
            f"admin=True must be given (the session runs as one of them)."
        )
    harness_integration_state: dict[
        str, object
    ] = {}  # fresh create: no row yet, so the harness integration starts blank
    harness_integration = _harness_integration_for_template(
        template,
        session_name=name,
        target=agent,
        admin=admin,
        vm=vm,
        workspace=workspace,
        state=harness_integration_state,
    )
    return PendingSessionNode(
        db,
        config,
        name,
        harness_integration,
        agent,
        workspace,
        vm,
        harness_integration_state=harness_integration_state,
        features=features,
    )


def live_session_node(
    row: SessionRow,
    template: ResolvedSessionTemplate,
    *,
    agent: AgentNode | None,
    workspace: WorkspaceNode,
    vm: LiveVMNode,
    features: tuple[Feature, ...],
) -> LiveSessionNode:
    """Build the live ``session/<name>`` node from its row, with the
    same one-object target wiring as the pending factory.

    Admin mode comes from the ROW'S word (``agent_name`` is null),
    never from the ``agent`` argument's absence: inferring admin from a
    missing argument would structurally disable the fork's loud branch
    (an agent-mode row handed no agent node would silently probe the
    admin user instead of raising). The factory cross-checks both
    directions and raises on mismatch.

    HARNESS INTEGRATION ENABLEMENT GATE: this factory threads no registry, so it
    cannot check whether the template's harness integration is a disabled plugin. Every
    caller MUST call ``ensure_harness_integration_enabled(registry, template.harness_integration)``
    first; the drift guard ``test_every_session_factory_caller_gates_the_harness_integration``
    pins that a future caller cannot silently bypass it.

    ``features`` are the template's activations as the caller bound them
    (``bind_session_features``, which needs the registry this factory does
    not thread). They are required, so no caller builds a session node
    without deciding them."""
    if row.agent_name is not None:
        if agent is None:
            raise StateError(
                f"session '{row.name}' runs as agent "
                f"'{row.agent_name}' but no agent node was handed to "
                f"the factory; refusing to fall back to admin mode."
            )
        if agent.name != row.agent_name:
            raise StateError(
                f"session '{row.name}' runs as agent "
                f"'{row.agent_name}' but the handed agent node is "
                f"'{agent.name}'; the row's word and the graph must "
                f"agree."
            )
    elif agent is not None:
        raise StateError(
            f"session '{row.name}' is an admin session but an agent node ('{agent.name}') was handed to the factory."
        )
    harness_integration_state = row.harness_integration_state  # stored full blob; a create-minted id survives
    harness_integration = _harness_integration_for_template(
        template,
        session_name=row.name,
        target=agent,
        admin=row.agent_name is None,
        vm=vm,
        workspace=workspace,
        state=harness_integration_state,
        last_started_at=row.last_started_at,
    )
    return LiveSessionNode(
        row,
        harness_integration,
        agent,
        workspace,
        vm,
        harness_integration_state=harness_integration_state,
        features=features,
    )
