"""The permissions the files step assumes, and the warning it gives for each.

A declared file takes its scope's mode (``declared_mode``) and its place's
owner and group, and a parent directory a write creates takes the place's
``parent_mode``; no declaration states any of them. :func:`assumed_permissions`
finds, from the step's decisions, each situation in which a run applies them:
an existing file whose mode or owner changes, a source's executable bit
dropped, a parent directory created, and a new file written.
:meth:`AssumedPermissions.warnings` words one warning per situation that
occurred, each ending with :func:`force_permissions_hint`, the one place that
says how to choose them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.declared_files.entry import SourceFileEntry
from agentworks.declared_files.prepare import FILE_LABELS
from agentworks.execution.files import Absent, ObservedFile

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
class AssumedPermissions:
    """What one run of the files step gives permissions nobody declared, by situation, each by guest path.

    ``changed`` maps each existing file rewritten whose mode or owner
    differ from its scope's to what was observed and what it becomes;
    ``unexecutable`` each file written or adopted from an executable source
    whose scope's mode has no execute bit, to its source; ``created`` holds
    each parent directory a write creates, outermost first; ``new`` maps each
    file written where none was to the mode it takes. Every file and
    directory is owned by ``owner``, the place's uid and gid.
    """

    place: FilesPlace
    owner: tuple[int, int]
    changed: Mapping[str, tuple[Ownership, Ownership]]
    unexecutable: Mapping[str, str]
    created: tuple[str, ...]
    new: Mapping[str, int]

    def warnings(self) -> list[str]:
        """One warning for each situation that occurred, naming each of its paths; none when nothing was assumed."""
        label = FILE_LABELS[self.place.component]
        uid, gid = self.owner
        group = "" if self.place.group is None else f":{self.place.group}"
        who = f"{self.place.owner}{group} ({uid}:{gid})"
        hint = force_permissions_hint(self.place.component, self.place.owner)
        warnings = []
        if self.changed:
            changes = ", ".join(
                f"{path} ({was.mode:04o} {was.uid}:{was.gid} to {becomes.mode:04o})"
                for path, (was, becomes) in self.changed.items()
            )
            warnings.append(
                f"Changing the mode or owner of {output.count(len(self.changed), label)} to their scope's, "
                f"owned by {who}: {changes}. {hint}"
            )
        if self.unexecutable:
            sources = ", ".join(f"{path} (from {source!r})" for path, source in self.unexecutable.items())
            warnings.append(
                f"No execute bit on {output.count(len(self.unexecutable), label)} from an executable source, "
                f"as their scope's mode has none: {sources}. {hint}"
            )
        if self.created:
            directories = output.count(len(self.created), "directory", "directories")
            warnings.append(
                f"Creating {directories} for {label}s with mode {self.place.parent_mode:04o}, owned by {who}: "
                f"{', '.join(self.created)}. {hint}"
            )
        if self.new:
            files = ", ".join(f"{path} ({mode:04o})" for path, mode in self.new.items())
            warnings.append(
                f"Writing {output.count(len(self.new), 'new ' + label)} with their scope's mode, as the declaration "
                f"names none, owned by {who}: {files}. {hint}"
            )
        return warnings


def force_permissions_hint(component: FilesComponent, owner: str) -> str:
    """The remedy every permission warning suggests: how a component's files could be given other permissions."""
    return f"The mode of {FILE_LABELS[component]}s and their owner, {owner}, are fixed by their scope for now."


def assumed_permissions(
    place: FilesPlace,
    prepared: PreparedFiles,
    observation: FilesObservation,
    owner: tuple[int, int],
    *,
    written: Sequence[str],
    adopted: Sequence[str],
) -> AssumedPermissions:
    """What the step's decisions give permissions nobody declared.

    ``written`` and ``adopted`` are the keys the step decided to write and to
    adopt, each in key order; ``observation`` is what it decided them from,
    and ``owner`` the uid and gid every file in ``place`` converges to. A key
    written where the observation found a file changes that file's mode or
    owner only when they differ from its scope's; one written where nothing
    was is new, and each parent directory missing on its way is created.
    """
    plan = prepared.plan
    uid, gid = owner
    changed: dict[str, tuple[Ownership, Ownership]] = {}
    new: dict[str, int] = {}
    created: set[str] = set()
    for key in written:
        path = place.path(key)
        fixed = Ownership(plan.files[key].mode, uid, gid)
        seen = observation.paths[path]
        match seen.state:
            case Absent():
                new[path] = fixed.mode
                created.update(seen.missing_parents)
            case ObservedFile() as observed if Ownership.of(observed) != fixed:
                changed[path] = (Ownership.of(observed), fixed)
    unexecutable = {
        place.path(key): planned.content.source
        for key in sorted({*written, *adopted})
        if isinstance((planned := plan.files[key]).content, SourceFileEntry)
        and prepared.captured[planned.content.source].executable
        and not planned.mode & 0o111
    }
    return AssumedPermissions(place, owner, changed, unexecutable, tuple(sorted(created)), new)
