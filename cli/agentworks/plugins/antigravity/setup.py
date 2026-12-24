"""Independent Antigravity user settings and native artifact setup roles."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from pydantic import ConfigDict, Field

from agentworks.artifacts.application import ArtifactApplication
from agentworks.artifacts.config_files import publish_config
from agentworks.artifacts.model import ArtifactInputs
from agentworks.artifacts.native.common import defer, render_setup_artifacts, validate_user_placement
from agentworks.artifacts.native.mcp import apply_mcp
from agentworks.capabilities.harness_integration.settings import SettingsMapping, prepare_settings
from agentworks.execution.files import guest_path
from agentworks.plugins.antigravity.artifacts import outer_artifacts
from agentworks.plugins.antigravity.discovery import check_discovery
from agentworks.plugins.antigravity.native_plugins import apply_plugins
from agentworks.plugins.antigravity.plugin_requests import PluginRequest
from agentworks.schema import AgwModel

if TYPE_CHECKING:
    from agentworks.capabilities.harness_integration.setup import (
        UserSetupInvocation,
        VMSetupInvocation,
        WorkspaceSetupInvocation,
    )


class AntigravityUserConfig(AgwModel):
    """Native plugins and preferences for one actual account."""

    model_config = ConfigDict(hide_input_in_errors=True)

    plugins: list[PluginRequest] | None = Field(default_factory=list, exclude_if=lambda value: value == [])
    """Guest directories, HTTPS GitHub repositories or built-in catalog selectors. Null clears inherited selection."""

    settings: SettingsMapping | None = None
    """Map a workstation JSON document to ~/.gemini/antigravity-cli/settings.json.

    Removing this mapping retains the native file and its current values.
    Authentication, hooks and MCP files are separate native roles.
    """


class AntigravitySetupConfig(AgwModel):
    """Activate an artifact-only VM or workspace facet."""


def vm_init(invocation: VMSetupInvocation, *, retiring: bool = False) -> ArtifactApplication:
    return (
        ArtifactApplication()
        if retiring
        else defer(invocation.artifacts, "user", "Antigravity has no supported machine-wide artifact location.")
    )


def user_init(
    invocation: UserSetupInvocation, *, config: AntigravityUserConfig, retiring: bool = False
) -> ArtifactApplication:
    """Plan artifact discovery before publishing separate preferences and MCP roles."""
    prepared = None if retiring or config.settings is None else prepare_settings(config.settings, format="json")
    root = guest_path(invocation.home) + "/.gemini/config"
    application = (
        ArtifactApplication()
        if retiring
        else render_setup_artifacts(invocation, lambda inputs: outer_artifacts(inputs, root))
    )
    validate_user_placement(application, invocation.home)
    application = check_discovery(invocation, application, root=root, preferences=prepared is not None)
    destination = guest_path(invocation.home) + "/.gemini/antigravity-cli/settings.json"
    mapped = None
    observed = None
    if prepared is not None:
        observed = invocation.files.read(destination)
        mapped = prepared.apply(observed, destination_path=destination)
    claims = apply_plugins(invocation, () if retiring else config.plugins or ())
    if mapped is not None:
        publish_config(
            invocation.files,
            destination,
            mapped.content,
            observed=observed,
            group=None,
            operation="Antigravity settings publication",
            reserved=invocation.reserved,
        )
    mcp = apply_mcp(
        "antigravity",
        replace(invocation, artifacts=ArtifactInputs()) if retiring else invocation,
        destination=root + "/mcp_config.json",
        claims=claims,
    )
    return replace(
        application,
        files=(*application.files, *mcp.files),
        deferred=(*application.deferred, *mcp.deferred),
        shared_paths=mcp.shared_paths,
        retain_file_origins=application.retain_file_origins | mcp.retain_file_origins,
    )


def workspace_init(invocation: WorkspaceSetupInvocation, *, retiring: bool = False) -> ArtifactApplication:
    root = guest_path(invocation.root) + "/.agents"
    application = (
        ArtifactApplication()
        if retiring
        else render_setup_artifacts(invocation, lambda inputs: outer_artifacts(inputs, root))
    )
    application = check_discovery(invocation, application, root=root)
    mcp = apply_mcp(
        "antigravity",
        replace(invocation, artifacts=ArtifactInputs()) if retiring else invocation,
        destination=root + "/mcp_config.json",
    )
    return replace(
        application,
        files=(*application.files, *mcp.files),
        deferred=(*application.deferred, *mcp.deferred),
        shared_paths=mcp.shared_paths,
        retain_file_origins=application.retain_file_origins | mcp.retain_file_origins,
    )
