"""Session template resolution and env/secret-target composition."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.db import SessionMode
from agentworks.errors import (
    AgentworksError,
    NotFoundError,
    ValidationError,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from agentworks.capabilities.feature import Feature
    from agentworks.config import Config
    from agentworks.db import AgentRow, Database, VMRow, WorkspaceRow
    from agentworks.env.applied import EnvScopes
    from agentworks.env.identity import ResourceContext
    from agentworks.execution.access import VMAccess
    from agentworks.feature_setup.session import SessionEmission
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry
    from agentworks.sessions.template import SessionTemplate
    from agentworks.sessions.templates import ResolvedSessionTemplate


def _resolve_layered_template(
    registry: Registry,
    template_name: str | None,
    *,
    db: Database | None = None,
    instance_name: str | None = None,
    overlay: SessionTemplate | None = None,
) -> LayeredResolution[ResolvedSessionTemplate]:
    """Resolve a session template by name with its layer provenance, applying inheritance."""
    from agentworks.sessions.templates import resolve_live_template_with_provenance, resolve_template_with_provenance

    try:
        if db is not None and instance_name is not None:
            return resolve_live_template_with_provenance(db, registry, instance_name, template_name)
        return resolve_template_with_provenance(
            registry,
            template_name,
            overlay=overlay,
            instance_name=instance_name,
        )
    except ValueError as e:
        raise ValidationError(
            str(e),
            entity_kind="session-template",
            entity_name=template_name,
        ) from None


def _display_registry(config: Config) -> Registry | None:
    """Build the registry for an unfiltered read-only display, degrading to
    ``None`` when config validation fails.

    ``load_request_registry`` builds and validates the registry and renders
    manifest/deprecation warnings at most once in the current request. It can
    raise ``AgentworksError`` for reasons
    unrelated to session templates (a misconfigured secret source
    chain, a bad ``defaults.site``, an unrelated resource collision).
    Unfiltered ``session list`` is read-only and never built the registry before
    the HARNESS INTEGRATION column existed, so a bad registry must degrade the
    HARNESS INTEGRATION cell to ``"-"`` for every row rather than abort the whole
    command. Catching ``AgentworksError`` keeps the same breadth as the
    per-template guard below. An explicit harness-integration filter instead
    requires the registry for validation and fails closed when it cannot be
    loaded.
    """
    from agentworks.bootstrap import load_request_registry

    try:
        return load_request_registry(config, include_live_resources=False)
    except AgentworksError:
        return None


def _display_harness_integration(registry: Registry | None, template_name: str) -> str:
    """Resolve a session template to its concrete harness integration name for display.

    ``load_request_registry`` and ``resolve_template`` are config-only (no SSH),
    so this is cheap enough to show in listings. Returns ``"-"`` when the
    registry is unavailable (see :func:`_display_registry`) or the
    template fails to resolve (unknown name, bad harness_integration), so one bad
    template never aborts a whole listing or a describe. The resolved
    ``harness_integration`` is always a concrete string (defaulting to ``shell``).
    """
    if registry is None:
        return "-"
    from agentworks.sessions.templates import resolve_template

    try:
        return resolve_template(registry, template_name).harness_integration
    except AgentworksError:
        return "-"


def _display_live_harness_integration(
    db: Database,
    registry: Registry | None,
    instance_name: str,
    template_name: str,
) -> str:
    """Resolve a live session's integration for read-only display, or degrade."""
    if registry is None:
        return "-"
    from agentworks.sessions.templates import resolve_live_template

    try:
        return resolve_live_template(db, registry, instance_name, template_name).harness_integration
    except AgentworksError:
        return "-"


def _check_session_env(
    db: Database,
    registry: Registry,
    scopes: EnvScopes,
    *,
    session_name: str,
    context: Mapping[str, str],
    vm: VMRow,
    workspace: WorkspaceRow | None,
    agent: AgentRow | None,
) -> None:
    """Check the env a session will launch with, before any of its secrets resolve.

    Warns once per request for each composed scope with declared changes it
    has not applied, then validates the plaintext against the launch's
    ``context``. The warning comes first since applying those changes may be
    what corrects an invalid value. A ``workspace`` or ``agent`` the command creates has no row yet,
    so it is ``None`` and nothing of it can be pending.
    """
    from agentworks.pending_changes import warn_if_pending

    warn_if_pending(db, registry, vm, workspace=workspace, agent=agent, admin=scopes.admin is not None)
    scopes.target(label=f"session={session_name}").validate_context(context)


