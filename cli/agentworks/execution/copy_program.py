"""Standard-library archive packing and receiving for literal scp operands.

This file also runs on the guest as a PythonProgram. Archives contain regular
files and directories only. Source links are followed. Receiving requires trusted,
stable destination directories; checks reject encountered child links but do not
confine writes against concurrent directory replacement.
"""

from __future__ import annotations

import errno
import gzip
import ntpath
import os
import shutil
import stat
import sys
import tarfile
import zlib
from pathlib import PureWindowsPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import BinaryIO


CHUNK_SIZE = 256 * 1024
MAX_PAX_BYTES = 256 * 1024

EXIT_RECURSIVE = 2
EXIT_MISSING = 3
EXIT_DENIED = 4
EXIT_CYCLE = 5
EXIT_TYPE = 6
EXIT_ARCHIVE = 7
EXIT_IO = 8


class CopyError(ValueError):
    """A fixed classification, never arbitrary peer diagnostics or file content."""

    def __init__(self, message: str, category: int = EXIT_ARCHIVE) -> None:
        super().__init__(message)
        self.category = category


def failure_category(error: BaseException) -> int:
    """Classify filesystem/archive failures without rendering their values."""
    if isinstance(error, CopyError):
        return error.category
    if isinstance(error, (gzip.BadGzipFile, zlib.error)):
        return EXIT_ARCHIVE
    if isinstance(error, OSError):
        if error.errno == errno.ENOENT:
            return EXIT_MISSING
        if error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
            return EXIT_DENIED
        if error.errno == errno.ELOOP:
            return EXIT_CYCLE
        if error.errno in (errno.ENOTDIR, errno.EISDIR):
            return EXIT_TYPE
        return EXIT_IO
    return EXIT_ARCHIVE


class _CopyTarInfo(tarfile.TarInfo):
    """Accept only the packer's ordinary entries and one bounded local PAX header.

    tarfile otherwise allocates extension bodies and recurses through chains
    before yielding a member. This hook checks their declarations first; it
    never sends GNU/global/sparse metadata through the stdlib extension parser.
    """

    def _proc_member(self, archive: tarfile.TarFile) -> tarfile.TarInfo:
        if self.size < 0:
            raise CopyError("negative archive size")
        if self.type == tarfile.XHDTYPE:
            return self._copy_pax(archive)
        if self.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE):
            raise CopyError("unsupported archive entry")
        return super()._proc_member(archive)  # type: ignore[misc,no-any-return]

    def _copy_pax(self, archive: tarfile.TarFile) -> tarfile.TarInfo:
        if self.size > MAX_PAX_BYTES:
            raise CopyError("archive path metadata is too large")
        body = archive.fileobj.read((self.size + 511) // 512 * 512)[: self.size]
        fields: dict[bytes, bytes] = {}
        position = 0
        while position < len(body):
            separator = body.find(b" ", position)
            if separator == -1:
                raise CopyError("invalid path metadata")
            length = int(body[position:separator])
            end = position + length
            if length < 5 or end > len(body) or body[end - 1 : end] != b"\n":
                raise CopyError("invalid path metadata")
            key, equals, value = body[separator + 1 : end - 1].partition(b"=")
            if not equals or key not in (b"path", b"size", b"hdrcharset") or key in fields:
                raise CopyError("unsupported path metadata")
            fields[key] = value
            position = end
        # Reading exactly one following raw header prevents cumulative extension
        # chains and recursion before the ordinary entry reaches the receiver.
        member = type(self).frombuf(archive.fileobj.read(512), archive.encoding, archive.errors)
        if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE):
            raise CopyError("archive extension chain is unsupported")
        member.offset = self.offset
        if b"path" in fields:
            encoding = archive.encoding if fields.get(b"hdrcharset") == b"BINARY" else "utf-8"
            member.name = fields[b"path"].decode(encoding, archive.errors).rstrip("/")
        if b"size" in fields:
            member.size = int(fields[b"size"])
        return member._proc_member(archive)


def pack(source: str, output: BinaryIO, recursive: bool, *, excluded_directory: tuple[int, int] | None = None) -> None:
    """Pack a local operand, following links and detecting ancestor cycles."""
    trailing = source.endswith(os.sep) or bool(os.altsep and source.endswith(os.altsep))
    spelling = source.rstrip(os.sep + (os.altsep or "")) or os.sep
    name = os.path.basename(spelling)
    if name in ("", ".", ".."):
        name = "."
    if trailing and not os.path.isdir(source):
        raise CopyError("trailing separator requires a directory", EXIT_TYPE)
    with tarfile.open(fileobj=output, mode="w|gz", dereference=True) as archive:
        _pack_entry(archive, source, name, recursive, (), excluded_directory)


