"""The ``grok-build`` harness integration.

Agentworks mints one UUID for each session and stores it in the integration's
state namespace. A fresh launch passes that UUID through Grok Build's
``--session-id`` flag. On restart, a persisted Grok ``summary.json`` for the
UUID selects ``--resume``; when no persisted session exists, the same UUID
starts a new conversation. The probe scans every encoded workspace directory
under Grok's session root, so it does not duplicate Grok's cwd encoding.

Config vocabulary is deliberately small and open. ``goal`` and
``initial_prompt`` seed a fresh conversation; ``agent`` and ``rules`` configure
every Grok process launch, including a real resume. ``permission_mode``,
``model``, ``reasoning_effort``, and ``sandbox`` forward to Grok-owned CLI
choice sets without mirroring their values. ``extra_args`` appends raw argv
tokens after generated options and before any fresh positional prompt, so new
upstream flags do not require an Agentworks release.
"""

from __future__ import annotations

import shlex
import uuid
from dataclasses import replace
from typing import TYPE_CHECKING, Annotated, ClassVar, Literal

from pydantic import Field

from agentworks import output
from agentworks.artifacts.application import ArtifactApplication
from agentworks.artifacts.model import ArtifactInputs, ArtifactType
from agentworks.artifacts.native.common import (
    NativeSessionArtifacts,
    defer,
    defer_setup_conflicts,
    prepare_session_delivery,
    render_setup_artifacts,
    validate_discovery_paths,
    validate_native_command,
    validate_user_placement,
)
from agentworks.artifacts.native.layout import unavailable_user_artifacts, user_layout
from agentworks.artifacts.native.mcp import apply_mcp, retained_mcp_file_origins, user_mcp_location
from agentworks.artifacts.native.probe import probe_native
from agentworks.capabilities.harness_integration.base import (
    HarnessIntegration,
    HarnessLaunchIntent,
    HarnessStart,
    require_commands,
)
from agentworks.errors import StateError
from agentworks.execution.requests import Script, Shell
from agentworks.plugins.grok.artifacts import outer_artifacts, session_artifacts
from agentworks.schema import AgwModel, Interpolated, MergeStrategy
from agentworks.topics import TopicProse

if TYPE_CHECKING:
    from pydantic import BaseModel

    from agentworks.artifacts.application import SessionArtifactContext
    from agentworks.capabilities.base import RunContext
    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.harness_integration.setup import (
        UserSetupInvocation,
        VMSetupInvocation,
        WorkspaceSetupInvocation,
    )
    from agentworks.execution.access import VMAccess


class GrokBuildSetupConfig(AgwModel):
    """Activate an artifact-only native facet."""


class GrokBuildConfig(AgwModel):
    """What a session template tells the ``grok-build`` integration.

    Every string choice belongs to Grok Build and forwards unvalidated. The
    installed CLI owns accepted values, warnings, errors, and model-specific
    interpretation. The top-level ``--agent`` and ``--rules`` flags,
    positional startup prompt, and ``/goal`` claims here were checked against
    official Grok Build 1.0.10 source at commit ``77cd7eb`` and its
    documentation. No 1.0.10 binary was installed for this recheck, so runtime
    observations below remain explicitly pinned to 1.0.4.
    """

    permission_mode: str | None = None
    """Forwarded as ``--permission-mode``. A child template's declared
    value replaces its parent's."""

    model: str | None = None
    """Forwarded as ``--model``. A child template's declared value replaces
    its parent's."""

    reasoning_effort: str | None = None
    """Forwarded as ``--reasoning-effort``. A child template's declared
    value replaces its parent's."""

    sandbox: str | None = None
    """Forwarded as ``--sandbox``. Grok Build 1.0.4 fails startup for an
    unknown profile rather than falling back. A child template's declared
    value replaces its parent's."""

    goal: str | None = None
    """A Grok Build ``/goal`` objective submitted when this integration
    starts a fresh conversation. It is not replayed on resume."""

    initial_prompt: str | None = None
    """The first prompt for a fresh conversation. When ``goal`` is also set,
    it becomes initial guidance inside the native goal directive. It is not
    replayed on resume."""

    agent: str | None = None
    """Forwarded as top-level ``--agent`` on every process launch, including
    resume. Grok Build owns identity lookup and validation."""

    rules: str | None = None
    """Forwarded as ``--rules`` on every process launch, including resume."""

    enabled_workarounds: list[Literal["session-home-skills"]] | None = Field(default_factory=list)
    """Session artifact carriers append and deduplicate across layers.
    Omission or an empty list inherits; null clears inherited opt-ins."""

    extra_args: Annotated[list[Annotated[str, Interpolated()]], MergeStrategy.REPLACE] = Field(default_factory=list)
    """Argv tokens appended after every managed flag and before
    any fresh positional prompt. Grok Build 1.0.4 rejects repeated managed
    flags, so use this for unmodeled flags rather than overriding a modeled
    field. A child template's declared list replaces its parent's instead of
    accumulating. Context references such as
    ${agw:workspace_dir} render before each argument is shell-quoted; replacement
    contents are literal data."""