def _session_context_values(
    db: Database,
    vm: VMRow,
    ws: WorkspaceRow,
    session_name: str,
    mode: SessionMode,
    agent_name: str | None,
) -> dict[str, str]:
    """Read the consuming identity for session interpolation without remote work."""
    from agentworks.interpolation import context_values

    user = vm.admin_username
    if mode == SessionMode.AGENT:
        assert agent_name is not None
        agent = db.get_agent(agent_name)
        if agent is None:
            raise NotFoundError(f"agent {agent_name!r} not found", entity_kind="agent", entity_name=agent_name)
        user = agent.linux_user
    return context_values(
        vm_name=vm.name,
        user=user,
        workspace_name=ws.name,
        workspace_dir=ws.workspace_path,
        agent_name=agent_name,
        session_name=session_name,
    )


def _compose_session_env(
    registry: Registry,
    scopes: EnvScopes,
    *,
    values: Mapping[str, str],
    vm: VMRow,
    ws: WorkspaceRow,
    session_name: str,
    mode: SessionMode,
    agent_name: str | None,
    linux_user: str,
) -> dict[str, str]:
    """Compose the env a session launches with from its scopes and the command's pre-resolved secret ``values``."""
    from agentworks.env.identity import LAUNCH_IDENTITY_ENV

    ctx = _session_resource_context(
        registry, vm=vm, ws=ws, session_name=session_name, mode=mode, agent_name=agent_name, linux_user=linux_user
    )
    resolved = scopes.compose(values, ctx)
    reserved = (LAUNCH_IDENTITY_ENV | {"AGENTWORKS_SESSION_UUID", "AGENTWORKS_RUN_ID"}).intersection(resolved)
    if reserved:
        raise ValidationError(
            "session environment conflicts with managed launch identity",
            entity_kind="session",
            entity_name=session_name,
            hint=f"Remove {', '.join(sorted(reserved))} from the session environment.",
        )
    return resolved


def _session_resource_context(
    registry: Registry,
    *,
    vm: VMRow,
    ws: WorkspaceRow,
    session_name: str,
    mode: SessionMode,
    agent_name: str | None,
    linux_user: str,
) -> ResourceContext:
    """The identity a session's launch renders env and templates for."""
    from agentworks.env import ResourceContext
    from agentworks.vms.sites import site_platform_name

    return ResourceContext(
        vm_name=vm.name,
        platform=site_platform_name(vm.site, registry),
        site=vm.site,
        user=linux_user,
        workspace_name=ws.name,
        workspace_dir=ws.workspace_path,
        agent_name=agent_name,
        session_name=session_name,
        session_kind="admin" if mode == SessionMode.ADMIN else "agent",
    )


def _run_session_features(
    registry: Registry,
    features: tuple[Feature, ...],
    *,
    session_env: dict[str, str],
    values: Mapping[str, str],
    vm: VMRow,
    ws: WorkspaceRow,
    session_name: str,
    session_template: ResolvedSessionTemplate,
    mode: SessionMode,
    agent_name: str | None,
    linux_user: str,
    access: VMAccess,
    admin_access: VMAccess,
    redactions: Iterable[str],
) -> SessionEmission:
    """Run a session's features before its launch, as the session's user, on its composed env.

    Called after the session env is composed and before artifact
    preparation and the harness ``start``: nothing of the new launch
    exists yet, and on a restart the running session has not been touched.
    A feature that fails raises, which refuses the launch. ``admin_access`` is
    for what core itself does as root around a feature, and none receives it.
    """
    from agentworks.capabilities.feature.setup import SessionFeatureInvocation
    from agentworks.feature_setup.session import run_session_features
    from agentworks.linux_users import managed_home
    from agentworks.owner_setup.outcomes import Redactor

    invocation = SessionFeatureInvocation(
        vm=vm,
        access=access,
        files=access.files(),
        environment=session_env,
        redactor=Redactor(redactions),
        session_name=session_name,
        username=linux_user,
        home=managed_home(linux_user),
        workspace_name=ws.name,
        root=ws.workspace_path,
    )
    context = _session_resource_context(
        registry, vm=vm, ws=ws, session_name=session_name, mode=mode, agent_name=agent_name, linux_user=linux_user
    )
    return run_session_features(
        features,
        invocation,
        admin_files=admin_access.files(),
        values=values,
        context=context,
        authored=session_template.env,
    )
