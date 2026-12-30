"""The env a setup facet runs with: its scope's authored and emitted winners plus core's identity values."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.compose import compose_env
from agentworks.env.entry import emitted_entry
from agentworks.env.identity import agentworks_identity_env
from agentworks.env.merge import ladder_winners
from agentworks.secrets.orchestration import SecretTarget

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.env.merge import EnvScope
    from agentworks.feature_setup.model import EmittedByComponent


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
    target: SecretTarget, values: Mapping[str, str], context: ResourceContext, emitted: EmittedByComponent
) -> dict[str, str]:
    """Render a scope's winners, authored or emitted, and supply core's complete managed identity.

    ``target`` stays what the operator authored. ``emitted`` joins only
    here, where values are composed: it is what features have emitted by
    now, not what the operation collected secrets with before any of its own
    features ran.
    """

    def authored(scope: dict[str, EnvEntry] | None) -> dict[str, EnvEntry]:
        return {key: entry for key, entry in (scope or {}).items() if not key.startswith("AGENTWORKS_")}

    declared: dict[EnvScope, dict[str, EnvEntry]] = {
        "vm": authored(target.vm),
        "workspace": authored(target.workspace),
        "admin": authored(target.admin),
        "agent": authored(target.agent),
        "session": authored(target.session),
    }
    winners = ladder_winners(
        declared,
        {component: {key: emitted_entry(value) for key, value in env.items()} for component, env in emitted.items()},
    )
    merged = compose_env({key: entry for key, (_, entry) in winners.items()}, values=values, ctx=context)
    return {
        **{name: value for name, value in merged.items() if not name.startswith("AGENTWORKS_")},
        **agentworks_identity_env(context),
    }
