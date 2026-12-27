"""Kind-neutral applied sets: what a scope declares, compared with what it recorded applying.

Each kind projects its declared and recorded entries to comparable references
by key, so this module knows nothing of any one kind; ``declared_files`` and
``env`` each supply such a projection.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from agentworks import output

if TYPE_CHECKING:
    from collections.abc import Hashable, Mapping

    from agentworks.db.instance_state import InstanceKind

type ProvisionedScope = Literal["vm", "admin", "workspace", "agent"]
"""A scope whose owner's create, reinit or repair applies what it declares; a session's launch applies its own."""


@dataclass(frozen=True)
class SetComparison:
    """The keys a scope's declarations add, change and remove against its record, each sorted."""

    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]

    @property
    def current(self) -> bool:
        """Whether the record already holds every declared reference and nothing else."""
        return not (self.added or self.changed or self.removed)


def compare(wanted: Mapping[str, Hashable], recorded: Mapping[str, Hashable]) -> SetComparison:
    """Compare ``wanted``, the declared references by key, with ``recorded``, the applied ones."""
    return SetComparison(
        added=tuple(sorted(key for key in wanted if key not in recorded)),
        changed=tuple(sorted(key for key in wanted if key in recorded and wanted[key] != recorded[key])),
        removed=tuple(sorted(key for key in recorded if key not in wanted)),
    )


def apply_remedy(owner_kind: InstanceKind, owner_name: str) -> str:
    """The command that applies an owner's declarations, of every kind at once."""
    match owner_kind:
        case "vm":
            return f"agw vm reinit {owner_name}"
        case "agent":
            return f"agw agent reinit {owner_name}"
        case "workspace":
            return f"agw workspace repair {owner_name}"
        case "session":
            return f"agw session restart {owner_name}"


def warn_pending(
    kind: str,
    owner_kind: InstanceKind,
    owner_name: str,
    component: str,
    comparison: SetComparison,
) -> None:
    """Warn, once per request, that a composed scope's declared ``kind`` differ from what it last applied.

    A command that composes a scope without applying it calls this, and the
    warning names the command that does apply it. The warning belongs to no
    one batch target, since several may share the scope.
    """
    if comparison.current:
        return
    scope = f"{owner_kind} {owner_name!r}" if component == owner_kind else f"{owner_kind} {owner_name!r} {component}"
    counts = ", ".join(
        f"{len(keys)} {change}"
        for keys, change in (
            (comparison.added, "added"),
            (comparison.changed, "changed"),
            (comparison.removed, "removed"),
        )
        if keys
    )
    with output.target(None):
        output.warn_once(
            f"{scope} has declared {kind} changes that are not applied yet ({counts}); "
            f"run '{apply_remedy(owner_kind, owner_name)}' to apply them.",
            key=f"pending:{kind}:{owner_kind}:{owner_name}:{component}",
        )
