"""Scope merge for env entries.

Implements the scope precedence ladder:

    session > (agent | admin) > workspace > vm

Exactly one of admin / agent applies to any given shell because a shell runs
as one Linux user. The caller decides which by passing the appropriate
argument as non-None; passing both is a programmer error.

Env that features emitted sits below the authored env of its own scope, so a
caller overlays the two within each scope before the merge.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection

    from agentworks.env.entry import EnvEntry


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
