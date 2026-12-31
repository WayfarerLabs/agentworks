"""Base interface for session harness integrations.

A harness integration is a capability (see ``capabilities/README.md``): it DECLARES
the shape of its own config block as a model
(``config_model``, which the core validates against), owns the
session's launch-target readiness (the required-commands probe and the
skip/defer/probe/error fork), and produces the tmux pane command string
that runs the workload as its single op (``start(intent=...)``). Unlike the
thin-wrapper git-credential capability, a harness integration is HELD by a rich
consuming node (the session node), which composes its readiness rather
than walking it (``capabilities/README.md``: "Rich (session over
harness integration)").

The harness integration addresses the tool through its OWN construction-time
identity (``session_name``, its ``target`` object) and reads only the
LEVEL off the operation scope; the scope's name fields are error framing
and the SESSION-level identity guard (:meth:`_check_identity`), never
addressing.
"""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, Protocol, Self

from agentworks.artifacts.application import ArtifactApplication
from agentworks.capabilities.base import Capability, ScopeLevel
from agentworks.command_checks import check_required_commands
from agentworks.env.identity import LAUNCH_IDENTITY_ENV
from agentworks.errors import StateError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import BaseModel

    from agentworks.artifacts.application import SessionArtifactContext
    from agentworks.capabilities.base import OperationScope, RunContext
    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.harness_integration.setup import (
        SetupGap,
        SetupReadiness,
        UserSetupInvocation,
        VMSetupInvocation,
        WorkspaceSetupInvocation,
    )
    from agentworks.execution.access import VMAccess
    from agentworks.resources.reference import ResourceReference

    # Structural, TYPE_CHECKING-only: the harness integration satisfies Readiness and
    # reads a target's ``.realized`` / ``.name``, but capabilities/harness_integration/
    # must not import orchestration/ or sessions/ at runtime (layering
    # rule, FRD R1 / HLA package layout). A Protocol keeps the type
    # without the import edge. The members are read-only properties (the
    # harness integration only READS them): the real agent nodes expose ``name`` /
    # ``realized`` as read-only ``@property``, which a read-write
    # attribute Protocol would not structurally satisfy.
    class _Target(Protocol):
        @property
        def name(self) -> str: ...
        @property
        def realized(self) -> bool: ...


@dataclass(frozen=True)
class HarnessStart:
    """An implemented harness launch decision.

    ``environment`` holds private variables for this one launch. Core adds
    them to the launched process's environment over any same-named variable
    from the session's scopes, and stores and prints none. A secret value here
    must be, unaltered, one the integration's config declares: the operation
    redacts the values it resolved, not ones derived from them. Names core
    manages (``AGENTWORKS_*`` and the launch identity) are refused.
    """

    command: str
    note: str | None = None
    artifacts: ArtifactApplication = ArtifactApplication()
    environment: Mapping[str, str] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class HarnessStartNotImplemented:
    """The integration does not implement the requested launch intent."""


type HarnessStartResult = HarnessStart | HarnessStartNotImplemented


class HarnessLaunchIntent(StrEnum):
    """Why core is asking an integration to choose a launch.

    Create and force-new both require a fresh conversation. Resume-only
    requires existing resumable state. Resume-or-new prefers that state but
    may start fresh when none exists.
    """

    CREATE = "create"
    RESUME_ONLY = "resume-only"
    RESUME_OR_NEW = "resume-or-new"
    FORCE_NEW = "force-new"

    @property
    def starts_fresh(self) -> bool:
        """Whether this launch must avoid resuming prior harness state."""
        return self in {HarnessLaunchIntent.CREATE, HarnessLaunchIntent.FORCE_NEW}


def require_implemented_start(
    result: HarnessStartResult,
    *,
    intent: HarnessLaunchIntent,
    harness_integration_name: str,
    session_name: str,
) -> HarnessStart:
    """Return an implemented launch or raise core's unsupported-intent error."""
    if isinstance(result, HarnessStart):
        managed = sorted(
            name for name in result.environment if name.startswith("AGENTWORKS_") or name in LAUNCH_IDENTITY_ENV
        )
        if managed:
            raise StateError(
                f"session '{session_name}': harness integration '{harness_integration_name}' set "
                f"{', '.join(managed)}, which Agentworks manages",
                entity_kind="session",
                entity_name=session_name,
            )
        return result
    if isinstance(result, HarnessStartNotImplemented):
        raise StateError(
            f"session '{session_name}': harness integration '{harness_integration_name}' "
            f"does not implement launch intent '{intent.value}'",
            entity_kind="session",
            entity_name=session_name,
            hint="Choose a harness integration that implements this intent, or request a different launch policy.",
        )
    raise StateError(
        f"session '{session_name}': harness integration '{harness_integration_name}' returned "
        f"invalid result type '{type(result).__name__}' for launch intent '{intent.value}'",
        entity_kind="session",
        entity_name=session_name,
        hint="Update the harness integration to implement contract version 8.",
    )