def source_metadata(path: str, recursive: bool) -> os.stat_result:
    """Check a caller-supplied source root or an entry at packing time, following links."""
    metadata = os.stat(path)
    directory = stat.S_ISDIR(metadata.st_mode)
    trailing = path.endswith(os.sep) or bool(os.altsep and path.endswith(os.altsep))
    if trailing and not directory:
        raise CopyError("trailing separator requires a directory", EXIT_TYPE)
    if not directory and not stat.S_ISREG(metadata.st_mode):
        raise CopyError("source is not a regular file or directory", EXIT_TYPE)
    if directory and not recursive:
        raise CopyError("directory source requires --recursive", EXIT_RECURSIVE)
    return metadata


def _pack_entry(
    archive: tarfile.TarFile,
    path: str,
    name: str,
    recursive: bool,
    ancestors: tuple[tuple[int, int], ...],
    excluded_directory: tuple[int, int] | None,
) -> None:
    metadata = source_metadata(path, recursive)
    directory = stat.S_ISDIR(metadata.st_mode)
    identity = (metadata.st_dev, metadata.st_ino)
    if directory and identity == excluded_directory:
        return
    if directory and identity in ancestors:
        raise CopyError("cyclic source directory link", EXIT_CYCLE)
    member = tarfile.TarInfo(name)
    member.mode = stat.S_IMODE(metadata.st_mode) & 0o777
    if directory:
        member.type = tarfile.DIRTYPE
        archive.addfile(member)
        archive.members.clear()  # type: ignore[attr-defined]
        with os.scandir(path) as entries:
            for entry in entries:
                _pack_entry(
                    archive, entry.path, name + "/" + entry.name, recursive, (*ancestors, identity), excluded_directory
                )
    else:
        member.size = metadata.st_size
        with open(path, "rb") as content:
            archive.addfile(member, content)
            if content.read(1):
                raise CopyError("source content exceeds its advertised size", EXIT_IO)
            archive.members.clear()  # type: ignore[attr-defined]


def _parts(name: str) -> list[str]:
    """Validate member names received from an external archive on this host."""
    parts = name.split("/")
    tail = parts[1:] if parts[0] == "." else parts
    if any(part in ("", ".", "..") or "\x00" in part for part in tail):
        raise CopyError("invalid archive name")
    if os.name == "nt":
        reserved = getattr(ntpath, "isreserved", None)
        for part in tail:
            if (
                part.rstrip(" .") != part
                or (reserved(part) if reserved is not None else PureWindowsPath(part).is_reserved())
                or any(character in '<>:"\\|?*' or ord(character) < 32 for character in part)
            ):
                raise CopyError("archive name is not representable on Windows")
    return parts


def _remember_destination(
    metadata: os.stat_result, parts: list[str], received: dict[tuple[int, int], tuple[str, ...]]
) -> None:
    identity = (metadata.st_dev, metadata.st_ino)
    name = tuple(parts)
    if received.setdefault(identity, name) != name:
        raise CopyError("archive names resolve to the same destination")


