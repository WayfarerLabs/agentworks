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
fly (there is no resolver to fall back to, by design). A launch never comes
here without a secret that an emitted entry names: a feature setup record
changed after the command collected its secrets, a conflict that
``agentworks.env.applied.EnvScopes.compose`` refuses first.

Identity vars take precedence over user-defined env on key collision: an
operator who sets AGENTWORKS_SESSION_KIND in their own env gets a load-time
warning during config validation and the value has no runtime effect.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.identity import per_context_identity_env
from agentworks.env.render import render_plaintext
from agentworks.interpolation import runtime_values

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext


def compose_env(env: Mapping[str, EnvEntry], *, values: Mapping[str, str], ctx: ResourceContext) -> dict[str, str]:
    """Assemble the rendered env dict for a shell-open site.

    ``env`` is the entry that won each variable, once the caller has merged
    the scopes that apply (:meth:`agentworks.env.applied.EnvScopes.winners`,
    :func:`agentworks.env.merge.ladder_winners`); an emitted entry is one like
    any other (``agentworks.env.entry.emitted_entry``). ``values`` are the
    secret values its ``resolve_for_command`` call returned. The result is a
    flat ``dict[str, str]`` ready to hand to the SSH layer via ``env=``.
    """
    identity = per_context_identity_env(ctx)
    merged = {key: entry for key, entry in env.items() if key not in identity}
    user_env = render_plaintext(merged, runtime_values(ctx))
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
    return {**user_env, **identity}
