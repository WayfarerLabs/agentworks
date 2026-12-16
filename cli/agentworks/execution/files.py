"""Files on a managed VM, as one identity, through the guest file program.

``VMAccess.files()`` returns a :class:`Files`. Each method is one ``run`` of
``file_program.py`` as a ``PythonProgram``: the source travels on the
connection, the parameters as one JSON argument, and content and its digests
on stdin, so the operation log, which records arguments, holds neither.
Nothing is read or written through a symbolic link, and every mutation holds
the VM-wide file lock. :meth:`Files.write` replaces a file whatever it holds;
every other mutation is conditional on what the caller observed.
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
    from collections.abc import Mapping

    from agentworks.execution.access import VMAccess
    from agentworks.execution.results import Result

_NO_INPUT = NoInput()
_CAPTURE = CaptureOutput()
_UNLOGGED_STREAMS = frozenset({"read", "stat"})
"""Operations whose output is file content or its digest, so their streams stay out of the log."""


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

    def write_if(
        self,
        path: str,
        data: bytes,
        *,
        expected: str | None,
        mode: int,
        parent_mode: int,
        group: str | None = None,
        preserve_metadata: bool = False,
        elevated: bool = False,
    ) -> FileIdentity:
        """Replace ``path`` with ``data`` only while it still has digest ``expected`` (``None``: still absent).

        The file is written beside the destination, private to the writer until
        the destination is checked, then given ``mode`` (and ``group``, set
        first) and renamed over it. With ``expected=None`` missing parents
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


def _file_identity(value: object) -> FileIdentity:
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError
    return FileIdentity(*(_natural(part) for part in value))


def _digest(value: object) -> str:
    if not isinstance(value, str) or len(value) != 64 or value.strip("0123456789abcdef"):
        raise ValueError
    return value
