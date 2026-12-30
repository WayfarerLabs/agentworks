"""The env a setup facet runs with: its scope's authored and emitted winners plus core's identity values."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.compose import compose_env
from agentworks.env.entry import emitted_entry
from agentworks.env.identity import agentworks_identity_env
from agentworks.env.merge import effective_env
from agentworks.secrets.orchestration import SecretTarget

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.entry import EmittedValue, EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.env.merge import EmittedEnv


def setup_environment_target(target: SecretTarget) -> SecretTarget:
    """Project a scope's authored env to what setup uses, before validation or secret use.

    Setup reserves the entire core identity namespace, so no authored
    ``AGENTWORKS_*`` entry contributes a value or a secret reference.
    """
    return SecretTarget(
        vm={key: entry for key, entry in target.effective_env().items() if not key.startswith("AGENTWORKS_")},
        handed_on=target.handed_on,
        label=target.label,
    )


def setup_environment(
    target: SecretTarget, values: Mapping[str, str], context: ResourceContext, emitted: EmittedEnv
) -> dict[str, str]:
    """Render a scope's winners, authored or emitted, and supply core's complete managed identity.

    ``target`` stays what the operator authored. ``emitted`` joins only
    here, where values are composed: it is what features have emitted by
    now, not what the operation collected secrets with before any of its own
    features ran.
    """

    def layer(below: Mapping[str, EmittedValue], scope: dict[str, EnvEntry] | None) -> dict[str, EnvEntry]:
        authored = {key: entry for key, entry in (scope or {}).items() if not key.startswith("AGENTWORKS_")}
        return {**{key: emitted_entry(value) for key, value in below.items()}, **authored}

    winners = effective_env(
        vm=layer(emitted.vm, target.vm),
        workspace=layer(emitted.workspace, target.workspace),
        admin=None if target.admin is None else layer(emitted.user, target.admin),
        agent=None if target.admin is not None else layer(emitted.user, target.agent),
        session=layer({}, target.session),
    )
    merged = compose_env(winners, values=values, ctx=context)
    return {
        **{name: value for name, value in merged.items() if not name.startswith("AGENTWORKS_")},
        **agentworks_identity_env(context),
    }
