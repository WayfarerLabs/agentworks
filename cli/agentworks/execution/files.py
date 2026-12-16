"""Files on a managed VM, as one identity, through the guest file program.

``VMAccess.files()`` returns a :class:`Files`. Each method is one ``run`` of
``file_program.py`` as a ``PythonProgram``: the source travels on the
connection, the parameters as one JSON argument, and content and its digests
on stdin, so the operation log, which records arguments, holds neither.
Nothing is read or written through a symbolic link, and every mutation holds
the VM-wide file lock. :meth:`Files.write` replaces a file whatever it holds;
every other mutation is conditional on what the caller observed, which
:meth:`Files.stat` or, for a batch, :meth:`Files.observe` reports.
``elevated=True`` runs the operation as root, which an agent's access refuses
before dispatch.

Modes and placement policy are the caller's: this module enforces only that a
path is absolute and normalized (:func:`guest_path`).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from importlib import resources
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, overload

from agentworks.errors import ExternalError, StateError
from agentworks.execution import file_program
from agentworks.execution.errors import (
    CommandFailed,
    FileConflict,
    FileContentMismatch,
    FileLockTimeout,
    PathRefusal,
    PathRefused,
)
from agentworks.execution.requests import CAPTURE_LIMIT_BYTES, Bytes, CaptureOutput, NoInput, PythonProgram

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agentworks.execution.access import VMAccess
    from agentworks.execution.results import Result

_NO_INPUT = NoInput()
_CAPTURE = CaptureOutput()
_UNLOGGED_STREAMS = frozenset({"read", "stat", "observe"})
"""Operations whose output is file content or its digest, so their streams stay out of the log."""
_OBSERVE_OUTPUT = CaptureOutput(64 * CAPTURE_LIMIT_BYTES)
"""What :meth:`Files.observe` keeps of its reply: about 250,000 states, past any batch a caller sends."""


def _encode(params: Mapping[str, object]) -> bytes:
    """One compact JSON object, ASCII only, on one line."""
    return json.dumps(params, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def program_source() -> str:
    """The text of ``file_program.py``, which every file operation sends."""
    return resources.files("agentworks.execution").joinpath("file_program.py").read_text(encoding="utf-8")


def guest_path(path: str) -> str:
    """``path`` if it is absolute, printable and has no empty, ``.`` or ``..`` component.

    Boundary: paths come from plugin output and from recorded ownership, which
    persists across executions, so each is checked before the program sees it.
    """
    if (
        not isinstance(path, str)
        or not path.startswith("/")
        or not path.isprintable()
        or any(part in ("", ".", "..") for part in path.split("/")[1:])
    ):
        raise StateError(f"guest file paths must be absolute and normalized: {path!r}")
    return str(PurePosixPath(path))


def normalized_guest_path(path: str) -> str:
    """``path`` as one spelling of the same guest path: empty and ``.`` components dropped.

    A leading ``//`` is ``/``, as Linux reads it. A ``..`` component is kept:
    collapsing it lexically would name another directory when the component
    before it is a symbolic link. A relative path stays relative, for the
    caller to refuse.
    """
    components = "/".join(part for part in path.split("/") if part not in ("", "."))
    return "/" + components if path.startswith("/") else components or "."


@dataclass(frozen=True)
class Absent:
    """Nothing is at the path, or a parent of it is missing."""


@dataclass(frozen=True)
class Directory:
    """A directory is at the path."""


@dataclass(frozen=True)
class RegularFile:
    """A regular file is at the path, with its SHA-256 and permission bits, both observed on the guest."""

    digest: str
    mode: int


PathState = Absent | Directory | RegularFile


@dataclass(frozen=True)
class FileIdentity:
    """Which file is at a path, and its change time, as the guest read them.

    A change to the file (content, owner, mode, links), or a new file at the
    path even on a reused inode, gives it another identity once the change
    time's clock tick has passed, so an unchanged identity says the file is
    the one a write left there, without reading its content.
    """

    device: int
    inode: int
    change_time_ns: int

    def as_list(self) -> list[int]:
        """The ``[dev, ino, ctime_ns]`` form the file program prints and the ``files`` record keeps."""
        return [self.device, self.inode, self.change_time_ns]


@dataclass(frozen=True)
class ObservedFile:
    """A regular file at an observed path: its metadata, read before its SHA-256."""

    digest: str
    mode: int
    uid: int
    gid: int
    identity: FileIdentity


@dataclass(frozen=True)
class Link:
    """A symbolic link is at the path or at one of its parents."""


@dataclass(frozen=True)
class OtherType:
    """Another file type is at the path, or something other than a directory where a parent belongs."""


@dataclass(frozen=True)
class Denied:
    """The observing identity may not look at the path."""


@dataclass(frozen=True)
class Unreadable:
    """Another error kept the observing identity from walking to the path or reading it.

    ``error`` is the guest's name for it, such as ``ENAMETOOLONG`` or ``EIO``.
    """

    error: str


ObservedState = Absent | Directory | ObservedFile | Link | OtherType | Denied | Unreadable


@dataclass(frozen=True)
class ObservedPath:
    """One path's state, the forbidden places its way reaches by identity, and the directories missing on it.

    ``reaches`` holds each forbidden place, as the caller spelled it, that
    is a directory the walk entered below ``/`` or is what is at the path,
    compared by device and inode, so a link to the place or a bind mount of
    it is caught whatever its spelling. ``missing_parents`` holds, for an
    absent path, each parent directory that does not exist, outermost
    first, which a write creating its parents would create; it is empty for
    any other state.
    """

    state: ObservedState
    reaches: tuple[str, ...]
    missing_parents: tuple[str, ...] = ()


@dataclass(frozen=True)
class FilesObservation:
    """What :meth:`Files.observe` saw: each path's state, and the owner and group named, resolved.

    ``uid`` and ``gid`` are ``None`` for a name not given or unknown on the VM;
    with no group named, ``gid`` is the owner's primary group.
    """

    paths: Mapping[str, ObservedPath]
    uid: int | None
    gid: int | None


class Pruned(Enum):
    """What :meth:`Files.prune_empty_parents` did."""

    COMPLETE = "complete"
    """Every empty parent up to the root is gone, or it stopped at the first one that is not empty."""
    ROOT_RETAINED = "root_retained"
    """The root is empty but stays, because its parent denies removing it."""


@dataclass(frozen=True)
class Files:
    """One identity's file operations on one VM; each method is one request bounded by ``deadline`` seconds."""

    access: VMAccess
    deadline: float | None = None

    def read(self, path: str, *, limit: int = CAPTURE_LIMIT_BYTES, elevated: bool = False) -> bytes | None:
        """The bytes of the regular file at ``path``, or ``None`` when it or a parent is absent.

        A file larger than ``limit`` is ``ExecutionIncomplete`` naming the limit.
        The content stays out of the operation log.
        """
        path = guest_path(path)
        status, result = self._run("read", {"path": path}, elevated=elevated, stdout=CaptureOutput(limit))
        if status == file_program.EXIT_ABSENT:
            return None
        self._require_done("read", path, status, result)
        return result.stdout

    def stat(self, path: str, *, elevated: bool = False) -> PathState:
        """What is at ``path``; a regular file's digest is computed on the guest, so no content travels."""
        path = guest_path(path)
        status, result = self._run("stat", {"path": path}, elevated=elevated)
        self._require_done("stat", path, status, result)
        try:
            observed = json.loads(result.stdout)
            kind, mode, digest = observed["kind"], observed["mode"], observed["digest"]
            if kind == "absent":
                return Absent()
            if kind == "directory":
                return Directory()
            if kind != "file":
                raise ValueError
            return RegularFile(_digest(digest), _mode(mode))
        except (ValueError, KeyError, TypeError):
            raise self._unreadable("stat", f"'{path}'") from None

    def observe(
        self,
        paths: Sequence[str],
        *,
        forbidden: Sequence[str] = (),
        owner: str | None = None,
        group: str | None = None,
        elevated: bool = False,
    ) -> FilesObservation:
        """What is at each of ``paths``, in one request, and the uid and gid of ``owner`` and ``group``.

        With no ``group`` named, the gid is ``owner``'s primary group, as the
        VM's account database has it.

        Each path is walked from ``/`` without following a link, and each
        ``forbidden`` place is known by the device and inode it has on the VM
        (a link on the place itself followed; a missing place has none), so
        a path whose way reaches one names it in ``reaches``. Comparing
        spellings is the caller's. An absent path names each parent
        directory missing on its way in ``missing_parents``. The paths and
        places travel on stdin, so a batch has no size of its own and stays
        out of the operation log, as does the reply, which holds digests. A
        reply over 64 MiB is ``ExecutionIncomplete``.
        """
        paths = list(dict.fromkeys(guest_path(path) for path in paths))
        forbidden = [guest_path(place) for place in forbidden]
        params = {"paths": paths, "forbidden": forbidden, "owner": owner, "group": group}
        status, result = self._run("observe", params, elevated=elevated, stdout=_OBSERVE_OUTPUT)
        if status != 0:
            # Each path's refusal is its state, so any status is the program's own failure.
            raise CommandFailed(self.access.vm_name, status, result, streams_logged=False)
        try:
            reply = json.loads(result.stdout)
            states = reply["paths"]
            if not isinstance(states, list) or len(states) != len(paths):
                raise ValueError
            observed = {
                path: ObservedPath(
                    _observed_state(state),
                    tuple(forbidden[index] for index in _reaches(state)),
                    _missing_parents(path, state),
                )
                for path, state in zip(paths, states, strict=True)
            }
            return FilesObservation(observed, _optional_id(reply["uid"]), _optional_id(reply["gid"]))
        except (ValueError, KeyError, TypeError, IndexError):
            raise self._unreadable("observe", f"{len(paths)} paths") from None

    def write_if(
        self,
        path: str,
        data: bytes,
        *,
        expected: str | None,
        mode: int,
        parent_mode: int,
        group: str | int | None = None,
        preserve_metadata: bool = False,
        elevated: bool = False,
    ) -> FileIdentity:
        """Replace ``path`` with ``data`` only while it still has digest ``expected`` (``None``: still absent).

        The file is written beside the destination, private to the writer until
        the destination is checked, then given ``mode`` (and ``group``, a name
        or a gid, set first) and renamed over it. With ``expected=None`` missing parents
        are created with ``parent_mode``; otherwise a missing parent is a
        conflict. ``preserve_metadata`` gives the new file the existing
        one's owner, group, mode and extended attributes instead. A changed
        destination is ``FileConflict``, and nothing is written. Returns the
        identity of the file written, read on the guest after the rename.
        """
        path = guest_path(path)
        params = {
            "path": path,
            "mode": mode,
            "group": group,
            "parent_mode": parent_mode,
            "preserve": preserve_metadata,
            "size": len(data),
            "expected": expected,
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        status, result = self._run("write_if", params, data=data, elevated=elevated)
        self._require_done("write_if", path, status, result)
        return self._written("write_if", path, result)

    def write(
        self,
        path: str,
        data: bytes,
        *,
        mode: int,
        parent_mode: int,
        owner: str | None = None,
        group: str | None = None,
        elevated: bool = False,
    ) -> FileIdentity:
        """Replace ``path`` with ``data`` whatever it holds, creating missing parents with ``parent_mode``.

        The file is written beside the destination, private to the writer until
        the destination is checked, then given ``owner`` and ``group`` (each
        kept as the writing identity's when not given), then ``mode``, and
        renamed over it, so the destination never holds the content without
        them. The existing file's metadata is not kept, and a
        link or anything but a regular file at the destination is
        ``PathRefused``. A created parent belongs to the writing identity.
        Returns the identity of the file written, read on the guest after the
        rename.
        """
        path = guest_path(path)
        params = {
            "path": path,
            "mode": mode,
            "owner": owner,
            "group": group,
            "parent_mode": parent_mode,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        status, result = self._run("write", params, data=data, elevated=elevated)
        self._require_done("write", path, status, result)
        return self._written("write", path, result)

    def update(
        self,
        path: str,
        data: bytes,
        *,
        observed: bytes | None,
        mode: int,
        parent_mode: int,
        group: str | None = None,
        preserve_metadata: bool = False,
        elevated: bool = False,
    ) -> bool:
        """Publish ``data`` over ``observed``, what the caller read at ``path`` (``None``: absent); whether it wrote.

        Data equal to ``observed`` sends nothing and returns ``False``, so an
        unchanged file keeps its inode, mode and ACLs. Otherwise this is
        :meth:`write_if` against the digest of ``observed``: a file changed
        since the read is ``FileConflict``, nothing is written and nothing
        retries.
        """
        if data == observed:
            return False
        self.write_if(
            path,
            data,
            expected=None if observed is None else hashlib.sha256(observed).hexdigest(),
            mode=mode,
            parent_mode=parent_mode,
            group=group,
            preserve_metadata=preserve_metadata,
            elevated=elevated,
        )
        return True

    def ensure_directory(
        self,
        path: str,
        *,
        mode: int,
        owner: str | None = None,
        group: str | None = None,
        elevated: bool = False,
    ) -> None:
        """Create the directory ``path``, and its missing parents, with ``mode``.

        Without ``owner`` and ``group`` an existing directory is left as it
        is. With either, the directory, new or existing, gets them and
        ``mode`` through a descriptor opened without following a link, which
        for another account's owner takes ``elevated``.
        """
        path = guest_path(path)
        params = {"path": path, "mode": mode, "owner": owner, "group": group}
        status, result = self._run("ensure_directory", params, elevated=elevated)
        self._require_done("ensure_directory", path, status, result)

    @overload
    def remove_if(self, path: str, *, expected: str, elevated: bool = False) -> None: ...
    @overload
    def remove_if(self, path: str, *, identity: FileIdentity, elevated: bool = False) -> None: ...
    def remove_if(
        self, path: str, *, expected: str | None = None, identity: FileIdentity | None = None, elevated: bool = False
    ) -> None:
        """Remove the regular file at ``path`` only while it has digest ``expected``, or else ``identity``.

        Exactly one is given. An identity is compared from the file's
        metadata, its content unread, and a file edited in place or recreated
        at the path no longer has it. A file without it, or an absent one, is
        ``FileConflict``, and nothing is removed.
        """
        if (expected is None) == (identity is None):
            raise TypeError("remove_if takes exactly one of expected and identity")
        path = guest_path(path)
        params = {
            "path": path,
            "expected": expected,
            "identity": None if identity is None else identity.as_list(),
        }
        status, result = self._run("remove_if", params, elevated=elevated)
        self._require_done("remove_if", path, status, result)

    def prune_empty_parents(self, path: str, *, root: str, elevated: bool = False) -> Pruned:
        """Remove the empty parents of ``path``, deepest first, up to and including ``root``.

        ``root`` must be a proper ancestor of ``path``. Pruning stops at the
        first parent that is not empty or is busy (a mount point).
        """
        path, root = guest_path(path), guest_path(root)
        if not path.startswith(root + "/"):
            raise StateError(f"'{path}' is not beneath the root '{root}' it is pruned to")
        status, result = self._run("prune_empty_parents", {"path": path, "root": root}, elevated=elevated)
        if status == file_program.EXIT_ROOT_RETAINED:
            return Pruned.ROOT_RETAINED
        self._require_done("prune_empty_parents", path, status, result)
        return Pruned.COMPLETE

    def _run(
        self,
        operation: str,
        params: Mapping[str, object],
        *,
        elevated: bool,
        data: bytes = b"",
        stdout: CaptureOutput = _CAPTURE,
    ) -> tuple[int, Result]:
        """Run ``operation``: its ``SEALED`` parameters and then ``data`` on stdin, the rest as its logged argument."""
        sealed = file_program.SEALED.get(operation, ())
        argument = {name: value for name, value in params.items() if name not in sealed}
        stdin = Bytes(_encode({name: params[name] for name in sealed}) + b"\n" + data) if sealed else _NO_INPUT
        request = PythonProgram(
            program_source(),
            args=(operation, _encode(argument).decode("ascii")),
            elevated=elevated,
            stdin=stdin,
            deadline=self.deadline,
            log_streams=operation not in _UNLOGGED_STREAMS,
        )
        result = self.access.run(request, stdout=stdout)
        return result.require_completed(self.access.vm_name), result

    def _written(self, operation: str, path: str, result: Result) -> FileIdentity:
        """The identity a write printed, or ``ExternalError`` when its reply is not one."""
        try:
            return _file_identity(json.loads(result.stdout))
        except (ValueError, TypeError):
            raise self._unreadable(operation, f"'{path}'") from None

    def _unreadable(self, operation: str, subject: str) -> ExternalError:
        vm_name = self.access.vm_name
        return ExternalError(f"the file program's {operation} of {subject} on VM '{vm_name}' was unreadable")

    def _require_done(self, operation: str, path: str, status: int, result: Result) -> None:
        """Raise the error for any status but 0."""
        vm_name = self.access.vm_name
        if status == 0:
            return
        if status == file_program.EXIT_CONFLICT:
            raise FileConflict(vm_name, operation, path)
        if status in (file_program.EXIT_UNSUITABLE, file_program.EXIT_DENIED):
            reason = PathRefusal.UNSUITABLE if status == file_program.EXIT_UNSUITABLE else PathRefusal.DENIED
            raise PathRefused(vm_name, operation, path, reason)
        if status == file_program.EXIT_LOCK_TIMEOUT:
            raise FileLockTimeout(vm_name, operation, path)
        if status == file_program.EXIT_CORRUPT_INPUT:
            raise FileContentMismatch(vm_name, path)
        raise CommandFailed(vm_name, status, result, streams_logged=operation not in _UNLOGGED_STREAMS)


def _natural(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError
    return value


def _mode(value: object) -> int:
    mode = _natural(value)
    if mode > 0o7777:
        raise ValueError
    return mode


def _optional_id(value: object) -> int | None:
    return None if value is None else _natural(value)


def _file_identity(value: object) -> FileIdentity:
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError
    return FileIdentity(*(_natural(part) for part in value))


def _digest(value: object) -> str:
    if not isinstance(value, str) or len(value) != 64 or value.strip("0123456789abcdef"):
        raise ValueError
    return value


def _reaches(state: object) -> list[int]:
    if not isinstance(state, dict) or not isinstance(state["reaches"], list):
        raise ValueError
    return [_natural(index) for index in state["reaches"]]


def _missing_parents(path: str, state: dict[str, object]) -> tuple[str, ...]:
    """The parent directories of ``path`` an ``absent`` state reports missing, outermost first."""
    if state["kind"] != "absent":
        return ()
    missing = _natural(state["missing_parents"])
    components = path.split("/")[1:-1]
    if missing > len(components):
        raise ValueError
    return tuple(
        "/" + "/".join(components[:depth]) for depth in range(len(components) - missing + 1, len(components) + 1)
    )


_ERROR_NAME_LIMIT = 64
"""The longest error name an ``unreadable`` state may carry; the guest sends an ``errno`` name."""

_KINDS: dict[str, ObservedState] = {
    "absent": Absent(),
    "directory": Directory(),
    "link": Link(),
    "other": OtherType(),
    "denied": Denied(),
}


def _observed_state(state: dict[str, object]) -> ObservedState:
    """One path's state from the guest's report. Boundary: the reply is an external process's output."""
    kind = state["kind"]
    if kind == "unreadable":
        error = state["error"]
        if not isinstance(error, str) or not 0 < len(error) <= _ERROR_NAME_LIMIT or not error.isprintable():
            raise ValueError
        return Unreadable(error)
    if kind != "file":
        if not isinstance(kind, str) or kind not in _KINDS:
            raise ValueError
        return _KINDS[kind]
    return ObservedFile(
        _digest(state["digest"]),
        _mode(state["mode"]),
        _natural(state["uid"]),
        _natural(state["gid"]),
        _file_identity(state["identity"]),
    )