def _child(root: str, parts: list[str], received: dict[tuple[int, int], tuple[str, ...]] | None = None) -> str:
    path = root
    for depth, part in enumerate(parts, 1):
        path = os.path.join(path, part)
        if os.path.lexists(path):
            metadata = os.lstat(path)
            if stat.S_ISLNK(metadata.st_mode) or (
                getattr(metadata, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            ):
                raise CopyError("destination child is a symbolic link or reparse point", EXIT_TYPE)
            if received is not None:
                _remember_destination(metadata, parts[:depth], received)
    return path


def _finish_directory(path: str, source_mode: int) -> None:
    # mkdir used source group/other bits and inherited the destination ACL.
    # Remove temporary owner access only, retaining the resulting ACL mask,
    # group/other policy and any destination-inherited setgid bit.
    current = stat.S_IMODE(os.stat(path).st_mode)
    os.chmod(path, (current & ~0o700) | (current & source_mode & 0o700))


def receive(
    destination: str,
    source: BinaryIO,
    recursive: bool,
    *,
    expected_root: str | None = None,
    require_directory: bool = False,
) -> None:
    """Receive an untrusted archive into an operator-selected destination.

    Downloads supply the independently requested root name and directory requirement, checked before writes.
    The explicit destination may follow links. Receiving requires a trusted
    destination directory namespace: its directory ancestors must remain stable
    during the copy. Archive checks reject unsupported names and the descendant
    links or reparse points they encounter. They do not confine writes against
    processes replacing destination directories while the copy runs. Coordinate
    those writers separately or choose a destination they cannot change.
    Overwrites retain file metadata; new entries inherit the receiving process's
    creation policy and ACLs. Failures can leave destination entries already copied.
    """
    trailing = destination.endswith(os.sep) or bool(os.altsep and destination.endswith(os.altsep))
    if trailing and not os.path.isdir(destination):
        raise CopyError("trailing separator requires a directory", EXIT_TYPE)
    directories: list[tuple[str, int, list[str]]] = []
    received: dict[tuple[int, int], tuple[str, ...]] = {}
    root: str | None = None
    root_name: str | None = None
    root_directory = False
    try:
        with gzip.GzipFile(fileobj=source, mode="rb") as compressed:
            with tarfile.open(fileobj=compressed, mode="r|", tarinfo=_CopyTarInfo) as archive:
                for member in archive:
                    archive.members.clear()  # type: ignore[attr-defined]  # Keep only the receiver's identity metadata.
                    parts = _parts(member.name)
                    if member.isdir() and not recursive:
                        raise CopyError("directory source requires --recursive", EXIT_RECURSIVE)
                    if root is None:
                        if len(parts) != 1 or (parts[0] == "." and not member.isdir()):
                            raise CopyError("invalid archive root")
                        if expected_root is not None and parts[0] != expected_root:
                            raise CopyError("archive root does not match the requested source")
                        if require_directory and not member.isdir():
                            raise CopyError("archive root is not the requested directory")
                        root_name = parts[0]
                        root_directory = member.isdir()
                        root = destination
                        if os.path.isdir(destination) and root_name != ".":
                            root = _child(destination, [root_name])
                        relative: list[str] = []
                    else:
                        if not root_directory or parts[0] != root_name or len(parts) == 1:
                            raise CopyError("archive has multiple roots")
                        relative = parts[1:]
                    while directories and relative[: len(directories[-1][2])] != directories[-1][2]:
                        path, mode, _ = directories.pop()
                        _finish_directory(path, mode)
                    target = _child(root, relative, received)
                    if member.isdir():
                        if not os.path.isdir(target):
                            if os.name == "nt":
                                # Exact 0700 requests a restricted Windows DACL instead of ordinary inheritance.
                                os.mkdir(target)
                            else:
                                os.mkdir(target, (member.mode & 0o777) | 0o700)
                                directories.append((target, member.mode, relative))
                        _remember_destination(os.stat(target), relative, received)
                    else:
                        if os.path.exists(target) and not stat.S_ISREG(os.stat(target).st_mode):
                            raise CopyError("destination is not a regular file", EXIT_TYPE)
                        content = archive.extractfile(member)
                        if content is None:
                            raise CopyError("archive file has no content")
                        flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0)
                        if relative:
                            flags |= getattr(os, "O_NOFOLLOW", 0)
                        with content, os.fdopen(os.open(target, flags, member.mode & 0o777), "wb") as output:
                            _remember_destination(os.fstat(output.fileno()), relative, received)
                            output.truncate(0)
                            shutil.copyfileobj(content, output, CHUNK_SIZE)
                if root is None:
                    raise CopyError("archive is empty")
            # Validate the gzip trailer even when tar has already reached its end.
            while compressed.read(CHUNK_SIZE):
                pass
    finally:
        while directories:
            path, mode, _ = directories.pop()
            _finish_directory(path, mode)


def main() -> int:
    """Run the guest half without printing archive bytes or tracebacks."""
    operation, path, recursive_arg = sys.argv[1:]
    recursive = recursive_arg == "1"
    if path == "~" or path.startswith("~/"):
        path = os.path.expanduser(path)
    try:
        if operation == "pack":
            pack(path, sys.stdout.buffer, recursive)
        else:
            receive(path, sys.stdin.buffer, recursive)
    except (OSError, ValueError, tarfile.TarError, EOFError, zlib.error) as error:
        return failure_category(error)
    return 0


if __name__ == "__main__":
    sys.exit(main())
