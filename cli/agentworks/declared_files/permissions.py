"""The permissions the files step changes on the guest, and the warning it gives for each.

A declared file takes its entry's ``mode``, or its scope's when it declares
none (``declared_mode``), and its place's owner and group; only the mode can
be declared. :func:`permission_changes` finds, from the step's decisions, the
two situations in which a run changes a file's permissions from what was
there before: an existing file whose mode or owner it changes, and a file
from an executable source that declares no mode, whose scope's mode drops the
source's executable bit. :meth:`PermissionChanges.warnings` words one warning
per situation that occurred, each ending with :func:`force_permissions_hint`,
the one place that says how to choose a mode.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.declared_files.entry import SourceFileEntry
from agentworks.declared_files.prepare import FILE_LABELS
from agentworks.execution.files import ObservedFile

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agentworks.declared_files.places import FilesPlace
    from agentworks.declared_files.prepare import PreparedFiles
    from agentworks.declared_files.record import FilesComponent
    from agentworks.execution.files import FilesObservation


@dataclass(frozen=True)
class Ownership:
    """A file's permission bits and its owner and group as numbers."""

    mode: int
    uid: int
    gid: int

    @classmethod
    def of(cls, observed: ObservedFile) -> Ownership:
        """The ownership of a file as the guest observed it."""
        return cls(observed.mode, observed.uid, observed.gid)


@dataclass(frozen=True)
class PermissionChanges:
    """How one run of the files step changes files' permissions, by situation, each by guest path.

    ``changed`` maps each existing file rewritten whose mode or owner differ
    from its planned mode and its place's owner to what was observed and
    what it becomes; ``unexecutable`` maps each file written or adopted from
    an executable source, declaring no mode, whose scope's mode has no
    execute bit, to its source. Every file is owned by ``owner``, the
    place's uid and gid.
    """

    place: FilesPlace
    owner: tuple[int, int]
    changed: Mapping[str, tuple[Ownership, Ownership]]
    unexecutable: Mapping[str, str]

    def warnings(self) -> list[str]:
        """One warning for each situation that occurred, naming each of its paths; none when nothing changed."""
        label = FILE_LABELS[self.place.component]
        hint = force_permissions_hint(self.place.component, self.place.owner)
        warnings = []
        if self.changed:
            uid, gid = self.owner
            group = "" if self.place.group is None else f":{self.place.group}"
            changes = ", ".join(
                f"{path} ({was.mode:04o} {was.uid}:{was.gid} to {becomes.mode:04o})"
                for path, (was, becomes) in self.changed.items()
            )
            warnings.append(
                f"Changing the mode or owner of {output.count(len(self.changed), label)} to their declared or "
                f"scope's mode, owned by {self.place.owner}{group} ({uid}:{gid}): {changes}. {hint}"
            )
        if self.unexecutable:
            sources = ", ".join(f"{path} (from {source!r})" for path, source in self.unexecutable.items())
            warnings.append(
                f"No execute bit on {output.count(len(self.unexecutable), label)} from an executable source, "
                f"as they declare no mode and their scope's has none: {sources}. {hint}"
            )
        return warnings


_INSTANCE_SPECS: dict[FilesComponent, str] = {
    "vm": "--spec on 'agw vm create'",
    "admin": "--admin-spec on 'agw vm create' or 'agw vm reinit'",
    "agent": "--spec on 'agw agent create' or 'agw agent reinit'",
    "workspace": "--spec on 'agw workspace create'",
}
"""Where an instance spec can declare a component's files: each command and option that takes one."""


def force_permissions_hint(component: FilesComponent, owner: str) -> str:
    """The remedy every permission warning suggests: declaring the file's mode, the one permission that can be."""
    return (
        f"Set 'mode' (such as \"0755\") on an entry to choose its file's mode, in the template or with "
        f"{_INSTANCE_SPECS[component]}; the owner, {owner}, is fixed by the scope."
    )


def permission_changes(
    place: FilesPlace,
    prepared: PreparedFiles,
    observation: FilesObservation,
    owner: tuple[int, int],
    *,
    written: Sequence[str],
    adopted: Sequence[str],
) -> PermissionChanges:
    """How the step's decisions change files' permissions.

    ``written`` and ``adopted`` are the keys the step decided to write and to
    adopt, each in key order; ``observation`` is what it decided them from,
    and ``owner`` the uid and gid every file in ``place`` converges to. A key
    written where the observation found a file changes that file's mode or
    owner only when they differ from its planned mode and ``owner``.
    """
    plan = prepared.plan
    uid, gid = owner
    changed: dict[str, tuple[Ownership, Ownership]] = {}
    for key in written:
        path = place.path(key)
        target = Ownership(plan.files[key].mode, uid, gid)
        observed = observation.paths[path].state
        if isinstance(observed, ObservedFile) and Ownership.of(observed) != target:
            changed[path] = (Ownership.of(observed), target)
    unexecutable = {
        place.path(key): planned.content.source
        for key in sorted({*written, *adopted})
        if isinstance((planned := plan.files[key]).content, SourceFileEntry)
        and planned.content.mode is None
        and prepared.captured[planned.content.source].executable
        and not planned.mode & 0o111
    }
    return PermissionChanges(place, owner, changed, unexecutable)
