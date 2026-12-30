"""Which entry wins each variable, among the scopes of one launch or setup.

The precedence ladder:

    session > (agent | admin) > workspace > vm

Within one scope, what is declared beats what the scope's features emitted.
Exactly one of admin / agent applies to any given shell because a shell runs
as one Linux user.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from agentworks.env.entry import EnvEntry

type EnvScope = Literal["vm", "workspace", "admin", "agent", "session"]
"""A component's name and a position on the precedence ladder alike."""

LADDER: tuple[EnvScope, ...] = ("vm", "workspace", "admin", "agent", "session")
"""The scopes from the most general to the most specific, whose variables override the rest."""


def ladder_winners[V](
    declared: Mapping[EnvScope, Mapping[str, V]], emitted: Mapping[EnvScope, Mapping[str, V]]
) -> dict[str, tuple[EnvScope, V]]:
    """The entry that wins each variable, with its scope: the one place that decides precedence."""
    winners: dict[str, tuple[EnvScope, V]] = {}
    for scope in LADDER:
        table = {**emitted.get(scope, {}), **declared.get(scope, {})}
        winners.update((key, (scope, entry)) for key, entry in table.items())
    return winners


def effective_env(
    *,
    vm: dict[str, EnvEntry],
    workspace: dict[str, EnvEntry] | None = None,
    admin: dict[str, EnvEntry] | None = None,
    agent: dict[str, EnvEntry] | None = None,
    session: dict[str, EnvEntry] | None = None,
    identity_keys: Collection[str] = (),
) -> dict[str, EnvEntry]:
    """The effective per-key map of declared env dicts.

    A shell runs as exactly one Linux user, so exactly one of ``admin`` /
    ``agent`` must be non-None per call. Passing both is a programmer error
    (the caller should know which mode the shell belongs to).

    ``identity_keys`` discards authored entries overwritten by managed identity,
    before either plaintext rendering or secret collection can inspect them.
    """
    if admin is not None and agent is not None:
        raise ValueError("effective_env: pass exactly one of admin / agent, not both")

    declared: dict[EnvScope, dict[str, EnvEntry]] = {
        "vm": vm,
        "workspace": workspace or {},
        "admin": admin or {},
        "agent": agent or {},
        "session": session or {},
    }
    return {key: entry for key, (_, entry) in ladder_winners(declared, {}).items() if key not in identity_keys}
