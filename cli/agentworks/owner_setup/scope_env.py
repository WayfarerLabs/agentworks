"""The env a setup facet runs with: its scope's authored and emitted winners plus core's identity values."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.compose import compose_env
from agentworks.env.identity import agentworks_identity_env
from agentworks.secrets.orchestration import SecretTarget

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.env.merge import EmittedEnv


def setup_environment_target(target: SecretTarget) -> SecretTarget:
    """Project a scope's authored env to what setup uses, before validation or secret use.

    Setup reserves the entire core identity namespace, so no authored
    ``AGENTWORKS_*`` entry contributes a value or a secret reference.
    """
    return SecretTarget(
        vm={key: entry for key, entry in target.effective_env().items() if not key.startswith("AGENTWORKS_")},
        label=target.label,
    )


def setup_environment(
    target: SecretTarget, values: Mapping[str, str], context: ResourceContext, emitted: EmittedEnv
) -> dict[str, str]:
    """Render a scope's winners, authored or emitted, and supply core's complete managed identity.

    ``target`` stays what the operator authored. ``emitted`` joins only
    here, where values are composed.
    """

    def authored(scope: dict[str, EnvEntry] | None) -> dict[str, EnvEntry] | None:
        if scope is None:
            return None
        return {key: entry for key, entry in scope.items() if not key.startswith("AGENTWORKS_")}

    merged = compose_env(
        values=values,
        ctx=context,
        vm=authored(target.vm) or {},
        workspace=authored(target.workspace),
        admin=authored(target.admin),
        agent=authored(target.agent),
        session=authored(target.session),
        emitted=emitted,
    )
    return {
        **{name: value for name, value in merged.items() if not name.startswith("AGENTWORKS_")},
        **agentworks_identity_env(context),
    }
