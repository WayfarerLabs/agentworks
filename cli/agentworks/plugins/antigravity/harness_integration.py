"""Native interactive Antigravity sessions with exact recorded conversation recovery."""

from __future__ import annotations

import shlex
import uuid
from typing import TYPE_CHECKING, Annotated, ClassVar

from pydantic import Field, field_validator

from agentworks.capabilities.harness_integration.base import (
    HarnessIntegration,
    HarnessLaunchIntent,
    HarnessStart,
    require_commands,
)
from agentworks.errors import ConfigError, StateError
from agentworks.execution.files import guest_path
from agentworks.plugins.antigravity import setup
from agentworks.plugins.antigravity.artifacts import session_artifacts
from agentworks.plugins.antigravity.conversation_probe import resumable_conversation
from agentworks.plugins.antigravity.recorder import helper_argv, install_recorder, title_settings
from agentworks.plugins.antigravity.visibility import warn_ancestor_visibility
from agentworks.schema import AgwModel, Interpolated, MergeStrategy
from agentworks.topics import TopicProse

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import BaseModel

    from agentworks.artifacts.application import ArtifactApplication
    from agentworks.capabilities.base import RunContext
    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.harness_integration.setup import (
        UserSetupInvocation,
        VMSetupInvocation,
        WorkspaceSetupInvocation,
    )
    from agentworks.execution.access import VMAccess


_MANAGED_FLAGS = {
    "--conversation",
    "--resume",
    "--continue",
    "--settings",
    "--print",
    "--prompt",
    "--prompt-interactive",
    "--remote-control",
    "--remote-agent",
    "--project",
    "--new-project",
    "--help",
    "-h",
    "--version",
}

# CLI 1.5.20's root command and alias set. Bare tokens select a different
# workload even when they follow generated root flags. Values colliding with
# these names remain available through --flag=value.
_ROOT_COMMANDS = {
    "acp",
    "agent",
    "agents",
    "changelog",
    "conversations",
    "help",
    "install",
    "mcp",
    "mic-serve",
    "models",
    "plugin",
    "plugins",
    "remote-control",
    "update",
}


def _validate_extra_args(tokens: Sequence[str]) -> None:
    """Validate external argv without freezing upstream model or option values."""
    for token in tokens:
        if token in _ROOT_COMMANDS:
            raise ConfigError(
                "Antigravity extra_args must not select a native subcommand.",
                hint="For a literal option value that matches a subcommand, use --flag=value.",
            )
        flag = token.split("=", 1)[0]
        # Go also accepts a single dash before long option names.
        long_flag = "--" + flag[1:] if flag.startswith("-") and not flag.startswith("--") else flag
        short = token.startswith(("-r", "-c", "-p", "-i")) and not token.startswith("--")
        if token == "--" or flag in _MANAGED_FLAGS or long_flag in _MANAGED_FLAGS or short:
            raise ConfigError("Antigravity extra_args overrides managed conversation or interactive launch controls.")
        if "\x00" in token:
            raise ConfigError("Antigravity extra_args must not contain NUL characters.")


class AntigravityConfig(AgwModel):
    """Focused native controls; upstream owns accepted string choices."""

    model: str | None = None
    """Forwarded as ``--model`` on every process launch."""

    reasoning_effort: str | None = None
    """Forwarded as ``--effort`` on every process launch."""

    mode: str | None = None
    """Forwarded as ``--mode``. Empty selects the observed ordinary review posture."""

    sandbox: bool | None = None
    """Set native terminal sandboxing explicitly, or preserve native preferences when omitted."""

    dangerously_skip_permissions: bool = False
    """Explicitly enable native permission bypass; never inferred from mode or sandbox failure."""

    agent: str | None = None
    """Native custom agent name, selected on every launch."""

    initial_prompt: str | None = None
    """Native interactive startup input, submitted only for a fresh conversation."""

    extra_args: Annotated[list[Annotated[str, Interpolated()]], MergeStrategy.REPLACE] = Field(default_factory=list)
    """Additional argv tokens, interpolated before quoting. A declared list replaces its parent's."""

    @field_validator("extra_args")
    @classmethod
    def _compatible_args(cls, value: list[str]) -> list[str]:
        _validate_extra_args(value)
        return value


def _uuid(value: object, *, field: str) -> str | None:
    """Validate optional identity values crossing a persistence or runtime-context boundary."""
    if value is None:
        return None
    try:
        if isinstance(value, str) and str(uuid.UUID(value)) == value:
            return value
    except ValueError:
        pass
    raise StateError(f"Antigravity {field} is not a canonical UUID.", hint="Repair session state or use --force-new.")


