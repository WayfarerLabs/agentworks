"""The files step: observe a component's declared and recorded files, decide each by ownership, write, remove, record.

:func:`apply_files` observes every declared and recorded key in one request,
decides each, and refuses before it writes anything when any declared key
cannot be applied. It then writes each declared file that differs from its
content, its planned mode or its scope's owner, conditional on what it observed,
and removes each recorded file no longer declared while it still holds what
was recorded, handing the component's record to its checkpoint after each
change. A recorded file it may not or need not remove is dropped from the
record and left in place.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import Enum
from functools import partial
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.declared_files.entry import SecretFileEntry, SourceFileEntry, TextFileEntry
from agentworks.declared_files.permissions import Ownership, permission_changes
from agentworks.declared_files.prepare import FILE_LABELS
from agentworks.declared_files.record import PlaintextContent, RecordedFile, SecretContent, SourceContent, write_files
from agentworks.errors import AgentworksError, StateError
from agentworks.execution.files import Absent, Denied, Directory, Link, ObservedFile, OtherType, Unreadable
from agentworks.execution.requests import Bytes, Command
from agentworks.execution.results import Completed
from agentworks.path_predicates import conflicts, within

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from agentworks.applied_set import ProvisionedScope
    from agentworks.db import Database
    from agentworks.db.instance_state import InstanceKind
    from agentworks.declared_files.places import FilesPlace
    from agentworks.declared_files.prepare import FilesPlan, PreparedFiles
    from agentworks.declared_files.record import ComponentFiles, RecordedContent
    from agentworks.execution.access import VMAccess
    from agentworks.execution.files import FileIdentity, Files, FilesObservation, ObservedPath

type Checkpoint = Callable[[Mapping[str, RecordedFile]], None]
"""Records a component's entries after a change: the whole component, replacing what was recorded."""

DPKG_OLD = ".dpkg-old"
"""The suffix dpkg gives the copy it keeps of a configuration file it replaces with a package's."""

GIT_CHECK_DEADLINE = 30
"""Seconds the workspace's ignore check may take before it is given up, warning nothing."""


class Blocker(Enum):
    """What keeps a declared file from being applied, which decides the remedy its refusal offers."""

    FILE = "file"
    """A file with other content that Agentworks has no record of writing."""
    DIRECTORY = "directory"
    LINK = "link"
    """A symbolic link at the path or on its way, which Agentworks never writes through."""
    OTHER = "other"
    """Another file type at the path, or something other than a directory on its way."""
    DENIED = "denied"
    """A place root may not look into."""
    UNREADABLE = "unreadable"
    """A path another error kept root from walking to or reading, such as a name too long or an I/O error."""
    FORBIDDEN = "forbidden"
    """A place another scope or Agentworks itself owns."""


_HINTS = {
    Blocker.FILE: "Remove the named file, or change the key.",
    Blocker.DIRECTORY: "Remove the directory if its contents are not needed, or change the key.",
    Blocker.LINK: (
        "Agentworks never writes through a link: remove the link, replace a linked directory with a real one, "
        "or change the key."
    ),
    Blocker.OTHER: (
        "Remove the named file, the one at the path or on the way to it where a directory is needed, or change the key."
    ),
    Blocker.DENIED: "The path cannot be read as root there: change the key, or make the place readable.",
    Blocker.UNREADABLE: "Change the key, or repair what keeps root from reading the path there.",
    Blocker.FORBIDDEN: "Change the key or the declaration; no removal makes that path eligible.",
}


def _feature_hint(feature: str, blocker: Blocker) -> str:
    """The remedy for a file ``feature`` keeps, whose key the operator cannot change."""
    match blocker:
        case Blocker.FORBIDDEN:
            action = "Move what owns that place, such as a dotfiles destination,"
        case Blocker.DENIED | Blocker.UNREADABLE:
            action = "Make the path readable to root"
        case Blocker.FILE | Blocker.DIRECTORY | Blocker.LINK | Blocker.OTHER:
            action = "Move what is at the path or on the way to it"
    return f"{action} or remove the activation of feature '{feature}'."


