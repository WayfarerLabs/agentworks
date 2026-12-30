"""Building the ``SecretTarget`` most tests want: one whose owners' features emitted nothing."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.merge import EmittedEnv
from agentworks.secrets.orchestration import SecretTarget

if TYPE_CHECKING:
    from agentworks.env.entry import EnvEntry


def authored_target(
    *,
    vm: dict[str, EnvEntry],
    workspace: dict[str, EnvEntry] | None = None,
    admin: dict[str, EnvEntry] | None = None,
    agent: dict[str, EnvEntry] | None = None,
    session: dict[str, EnvEntry] | None = None,
    label: str | None = None,
) -> SecretTarget:
    return SecretTarget(
        vm=vm, workspace=workspace, admin=admin, agent=agent, session=session, emitted=EmittedEnv(), label=label
    )