class AntigravityIntegration(HarnessIntegration):
    """Launch the native TUI and resume only this session's exact observed conversation."""

    contract_version: ClassVar[int] = 8
    name: ClassVar[str] = "antigravity"
    description: ClassVar[str] = "Run Antigravity CLI with exact conversation recovery"
    config_model: ClassVar[type[AntigravityConfig]] = AntigravityConfig
    prose: ClassVar[TopicProse | None] = TopicProse(
        title="Antigravity CLI",
        overview="""
        Runs the native `agy` TUI as the session's agent or admin user.
        The opt-in `antigravity` plugin bundles its user-scoped installer and example templates.
        Sign in with Google directly as that launch user before starting useful work.

        A session-local title callback records native conversation identity. Restart verifies the
        exact saved database before resuming; resume-only refuses missing or unverifiable state.
        Create and force-new start fresh without deleting native history. Existing native title
        commands retain their JSON input and output. Small private binding metadata is retained
        after session deletion; subsequent launches prune recognized obsolete run records.

        User and workspace facets support native setup and artifact delivery. Session artifacts
        remain explicitly deferred. Model, effort and mode values belong to the installed CLI.
        Native `/goal` remains available interactively; startup goal dispatch is not provided.
        """,
    )

    @classmethod
    def config_for(cls, facet: Facet | None = None) -> type[BaseModel] | None:
        if facet == "user":
            return setup.AntigravityUserConfig
        if facet in ("vm", "workspace"):
            return setup.AntigravitySetupConfig
        return AntigravityConfig if facet == "session" else None

    def vm_init(self, invocation: VMSetupInvocation) -> ArtifactApplication:
        return setup.vm_init(invocation, retiring=self.retiring)

    def user_init(self, invocation: UserSetupInvocation) -> ArtifactApplication:
        config = setup.AntigravityUserConfig() if self.retiring else self._config_as(setup.AntigravityUserConfig)
        return setup.user_init(invocation, config=config, retiring=self.retiring)

    def workspace_init(self, invocation: WorkspaceSetupInvocation) -> ArtifactApplication:
        return setup.workspace_init(invocation, retiring=self.retiring)

    @property
    def config(self) -> AntigravityConfig:
        return self._config_as(AntigravityConfig)

    def start(
        self, ctx: RunContext, *, intent: HarnessLaunchIntent = HarnessLaunchIntent.RESUME_OR_NEW
    ) -> HarnessStart:
        context = self._session_binding.artifact_context
        access = ctx.admin_access() if self._admin else ctx.agent_access()
        if context is None or access is None:
            raise StateError("Antigravity launch requires its actual target and core-prepared session identities.")
        home = guest_path(context.home)
        session_uuid = _uuid(context.session_uuid, field="session UUID")
        run_id = _uuid(context.run_id, field="run UUID")
        if session_uuid is None or run_id is None:
            raise StateError("Antigravity launch requires session and run UUIDs.")
        extra_args = self.render_context_args("extra_args", self.config.extra_args)
        _validate_extra_args(extra_args)
        artifacts = session_artifacts(context)

        previous_run = None
        cached = None
        if not intent.starts_fresh:
            previous_run = _uuid(self._state.get("recording_run_id"), field="recording run UUID")
            cached = _uuid(self._state.get("conversation_id"), field="conversation UUID")
            previous_home = self._state.get("home")
            if previous_home is not None and previous_home != home:
                raise StateError("Antigravity launch account home changed; use --force-new for the new account.")
            if (previous_run is not None or cached is not None) and previous_home is None:
                raise StateError("Antigravity binding has no recorded launch home; repair it or use --force-new.")
        conversation = resumable_conversation(
            access,
            home=home,
            session_uuid=session_uuid,
            run_id=previous_run,
            conversation_id=cached,
            environment=dict(context.environment),
        )
        if conversation is None and intent is HarnessLaunchIntent.RESUME_ONLY:
            raise StateError(
                f"session '{self._session_name}' has no resumable Antigravity conversation on its launch target.",
                entity_kind="session",
                entity_name=self._session_name,
                hint="Retry without --resume-only to allow a fresh conversation.",
            )

        warn_ancestor_visibility(access, context)
        install_recorder(access, home=home)
        native = ["agy", "--settings", title_settings(home=home, session_uuid=session_uuid, run_id=run_id)]
        if conversation is not None:
            native.extend(("--conversation", conversation))
        for field, flag in (
            ("model", "--model"),
            ("reasoning_effort", "--effort"),
            ("mode", "--mode"),
            ("agent", "--agent"),
        ):
            if (value := getattr(self.config, field)) is not None:
                native.append(f"{flag}={value}")
        if self.config.sandbox is not None:
            native.append(f"--sandbox={str(self.config.sandbox).lower()}")
        if self.config.dangerously_skip_permissions:
            native.append("--dangerously-skip-permissions")
        native.extend(extra_args)
        if conversation is None and self.config.initial_prompt is not None:
            native.extend(("--prompt-interactive", self.config.initial_prompt))
        prepare = shlex.join(helper_argv("prepare", home=home, session_uuid=session_uuid, run_id=run_id))
        command = f"sh -c {shlex.quote(prepare + ' && exec ' + shlex.join(native))}"
        self._state.update(home=home, recording_run_id=run_id, conversation_id=conversation)
        note = (
            "Resuming the recorded Antigravity conversation."
            if conversation
            else "Starting a fresh Antigravity conversation."
        )
        return HarnessStart(command, note, artifacts.application)

    def _probe_target(self, access: VMAccess) -> None:
        require_commands(
            ("agy", "/usr/bin/python3"),
            access,
            harness_integration_name=self.name,
            template_name=self.owner_name,
            session_name=self._session_name,
            target_label=self._target_label,
        )