def require_commands(
    commands: tuple[str, ...],
    access: VMAccess,
    *,
    harness_integration_name: str,
    template_name: str,
    session_name: str,
    target_label: str,
) -> None:
    """Probe every required command with ``command -v <cmd>`` in the
    account's login and interactive shell (``check_required_commands``),
    the same startup the tmux pane command gets. Matters because PATH
    additions can live in any of the dotfiles those flags source:

    - ``-l`` (login): /etc/profile, ~/.profile, ~/.bash_profile,
      where mise activation and the agentworks profile fragments
      live.
    - ``-i`` (interactive): ~/.bashrc, ~/.zshrc, and any user PATH
      addition guarded by ``[[ $- == *i* ]]`` or ``[ -n "$PS1" ]``.

    The probe runs without a PTY, so shells may emit a "no job control in
    this shell" warning when started interactive. The warning lands on
    stderr, which the probe discards, and does not change the status.

    One residual gap: tools that gate PATH on ``[[ -t 0 ]]`` (real
    TTY check) won't be visible to the probe. Closing that would
    require requesting a PTY for the probe, which has its own side
    effects. PATH mutations gated on a real TTY are rare; leaving
    uncovered for now.

    Without this check, a missing binary surfaces only as a cryptic
    downstream failure: the pane command dies instantly, the fresh
    per-session tmux server exits, and the next tmux request fails
    against a now-dead socket. Checking up front turns
    that into an actionable error with no partial state to roll
    back (and, for restart, with the old session still running).

    ``target_label`` is passed in (not recomputed): a shared helper
    takes no ``self``, so the caller derives the label the same way the
    imperative call sites do (``VM '<vm>'`` in admin/no-target mode,
    ``agent '<name>'`` otherwise) and hands it in.
    """
    missing = check_required_commands(commands, access)
    if not missing:
        return
    joined = ", ".join(repr(c) for c in missing)
    verb = "is" if len(missing) == 1 else "are"
    raise StateError(
        f"the '{harness_integration_name}' harness integration (session-template "
        f"'{template_name}') requires {joined}, which {verb} not "
        f"installed or not on PATH for {target_label}.",
        entity_kind="session",
        entity_name=session_name,
        hint=(
            f"Install the missing command(s) on {target_label}, or "
            "create the session with a different template "
            "(--template)."
        ),
    )


@dataclass(frozen=True, kw_only=True)
class SessionBinding:
    """The existing session identity and mutable conversation namespace."""

    session_name: str
    vm_name: str
    workspace_name: str
    workspace_path: str
    target: _Target | None
    admin: bool
    state: dict[str, object]
    last_started_at: str | None = None
    artifact_context: SessionArtifactContext | None = None
    context_values: Mapping[str, str] = field(default_factory=dict)
    launch_intent: HarnessLaunchIntent = HarnessLaunchIntent.RESUME_OR_NEW


