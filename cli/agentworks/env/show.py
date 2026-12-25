"""Service-layer implementation for ``agw env show``.

Resolves a context from the operator's flags, computes the effective env
with per-key provenance (which scope won, what value), and renders the
result. Secret-backed entries are redacted by default; ``reveal_secrets``
runs them through the configured source chain.

Lives next to the env model so the inspection logic stays close to the
producers (``EnvScopes``, ``per_context_identity_env``) it inspects.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from agentworks import output
from agentworks.env.applied import applied_scopes, planned_table
from agentworks.env.identity import ResourceContext, per_context_identity_env
from agentworks.env.render import render_plaintext
from agentworks.errors import ValidationError
from agentworks.interpolation import runtime_values
from agentworks.secrets.outcomes import format_outcome
from agentworks.secrets.policy import require_exact_tty_interaction_policy
from agentworks.terminal import TERMINAL_UNSAFE_CATEGORIES

if TYPE_CHECKING:
    from agentworks.config import Config  # noqa: F401 - used in signatures
    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.env.applied import EnvScopes, ScopeTable
    from agentworks.env.entry import EnvEntry
    from agentworks.env.record import EnvScope
    from agentworks.resources.registry import Registry
    from agentworks.secrets.policy import TtyInteractionPolicy


# Source scopes appear in this fixed order in the rendered output (most
# general to most specific), matching the scope precedence ladder. The
# "identity" scope sits last because per-context identity vars win on
# collision with user-defined env.
Scope = Literal["vm", "workspace", "admin", "agent", "session", "identity"]

_SCOPE_ORDER: tuple[Scope, ...] = (
    "vm",
    "workspace",
    "admin",
    "agent",
    "session",
    "identity",
)


@dataclass(frozen=True)
class ResolvedEnvRow:
    """One row of the rendered output for ``agw env show``."""

    key: str
    rendered_value: str
    scope: Scope
    is_secret: bool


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
    reveal_secrets: bool = False,
    interaction: TtyInteractionPolicy,
) -> list[ResolvedEnvRow]:
    """Resolve the context, compute provenance-aware env, render rows.

    Returns the rendered rows AND emits them via ``agentworks.output`` for
    the CLI to display. Returning the structured rows lets tests pin the
    contract without having to parse the formatted output.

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
    scopes = _launch_scopes(db, registry, ctx)

    # Build the resource context for identity vars.
    resource_ctx = _build_resource_context(ctx, registry)
    identity_env = per_context_identity_env(resource_ctx)

    # The authored variables a launch gets, each with its winning scope;
    # identity is applied last with its own scope label.
    winners = scopes.winners()
    authored = {key: var.entry for key, (_, var) in winners.items()}
    plaintext = render_plaintext(
        authored, runtime_values(resource_ctx), legacy_keys={} if scopes.session is None else scopes.session.entries
    )

    # Reveal mode resolves each referenced secret exactly once (deduped
    # by name; several keys may reference one secret), per-secret so one
    # failure renders inline as <error: ...> without aborting the table.
    values, errors = _reveal_values(
        config,
        registry,
        authored,
        reveal=reveal_secrets,
        interaction=interaction,
    )

    rows: list[ResolvedEnvRow] = []
    for key in sorted(authored.keys() | identity_env.keys()):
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
        entry = authored[key]
        scope = winners[key][0]
        if entry.secret is None:
            rendered, is_secret = plaintext[key], False
        else:
            rendered, is_secret = _render_secret(entry.secret, values, errors, reveal_secrets), True
        rows.append(
            ResolvedEnvRow(
                key=key,
                rendered_value=rendered,
                scope=scope,
                is_secret=is_secret,
            )
        )

    _print_table(rows, ctx=ctx, reveal_secrets=reveal_secrets)
    return rows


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


