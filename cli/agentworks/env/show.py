"""Service-layer implementation for ``agw env show``.

Resolves a context from the operator's flags, composes the env a launch
there would get with each variable's winning scope and declaring layer, and
prints it above what each scope has yet to apply. Secret-backed entries are
redacted by default; ``reveal_secrets`` runs them through the configured
source chain.

Lives next to the env model so the inspection logic stays close to the
producers (``EnvScopes``, ``per_context_identity_env``) it inspects.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from agentworks import output
from agentworks.env.applied import EnvScopes, ScopeTable, applied_scopes, planned_table
from agentworks.env.identity import ResourceContext, per_context_identity_env
from agentworks.env.inspection import compare_env
from agentworks.env.merge import LADDER, EnvScope
from agentworks.env.record import UnsupportedEnvVersionError, read_env
from agentworks.env.render import render_plaintext
from agentworks.env.view import EnvView, ResolvedEnvRow, RowMark, ScopeStatus, print_scopes, print_table
from agentworks.errors import StateError, ValidationError
from agentworks.interpolation import runtime_values
from agentworks.secrets.base import SecretDecl
from agentworks.secrets.outcomes import format_outcome
from agentworks.secrets.policy import require_exact_tty_interaction_policy

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from agentworks.config import Config  # noqa: F401 - used in signatures
    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.db.instance_state import InstanceKind
    from agentworks.resources.registry import Registry
    from agentworks.secrets.policy import TtyInteractionPolicy


@dataclass(frozen=True)
class _ResolvedContext:
    """The resource chain the operator's flags pinned, with auto-resolution
    applied (e.g. ``--session`` infers workspace / agent / vm)."""

    vm: VMRow
    workspace: WorkspaceRow | None
    agent: AgentRow | None
    session: SessionRow | None


def show_env(
    db: Database,
    config: Config,
    *,
    vm_name: str | None = None,
    workspace_name: str | None = None,
    agent_name: str | None = None,
    session_name: str | None = None,
    declared: bool = False,
    reveal_secrets: bool = False,
    interaction: TtyInteractionPolicy,
) -> EnvView:
    """Show the env a launch in the context would get, and what each scope has yet to apply.

    The variables come from what each scope last applied, or with
    ``declared`` from what each now declares, which leaves out what features
    emitted. A session's own are always its current declaration, which its
    next launch applies. Returns what it prints through ``agentworks.output``.

    Raises ``ValidationError`` when no context flag is provided.
    """
    require_exact_tty_interaction_policy(interaction)
    ctx = _resolve_context(
        db,
        vm_name=vm_name,
        workspace_name=workspace_name,
        agent_name=agent_name,
        session_name=session_name,
    )

    from agentworks.bootstrap import load_request_registry

    # This display owns an explicit base-safe overlay fallback below. It does
    # not claim a complete live graph and must remain usable when a stored
    # desired layer was written by a newer release.
    registry = load_request_registry(config, include_live_resources=False)
    declarations = _declared_tables(db, registry, ctx)
    scopes = _declared_scopes(declarations) if declared else _launch_scopes(db, registry, ctx, declarations)
    statuses = _scope_statuses(db, ctx, declarations)
    status_of = {status.scope: status for status in statuses}

    # Build the resource context for identity vars.
    resource_ctx = _build_resource_context(ctx, registry)
    identity_env = per_context_identity_env(resource_ctx)

    # The variables a launch gets, authored or emitted, each with its winning
    # scope; identity is applied last with its own scope label.
    winners = scopes.winners()
    entries = {key: var.entry for key, (_, var) in winners.items()}
    plaintext = render_plaintext(entries, runtime_values(resource_ctx))

    # Reveal mode resolves each referenced secret exactly once (deduped
    # by name; several keys may reference one secret), per-secret so one
    # failure renders inline as <error: ...> without aborting the table.
    values, errors = _reveal_values(
        config,
        registry,
        [
            *(
                SecretDecl(name=var.entry.secret, description="")
                for _, var in winners.values()
                if var.entry.secret is not None and not var.is_emitted
            ),
            *scopes.handed_on(),
        ],
        reveal=reveal_secrets,
        interaction=interaction,
    )

    rows: list[ResolvedEnvRow] = []
    for key in sorted(winners.keys() | identity_env.keys()):
        if key in identity_env:
            # Identity wins on collision; rendered as the identity row.
            rows.append(
                ResolvedEnvRow(
                    key=key,
                    rendered_value=identity_env[key],
                    scope="identity",
                    is_secret=False,
                )
            )
            continue
        scope, var = winners[key]
        if var.entry.secret is None:
            rendered, is_secret = plaintext[key], False
        else:
            rendered, is_secret = _render_secret(var.entry.secret, values, errors, reveal_secrets), True
        rows.append(
            ResolvedEnvRow(
                key=key,
                rendered_value=rendered,
                scope=scope,
                is_secret=is_secret,
                declared_by=var.declared_by,
                mark=None if declared or var.is_emitted else _row_mark(status_of[scope], key),
            )
        )

    print_table(rows, context=_context_line(ctx, declared), reveal_secrets=reveal_secrets)
    print_scopes(statuses)
    return EnvView(rows, statuses)


# ---------------------------------------------------------------------------
# Context resolution
# ---------------------------------------------------------------------------


def _resolve_context(
    db: Database,
    *,
    vm_name: str | None,
    workspace_name: str | None,
    agent_name: str | None,
    session_name: str | None,
) -> _ResolvedContext:
    """Resolve the four context flags into concrete DB rows, applying
    auto-resolution from the most-specific flag.

    Operator-supplied flags take precedence over auto-resolved values when
    both are present and conflict.
    """
    if not any((vm_name, workspace_name, agent_name, session_name)):
        raise ValidationError(
            "agw env show requires a context",
            hint=(
                "Pass at least one of --vm / --workspace / --agent / "
                "--session so env can be resolved relative to a resource."
            ),
        )

    session = None
    if session_name is not None:
        session = db.get_session(session_name)
        if session is None:
            raise ValidationError(
                f"session {session_name!r} not found",
                entity_kind="session",
                entity_name=session_name,
            )

    workspace_n = workspace_name or (session.workspace_name if session else None)
    workspace = None
    if workspace_n is not None:
        workspace = db.get_workspace(workspace_n)
        if workspace is None:
            raise ValidationError(
                f"workspace {workspace_n!r} not found",
                entity_kind="workspace",
                entity_name=workspace_n,
            )

    agent_n = agent_name or (session.agent_name if session else None)
    agent = None
    if agent_n is not None:
        agent = db.get_agent(agent_n)
        if agent is None:
            raise ValidationError(
                f"agent {agent_n!r} not found",
                entity_kind="agent",
                entity_name=agent_n,
            )

    # VM is the union of: explicit flag, agent's vm, session's workspace's vm,
    # workspace's vm. The most-specific source that's available wins.
    vm_candidates = [
        vm_name,
        agent.vm_name if agent else None,
        workspace.vm_name if workspace else None,
    ]
    vm_n = next((v for v in vm_candidates if v), None)
    if vm_n is None:
        raise ValidationError(
            "could not resolve a VM from the supplied flags",
            hint="Pass --vm explicitly.",
        )
    vm = db.get_vm(vm_n)
    if vm is None:
        raise ValidationError(
            f"VM {vm_n!r} not found",
            entity_kind="VM",
            entity_name=vm_n,
        )

    return _ResolvedContext(vm=vm, workspace=workspace, agent=agent, session=session)


# ---------------------------------------------------------------------------
# Per-scope env resolution
# ---------------------------------------------------------------------------


def _declared_tables(db: Database, registry: Registry, ctx: _ResolvedContext) -> dict[EnvScope, ScopeTable | None]:
    """Each composed scope's current declaration, or ``None`` when it does not resolve.

    The session's raises instead, since every launch applies it: without it
    there is nothing to preview.
    """
    from agentworks.scope_declarations import scope_declarations
    from agentworks.sessions.templates import resolve_live_template_with_provenance

    tables: dict[EnvScope, ScopeTable | None] = {
        scope: None if resolution is None else planned_table(resolution)
        for scope, resolution in scope_declarations(
            db, registry, ctx.vm, workspace=ctx.workspace, agent=ctx.agent, admin=ctx.agent is None
        ).items()
    }
    if ctx.session is not None:
        tables["session"] = planned_table(
            resolve_live_template_with_provenance(db, registry, ctx.session.name, ctx.session.template)
        )
    return tables


def _declared_scopes(declarations: Mapping[EnvScope, ScopeTable | None]) -> EnvScopes:
    """The scopes as declared. One that does not resolve is empty here and reported by its status."""
    return EnvScopes.of({scope: table or ScopeTable({}) for scope, table in declarations.items()})


def _launch_scopes(
    db: Database, registry: Registry, ctx: _ResolvedContext, declarations: Mapping[EnvScope, ScopeTable | None]
) -> EnvScopes:
    """The scopes a launch in ``ctx`` composes: the applied ones, and a session's current declaration.

    A session's own scope is what its next launch applies.

    This display stays usable when a feature setup record cannot be read: it
    then warns and shows no emitted env at all, since what the others won
    against the missing one is unknown.
    """
    session = declarations.get("session")
    scopes = applied_scopes(
        db,
        registry,
        ctx.vm,
        workspace=ctx.workspace,
        agent=ctx.agent,
        admin=ctx.agent is None,
        applying={} if session is None else {"session": session},
        tolerant_workspace=True,
        emission=False,
    )
    try:
        return scopes.with_current_emission(
            db,
            vm=ctx.vm.name,
            workspace=None if ctx.workspace is None else ctx.workspace.name,
            agent=None if ctx.agent is None else ctx.agent.name,
        )
    except StateError as error:
        detail = ". ".join(part for part in (str(error).rstrip("."), error.hint) if part)
        output.warn(f"Env that features emitted is not shown: {detail.rstrip('.')}")
        return scopes


def _scope_statuses(
    db: Database, ctx: _ResolvedContext, declarations: Mapping[EnvScope, ScopeTable | None]
) -> tuple[ScopeStatus, ...]:
    """Each composed scope's status, in the order the scopes override each other."""
    owners: dict[EnvScope, tuple[InstanceKind, str]] = {"vm": ("vm", ctx.vm.name), "admin": ("vm", ctx.vm.name)}
    if ctx.workspace is not None:
        owners["workspace"] = ("workspace", ctx.workspace.name)
    if ctx.agent is not None:
        owners["agent"] = ("agent", ctx.agent.name)
    if ctx.session is not None:
        owners["session"] = ("session", ctx.session.name)

    def status(scope: EnvScope) -> ScopeStatus:
        kind, name = owners[scope]
        try:
            record = read_env(db, kind, name)
        except UnsupportedEnvVersionError:
            return ScopeStatus(scope, kind, name, "newer")
        except StateError:
            return ScopeStatus(scope, kind, name, "unreadable")
        if record is None:
            return ScopeStatus(scope, kind, name, "never-applied", resolves=declarations[scope] is not None)
        table = declarations[scope]
        if table is None:
            return ScopeStatus(scope, kind, name, "unresolved")
        changes = compare_env(table.env(), record.components[scope])
        return ScopeStatus(scope, kind, name, "current" if changes.current else "pending", changes)

    return tuple(status(scope) for scope in LADDER if scope in declarations)