class HarnessIntegration(Capability):
    """Capability: configures, runs, and manages one session's workload.

    A harness integration owns the launch-target readiness fork and the
    required-commands probe, and it ADDS the :meth:`start` operation the
    session's service layer consumes to build the tmux pane.

    Subclasses (``ShellIntegration``, ``ClaudeCodeIntegration``) implement the
    start and :meth:`_probe_target` (their own required-command set);
    the fork (:meth:`_run_readiness`), the SESSION-level identity guard
    (:meth:`_check_identity`), and the single-fire guard live here so
    every member shares one copy.
    """

    owner_kind: str = "session-template"

    @classmethod
    def config_for(cls, facet: Facet | None = None) -> type[BaseModel] | None:
        """Offer the session model and no setup config by default."""
        if facet is None:
            raise StateError("harness config requires an explicit facet")
        return cls.config_model if facet == "session" else None

    @classmethod
    def validate_launch_config(cls, config: Mapping[str, object], *, intent: HarnessLaunchIntent) -> None:
        """Reject local config/intent conflicts before accepting desired state.

        Config shape is already validated. This optional preflight performs no
        target work or state mutation; the default adds no policy.
        """

    def __init__(
        self,
        owner_name: str,  # the session-template name (config owner)
        config: Mapping[str, object],  # the merged harness config, without the tag
        *,
        session_name: str,  # the session's own name (addresses the tool)
        vm_name: str,  # the session's VM ancestor
        workspace_name: str,  # the session's workspace ancestor
        workspace_path: str,  # the workspace's VM-side directory (the pane cd's here)
        target: _Target | None,  # the agent node it runs as; None in admin mode
        admin: bool,  # admin mode (uses ctx.admin_access())
        state: dict[str, object],  # this harness integration's OWN namespace of the persisted blob (mutated in place)
        artifact_context: SessionArtifactContext | None = None,
        last_started_at: str | None = None,
    ) -> None:
        super().__init__(owner_name, config, facet="session")
        self._session: SessionBinding | None = SessionBinding(
            session_name=session_name,
            vm_name=vm_name,
            workspace_name=workspace_name,
            workspace_path=workspace_path,
            target=target,
            admin=admin,
            state=state,
            artifact_context=artifact_context,
            last_started_at=last_started_at,
        )
        self._probed = False

    @classmethod
    def implements_setup(cls, facet: Literal["vm", "user", "workspace"]) -> bool:
        """Distinguish implemented setup from the base unsupported-facet refusal."""
        method = f"{facet}_init"
        return getattr(cls, method) is not getattr(HarnessIntegration, method)

    @classmethod
    def require_setup_implementation(
        cls, facet: Literal["vm", "user", "workspace"], *, owner_kind: str, owner_name: str
    ) -> None:
        """Refuse an unsupported selected setup facet before owning mutations."""
        if not cls.implements_setup(facet):
            raise StateError(
                f"harness integration '{cls.name}' does not implement setup facet '{facet}'",
                entity_kind=owner_kind,
                entity_name=owner_name,
            )

    @classmethod
    def for_setup(
        cls,
        *,
        owner_kind: str,
        owner_name: str,
        facet: Literal["vm", "user", "workspace"],
        config: Mapping[str, object] | None,
    ) -> Self:
        """Bind one integration activation without inventing a session identity.

        The core passes absent desired config only when retiring a previous
        integration activation. Retirement neither validates an empty config
        nor supplies defaults for fields that are no longer desired.
        """
        if facet not in ("vm", "user", "workspace"):
            raise StateError("setup construction requires a setup facet")
        if config is not None:
            cls.require_setup_implementation(facet, owner_kind=owner_kind, owner_name=owner_name)
        instance = cls.__new__(cls)
        Capability.__init__(instance, owner_name, config, facet=facet, owner_kind=owner_kind)
        instance._session = None
        instance._probed = False
        return instance

    @property
    def retiring(self) -> bool:
        """Whether the owner removed this previously applied integration activation."""
        return self._config is None

    def vm_init(self, invocation: VMSetupInvocation) -> ArtifactApplication:
        """Reject activation unless the integration implements VM setup."""
        raise StateError(
            f"harness integration '{self.name}' does not implement setup facet 'vm'",
            entity_kind=self.owner_kind,
            entity_name=self.owner_name,
        )

    def user_init(self, invocation: UserSetupInvocation) -> ArtifactApplication:
        """Reject activation unless the integration implements user setup."""
        raise StateError(
            f"harness integration '{self.name}' does not implement setup facet 'user'",
            entity_kind=self.owner_kind,
            entity_name=self.owner_name,
        )

    def workspace_init(self, invocation: WorkspaceSetupInvocation) -> ArtifactApplication:
        """Reject activation unless the integration implements workspace setup."""
        raise StateError(
            f"harness integration '{self.name}' does not implement setup facet 'workspace'",
            entity_kind=self.owner_kind,
            entity_name=self.owner_name,
        )

    def check_setup(self, evidence: SetupReadiness) -> tuple[SetupGap, ...]:
        """Report upstream prerequisites without changing their native setup.

        The default preserves session-only use. An integration may use current
        evidence and inexpensive native probes to require or recommend setup
        for the session's actual user, workspace or VM.
        """
        _ = self._session_binding
        return ()

    def prepare_artifacts(self, context: SessionArtifactContext) -> None:
        """Bind core-prepared inputs before the integration chooses its launch."""
        self._session = replace(self._session_binding, artifact_context=context)

    def prepare_context(self, values: Mapping[str, str], *, intent: HarnessLaunchIntent) -> None:
        """Bind known launch facts before preflight selects or renders input."""
        self._session = replace(self._session_binding, context_values=dict(values), launch_intent=intent)

    def render_context_args(self, field_name: str, value: list[str]) -> tuple[str, ...]:
        """Render an opted-in argument field against this invocation's context."""
        from agentworks.interpolation_fields import render_list_field

        return tuple(
            render_list_field(
                type(self.config),
                field_name,
                value,
                self._session_binding.context_values,
                location=f"{self.owner_kind}/{self.owner_name}.{field_name}",
            )
        )

    @property
    def _session_binding(self) -> SessionBinding:
        if self._session is None:
            raise StateError("session identity and conversation state are unavailable during setup")
        return self._session

    @property
    def _session_name(self) -> str:
        return self._session_binding.session_name

    @property
    def _vm_name(self) -> str:
        return self._session_binding.vm_name

    @property
    def _workspace_name(self) -> str:
        return self._session_binding.workspace_name

    @property
    def _workspace_path(self) -> str:
        return self._session_binding.workspace_path

    @property
    def _target(self) -> _Target | None:
        return self._session_binding.target

    @property
    def _admin(self) -> bool:
        return self._session_binding.admin

    @property
    def _state(self) -> dict[str, object]:
        return self._session_binding.state

    @property
    def state(self) -> dict[str, object]:
        """The harness integration's per-session state dict: its OWN namespace of the
        session row's ``harness_integration_state`` blob (the platform seam,
        ``sessions/nodes._harness_integration_for_template``, splits the stored blob
        by harness integration name, so no harness integration ever sees another's keys). A
        harness integration reads and mutates it in place during its ops
        (``claude-code`` mints and records its Claude session id on the
        first ``start``); the dict is shared with the session node's full
        blob, which the manager persists after the op. Empty for a
        harness integration that keeps no state (``shell``).
        """
        return self._state

    def config_secret_refs(self) -> tuple[ResourceReference, ...]:
        """The full config-secret references this harness integration declares
        (the secret-kind references the core extracted from its declared
        model, bound at construct into ``self._secret_refs``), sourced to the owning
        session-template, for the holding session node to expose as its
        own ``config_secret_refs`` (what the preflight sweep predicts
        resolvability over) and to derive its bare-name ``secret_refs``
        union from.

        Full references rather than bare names because a prediction
        failure needs the owner/usage framing every other declared
        config secret gets (issue #305). The usage is the capability's
        own prose plus the declaration site: the sweep frames its error
        with the NODE's key (``session/<name>``), which names the
        session but not the template whose ``harness_integration`` table
        named the secret, so the reference carries that locating info itself. A
        public accessor, so the node never reaches into the base
        ``Capability._secret_refs`` private field. Empty for a config
        that names no secret; ``claude-code``'s ``auth`` names one.
        """
        from dataclasses import replace

        from agentworks.resources.reference import sourced_references

        field_name = "harness_integration" if self._session is not None else "harness_integrations"
        enriched = tuple(
            replace(
                ref,
                usage=f"{ref.usage}, from the {field_name} of {self.owner_kind} '{self.owner_name}'",
            )
            for ref in self._secret_refs
        )
        return tuple(sourced_references(enriched, (self.owner_kind, self.owner_name)))

    @classmethod
    def hoist_legacy_state(cls, blob: dict[str, object]) -> None:
        """Adopt a pre-namespacing ``harness_integration_state`` blob in place.

        Compatibility (pre-namespacing ``harness_integration_state``): DELETE on the next
        major release, together with the ``claude-code`` override and the
        seam call in ``sessions/nodes._harness_integration_for_template``.

        The seam calls this once with the session's FULL stored blob,
        BEFORE the harness integration's own namespace is split out of it. Rows
        written before the blob was namespaced by harness integration name carry that
        era's keys at the top level; a harness integration that ever wrote
        unnamespaced state overrides this to move its keys into its own
        namespace, idempotently. Only ``claude-code`` ever did, so the
        default is a no-op; the hook lives on the base so the platform
        seam stays integration-agnostic.
        """

    @abstractmethod
    def start(
        self,
        ctx: RunContext,
        *,
        intent: HarnessLaunchIntent = HarnessLaunchIntent.RESUME_OR_NEW,
    ) -> HarnessStartResult:
        """Choose the raw pane command for a session launch.

        Return :class:`HarnessStart` when the intent is implemented, or
        :class:`HarnessStartNotImplemented` when this integration does not
        implement that intent. An empty implemented ``command`` means a login
        shell. Core owns lifecycle and the policy represented by the intent.
        """

    @abstractmethod
    def _probe_target(self, access: VMAccess) -> None:
        """Run the harness integration's required-command probe through ``access``
        (the resolved launch target's). Called by :meth:`_run_readiness` at
        the probe slot; each member names its own commands (``shell``: the
        merged ``required_commands``; ``claude-code``: ``claude``)."""

    def preflight(self, ctx: RunContext) -> None:
        self._run_readiness(ctx, stage="preflight")

    def runup(self, ctx: RunContext) -> None:
        self._run_readiness(ctx, stage="runup")

    @property
    def _target_label(self) -> str:
        """Error-framing label, parity with the imperative call sites:
        admin mode (or no target) names the VM, agent mode names the
        agent. Both members pass this to :func:`require_commands`."""
        if self._admin or self._target is None:
            return f"VM '{self._vm_name}'"
        return f"agent '{self._target.name}'"

    def _run_readiness(self, ctx: RunContext, *, stage: Literal["preflight", "runup"]) -> None:
        """The skip/defer/probe/error readiness fork (including the fifth
        ``scope is None`` loud branch), with the SESSION-level identity
        guard added ahead of the single-fire short-circuit."""
        scope = ctx.operation_scope
        if scope is None:
            # A scope-less context reaching node readiness is an
            # orchestrator bug, not an out-of-scope level: skipping
            # here would silently disable the harness integration forever.
            raise StateError(
                f"session '{self._session_name}': the harness integration received a "
                f"context with no operation scope; the orchestrator must "
                f"attach one (the skip case is out-of-scope-for-the-LEVEL, "
                f"never scope-less)."
            )
        if scope.level is not ScopeLevel.SESSION:
            # Out of scope for the level (a system-scoped doctor scan):
            # there is legitimately no session target here; skip. The
            # identity guard does NOT run on the skip branch (the broader
            # scope legitimately describes more than this session).
            return
        self._check_identity(scope)
        if self._probed:
            return
        if self._admin:
            access = ctx.admin_access()
        else:
            if self._target is None:
                # Anti-silent-skip: in scope with no target is a
                # selection bug, never something to skip past.
                raise StateError(
                    f"session '{self._session_name}': no launch target for "
                    f"the harness integration readiness (agent mode with no agent "
                    f"node); refusing to skip it."
                )
            if not self._target.realized:
                return  # pending target: defer to runup
            access = ctx.agent_access()
        if access is None:
            if stage == "preflight":
                # The command-start context did not carry the target;
                # the op-start context must.
                return
            raise StateError(
                f"session '{self._session_name}': the harness integration reached runup "
                f"with no launch target on the context; the orchestrator "
                f"must hand the op-start context the target's access."
            )
        self._probe_target(access)
        self._probed = True

    def _check_identity(self, scope: OperationScope) -> None:
        """SESSION-level identity guard: the harness integration's construction-time
        identity must match the operation scope it is handed. A mismatch
        is an orchestrator bug (a context assembled for a different
        session), and the harness integration runs commands on a VM as a user, so
        this RAISES rather than warns.

        Runs on every non-SKIP readiness call, before the single-fire
        short-circuit, so it validates each context; it is cheap
        value-equality, so re-running it costs nothing. The
        ``self._target is not None`` check is explicit so a mis-wired
        agent-mode context with a ``None`` target raises cleanly here
        rather than an ``AttributeError``.
        """
        mismatches: list[str] = []
        if scope.vm != self._vm_name:
            mismatches.append(f"names VM {scope.vm!r} but this harness integration is wired for VM {self._vm_name!r}")
        if scope.workspace != self._workspace_name:
            mismatches.append(
                f"names workspace {scope.workspace!r} but this harness integration is wired for workspace "
                f"{self._workspace_name!r}"
            )
        if scope.session != self._session_name:
            mismatches.append(
                f"names session {scope.session!r} but this harness integration is wired for session "
                f"{self._session_name!r}"
            )
        if scope.admin != self._admin:
            mismatches.append(f"is admin={scope.admin} but this harness integration is wired for admin={self._admin}")
        elif not self._admin:
            target_name = self._target.name if self._target is not None else None
            if scope.agent != target_name:
                mismatches.append(
                    f"names agent {scope.agent!r} but this harness integration runs as agent {target_name!r}"
                )
        if mismatches:
            raise StateError(
                f"session '{self._session_name}': the operation scope "
                f"{'; '.join(mismatches)}; the orchestrator handed a context "
                f"assembled for a different session.",
                entity_kind="session",
                entity_name=self._session_name,
            )