# Grok Build 1.0.4 resolves its user-state root through the official
# ``xai-grok-home`` crate: a non-empty ``GROK_HOME`` verbatim, otherwise
# ``$HOME/.grok``. Sessions are stored below that same root.
_SESSIONS_DIR = "${GROK_HOME:-$HOME/.grok}/sessions"
_FIND_FAILED_EXIT = 6  # find itself failed (not a mere no-match): raise


def session_probe(sid: str) -> Script:
    """Whether a persisted Grok session ``sid`` exists: exit 0 found, 1 not, 6 when ``find`` failed.

    Grok treats a UUID directory as resumable only when it holds a regular
    ``summary.json`` (``sessions/<encoded-cwd>/<uuid>/summary.json``). The
    probe runs in the launch target's login and interactive shell, so
    ``GROK_HOME`` resolves as the pane's Grok resolves it.
    """
    summary_path = shlex.quote(f"*/{sid}/summary.json")
    inner = (
        f'[ -d "{_SESSIONS_DIR}" ] || exit 1; '
        f'out=$(find "{_SESSIONS_DIR}" -mindepth 3 -maxdepth 3 -type f '
        f"-path {summary_path} -print -quit 2>/dev/null); rc=$?; "
        f'[ -n "$out" ] && exit 0; [ "$rc" -eq 0 ] || exit {_FIND_FAILED_EXIT}; exit 1'
    )
    return Script(inner, Shell.USER_DEFAULT, login=True, interactive=True)


