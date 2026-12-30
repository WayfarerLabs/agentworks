"""The env a setup facet runs with: its scope's authored and emitted winners plus core's identity values."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks.env.compose import compose_env
from agentworks.env.entry import literal_entry
from agentworks.env.identity import agentworks_identity_env

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.secrets.orchestration import SecretTarget


def setup_environment_target(target: SecretTarget) -> SecretTarget:
    """Project a scope's authored env to what setup uses, before validation or secret use.

    Setup reserves the entire core identity namespace, so no authored
    ``AGENTWORKS_*`` entry contributes a value or a secret reference. The
    scopes stay apart, since which emitted entry wins depends on them.
    """

    def layer(below: Mapping[str, str], scope: dict[str, EnvEntry] | None) -> dict[str, EnvEntry]:
        authored = {key: entry for key, entry in (scope or {}).items() if not key.startswith("AGENTWORKS_")}
        return {**{key: literal_entry(value) for key, value in below.items()}, **authored}

    return replace(
        target,
        vm=usable(target.vm) or {},
        workspace=usable(target.workspace),
        admin=usable(target.admin),
        agent=usable(target.agent),
        session=usable(target.session),
    )


def setup_environment(target: SecretTarget, values: Mapping[str, str], context: ResourceContext) -> dict[str, str]:
    """Render a scope's winners, authored or emitted, and supply core's complete managed identity.

    ``target.emitted`` is what features have emitted by now, not what the
    operation collected secrets with before any of its own features ran.
    """
    usable = setup_environment_target(target)
    merged = compose_env(
        values=values,
        ctx=context,
        vm=layer(emitted.vm, target.vm),
        workspace=layer(emitted.workspace, target.workspace),
        admin=None if target.admin is None else layer(emitted.user, target.admin),
        agent=None if target.admin is not None else layer(emitted.user, target.agent),
        session=layer({}, target.session),
    )
    return {
        **{name: value for name, value in merged.items() if not name.startswith("AGENTWORKS_")},
        **agentworks_identity_env(context),
    }