class DeclaredFileRefused(StateError):
    """A declared file the files step will not apply, raised before the step writes anything."""

    def __init__(self, label: str, path: str, blocker: Blocker, reason: str, *, feature: str | None = None) -> None:
        kept = "" if feature is None else f", which feature '{feature}' keeps,"
        super().__init__(
            f"{label} {path}{kept} cannot be applied: {reason}",
            hint=_HINTS[blocker] if feature is None else _feature_hint(feature, blocker),
        )
        self.path = path
        self.blocker = blocker


@dataclass(frozen=True)
class AppliedComponent:
    """What the files step left: the component's record and each key it changed.

    ``written`` holds each key written, new or rewritten; ``adopted`` each
    unrecorded key already holding its declaration, now recorded without a
    write. ``dropped`` holds each recorded key let go from the record with
    its path left as it is, whether nothing was there any more or the step
    warned why it kept it. ``reserved`` holds the guest path of each
    declared file, which the scope's harness setup leaves alone.
    """

    entries: Mapping[str, RecordedFile]
    written: tuple[str, ...]
    adopted: tuple[str, ...]
    removed: tuple[str, ...]
    dropped: tuple[str, ...]
    reserved: frozenset[str]

    @property
    def changed(self) -> bool:
        """Whether the step changed a file or the record: wrote, adopted, removed or dropped a key."""
        return bool(self.written or self.adopted or self.removed or self.dropped)

    @classmethod
    def nothing(cls) -> AppliedComponent:
        """The step's result for a component with nothing declared and nothing recorded."""
        return cls({}, (), (), (), (), frozenset())


@dataclass(frozen=True)
class _Write:
    key: str
    expected: str | None


@dataclass(frozen=True)
class _Decisions:
    """What the step will do, decided from one observation before it changes anything."""

    entries: dict[str, RecordedFile]
    """The record once the keys needing no change are settled: adopted or healed, and dropped."""
    adopted: list[str]
    writes: list[_Write]
    removals: list[str]
    dropped: list[str]
    warnings: list[str]