class GrokBuildIntegration(HarnessIntegration):
    """Run Grok Build, resuming its persisted session when one exists."""

    contract_version: ClassVar[int] = 8
    name: ClassVar[str] = "grok-build"
    description: ClassVar[str] = "Run Grok Build, resuming its session when one exists"
    config_model: ClassVar[type[GrokBuildConfig]] = GrokBuildConfig
    prose: ClassVar[TopicProse | None] = TopicProse(
        title="Grok Build",
        overview="""
        Runs Grok Build as the session workload. Agentworks assigns the
        conversation a stable UUID, resumes it while Grok's local session state
        exists, and starts fresh when that state is absent.

        Ships as the opt-in `grok` system plugin and requires the `grok` CLI on
        the session's launch target.

        User facets publish native rules, skills and personas. Workspace guidance uses
        skills so exact local Git exclusions do not disable native rule discovery.
        Session artifacts are unhandled by default. `session-home-skills` publishes
        one stable session-specific entry in the shared user skill catalog. That entry
        reads rules, hints and complete skills through the current private run index;
        individual indexed skills are not native registrations. Applicability is best
        effort, and old conversations may need fresh setup or manual index reading on
        first adoption. Session personas remain unhandled. Native trust and model
        cooperation still govern consumption.
        """,
    )

    _resumed: bool | None = None
    _artifact_plan: NativeSessionArtifacts = NativeSessionArtifacts()
    _rendered_extra_args: tuple[str, ...] = ()

    @classmethod
    def config_for(cls, facet: Facet | None = None) -> type[BaseModel] | None:
        return GrokBuildSetupConfig if facet in ("vm", "user", "workspace") else GrokBuildConfig

    def vm_init(self, invocation: VMSetupInvocation) -> ArtifactApplication:
        return (
            ArtifactApplication()
            if self.retiring
            else defer(invocation.artifacts, "user", "Grok Build has no supported machine-wide artifact file location")
        )

    def user_init(self, invocation: UserSetupInvocation) -> ArtifactApplication:
        if not (
            invocation.artifacts or (invocation.prior and (invocation.prior.claims or invocation.prior.artifact_files))
        ):
            return ArtifactApplication()
        layout = user_layout("grok", invocation)
        if layout is None:
            return unavailable_user_artifacts(invocation, retiring=self.retiring)
        root = layout.root
        plan = (
            ArtifactApplication()
            if self.retiring
            else render_setup_artifacts(
                invocation,
                lambda inputs: outer_artifacts(inputs, root),
            )
        )
        validate_user_placement(plan, invocation.home)
        if not self.retiring and any(
            item.content.type is not ArtifactType.MCP_SERVER for item in invocation.artifacts.items()
        ):
            probe_native(
                invocation.access,
                tool="grok",
                environment=invocation.request_environment(),
                redactor=invocation.redactor,
                home=invocation.home,
                native_root=root,
                check_policy=False,
            )
        mcp_destination, skip_mcp, mcp_deferred = user_mcp_location(layout, invocation, retiring=self.retiring)
        if skip_mcp:
            mcp = ArtifactApplication()
        else:
            assert mcp_destination is not None
            mcp = apply_mcp(
                "grok",
                replace(invocation, artifacts=ArtifactInputs()) if self.retiring else invocation,
                destination=mcp_destination,
            )
        mcp = replace(
            mcp,
            deferred=(*mcp.deferred, *mcp_deferred),
            retain_file_origins=retained_mcp_file_origins(invocation) if skip_mcp else mcp.retain_file_origins,
        )

        if not self.retiring:
            plan = defer_setup_conflicts(
                plan,
                invocation,
                lambda files: probe_native(
                    invocation.access,
                    tool="grok",
                    environment=invocation.request_environment(),
                    redactor=invocation.redactor,
                    home=invocation.home,
                    native_root=root,
                    files=files,
                    setup=invocation,
                ),
            )
        return replace(
            plan,
            files=(*plan.files, *mcp.files),
            deferred=(*plan.deferred, *mcp.deferred),
            shared_paths=mcp.shared_paths,
            retain_file_origins=plan.retain_file_origins | mcp.retain_file_origins,
        )

    def workspace_init(self, invocation: WorkspaceSetupInvocation) -> ArtifactApplication:
        plan = (
            ArtifactApplication()
            if self.retiring
            else render_setup_artifacts(
                invocation, lambda inputs: outer_artifacts(inputs, f"{invocation.root}/.grok", workspace=True)
            )
        )
        mcp = apply_mcp(
            "grok",
            replace(invocation, artifacts=ArtifactInputs()) if self.retiring else invocation,
            destination=f"{invocation.root}/.grok/config.toml",
        )
        if not self.retiring:
            plan = defer_setup_conflicts(
                plan,
                invocation,
                lambda files: probe_native(
                    invocation.access,
                    tool="grok",
                    environment=invocation.request_environment(),
                    redactor=invocation.redactor,
                    workspace=invocation.root,
                    files=files,
                    setup=invocation,
                    workspace_only=True,
                ),
            )
        return replace(
            plan,
            files=(*plan.files, *mcp.files),
            deferred=(*plan.deferred, *mcp.deferred),
            shared_paths=mcp.shared_paths,
            retain_file_origins=plan.retain_file_origins | mcp.retain_file_origins,
        )

    @property
    def config(self) -> GrokBuildConfig:
        """This session's validated Grok Build config."""
        return self._config_as(GrokBuildConfig)

    def start(
        self,
        ctx: RunContext,
        *,
        intent: HarnessLaunchIntent = HarnessLaunchIntent.RESUME_OR_NEW,
    ) -> HarnessStart:
        """Choose the requested fresh, strict-resume, or fallback policy."""
        self._rendered_extra_args = self.render_context_args("extra_args", self.config.extra_args)
        artifact_context = self._session_binding.artifact_context
        access = ctx.admin_access() if self._admin else ctx.agent_access()

        def resolve_home(current: SessionArtifactContext) -> str:
            if access is None:
                raise StateError("artifact delivery requires the actual native launch target")
            return probe_native(
                access,
                tool="grok",
                environment=current.environment,
                redactor=current.redactor,
                home=current.home,
                check_policy=False,
            )

        self._artifact_plan, native_root = prepare_session_delivery(
            access,
            tool="grok",
            integration=self.name,
            context=artifact_context,
            render=lambda prepared: session_artifacts(
                prepared,
                extra_args=self._rendered_extra_args,
                enabled_workarounds=self.config.enabled_workarounds or (),
                resolve_home=resolve_home,
            ),
            workspace=self._workspace_path,
        )
        if artifact_context is not None and native_root is not None:
            validate_discovery_paths(artifact_context, (native_root, f"{self._workspace_path}/.grok"))
        command = self._resume_or_launch(ctx, intent=intent)
        if self._resumed and self._artifact_plan.application.artifacts_dir is not None:
            output.warn(
                "Grok resume may retain a catalog from before this session's artifact entry was installed. "
                "If the entry is unavailable, use --force-new for a fresh conversation or read "
                "$AGENTWORKS_ARTIFACTS_DIR/index.json manually in the current workload."
            )
        if intent is HarnessLaunchIntent.FORCE_NEW:
            note = "Fresh Grok Build session requested. Starting a new one without resuming prior state..."
        elif intent is HarnessLaunchIntent.CREATE:
            note = "Starting a new Grok Build session..."
        elif self._resumed:
            note = "Existing Grok Build session found. Resuming..."
        else:
            note = "No existing Grok Build session. Starting a new one..."
        if self._artifact_plan.argv:
            validate_native_command(command)
        return HarnessStart(command, note, self._artifact_plan.application)

    def _resume_or_launch(self, ctx: RunContext, *, intent: HarnessLaunchIntent) -> str:
        fresh = intent.starts_fresh
        resume_only = intent is HarnessLaunchIntent.RESUME_ONLY
        stored_sid = self._state.get("session_id")
        if resume_only and not (isinstance(stored_sid, str) and stored_sid):
            raise self._resume_only_error()
        sid = self._session_id(fresh=fresh)
        launch_target = ctx.admin_access() if self._admin else ctx.agent_access()
        resume = not fresh and launch_target is not None and self._session_exists(launch_target, sid)
        if resume_only and not resume:
            raise self._resume_only_error()
        self._resumed = resume

        if resume:
            identity = ["--resume", sid]
            message = f"agentworks harness integration (grok-build): resuming session {self._session_name}"
        else:
            identity = ["--session-id", sid]
            message = f"agentworks harness integration (grok-build): starting new session {self._session_name}"

        parts = [shlex.quote(token) for token in (*identity, *self._managed_flags())]
        if self.config.agent is not None:
            parts += ["--agent", shlex.quote(self.config.agent)]
        if self.config.rules is not None:
            parts += ["--rules", shlex.quote(self.config.rules)]
        parts += [shlex.quote(token) for token in self._artifact_plan.argv]
        parts += [shlex.quote(token) for token in self._rendered_extra_args]
        if not resume and (prompt := self._fresh_prompt()) is not None:
            parts += ["--", shlex.quote(prompt)]
        argv = " ".join(parts)
        inner = f"echo {shlex.quote(message)}; exec grok {argv}"
        return f"sh -c {shlex.quote(inner)}"

    def _resume_only_error(self) -> StateError:
        return StateError(
            f"session '{self._session_name}': Grok Build has no resumable conversation on its launch target",
            entity_kind="session",
            entity_name=self._session_name,
            hint="Retry without --resume-only to allow a new Grok Build conversation.",
        )

    def _session_id(self, *, fresh: bool = False) -> str:
        """Read or mint the UUID persisted in this integration's namespace.

        The state blob crosses executions and is therefore a validation
        boundary. Grok-owned choice sets stay open, but this UUID is minted and
        owned by Agentworks, so malformed persisted strings fail before they
        can influence the filesystem probe or die opaquely in the pane.
        """
        sid = None if fresh else self._state.get("session_id")
        if not isinstance(sid, str):
            sid = str(uuid.uuid4())
            self._state["session_id"] = sid
            return sid
        try:
            canonical_sid = str(uuid.UUID(sid))
        except ValueError:
            canonical_sid = None
        if canonical_sid != sid:
            raise StateError(
                f"session '{self._session_name}': stored Grok Build session id is not a canonical UUID.",
                entity_kind="session",
                entity_name=self._session_name,
                hint="Repair or recreate the session before starting Grok Build again.",
            ) from None
        return sid

    def _managed_flags(self) -> list[str]:
        tokens: list[str] = []
        if self.config.permission_mode is not None:
            tokens += ["--permission-mode", self.config.permission_mode]
        if self.config.model is not None:
            tokens += ["--model", self.config.model]
        if self.config.reasoning_effort is not None:
            tokens += ["--reasoning-effort", self.config.reasoning_effort]
        if self.config.sandbox is not None:
            tokens += ["--sandbox", self.config.sandbox]
        return tokens

    def _fresh_prompt(self) -> str | None:
        """The single initial input Grok accepts for a fresh TUI session.

        Grok's native ``/goal`` command starts the first turn itself. When
        both fields are set, the initial prompt is therefore carried as
        guidance in that goal directive rather than submitted as a second
        turn that the CLI has no startup channel for.
        """
        if self.config.goal is None:
            return self.config.initial_prompt
        prompt = f"/goal {self.config.goal}"
        if self.config.initial_prompt is not None:
            prompt += f"\n\nInitial guidance for this goal:\n{self.config.initial_prompt}"
        return prompt

    def _session_exists(self, access: VMAccess, sid: str) -> bool:
        """Check Grok's own persisted-session boundary for ``sid``.

        Grok treats a UUID directory as resumable only when it contains a
        regular ``summary.json``. Its storage layout is
        ``sessions/<encoded-cwd>/<uuid>/summary.json``. The scan stays
        cwd-independent and uses that same durable boundary without attempting
        to reproduce Grok's cwd encoder. Verified against Grok Build 1.0.4;
        re-verify the boundary after a major upstream update.

        Exit 1 is a clean absence (:func:`session_probe`). Exit 6 keeps a
        failed ``find`` distinct, and a probe that may not have run raises its
        typed execution error, so an unreadable session root or transport
        failure never becomes an accidental fresh launch over a persisted UUID.
        """
        status = access.run(session_probe(sid)).require_completed(access.vm_name)
        if status == 0:
            return True
        if status == 1:
            return False
        raise StateError(
            f"session '{self._session_name}': could not probe for the Grok Build "
            f"session on {self._target_label} (exit {status}); "
            "refusing to guess resume-vs-launch.",
            entity_kind="session",
            entity_name=self._session_name,
            hint=(
                "Check that the Grok session directory ($GROK_HOME/sessions, by default ~/.grok/sessions) "
                "is readable by the launch user, then retry."
                if status == _FIND_FAILED_EXIT
                else "Check that the launch user's login and interactive shell startup files run to "
                "completion without exiting or failing, then retry."
            ),
        )

    def _probe_target(self, access: VMAccess) -> None:
        """Readiness proves only that the Grok Build CLI is installed."""
        require_commands(
            ("grok",),
            access,
            harness_integration_name=self.name,
            template_name=self.owner_name,
            session_name=self._session_name,
            target_label=self._target_label,
        )
