"""Standard-library archive packing and receiving for literal scp operands.

This file also runs on the guest as a PythonProgram. Archives contain regular
files and directories only. Source links are followed; destination child links
are refused so incoming archive names cannot redirect writes outside the target.
"""

from __future__ import annotations

import gzip
import os
import shutil
import stat
import sys
import tarfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import BinaryIO


CHUNK_SIZE = 256 * 1024


class CopyError(ValueError):
    """An authored diagnostic that contains no archive text or file content."""


def pack(source: str, output: BinaryIO, recursive: bool) -> None:
    """Pack a local operand, following links and detecting ancestor cycles."""
    trailing = source.endswith(os.sep) or bool(os.altsep and source.endswith(os.altsep))
    spelling = source.rstrip(os.sep + (os.altsep or "")) or os.sep
    name = os.path.basename(spelling)
    if name in ("", ".", ".."):
        name = "."
    if trailing and not os.path.isdir(source):
        raise NotADirectoryError(source)
    with tarfile.open(fileobj=output, mode="w|gz", dereference=True) as archive:
        _pack_entry(archive, source, name, recursive, ())


def _pack_entry(
    archive: tarfile.TarFile, path: str, name: str, recursive: bool, ancestors: tuple[tuple[int, int], ...]
) -> None:
    metadata = os.stat(path)
    directory = stat.S_ISDIR(metadata.st_mode)
    if not directory and not stat.S_ISREG(metadata.st_mode):
        raise CopyError("source is not a regular file or directory")
    if directory and not recursive:
        raise CopyError("directory source requires --recursive")
    identity = (metadata.st_dev, metadata.st_ino)
    if directory and identity in ancestors:
        raise CopyError("cyclic source directory link")
    member = tarfile.TarInfo(name)
    member.mode = stat.S_IMODE(metadata.st_mode) & 0o777
    if directory:
        member.type = tarfile.DIRTYPE
        archive.addfile(member)
        archive.members.clear()  # type: ignore[attr-defined]
        with os.scandir(path) as entries:
            for entry in entries:
                _pack_entry(archive, entry.path, name + "/" + entry.name, recursive, (*ancestors, identity))
    else:
        member.size = metadata.st_size
        with open(path, "rb") as content:
            archive.addfile(member, content)
            archive.members.clear()  # type: ignore[attr-defined]


def _parts(name: str) -> list[str]:
    """Validate member names received from an external archive on this host."""
    parts = name.split("/")
    tail = parts[1:] if parts[0] == "." else parts
    if not tail and name != ".":
        raise CopyError("invalid archive name")
    if any(part in ("", ".", "..") or "\x00" in part for part in tail):
        raise CopyError("invalid archive name")
    if os.name == "nt":
        reserved = {
            "CON",
            "PRN",
            "AUX",
            "NUL",
            *("COM" + str(n) for n in range(1, 10)),
            *("LPT" + str(n) for n in range(1, 10)),
        }
        for part in tail:
            if (
                part.rstrip(" .") != part
                or part.split(".")[0].upper() in reserved
                or any(character in '<>:"\\|?*' or ord(character) < 32 for character in part)
            ):
                raise CopyError("archive name is not representable on Windows")
    return parts


def _child(root: str, parts: list[str]) -> str:
    path = root
    for part in parts:
        path = os.path.join(path, part)
        if os.path.lexists(path):
            metadata = os.lstat(path)
            if stat.S_ISLNK(metadata.st_mode) or (
                getattr(metadata, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            ):
                raise CopyError("destination child is a symbolic link or reparse point")
    return path


def _finish_directory(path: str, source_mode: int) -> None:
    # mkdir used source group/other bits and inherited the destination ACL.
    # Remove temporary owner access only, retaining the resulting ACL mask,
    # group/other policy and any destination-inherited setgid bit.
    current = stat.S_IMODE(os.stat(path).st_mode)
    os.chmod(path, (current & ~0o700) | (current & source_mode & 0o700))


def receive(destination: str, source: BinaryIO, recursive: bool) -> None:
    """Receive an untrusted archive into an operator-selected destination.

    The explicit destination may follow links. Names inside the archive cannot
    traverse links or leave that destination. Overwrites retain file metadata;
    new entries inherit the receiving process's creation policy and ACLs.
    Failures can leave destination entries already copied.
    """
    trailing = destination.endswith(os.sep) or bool(os.altsep and destination.endswith(os.altsep))
    if trailing and not os.path.isdir(destination):
        raise NotADirectoryError(destination)
    directories: list[tuple[str, int, list[str]]] = []
    root: str | None = None
    root_name: str | None = None
    root_directory = False
    try:
        with gzip.GzipFile(fileobj=source, mode="rb") as compressed:
            with tarfile.open(fileobj=compressed, mode="r|") as archive:
                for member in archive:
                    archive.members.clear()  # type: ignore[attr-defined]  # Streaming mode on guest Python also needs bounded metadata.
                    parts = _parts(member.name)
                    if not member.isdir() and not member.isreg():
                        raise CopyError("archive contains a link or special file")
                    if member.isdir() and not recursive:
                        raise CopyError("directory source requires --recursive")
                    if root is None:
                        if len(parts) != 1 or (parts[0] == "." and not member.isdir()):
                            raise CopyError("invalid archive root")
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
                    target = _child(root, relative)
                    if member.isdir():
                        if not os.path.isdir(target):
                            os.mkdir(target, (member.mode & 0o777) | 0o700)
                            directories.append((target, member.mode, relative))
                    else:
                        if os.path.exists(target) and not stat.S_ISREG(os.stat(target).st_mode):
                            raise CopyError("destination is not a regular file")
                        content = archive.extractfile(member)
                        if content is None:
                            raise CopyError("archive file has no content")
                        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
                        if relative:
                            flags |= getattr(os, "O_NOFOLLOW", 0)
                        with content, os.fdopen(os.open(target, flags, member.mode & 0o777), "wb") as output:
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
    except CopyError as error:
        print("copy failed (" + str(error) + ")", file=sys.stderr)
        return 1
    except (OSError, ValueError, tarfile.TarError, EOFError) as error:
        # Archive headers and bytes can be attacker-controlled. Only the error
        # category and OS errno are safe diagnostics, never their text.
        detail = "errno " + str(error.errno) if isinstance(error, OSError) else type(error).__name__
        print("copy failed (" + detail + ")", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