def _launch_scopes(db: Database, registry: Registry, ctx: _ResolvedContext) -> EnvScopes:
    """The scopes a launch in ``ctx`` composes: the applied ones, and a session's current declaration.

    A session's own scope is what its next launch applies.
    """
    from agentworks.sessions.templates import resolve_live_template_with_provenance

    applying: dict[EnvScope, ScopeTable] = {}
    if ctx.session is not None:
        applying["session"] = planned_table(
            resolve_live_template_with_provenance(db, registry, ctx.session.name, ctx.session.template)
        )
    return applied_scopes(
        db,
        registry,
        ctx.vm,
        workspace=ctx.workspace,
        agent=ctx.agent,
        admin=ctx.agent is None,
        applying=applying,
        tolerant_workspace=True,
    )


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
    merged: dict[str, EnvEntry],
    *,
    reveal: bool,
    interaction: TtyInteractionPolicy,
) -> tuple[dict[str, str], dict[str, str]]:
    """Resolve every secret referenced by ``merged`` when revealing.

    Returns ``(values, errors)`` keyed by secret name: ONE batched
    resolve for every referenced secret (deduped by name; several env
    keys may reference one secret) so interactive prompts arrive up
    front in a single interaction, run in the loop's collect mode:
    per-secret failures land in ``errors`` and render inline instead of
    aborting the table, while successfully-resolved values (including
    already-answered prompts) are kept. A value is returned as resolved,
    line breaks included; the table escapes it (:func:`_table_value`).
    """
    if not reveal:
        return {}, {}
    from agentworks.resources.access import secret_decls
    from agentworks.secrets import SecretDecl
    from agentworks.secrets.outcomes import ResolutionStatus
    from agentworks.secrets.resolve import active_sources, resolve_partial_for_reveal

    decls = secret_decls(registry)
    sources = active_sources(config, registry)
    needed: list[SecretDecl] = []
    seen: set[str] = set()
    for entry in merged.values():
        name = entry.secret
        if name is None or name in seen:
            continue
        seen.add(name)
        needed.append(decls.get(name) or SecretDecl(name=name, description=""))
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


def _table_value(value: str) -> str:
    r"""``value`` as one table cell: ``\`` doubled and every terminal-unsafe character escaped.

    A plaintext value or a revealed secret may hold line breaks, and a raw
    one would end its row and print the rest as rows of its own. Each control,
    format or separator character is shown as Python spells it in a string
    (``\n``, ``\r``, ``\t``, ``\x1b``, ``\u202e``), and the backslash is
    doubled, so every value has one spelling and no spelling two values.
    """
    return "".join(
        character.encode("unicode_escape").decode("ascii")
        if character == "\\" or unicodedata.category(character) in TERMINAL_UNSAFE_CATEGORIES
        else character
        for character in value
    )


def _print_table(
    rows: list[ResolvedEnvRow],
    *,
    ctx: _ResolvedContext,
    reveal_secrets: bool,
) -> None:
    """Render the rows as a header + table."""
    context_parts = [f"vm={ctx.vm.name}"]
    if ctx.workspace is not None:
        context_parts.append(f"workspace={ctx.workspace.name}")
    if ctx.agent is not None:
        context_parts.append(f"agent={ctx.agent.name}")
    if ctx.session is not None:
        context_parts.append(f"session={ctx.session.name}")
    output.info(f"Effective env for {' '.join(context_parts)}")

    if not rows:
        output.info("(no env entries; identity vars only appear when scope applies)")
        return

    if not reveal_secrets and any(r.is_secret for r in rows):
        output.detail("Secret values redacted. Pass --resolve to resolve and print.")

    # Sort by (scope-order, key) so the table groups by precedence ladder
    # and keys within each scope are alphabetical.
    scope_idx = {s: i for i, s in enumerate(_SCOPE_ORDER)}
    sorted_rows = sorted(rows, key=lambda r: (scope_idx[r.scope], r.key))

    key_w = max((len(r.key) for r in sorted_rows), default=3)
    scope_w = max((len(r.scope) for r in sorted_rows), default=5)
    header = f"{'KEY':<{key_w}}  {'SCOPE':<{scope_w}}  VALUE"
    output.info(header)
    output.info(f"{'-' * key_w}  {'-' * scope_w}  {'-' * 5}")
    for r in sorted_rows:
        output.info(f"{r.key:<{key_w}}  {r.scope:<{scope_w}}  {_table_value(r.rendered_value)}")