def apply_files(
    writer: Files,
    admin: Files,
    place: FilesPlace,
    prepared: PreparedFiles,
    values: Mapping[str, str],
    recorded: ComponentFiles,
    checkpoint: Checkpoint,
    *,
    dpkg_leftovers: bool = False,
) -> AppliedComponent:
    """Apply ``prepared`` in ``place`` against what the component ``recorded``, checkpointing after each change.

    ``contents`` holds each planned key's bytes (``PreparedFiles.contents``).
    ``admin`` observes, as root; ``writer`` writes and removes, as
    ``place`` says. With nothing declared and nothing recorded, nothing is
    sent. A declared key that cannot be applied raises
    :class:`DeclaredFileRefused` before anything is written or recorded. A
    write or removal that fails raises with each earlier change recorded.
    For a workspace, the paths written that its clone does not ignore draw a
    warning (:func:`warn_unignored`). With ``dpkg_leftovers``, after a
    package installation, each declared secret file's :data:`DPKG_OLD`
    sibling is observed in the same request, and a file there, the copy dpkg
    kept when it replaced the secret file with a package's, draws a warning
    naming it; the step never removes it. Before it writes, it warns of
    each file whose permissions it changes (:func:`permission_changes`). A
    plan that holds a secret needs its ``selected_identifiers``: without them
    it raises before sending anything, since recording no name would erase
    one recorded earlier.
    """
    plan = prepared.plan
    if not plan.files and not recorded:
        return AppliedComponent.nothing()
    if plan.secret_names and prepared.selected_identifiers is None:
        raise StateError(f"{FILE_LABELS[place.component]}s hold secrets but not what each was read from")
    contents = prepared.contents(values)
    leftovers = _dpkg_leftovers(place, plan) if dpkg_leftovers else []
    observation = admin.observe(
        [*(place.path(key) for key in sorted({*plan.files, *recorded})), *leftovers],
        forbidden=place.forbidden,
        owner=place.owner,
        group=place.group,
        elevated=True,
    )
    uid, gid = _fixed_owner(place, observation)
    decided = _decide(place, prepared, contents, recorded, observation, (uid, gid))
    entries = decided.entries
    written = tuple(write.key for write in decided.writes)
    changes = permission_changes(place, prepared, observation, (uid, gid), recorded, written=written)
    for warning in [*decided.warnings, *changes.warnings()]:
        output.warn(warning)
    for leftover in leftovers:
        if isinstance(observation.paths[leftover].state, ObservedFile):
            output.warn(
                f"{leftover} is the copy a package installation kept of {FILE_LABELS[place.component]} "
                f"{leftover.removesuffix(DPKG_OLD)}, so it may hold the secret; Agentworks does not remove it. "
                "Remove it once its previous value is no longer needed."
            )
    if entries != recorded:
        checkpoint(dict(entries))
    _report(place, "Adopted", decided.adopted)
    for write in decided.writes:
        data = contents[write.key]
        identity = writer.write_if(
            place.path(write.key),
            data,
            expected=write.expected,
            mode=plan.files[write.key].mode,
            parent_mode=place.parent_mode,
            group=gid,
            elevated=place.elevated,
        )
        entries[write.key] = _recorded(prepared, write.key, data, identity)
        checkpoint(dict(entries))
    _report(place, "Wrote", written)
    for key in decided.removals:
        _remove(writer, place, key, recorded[key].content)
        del entries[key]
        checkpoint(dict(entries))
    _report(place, "Removed", decided.removals)
    if place.component == "workspace" and written:
        warn_unignored(admin.access, place.root, written)
    return AppliedComponent(
        entries,
        written,
        tuple(decided.adopted),
        tuple(decided.removals),
        tuple(decided.dropped),
        frozenset(place.path(key) for key in plan.files),
    )


def direct_checkpoint(
    db: Database, kind: InstanceKind, name: str, component: ProvisionedScope, *, operation: str
) -> Checkpoint:
    """A checkpoint for an existing owner: each one replaces the component's entries in the owner's record."""

    def checkpoint(entries: Mapping[str, RecordedFile]) -> None:
        write_files(db, kind, name, component, entries, operation=operation)

    return checkpoint


def buffered_checkpoint(entries: Mapping[str, RecordedFile]) -> None:
    """A checkpoint for a fresh agent or workspace, which has no row to record against yet.

    It records nothing: the caller records :attr:`AppliedComponent.entries`
    in the transaction that inserts the owner's row, as native setup's
    buffered state is. A create that fails removes its place with the files
    in it, so no prefix needs keeping.
    """


def warn_unignored(admin: VMAccess, root: str, keys: Sequence[str]) -> None:
    """Warn of each written workspace key the clone at ``root`` does not ignore; best effort, never raising.

    One ``git check-ignore`` runs as the admin, who owns the clone, with the
    keys NUL-separated on its input and ``core.fsmonitor`` off, so a clone
    config the workspace group can write starts no monitor process as the
    admin. Exit 0 or 1 is its answer, and each key it does not list is named;
    a tracked file is not listed either, which ``git status`` would show too. Anything else (no clone, no Git, a path in
    a submodule, a timeout, a failed request) warns nothing. A key under
    ``.git/`` is never checked, since Git never lists one.
    """
    checked = [key for key in keys if not key.startswith(".git/")]
    if not checked:
        return
    request = Command(
        ("git", "-c", "core.fsmonitor=", "-C", root, "check-ignore", "--stdin", "-z"),
        stdin=Bytes(b"".join(key.encode() + b"\0" for key in checked)),
        deadline=GIT_CHECK_DEADLINE,
    )
    try:
        result = admin.run(request)
    except AgentworksError:
        return
    if not isinstance(result.completion, Completed) or result.completion.status not in (0, 1):
        return
    ignored = set(result.stdout.split(b"\0"))
    unignored = [key for key in checked if key.encode() not in ignored]
    if unignored:
        root = root.rstrip("/")
        output.warn(
            "These workspace files are not ignored by the workspace's Git clone, so Git can commit them: "
            + ", ".join(f"{root}/{key}" for key in unignored)
        )


