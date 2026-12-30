"""The ``claude-code`` harness integration: run Claude Code as the session workload,
resuming its transcript when one exists and launching fresh otherwise.

Config vocabulary (all optional): ``goal`` and ``initial_prompt`` seed a fresh
conversation; ``agent`` and ``append_system_prompt`` configure every launched
Claude process, including a real resume;
``permission_mode``, ``model``, and
``reasoning_effort`` map to the ``--permission-mode`` / ``--model`` /
``--effort`` flags verbatim; ``remote_control`` enables Claude Code Remote
Control; ``vim_mode`` and ``terminal_bell`` become session-local settings;
``skip_onboarding`` and ``trust_workspaces`` answer two of Claude's startup
questions in the launch user's Claude file (``user_file.py``); ``auth`` signs this session's
Claude in with a secret; and
``extra_args`` is a list of raw argv tokens emitted after generated options
(the operator escape hatch for any flag the harness integration does not model).

Addressing uses a stored per-session UUID in the integration's ``session_id``
state. Normal launches detect explicit continuation and parked-job pointers
before starting Claude, refusing with an actionable recovery when a target UUID
is known. ``force_uuid`` adopts an exact existing conversation and suppresses
detection until removed. Missing transcripts on previously started sessions warn
before retaining the ordinary resume-or-new policy. No pointer is followed
automatically and no conversation is deleted.
"""

from __future__ import annotations

import json
import shlex
import uuid
from dataclasses import replace
from typing import TYPE_CHECKING, Annotated, ClassVar, Literal, Self

from pydantic import Field, model_validator

from agentworks import output
from agentworks.artifacts.application import ArtifactApplication, ArtifactDeferral
from agentworks.artifacts.model import ArtifactType
from agentworks.artifacts.native.common import (
    NativeSessionArtifacts,
    defer_setup_conflicts,
    prepare_session_delivery,
    render_setup_artifacts,
    validate_discovery_paths,
    validate_native_command,
    validate_user_placement,
)
from agentworks.artifacts.native.layout import unavailable_user_artifacts, user_layout
from agentworks.artifacts.native.mcp import session_mcp_conflicts, user_mcp_location
from agentworks.artifacts.native.probe import probe_native
from agentworks.artifacts.session import session_artifact_home
from agentworks.capabilities.harness_integration.base import (
    HarnessIntegration,
    HarnessLaunchIntent,
    HarnessStart,
    require_commands,
)
from agentworks.errors import StateError, ValueFreeError
from agentworks.owner_setup.outcomes import Redactor
from agentworks.plugins._harness_native.native import setup_user, setup_workspace
from agentworks.plugins._harness_native.native_config import NativeUserConfig, NativeWorkspaceConfig
from agentworks.plugins.claude.artifacts import outer_artifacts, session_artifacts
from agentworks.plugins.claude.conversation_probe import probe_conversation
from agentworks.plugins.claude.user_file import answer_first_run_prompts
from agentworks.schema import AgwModel, InstanceOnly, Interpolated, MergeStrategy, NonEmptyStr, SecretRef
from agentworks.topics import TopicProse

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import BaseModel

    from agentworks.capabilities.base import RunContext
    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.harness_integration.setup import (
        UserSetupInvocation,
        VMSetupInvocation,
        WorkspaceSetupInvocation,
    )
    from agentworks.execution.access import VMAccess


_OAUTH_TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
_BARE = "--bare"
"""Claude Code's minimal mode, which reads no OAuth token."""
_OAUTH_TOKEN_OVERRIDES = (
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "CLAUDE_CODE_SIMPLE",
)
"""Variables that keep Claude Code from using the token: those its documentation ranks above
``CLAUDE_CODE_OAUTH_TOKEN`` (https://code.claude.com/docs/en/authentication, "Authentication
precedence"), then the one :data:`_BARE` sets."""


class ClaudeCodeUserConfig(NativeUserConfig):
    """Native ClaudeCode setup for one actual user."""


class ClaudeCodeWorkspaceConfig(NativeWorkspaceConfig):
    """Native ClaudeCode project settings."""


class ClaudeCodeSetupConfig(AgwModel):
    """Activate an artifact-only native facet."""


