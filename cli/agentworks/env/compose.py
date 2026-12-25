"""Compose the rendered env for a shell-open site.

Combines AGENTWORKS_* identity vars (per-context subset only; VM-stable and
per-user subsets live in VM-side profile fragments) with the user-defined
env merged across the precedence ladder, secret references filled from the
command's pre-resolved values. The resulting flat ``dict[str, str]`` becomes
a request's ``env`` (``agentworks.execution``), which travels in the request
envelope on the connection's standard input, never on a command line; a
console pane's is in the request its terminal handover parks.

``values`` is the dict returned by the command's single
``resolve_for_command`` call. When it lacks a secret that an authored entry
references, the eager-resolve target and this compose site drifted apart, a
bug in the calling command surfaced loudly rather than resolved on the
fly (there is no resolver to fall back to, by design). When it lacks one
that an emitted entry names, a feature setup record changed after the
command collected its secrets: a conflict, which running the command again
settles.

Identity vars take precedence over user-defined env on key collision: an
operator who sets AGENTWORKS_SESSION_KIND in their own env gets a load-time
warning during config validation and the value has no runtime effect.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.identity import per_context_identity_env
from agentworks.env.merge import EmittedEnv, effective_env, emitted_winners
from agentworks.env.render import render_plaintext
from agentworks.errors import StateConflictError
from agentworks.interpolation import runtime_values

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.env.merge import EmittedScope


def compose_env(
    *,
    values: Mapping[str, str],
    ctx: ResourceContext,
    vm: dict[str, EnvEntry],
    workspace: dict[str, EnvEntry] | None = None,
    admin: dict[str, EnvEntry] | None = None,
    agent: dict[str, EnvEntry] | None = None,
    session: dict[str, EnvEntry] | None = None,
    emitted: EmittedEnv,
) -> dict[str, str]:
    """Assemble the rendered env dict for a shell-open site.

    Caller picks which scope env dicts apply (admin vs agent is mutually
    exclusive; workspace / session are optional) and passes the secret
    ``values`` its ``resolve_for_command`` call returned. The result is
    a flat ``dict[str, str]`` ready to hand to the SSH layer via
    ``env=``.

    ``emitted`` is what features emitted at the same scopes
    (``agentworks.env.scopes``), required so that no site composes
    without deciding it. An emitted literal that wins is used as it is,
    never interpolated, and an emitted secret name that wins takes the
    secret's value from ``values``. The authored entry either replaces is
    neither rendered nor read.
    """
    identity = per_context_identity_env(ctx)
    overlay: dict[str, str] = {}
    winners = emitted_winners(
        emitted,
        vm=vm,
        workspace=workspace,
        user=admin if agent is None else agent,
        session=session,
    )
    for name, (scope, entry) in winners.items():
        if isinstance(entry, str):
            overlay[name] = entry
        elif entry.secret in values:
            overlay[name] = values[entry.secret]
        else:
            owner_kind, owner_name = _emitting_owner(scope, ctx)
            raise StateConflictError(
                f"env var {name!r}, which a feature of {owner_kind} '{owner_name}' emitted, "
                f"names secret {entry.secret!r}, which this command did not resolve",
                entity_kind=owner_kind,
                entity_name=owner_name,
                hint="The owner's setup changed while this command was preparing. Run the command again.",
            )
    merged = effective_env(
        vm=vm,
        workspace=workspace,
        admin=admin,
        agent=agent,
        session=session,
        identity_keys=identity.keys() | overlay.keys(),
    )
    user_env = render_plaintext(merged, runtime_values(ctx), legacy_keys=session or {})
    for key, authored in merged.items():
        if authored.secret is not None:
            if authored.secret not in values:
                raise RuntimeError(
                    f"env var {key!r} references secret {authored.secret!r}, "
                    "which the command's eager-resolve pass did not cover. "
                    "The SecretTarget and this compose_env site must be "
                    "built from the same scope dicts (drift bug)."
                )
            user_env[key] = values[authored.secret]
    # Applicable identity collisions were discarded before rendering and
    # secret use. Their managed values are added only at this final step.
    return {**user_env, **overlay, **identity}


def _emitting_owner(scope: EmittedScope, ctx: ResourceContext) -> tuple[str, str]:
    """The owner whose record holds one emitted layer of the shell ``ctx`` describes."""
    if scope == "workspace" and ctx.workspace_name is not None:
        return "workspace", ctx.workspace_name
    if scope == "user" and ctx.agent_name is not None:
        return "agent", ctx.agent_name
    return "vm", ctx.vm_name
