"""Kind-neutral applied sets: what a scope declares, compared with what it recorded applying.

Each kind projects its declared and recorded entries to comparable references
by key, so this module knows nothing of any one kind; ``declared_files`` is the
first to supply such a projection, and ``env`` can supply its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Hashable, Mapping


@dataclass(frozen=True)
class SetComparison:
    """The keys a scope's declarations add, change and remove against its record, each sorted."""

    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]


def compare(wanted: Mapping[str, Hashable], recorded: Mapping[str, Hashable]) -> SetComparison:
    """Compare ``wanted``, the declared references by key, with ``recorded``, the applied ones."""
    return SetComparison(
        added=tuple(sorted(key for key in wanted if key not in recorded)),
        changed=tuple(sorted(key for key in wanted if key in recorded and wanted[key] != recorded[key])),
        removed=tuple(sorted(key for key in recorded if key not in wanted)),
    )