class ClaudeCodeAuth(AgwModel):
    """How a session's Claude signs in, in place of the launch user's own login."""

    oauth_token: Annotated[NonEmptyStr, SecretRef(usage="the Claude Code OAuth token")]
    """The secret holding a long-lived token from ``claude setup-token``. Only
    this session's process environment receives it, as
    ``CLAUDE_CODE_OAUTH_TOKEN``, in place of any value the session's ``env``
    gives that name."""


class ClaudeCodeConfig(AgwModel):
    """A session's effective ``claude-code`` harness configuration.

    The ``--permission-mode``, ``--model``, and ``--effort`` choice sets are
    Claude's own and drift between releases, so their values are forwarded
    unvalidated rather than mirrored here. The installed Claude version owns
    whether a value fails, falls back, or is interpreted for a specific model.
    The native workload flags, positional parser behavior, and ``/goal``
    composition were rechecked with Claude Code 2.1.231.
    """

    force_uuid: Annotated[str | None, InstanceOnly()] = Field(
        default=None,
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
    )
    """Adopt this exact existing Claude conversation on creation or start.
    Session instance only; templates cannot set it. Named start/restart
    ``--spec`` replaces the complete instance spec; preserve other desired fields.
    Requires a transcript or
    live background job on the launch target. Suppresses detachment detection
    and warns on every use; remove after adoption to restore detection.
    An explicit force-new launch conflicts with this setting."""

    permission_mode: str | None = None
    """Forwarded as ``--permission-mode``."""

    model: str | None = None
    """Forwarded as ``--model``."""

    reasoning_effort: str | None = None
    """Forwarded as ``--effort`` without validating Claude's evolving choice
    set. A child template's declared value replaces its parent's."""

    goal: str | None = None
    """A Claude Code ``/goal`` condition submitted when this integration
    starts a fresh conversation. It is not replayed on resume."""

    initial_prompt: str | None = None
    """The first prompt for a fresh conversation. When ``goal`` is also set,
    it becomes initial guidance inside the native goal directive. It is not
    replayed on resume."""

    agent: str | None = None
    """Select a Claude agent on every process launch, including resume.

    Use the delivered name for a session artifact, such as ``vm-review``.
    Agentworks qualifies that name with the session plugin when it supplies
    the persona. Claude Code owns discovery and validation."""

    append_system_prompt: str | None = None
    """Forwarded as ``--append-system-prompt`` on every process launch,
    including resume."""

    remote_control: bool = False
    """When true, enable Claude Code Remote Control and use the Agentworks
    session name as its title. Remote Control requires a Claude subscription
    login, does not support API-key authentication, and may require
    organization-level enablement. False (the default) adds no override. A
    child template's value replaces its parent's. A session with an ``auth``
    token cannot use it."""

    skip_onboarding: bool = False
    """When true, mark Claude Code's first-run setup complete for the launch
    user before each launch, so a user who never ran Claude interactively does
    not wait on it. Turning it off later leaves the mark in place."""

    trust_workspaces: bool = False
    """When true, trust the workspace folder before each launch, for the launch
    user, so the session does not wait on the trust dialog. Claude may still ask
    when the workspace is a folder inside a larger repository, or is itself a
    linked worktree. A trusted repository's own settings and hooks can run
    commands without asking, so set this only for repositories you trust.
    Turning it off later leaves the folders already trusted as they are."""

    auth: ClaudeCodeAuth | None = None
    """Sign this session's Claude in with a secret. Omitted or null, Claude uses
    the launch user's own login. For an unattended session, also set
    ``skip_onboarding`` and ``trust_workspaces``; Claude has other startup
    questions that none of these answers. Sessions whose agents need
    different tokens need different templates."""

    vim_mode: bool = False
    """When true, enable Vim-style prompt editing through a session-local
    Claude setting. A raw ``--settings`` in ``extra_args`` comes later and
    replaces this generated setting. False (the default) adds no override. A
    child template's value replaces its parent's."""

    terminal_bell: bool = False
    """When true, ask Claude Code to ring the terminal bell when a task
    finishes or needs permission. A raw ``--settings`` in ``extra_args`` comes
    later and replaces this generated setting. False (the default) adds no
    override. A child template's value replaces its parent's."""

    enabled_workarounds: (
        list[Literal["session-skill-plugin", "session-agent-definitions", "session-mcp-config"]] | None
    ) = Field(default_factory=list)
    """Session artifact carriers append and deduplicate across layers.
    Omission or an empty list inherits; null clears inherited opt-ins."""

    extra_args: Annotated[list[Annotated[str, Interpolated()]], MergeStrategy.REPLACE] = Field(default_factory=list)
    """Appended after every generated CLI option, so it can carry
    any flag this integration does not model. Claude uses the last
    ``--settings`` occurrence, so a raw one here replaces all generated
    session settings. On a fresh launch with an initial input, only the
    ``--`` prompt separator and prompt value follow these option tokens. A
    child template's declared list replaces its parent's. Context references such as
    ${agw:workspace_dir} render before each argument is shell-quoted; replacement
    contents are literal data."""

    @model_validator(mode="after")
    def _token_reaches_claude(self) -> Self:
        """Refuse a token beside an option Claude Code cannot use it with."""
        if self.auth is not None:
            if self.remote_control:
                raise ValueFreeError("auth.oauth_token cannot be used with remote_control: true")
            if _BARE in self.extra_args:
                raise ValueFreeError(f"auth.oauth_token cannot be used with {_BARE} in extra_args, which ignores it")
        return self


