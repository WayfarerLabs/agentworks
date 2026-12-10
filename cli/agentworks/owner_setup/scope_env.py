"""The env a setup facet runs with: its scope's authored winners plus core's identity values."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.compose import compose_env
from agentworks.env.identity import agentworks_identity_env
from agentworks.secrets.orchestration import SecretTarget

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.identity import ResourceContext


def setup_environment_target(target: SecretTarget) -> SecretTarget:
    """Project a scope's authored env to what setup uses, before validation or secret use.

    Setup reserves the entire core identity namespace, so no authored
    ``AGENTWORKS_*`` entry contributes a value or a secret reference.
    """
    return SecretTarget(
        vm={key: entry for key, entry in target.effective_env().items() if not key.startswith("AGENTWORKS_")},
        label=target.label,
    )


def setup_environment(target: SecretTarget, values: Mapping[str, str], context: ResourceContext) -> dict[str, str]:
    """Render a scope's authored winners and supply core's complete managed identity."""
    merged = compose_env(values=values, ctx=context, vm=setup_environment_target(target).vm)
    return {
        **{name: value for name, value in merged.items() if not name.startswith("AGENTWORKS_")},
        **agentworks_identity_env(context),
    }
