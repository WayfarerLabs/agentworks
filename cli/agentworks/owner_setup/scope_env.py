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

    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.feature_setup.model import EmittedByComponent, FeatureComponent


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

    def layer(component: FeatureComponent, scope: dict[str, EnvEntry] | None) -> dict[str, EnvEntry] | None:
        """A component's authored env over what its features emitted, or ``None`` when setup has neither."""
        if scope is None and component not in emitted:
            return None
        below = {key: emitted_entry(value) for key, value in emitted.get(component, {}).items()}
        return {**below, **authored(scope)}

    winners = effective_env(
        vm=layer("vm", target.vm) or {},
        workspace=layer("workspace", target.workspace),
        admin=layer("admin", target.admin),
        agent=layer("agent", target.agent),
        session=authored(target.session),
    )
    merged = compose_env(winners, values=values, ctx=context)
    return {
        **{name: value for name, value in merged.items() if not name.startswith("AGENTWORKS_")},
        **agentworks_identity_env(context),
    }