def _row_mark(status: ScopeStatus, key: str) -> RowMark | None:
    """How ``key``, which its scope supplies as applied, stands against what that scope declares.

    A session's has no mark: its rows are already what its next launch applies.
    """
    if status.scope == "session":
        return None
    if status.state == "never-applied":
        return "never-applied"
    if key in status.changes.changed:
        return "changed"
    return "removed" if key in status.changes.removed else None


def _build_resource_context(ctx: _ResolvedContext, registry: Registry) -> ResourceContext:
    """Build the ResourceContext that ``per_context_identity_env`` consumes."""
    from agentworks.vms.sites import site_platform_name

    session_kind: Literal["admin", "agent"] | None = None
    if ctx.session is not None:
        from agentworks.db import SessionMode

        session_kind = "admin" if ctx.session.mode == SessionMode.ADMIN.value else "agent"

    user = ctx.agent.linux_user if ctx.agent is not None else ctx.vm.admin_username

    return ResourceContext(
        vm_name=ctx.vm.name,
        platform=site_platform_name(ctx.vm.site, registry),
        site=ctx.vm.site,
        user=user,
        workspace_name=ctx.workspace.name if ctx.workspace else None,
        workspace_dir=ctx.workspace.workspace_path if ctx.workspace else None,
        agent_name=ctx.agent.name if ctx.agent else None,
        session_name=ctx.session.name if ctx.session else None,
        session_kind=session_kind,
    )


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _reveal_values(
    config: Config,
    registry: Registry,
    candidates: Iterable[SecretDecl],
    *,
    reveal: bool,
    interaction: TtyInteractionPolicy,
) -> tuple[dict[str, str], dict[str, str]]:
    """Resolve every secret in ``candidates`` when revealing; its configured declaration, if any, replaces it.

    Returns ``(values, errors)`` keyed by secret name: ONE batched
    resolve for every referenced secret (deduped by name; several env
    keys may reference one secret) so interactive prompts arrive up
    front in a single interaction, run in the loop's collect mode:
    per-secret failures land in ``errors`` and render inline instead of
    aborting the table, while successfully-resolved values (including
    already-answered prompts) are kept. A value is returned as resolved,
    line breaks included; the table escapes it.
    """
    if not reveal:
        return {}, {}
    from agentworks.resources.access import secret_decls
    from agentworks.secrets.outcomes import ResolutionStatus
    from agentworks.secrets.resolve import active_sources, resolve_partial_for_reveal

    decls = secret_decls(registry)
    sources = active_sources(config, registry)
    needed: list[SecretDecl] = []
    seen: set[str] = set()
    for decl in candidates:
        if decl.name in seen:
            continue
        seen.add(decl.name)
        needed.append(decls.get(decl.name) or decl)
    if not needed:
        return {}, {}

    result = resolve_partial_for_reveal(needed, sources, interaction=interaction)
    errors = {
        outcome.name: format_outcome(outcome)
        for outcome in result.outcomes
        if outcome.status is not ResolutionStatus.RESOLVED
    }
    return dict(result.values), errors


def _render_secret(
    name: str,
    values: dict[str, str],
    errors: dict[str, str],
    reveal_secrets: bool,
) -> str:
    """Render a redacted secret reference or its explicitly resolved outcome."""
    if not reveal_secrets:
        return f"<from secret: {name}>"
    if name in errors:
        return f"<error: {errors[name]}>"
    return values[name]


def _context_line(ctx: _ResolvedContext, declared: bool) -> str:
    """The line above the table: the context's owners, and where its variables come from."""
    owners = {"vm": ctx.vm, "workspace": ctx.workspace, "agent": ctx.agent, "session": ctx.session}
    names = " ".join(f"{kind}={owner.name}" for kind, owner in owners.items() if owner is not None)
    if declared:
        return f"Env declared for {names}, whether or not it is applied"
    if ctx.session is not None:
        return f"Env the next launch gets for {names}"
    return f"Env applied for {names}"
