"""The env a setup facet runs with: its scope's authored and emitted winners plus core's identity values."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks.env.compose import compose_env
from agentworks.env.identity import agentworks_identity_env

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.env.merge import EmittedEnv
    from agentworks.secrets.orchestration import SecretTarget


def setup_environment_target(target: SecretTarget) -> SecretTarget:
    """Project a scope's authored env to what setup uses, before validation or secret use.

    Setup reserves the entire core identity namespace, so no authored
    ``AGENTWORKS_*`` entry contributes a value or a secret reference. The
    scopes stay apart, since which emitted entry wins depends on them.
    """

    def usable(scope: dict[str, EnvEntry] | None) -> dict[str, EnvEntry] | None:
        if scope is None:
            return None
        return {key: entry for key, entry in scope.items() if not key.startswith("AGENTWORKS_")}

    return replace(
        target,
        vm=usable(target.vm) or {},
        workspace=usable(target.workspace),
        admin=usable(target.admin),
        agent=usable(target.agent),
        session=usable(target.session),
    )


def setup_environment(
    target: SecretTarget, values: Mapping[str, str], context: ResourceContext, emitted: EmittedEnv
) -> dict[str, str]:
    """Render a scope's winners, authored or emitted, and supply core's complete managed identity.

    ``emitted`` is what features have emitted by now. It is used in place
    of the ``target``'s own, which is what the operation collected
    secrets from: the ancestors' emission alone, as it was then.
    """
    usable = setup_environment_target(target)
    merged = compose_env(
        values=values,
        ctx=context,
        vm=usable.vm,
        workspace=usable.workspace,
        admin=usable.admin,
        agent=usable.agent,
        session=usable.session,
        emitted=emitted,
    )
    return {
        **{name: value for name, value in merged.items() if not name.startswith("AGENTWORKS_")},
        **agentworks_identity_env(context),
    }
