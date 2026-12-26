"""Scope merge for env entries.

Implements the scope precedence ladder:

    session > (agent | admin) > workspace > vm

Exactly one of admin / agent applies to any given shell because a shell runs
as one Linux user. The caller decides which by passing the appropriate
argument as non-None; passing both is a programmer error.

Env that features emitted joins the same ladder one step below the authored
env of its own scope (:func:`emitted_winners`).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from agentworks.env.entry import EnvEntry

type EmittedScope = Literal["vm", "workspace", "user"]


@dataclass(frozen=True)
class EmittedEnv:
    """The literal env that features emitted at each scope a shell composes.

    ``user`` is the one user the shell runs as, the admin or an agent. A
    session has no emitted layer of its own.
    """

    vm: Mapping[str, str] = field(default_factory=dict)
    workspace: Mapping[str, str] = field(default_factory=dict)
    user: Mapping[str, str] = field(default_factory=dict)

    def with_scope(self, scope: EmittedScope, env: Mapping[str, str]) -> EmittedEnv:
        """This env with ``scope``'s layer replaced."""
        return replace(self, **{scope: env})


def effective_env(
    *,
    vm: dict[str, EnvEntry],
    workspace: dict[str, EnvEntry] | None = None,
    admin: dict[str, EnvEntry] | None = None,
    agent: dict[str, EnvEntry] | None = None,
    session: dict[str, EnvEntry] | None = None,
    identity_keys: Collection[str] = (),
) -> dict[str, EnvEntry]:
    """Merge env dicts low-to-high, returning the effective per-key map.

    A shell runs as exactly one Linux user, so exactly one of ``admin`` /
    ``agent`` must be non-None per call. Passing both is a programmer error
    (the caller should know which mode the shell belongs to).

    Empty / None scopes contribute nothing. Later scopes overwrite earlier
    scopes on key collision; entries appearing only at one scope pass through.
    ``identity_keys`` discards authored entries overwritten by managed identity,
    before either plaintext rendering or secret collection can inspect them.
    """
    if admin is not None and agent is not None:
        raise ValueError("effective_env: pass exactly one of admin / agent, not both")

    merged: dict[str, EnvEntry] = dict(vm)
    if workspace:
        merged.update(workspace)
    if agent:
        merged.update(agent)
    elif admin:
        merged.update(admin)
    if session:
        merged.update(session)
    for key in identity_keys:
        merged.pop(key, None)
    return merged


def emitted_winners(
    emitted: EmittedEnv,
    *,
    vm: Mapping[str, EnvEntry],
    workspace: Mapping[str, EnvEntry] | None = None,
    user: Mapping[str, EnvEntry] | None = None,
    session: Mapping[str, EnvEntry] | None = None,
) -> dict[str, tuple[EmittedScope, str]]:
    """The emitted names that win over authored env, each with its scope and value.

    Within one scope an authored entry beats an emitted one, whether it is a
    literal or a secret. Across scopes the ladder is unchanged, so an emitted
    value at an inner scope replaces an authored one at an outer scope.
    ``user`` is the admin's or the agent's authored env, whichever applies.
    """
    winners: dict[str, tuple[EmittedScope, str]] = {}
    layers: tuple[tuple[EmittedScope, Mapping[str, str], Mapping[str, EnvEntry] | None], ...] = (
        ("vm", emitted.vm, vm),
        ("workspace", emitted.workspace, workspace),
        ("user", emitted.user, user),
    )
    for scope, literal, authored in layers:
        winners.update({name: (scope, value) for name, value in literal.items()})
        for name in authored or ():
            winners.pop(name, None)
    for name in session or ():
        winners.pop(name, None)
    return winners
