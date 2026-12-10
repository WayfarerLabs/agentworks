"""Compose the rendered env for a shell-open site.

Combines AGENTWORKS_* identity vars (per-context subset only; VM-stable and
per-user subsets live in VM-side profile fragments) with the user-defined
env merged across the precedence ladder, secret references filled from the
command's pre-resolved values. The resulting flat ``dict[str, str]`` becomes
a request's ``env`` (``agentworks.execution``), which travels in the request
envelope on the connection's standard input, never on a command line; a
console pane's is in the request its terminal handover parks.

``values`` is the dict returned by the command's single
``resolve_for_command`` call. A secret referenced here but absent from it
means the eager-resolve target and this compose site drifted apart, a
bug in the calling command surfaced loudly rather than resolved on the
fly (there is no resolver to fall back to, by design).

Identity vars take precedence over user-defined env on key collision: an
operator who sets AGENTWORKS_SESSION_KIND in their own env gets a load-time
warning during config validation and the value has no runtime effect.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.identity import per_context_identity_env
from agentworks.env.merge import EmittedEnv, effective_env, emitted_winners
from agentworks.env.render import render_plaintext
from agentworks.interpolation import runtime_values

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext


def compose_env(
    *,
    values: Mapping[str, str],
    ctx: ResourceContext,
    vm: dict[str, EnvEntry],
    workspace: dict[str, EnvEntry] | None = None,
    admin: dict[str, EnvEntry] | None = None,
    agent: dict[str, EnvEntry] | None = None,
    session: dict[str, EnvEntry] | None = None,
    emitted: EmittedEnv | None = None,
) -> dict[str, str]:
    """Assemble the rendered env dict for a shell-open site.

    Caller picks which scope env dicts apply (admin vs agent is mutually
    exclusive; workspace / session are optional) and passes the secret
    ``values`` its ``resolve_for_command`` call returned. The result is
    a flat ``dict[str, str]`` ready to hand to the SSH layer via
    ``env=``.

    ``emitted`` is what features emitted at the same scopes
    (``agentworks.env.scopes``). An emitted value that wins is used as it
    is: it is never interpolated and never a secret reference, and the
    authored entry it replaces is neither rendered nor resolved.
    """
    identity = per_context_identity_env(ctx)
    literal = {
        name: value
        for name, (_, value) in emitted_winners(
            emitted or EmittedEnv(),
            vm=vm,
            workspace=workspace,
            user=admin if agent is None else agent,
            session=session,
        ).items()
        if name not in identity
    }
    merged = effective_env(
        vm=vm,
        workspace=workspace,
        admin=admin,
        agent=agent,
        session=session,
        identity_keys=identity.keys() | literal.keys(),
    )
    user_env = render_plaintext(merged, runtime_values(ctx), legacy_keys=session or {})
    for key, entry in merged.items():
        if entry.secret is not None:
            if entry.secret not in values:
                raise RuntimeError(
                    f"env var {key!r} references secret {entry.secret!r}, "
                    "which the command's eager-resolve pass did not cover. "
                    "The SecretTarget and this compose_env site must be "
                    "built from the same scope dicts (drift bug)."
                )
            user_env[key] = values[entry.secret]
    # Applicable identity collisions were discarded before rendering and
    # secret use. Their managed values are added only at this final step.
    return {**user_env, **literal, **identity}