def _decide(
    place: FilesPlace,
    prepared: PreparedFiles,
    contents: Mapping[str, bytes],
    recorded: ComponentFiles,
    observation: FilesObservation,
    fixed_owner: tuple[int, int],
) -> _Decisions:
    """Decide every declared and recorded key by the ownership table; the first refusal raises."""
    plan = prepared.plan
    uid, gid = fixed_owner
    label = FILE_LABELS[place.component]
    decided = _Decisions(dict(recorded), [], [], [], [], [])
    for key in sorted({*plan.files, *recorded}):
        path = place.path(key)
        seen = observation.paths[path]
        planned = plan.files.get(key)
        if planned is not None:
            target = Ownership(planned.mode, uid, gid)
            declared = _decide_declared(place, key, prepared, contents[key], key in recorded, seen, target)
            if isinstance(declared, _Write):
                decided.writes.append(declared)
            else:
                decided.entries[key] = declared
                if key not in recorded:
                    decided.adopted.append(key)
            continue
        kept = _kept_reason(place, path, recorded[key], seen)
        if kept is None:
            decided.removals.append(key)
            continue
        decided.dropped.append(key)
        del decided.entries[key]
        if kept:
            decided.warnings.append(f"{label} {path} is no longer declared, but {kept}, so it was left in place.")
    return decided


def _dpkg_leftovers(place: FilesPlace, plan: FilesPlan) -> list[str]:
    """Where dpkg would keep its copy of each declared secret file in ``plan`` that a package replaced."""
    return [
        place.path(key) + DPKG_OLD
        for key, planned in sorted(plan.files.items())
        if isinstance(planned.content, SecretFileEntry)
    ]


def _report(place: FilesPlace, action: str, keys: Sequence[str]) -> None:
    """Name each of ``keys`` the step ``action`` (wrote, adopted, removed) by its guest path, as publication does."""
    if keys:
        label = output.count(len(keys), FILE_LABELS[place.component])
        output.info(f"{action} {label} ({', '.join(place.path(key) for key in keys)}).")


def _fixed_owner(place: FilesPlace, observation: FilesObservation) -> tuple[int, int]:
    """The uid and gid every file in ``place`` converges to, as the VM resolved them, which its writes give."""
    if observation.uid is None:
        raise StateError(f"the owner of {FILE_LABELS[place.component]}s, '{place.owner}', is not an account on the VM")
    if observation.gid is None:
        raise StateError(f"the group of {FILE_LABELS[place.component]}s, '{place.group}', is not a group on the VM")
    return observation.uid, observation.gid


