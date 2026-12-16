"""The permissions the files step changes on the guest, and the warning it gives for each.

A declared file takes its entry's ``mode``, or its scope's when it declares
none (``declared_mode``), and its place's owner and group; only the mode can
be declared. :func:`permission_changes` finds, from the files the step
writes, the two situations in which a run changes a file's permissions in a
way nobody declared: an existing file whose mode or owner it changes from
what was recorded or found there, and a file from an executable source that
declares no mode, whose scope's mode drops the source's executable bit.
:meth:`PermissionChanges.warnings` words one warning per situation that
occurred, each ending with :data:`MODE_HINT`, the one place that says how to
choose a mode.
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
    from agentworks.declared_files.record import ComponentFiles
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
    from its planned mode and its place's owner, other than by a declared
    change to its recorded mode, to what was observed and what it becomes;
    ``unexecutable`` maps each file written from an executable source,
    declaring no mode, to its source, since its scope's mode has no execute
    bit. Every file is owned by ``owner``, the place's uid and gid.
    """

    place: FilesPlace
    owner: tuple[int, int]
    changed: Mapping[str, tuple[Ownership, Ownership]]
    unexecutable: Mapping[str, str]

    def warnings(self) -> list[str]:
        """One warning for each situation that occurred, naming each of its paths; none when nothing changed."""
        label = FILE_LABELS[self.place.component]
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
                f"scope's mode, owned by {self.place.owner}{group} ({uid}:{gid}): {changes}. {MODE_HINT}"
            )
        if self.unexecutable:
            sources = ", ".join(f"{path} (from {source!r})" for path, source in self.unexecutable.items())
            warnings.append(
                f"No execute bit on {output.count(len(self.unexecutable), label)} from an executable source, "
                f"as they declare no mode and their scope's has none: {sources}. {MODE_HINT}"
            )
        return warnings


MODE_HINT = (
    "To choose a file's mode, set 'mode' on its entry in its template or instance spec; its owner is fixed by "
    "the scope."
)
"""The remedy every permission warning suggests: declaring the file's mode, the one permission that can be."""


def permission_changes(
    place: FilesPlace,
    prepared: PreparedFiles,
    observation: FilesObservation,
    owner: tuple[int, int],
    recorded: ComponentFiles,
    *,
    written: Sequence[str],
) -> PermissionChanges:
    """How writing ``written``, the keys the step decided to write in key order, changes files' permissions.

    ``observation`` is what the step decided them from, ``recorded`` the
    component's record it decided them against, and ``owner`` the uid and
    gid every file in ``place`` converges to. A key written where the
    observation found a file changes that file's mode or owner when they
    differ from its planned mode and ``owner``, unless the file still has
    its recorded mode and ``owner``: then the change is the declaration's,
    which the operator made.
    """
    plan = prepared.plan
    uid, gid = owner
    changed: dict[str, tuple[Ownership, Ownership]] = {}
    for key in written:
        path = place.path(key)
        observed = observation.paths[path].state
        if not isinstance(observed, ObservedFile):
            continue
        was = Ownership.of(observed)
        target = Ownership(plan.files[key].mode, uid, gid)
        if was != target and (key not in recorded or was != Ownership(recorded[key].mode, uid, gid)):
            changed[path] = (was, target)
    unexecutable = {
        place.path(key): planned.content.source
        for key in written
        if isinstance((planned := plan.files[key]).content, SourceFileEntry)
        and planned.content.mode is None
        and prepared.captured[planned.content.source].executable
    }
    return PermissionChanges(place, owner, changed, unexecutable)