class ClaudeCodeIntegration(HarnessIntegration):
    """Runs Claude Code, resuming or launching fresh per on-disk state."""

    contract_version: ClassVar[int] = 8
    name: ClassVar[str] = "claude-code"
    description: ClassVar[str] = "Run Claude Code, resuming its session when one exists"
    config_model: ClassVar[type[ClaudeCodeConfig]] = ClaudeCodeConfig
    prose: ClassVar[TopicProse | None] = TopicProse(
        title="Claude Code",
        overview="""
        Runs Claude Code as the session's workload. Starting a session that already has
        on-disk state resumes that conversation; starting a fresh one launches fresh, so
        ordinary `agw session start` or `agw session restart` and a reattach after a
        reboot behave the way an operator expects without either being configured.

        Explicit continuation or parked-job evidence refuses launch with candidate UUIDs
        and an instance-only `force_uuid` recovery setting. Set it to adopt an exact
        existing conversation, then remove it to restore detection. Missing transcripts
        after a prior start warn before following the ordinary launch policy. No branch
        is selected automatically and no conversation is deleted.

        For a session nobody attends, `auth.oauth_token` names a secret holding a
        `claude setup-token` token, and `skip_onboarding` and `trust_workspaces` answer
        Claude's first-run setup and its trust question for the workspace folder. Claude
        may still ask about trust when the workspace is a folder inside a larger
        repository, or is itself a linked worktree, and it can still stop at other startup
        questions, such as its Bypass Permissions warning, a repository's unapproved MCP
        servers or `CLAUDE.md` imports from outside the start folder. The token cannot use
        Remote Control. Trust lets a repository's own settings and hooks run without
        asking, so turn it on only for repositories you trust.

        Ships as the opt-in `claude` system plugin, and needs the `claude` CLI on the
        session's target.

        Artifact bundles activated at a user or workspace facet publish native rules,
        skills and agent personas. Session artifacts are optional and unhandled by
        default. `session-skill-plugin` delivers rules, hints and skills through a
        private native plugin; `session-agent-definitions` adds personas to that plugin.
        Generated guidance skills request reading before work; publication does not
        guarantee model cooperation or replace old conversation content. Raw arguments
        that disable or replace active artifact carriers are rejected.
        """,
    )

    _artifact_plan: NativeSessionArtifacts = NativeSessionArtifacts()
    _rendered_extra_args: tuple[str, ...] = ()

    @classmethod
    def config_for(cls, facet: Facet | None = None) -> type[BaseModel] | None:
        """Select independent config for user, workspace, or session setup."""
        if facet == "vm":
            return ClaudeCodeSetupConfig
        if facet == "user":
            return ClaudeCodeUserConfig
        if facet == "workspace":
            return ClaudeCodeWorkspaceConfig
        return super().config_for(facet)

    def vm_init(self, invocation: VMSetupInvocation) -> ArtifactApplication:
        plan = (
            ArtifactApplication()
            if self.retiring
            else render_setup_artifacts(
                invocation,
                lambda inputs: outer_artifacts(inputs, "/etc/claude-code/.claude", guidance_as_skills=True),
            )
        )
        if not self.retiring:
            plan = defer_setup_conflicts(
                plan,
                invocation,
                lambda files: probe_native(
                    invocation.access,
                    tool="claude",
                    environment=invocation.request_environment(),
                    redactor=invocation.redactor,
                    files=files,
                    setup=invocation,
                    vm_only=True,
                ),
            )
        if not self.retiring:
            plan = replace(
                plan,
                deferred=(
                    *plan.deferred,
                    *(
                        ArtifactDeferral(
                            input_id=item.identity,
                            destination="user",
                            reason="Claude Code MCP registration uses native user placement",
                        )
                        for item in invocation.artifacts.items()
                        if item.content.type is ArtifactType.MCP_SERVER
                    ),
                ),
            )
        return plan

    def user_init(self, invocation: UserSetupInvocation) -> ArtifactApplication:
        """Apply native setup and return the user's artifact publication plan."""
        config = None if self.retiring else self._config_as(ClaudeCodeUserConfig)
        if not (
            invocation.artifacts
            or (invocation.prior and (invocation.prior.claims or invocation.prior.artifact_files))
            or (config and (config.settings is not None or config.plugins or config.marketplaces))
        ):
            return ArtifactApplication()
        layout = user_layout("claude", invocation)
        if layout is None:
            if self.retiring:
                setup_user("claude", None, invocation, native_root=None, skip_mcp=True)
            return unavailable_user_artifacts(invocation, retiring=self.retiring)
        root = layout.root
        plan = (
            ArtifactApplication()
            if self.retiring
            else render_setup_artifacts(
                invocation,
                lambda inputs: outer_artifacts(
                    inputs,
                    root,
                ),
            )
        )
        validate_user_placement(plan, invocation.home)
        if not self.retiring and any(
            item.content.type is not ArtifactType.MCP_SERVER for item in invocation.artifacts.items()
        ):
            probe_native(
                invocation.access,
                tool="claude",
                environment=invocation.request_environment(),
                redactor=invocation.redactor,
                home=invocation.home,
                native_root=root,
                check_policy=False,
            )
        mcp_destination, skip_mcp, mcp_deferred = user_mcp_location(layout, invocation, retiring=self.retiring)
        mcp = setup_user(
            "claude",
            config,
            invocation,
            native_root=root,
            mcp_destination=mcp_destination,
            skip_mcp=skip_mcp,
        )
        mcp = replace(mcp, deferred=(*mcp.deferred, *mcp_deferred))
        if not self.retiring:
            plan = defer_setup_conflicts(
                plan,
                invocation,
                lambda files: probe_native(
                    invocation.access,
                    tool="claude",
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
        )

    def workspace_init(self, invocation: WorkspaceSetupInvocation) -> ArtifactApplication:
        """Apply project settings and return workspace-owned artifact files."""
        config = None if self.retiring else self._config_as(ClaudeCodeWorkspaceConfig)
        plan = (
            ArtifactApplication()
            if self.retiring
            else render_setup_artifacts(
                invocation, lambda inputs: outer_artifacts(inputs, f"{invocation.root}/.claude")
            )
        )
        mcp = setup_workspace("claude", config, invocation)
        if not self.retiring:
            plan = defer_setup_conflicts(
                plan,
                invocation,
                lambda files: probe_native(
                    invocation.access,
                    tool="claude",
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
        )

    @property
    def config(self) -> ClaudeCodeConfig:
        """This session's validated claude-code config."""
        return self._config_as(ClaudeCodeConfig)

    @classmethod
    def validate_launch_config(cls, config: Mapping[str, object], *, intent: HarnessLaunchIntent) -> None:
        if config.get("force_uuid") is not None and intent is HarnessLaunchIntent.FORCE_NEW:
            raise StateError(
                "force_uuid conflicts with force-new; remove force_uuid before requesting a new conversation."
            )

    @classmethod
    def hoist_legacy_state(cls, blob: dict[str, object]) -> None:
        """Compatibility (pre-namespacing harness_state): DELETE on the
        next major release, together with the base hook and its seam call.

        Pre-namespacing rows stored this harness integration's ``session_id`` at the
        blob's top level; adopt it into the ``claude-code`` namespace so
        the session resumes with the same id after the seam split. One
        coherent rule: a NON-EMPTY string is the only value this harness integration
        ever wrote, so only that shape is adopted, and it is adopted
        whenever the namespaced ``session_id`` is not itself a non-empty
        string (a valid namespaced id wins; hand-edited garbage there
        does not get to discard a real legacy id). The flat key is
        removed for ANY string (empty-string garbage is swept too),
        which also makes the hoist idempotent; a non-string flat value
        is not this harness integration's legacy shape and is left alone.

        "Namespaced wins" assumes forward-only history, consistent with
        the repo's forward-only migration doctrine: after the namespacing
        release only the namespace is ever written, so the namespaced
        value is the recent one. A downgrade-then-upgrade interleaving
        (where the flat id would be the recent one) is out of scope.
        """
        legacy = blob.get("session_id")
        if not isinstance(legacy, str):
            return
        del blob["session_id"]
        if not legacy:
            return
        namespace = blob.get(cls.name)
        if not isinstance(namespace, dict):
            namespace = {}
            blob[cls.name] = namespace
        namespaced = namespace.get("session_id")
        if not (isinstance(namespaced, str) and namespaced):
            namespace["session_id"] = legacy

    def start(
        self,
        ctx: RunContext,
        *,
        intent: HarnessLaunchIntent = HarnessLaunchIntent.RESUME_OR_NEW,
    ) -> HarnessStart:
        """Choose the requested fresh, strict-resume, or fallback policy.

        The launch user's Claude file is edited last, once nothing here can
        refuse the launch any more.
        """
        sid, resume = self._conversation(ctx, intent=intent)
        self._rendered_extra_args = self.render_context_args("extra_args", self.config.extra_args)
        artifact_context = self._session_binding.artifact_context
        access = ctx.admin_access() if self._admin else ctx.agent_access()
        self._artifact_plan, native_root = prepare_session_delivery(
            access,
            tool="claude",
            integration=self.name,
            context=artifact_context,
            render=lambda prepared: session_artifacts(
                prepared,
                extra_args=self._rendered_extra_args,
                enabled_workarounds=self.config.enabled_workarounds or (),
                mcp_conflicts=lambda inputs, prepared: session_mcp_conflicts(
                    "claude",
                    access,
                    inputs,
                    home=prepared.home,
                    environment=prepared.environment,
                    workspace=self._workspace_path,
                ),
            ),
            workspace=self._workspace_path,
        )
        if artifact_context is not None and native_root is not None:
            validate_discovery_paths(
                artifact_context,
                (native_root, f"{self._workspace_path}/.claude", "/etc/claude-code/.claude"),
                files=("/etc/claude-code/CLAUDE.md",),
            )
        command = self._resume_or_launch(sid, resume=resume)
        if intent is HarnessLaunchIntent.FORCE_NEW:
            note = "Fresh Claude Code session requested. Starting a new one without resuming prior state..."
        elif resume:
            note = "Existing Claude Code session found. Resuming..."
        elif intent is HarnessLaunchIntent.CREATE:
            note = "Starting a new Claude Code session..."
        else:
            note = "No existing Claude Code session. Starting a new one..."
        if self._artifact_plan.argv:
            validate_native_command(command)
        environment = self._auth_environment(ctx)
        self._answer_first_run_prompts(access)
        self._state["session_id"] = sid
        return HarnessStart(command, note, self._artifact_plan.application, environment)

    def _auth_environment(self, ctx: RunContext) -> dict[str, str]:
        """The configured token for the launched process, warning about what keeps it from being enough."""
        if self.config.auth is None:
            return {}
        missing = [name for name in ("skip_onboarding", "trust_workspaces") if not getattr(self.config, name)]
        if missing:
            output.warn(
                f"session '{self._session_name}' signs Claude in with auth.oauth_token but does not set "
                f"{' or '.join(missing)}; Claude can wait on a startup question until someone attaches."
            )
        context = self._session_binding.artifact_context
        overrides = [name for name in _OAUTH_TOKEN_OVERRIDES if context is not None and context.environment.get(name)]
        if overrides:
            output.warn(
                f"session '{self._session_name}' sets {', '.join(overrides)} in its environment, which can keep "
                "Claude Code from using auth.oauth_token. Remove it, or remove auth."
            )
        return {_OAUTH_TOKEN_ENV: ctx.secret(self.config.auth.oauth_token)}

    def _answer_first_run_prompts(self, access: VMAccess | None) -> None:
        if not (self.config.skip_onboarding or self.config.trust_workspaces):
            return
        context = self._session_binding.artifact_context
        if access is None or context is None:
            raise StateError(f"session '{self._session_name}': the launch target is unavailable for Claude setup")
        answer_first_run_prompts(
            access,
            home=session_artifact_home(access),
            environment=context.environment,
            workspace=self._workspace_path,
            skip_onboarding=self.config.skip_onboarding,
            trust_workspace=self.config.trust_workspaces,
        )

    def _conversation(self, ctx: RunContext, *, intent: HarnessLaunchIntent) -> tuple[str, bool]:
        """Observe addressing before artifact preparation or any Claude invocation."""
        fresh = intent.starts_fresh
        resume_only = intent is HarnessLaunchIntent.RESUME_ONLY
        stored_sid = self._state.get("session_id")
        forced = self.config.force_uuid
        if forced is not None:
            forced = forced.lower()
            warning = (
                "This has been adopted, please remove it to avoid future problems."
                if stored_sid == forced
                else f"Adopting exact conversation {forced}; remove this setting after adoption."
            )
            output.warn(f"Claude force_uuid: {warning} Detachment detection is disabled while this setting remains.")
        self.validate_launch_config(self.config.model_dump(), intent=intent)
        if resume_only and forced is None and not (isinstance(stored_sid, str) and stored_sid):
            raise self._resume_only_error()
        sid = forced or (stored_sid if not fresh and isinstance(stored_sid, str) and stored_sid else str(uuid.uuid4()))
        launch_target = ctx.admin_access() if self._admin else ctx.agent_access()
        resume = False
        if (not fresh or forced is not None) and launch_target is not None:
            try:
                context = self._session_binding.artifact_context
                observed = probe_conversation(
                    launch_target,
                    sid,
                    detect=forced is None,
                    environment=context.environment if context is not None else {},
                    redactor=context.redactor if context is not None else Redactor(),
                )
            except StateError as error:
                raise StateError(
                    f"session '{self._session_name}' on {self._target_label}: {error}",
                    entity_kind="session",
                    entity_name=self._session_name,
                    hint=error.hint,
                ) from error
            resume = observed.transcript_exists or (forced is not None and observed.background_exists)
            if forced is None:
                if observed.candidates:
                    settings = "; or ".join(
                        json.dumps({"harness_integration": {"name": self.name, "force_uuid": candidate}})
                        for candidate in observed.candidates
                    )
                    raise StateError(
                        f"session '{self._session_name}': Claude conversation {sid} was handed off to "
                        f"{', '.join(observed.candidates)}; refusing to resume the pinned conversation.",
                        entity_kind="session",
                        entity_name=self._session_name,
                        hint=f"Use named session start/restart --spec with a complete JSON spec containing {settings}. "
                        "--spec replaces all instance overrides; retain other desired fields. "
                        "Choose the intended conversation, then remove force_uuid after adoption.",
                    )
                if observed.parked_job_ids:
                    output.warn(
                        f"session '{self._session_name}': Claude conversation {sid} has parked job(s) "
                        f"{', '.join(observed.parked_job_ids)}, but their full conversation UUID "
                        "could not be resolved. "
                        "Inspect claude agents --json on the launch target before continuing work."
                    )
                elif not observed.transcript_exists and self._session_binding.last_started_at is not None:
                    output.warn(
                        f"session '{self._session_name}': previously started Claude conversation {sid} "
                        "has no transcript on its launch target. This can occur before the first prompt "
                        "or after backgrounding. If existing history is expected, inspect claude agents --json "
                        "before setting force_uuid on this session to recover it."
                    )
        if forced is not None and not resume:
            raise StateError(
                f"force_uuid {forced}: no existing transcript or live background conversation on the launch target.",
                entity_kind="session",
                entity_name=self._session_name,
            )
        if resume_only and not resume:
            raise self._resume_only_error()
        return sid, resume

    def _resume_or_launch(self, sid: str, *, resume: bool) -> str:
        """Render the selected addressing and prepared artifact flags as one pane command."""
        if resume:
            identity = ["--resume", sid]
            msg = f"agentworks harness integration (claude-code): resuming session {self._session_name}"
        else:
            identity = ["--session-id", sid]
            msg = f"agentworks harness integration (claude-code): starting new session {self._session_name}"
        parts = [shlex.quote(token) for token in (*identity, "--name", self._session_name, *self._managed_flags())]
        if self.config.agent is not None:
            selected_agent = self.config.agent
            for file in self._artifact_plan.application.files:
                kind, _, qualified = (file.native_identity or "").partition(":")
                plugin, _, delivered = qualified.partition(":")
                if kind == "agent" and plugin and delivered and delivered == selected_agent:
                    selected_agent = qualified
                    break
            parts += ["--agent", shlex.quote(selected_agent)]
        if self.config.append_system_prompt is not None:
            parts += ["--append-system-prompt", shlex.quote(self.config.append_system_prompt)]
        parts += [shlex.quote(token) for token in self._artifact_plan.argv]
        parts += [shlex.quote(token) for token in self._rendered_extra_args]
        if not resume and (prompt := self._fresh_prompt()) is not None:
            parts += ["--", shlex.quote(prompt)]
        argv = " ".join(parts)
        # A single ``sh -c`` so the whole thing survives the ``exec``
        # wrapping the tmux pane applies (``exec`` takes one simple
        # command): the login shell execs this sh, which echoes then
        # execs claude, so the pane becomes Claude. The manager consumes
        # this completed command without further interpolation.
        inner = f"echo {shlex.quote(msg)}; exec claude {argv}"
        return f"sh -c {shlex.quote(inner)}"

    def _resume_only_error(self) -> StateError:
        return StateError(
            f"session '{self._session_name}': Claude Code has no resumable conversation on its launch target",
            entity_kind="session",
            entity_name=self._session_name,
            hint="Retry without --resume-only to allow a new Claude Code conversation.",
        )

    def _managed_flags(self) -> list[str]:
        """Managed argv tokens for this launch.

        Process preferences apply whenever the process is launched. The caller
        adds literal workload controls, then ``extra_args`` and any separated
        fresh prompt.
        """
        tokens: list[str] = []
        if self.config.permission_mode is not None:
            tokens += ["--permission-mode", self.config.permission_mode]
        if self.config.model is not None:
            tokens += ["--model", self.config.model]
        if self.config.reasoning_effort is not None:
            tokens += ["--effort", self.config.reasoning_effort]
        if self.config.remote_control:
            # The flag's value is optional. Supplying the display name keeps a
            # later positional in extra_args from becoming the Remote Control
            # title accidentally.
            tokens += ["--remote-control", self._session_name]
        settings: dict[str, str] = {}
        if self.config.vim_mode:
            settings["editorMode"] = "vim"
        if self.config.terminal_bell:
            settings["preferredNotifChannel"] = "terminal_bell"
        if settings:
            tokens += ["--settings", json.dumps(settings, separators=(",", ":"))]
        return tokens

    def _fresh_prompt(self) -> str | None:
        """The single initial input Claude accepts for a fresh TUI session.

        Claude's native ``/goal`` command starts the first turn itself. When
        both fields are set, the initial prompt is therefore carried as
        guidance in that goal directive rather than submitted as a second
        turn that the CLI has no startup channel for. Without a goal, one
        leading newline is a lexical transport guard: Claude dispatches an
        exact subcommand name even after ``--``, while the prefixed value
        remains prompt data without mirroring its evolving command set.
        """
        if self.config.goal is None:
            return None if self.config.initial_prompt is None else f"\n{self.config.initial_prompt}"
        prompt = f"/goal {self.config.goal}"
        if self.config.initial_prompt is not None:
            prompt += f"\n\nInitial guidance for this goal:\n{self.config.initial_prompt}"
        return prompt

    def _probe_target(self, access: VMAccess) -> None:
        """Readiness proves only that ``claude`` is installed; it never
        inspects session state (detection is an op-time concern)."""
        require_commands(
            ("claude",),
            access,
            harness_integration_name=self.name,
            template_name=self.owner_name,
            session_name=self._session_name,
            target_label=self._target_label,
        )