def _decide_declared(
    place: FilesPlace,
    key: str,
    prepared: PreparedFiles,
    data: bytes,
    recorded: bool,
    seen: ObservedPath,
    target: Ownership,
) -> _Write | RecordedFile:
    """What a declared key needs: a write, or only its record; a refusal raises.

    ``target`` is the file's planned mode and its place's owner, which an
    existing file must have, with its content, to need no write.
    """
    path = place.path(key)
    label = FILE_LABELS[place.component]
    declarer_kind, declarer = prepared.plan.files[key].declared_by
    refused = partial(DeclaredFileRefused, label, path, feature=declarer if declarer_kind == "feature" else None)
    forbidden = _forbidden_reason(place, path, seen, declared=True)
    if forbidden is not None:
        raise refused(Blocker.FORBIDDEN, forbidden)
    match seen.state:
        case Absent():
            return _Write(key, None)
        case ObservedFile() as observed:
            digest = hashlib.sha256(data).hexdigest()
            if not recorded and observed.digest != digest:
                raise refused(Blocker.FILE, "a file with other content is there, which Agentworks did not record")
            if observed.digest == digest and Ownership.of(observed) == target:
                return _recorded(prepared, key, data, observed.identity)
            return _Write(key, observed.digest)
        case Directory():
            raise refused(Blocker.DIRECTORY, "a directory is there")
        case Link():
            raise refused(Blocker.LINK, "a symbolic link is there or on the way to it")
        case OtherType():
            raise refused(Blocker.OTHER, "something other than a file is there, or other than a directory on its way")
        case Denied():
            raise refused(Blocker.DENIED, "root may not look there")
        case Unreadable(error=error):
            raise refused(Blocker.UNREADABLE, f"root could not read it ({error})")


def _kept_reason(place: FilesPlace, path: str, entry: RecordedFile, seen: ObservedPath) -> str | None:
    """Why an undeclared recorded key is dropped rather than removed: ``None`` to remove it, ``""`` when it is gone."""
    forbidden = _forbidden_reason(place, path, seen, declared=False)
    if forbidden is not None:
        return forbidden
    match seen.state:
        case Absent():
            return ""
        case ObservedFile() as observed:
            match entry.content:
                case SecretContent(identity=identity):
                    holds = observed.identity == identity
                case PlaintextContent(sha256=digest) | SourceContent(sha256=digest):
                    holds = observed.digest == digest
            return None if holds else "it was changed or replaced since Agentworks recorded it"
        case Directory():
            return "a directory is there now"
        case Link():
            return "a symbolic link is there or on the way to it now"
        case OtherType():
            return "something other than a file is there now"
        case Denied():
            return "root may not look there now"
        case Unreadable(error=error):
            return f"root could not read it now ({error})"


def _forbidden_reason(place: FilesPlace, path: str, seen: ObservedPath, *, declared: bool) -> str | None:
    """Why ``path`` lies in a forbidden place, by spelling or by identity, or ``None``.

    A declared key may not be, hold or lie inside a place, so a missing
    place is not created or shadowed; a recorded key is held to being or
    lying inside one, since a file holding a place has nothing beneath it
    to reach and is retired as any other.
    """
    for forbidden in place.forbidden:
        if conflicts(path, forbidden) if declared else path == forbidden or within(path, forbidden):
            return f"it is, holds or lies inside {forbidden}, which Agentworks or another scope owns"
    if seen.reaches:
        return f"its way reaches {seen.reaches[0]}, which Agentworks or another scope owns, through a link or mount"
    return None


def _recorded(prepared: PreparedFiles, key: str, data: bytes, identity: FileIdentity) -> RecordedFile:
    """The record of the declared file at ``key`` holding ``data``, whose file has ``identity``."""
    planned = prepared.plan.files[key]
    content: RecordedContent
    match planned.content:
        case TextFileEntry():
            content = PlaintextContent(hashlib.sha256(data).hexdigest())
        case SecretFileEntry(secret=name):
            assert prepared.selected_identifiers is not None  # apply_files refused the plan otherwise
            content = SecretContent(name, identity, prepared.selected_identifiers.get(name))
        case SourceFileEntry(source=source):
            content = SourceContent(source, hashlib.sha256(data).hexdigest())
    return RecordedFile(planned.mode, planned.declared_by, content)


def _remove(writer: Files, place: FilesPlace, key: str, content: RecordedContent) -> None:
    """Remove a recorded file while it holds what was recorded: a secret by its identity, any other by digest."""
    path = place.path(key)
    if isinstance(content, SecretContent):
        writer.remove_if(path, identity=content.identity, elevated=place.elevated)
    else:
        writer.remove_if(path, expected=content.sha256, elevated=place.elevated)
