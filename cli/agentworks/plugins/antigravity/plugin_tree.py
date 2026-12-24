"""Standard-library guest code for bounded native package and metadata observations.

The adapter ships this source to the account's system Python. Directory descriptors
pin each traversed parent during capture, including the initial absolute path.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
_DIR = _FLAGS | getattr(os, "O_DIRECTORY", 0)
_TRAVERSE = getattr(os, "O_PATH", os.O_RDONLY) | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


@contextmanager
def opened(path: Path, *, directory: bool = False) -> Iterator[int]:
    if not path.is_absolute():
        raise ValueError("invalid absolute path")
    fd = os.open("/", _TRAVERSE if len(path.parts) > 1 else _DIR)
    try:
        for i, part in enumerate(path.parts[1:], 2):
            flags = _TRAVERSE if i < len(path.parts) else _DIR if directory else _FLAGS
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("invalid JSON number")
    return number


def document(path: Path, limit: int, *, shared: bool = False) -> dict[str, Any]:
    with opened(path) as fd:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit or (shared and info.st_nlink != 1):
            raise ValueError("unsafe metadata")
        with os.fdopen(os.dup(fd), "rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) != info.st_size or stamp(os.fstat(fd)) != stamp(info):
            raise ValueError("metadata changed")
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=finite, parse_float=finite)
        if not isinstance(result, dict):
            raise ValueError("invalid metadata")
        return result


def stamp(info: os.stat_result) -> tuple[int, ...]:
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _lfs_pointer_header(data: bytes) -> bool:
    # Git LFS trims Unicode whitespace and only inspects files below 1 KiB.
    if len(data) >= 1024:
        return False
    for line in data.decode("utf-8", errors="replace").strip().split("\n"):
        line = line.removesuffix("\r")
        # The LFS decoder permits extension records before the version field.
        if line and not line.startswith("ext-"):
            return line in (
                "version http://git-media.io/v/2",
                "version https://hawser.github.com/spec/v1",
                "version https://git-lfs.github.com/spec/v1",
            )
    return False


class TreeDigests(NamedTuple):
    raw: str
    package: str


def package_tree(
    source: Path, limits: dict[str, int], copy: Path | None = None, *, reject_lfs_pointers: bool = False
) -> TreeDigests:
    """Hash the raw tree and its payload as installed with native-created directories."""
    digest = hashlib.sha256()
    package = hashlib.sha256()
    observed: dict[str, tuple[int, ...]] = {}
    total = 0

    def walk(fd: int, rel: str, depth: int, verify: bool) -> None:
        nonlocal total
        info = os.fstat(fd)
        folder = stat.S_ISDIR(info.st_mode)
        if not folder and not stat.S_ISREG(info.st_mode):
            raise ValueError("unsupported plugin entry")
        if verify:
            if observed.get(rel) != stamp(info):
                raise ValueError("plugin changed during capture")
        else:
            observed[rel] = stamp(info)
            if len(observed) - 1 > limits["members"] or depth > limits["depth"]:
                raise ValueError("plugin tree exceeds its bounds")
            execute = info.st_mode & 0o111
            for hasher, bits in ((digest, execute), (package, 0 if folder else execute)):
                hasher.update(json.dumps([rel, folder, bits], separators=(",", ":")).encode() + b"\0")
            if not folder:
                total += info.st_size
                if info.st_size > limits["member_bytes"] or total > min(limits["total_bytes"], limits["storage_bytes"]):
                    raise ValueError("plugin bytes exceed capture bounds")
                with os.fdopen(os.dup(fd), "rb") as stream:
                    data = stream.read(info.st_size + 1)
                if len(data) != info.st_size:
                    raise ValueError("plugin changed during capture")
                if reject_lfs_pointers and _lfs_pointer_header(data):
                    raise ValueError("unresolved Git LFS pointer in captured plugin")
                content = hashlib.sha256(data).digest()
                digest.update(content)
                package.update(content)
                if copy:
                    target = copy / rel
                    with target.open("xb") as target_file:
                        target_file.write(data)
                    target.chmod(0o600 | (info.st_mode & 0o111))
        if folder:
            if copy and not verify and rel:
                (copy / rel).mkdir(mode=0o700)
            children: list[str] = []
            with os.scandir(fd) as entries:
                for entry in entries:
                    if copy is not None and not rel and entry.name == ".git":
                        continue
                    if len(children) >= limits["members"] or entry.name.casefold() == ".git":
                        raise ValueError("unsupported plugin directory")
                    children.append(entry.name)
            for name in sorted(children):
                child_path = name if not rel else rel + "/" + name
                child_info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not (stat.S_ISREG(child_info.st_mode) or stat.S_ISDIR(child_info.st_mode)):
                    raise ValueError("unsupported plugin entry")
                child = os.open(name, _FLAGS, dir_fd=fd)
                try:
                    if stamp(child_info) != stamp(os.fstat(child)):
                        raise ValueError("plugin entry changed during capture")
                    walk(child, child_path, depth + 1, verify)
                finally:
                    os.close(child)
            if copy and not verify and rel:
                (copy / rel).chmod(0o600 | (info.st_mode & 0o111))
        if stamp(os.fstat(fd)) != observed[rel]:
            raise ValueError("plugin changed during capture")

    for verify in (False, True):
        with opened(source, directory=True) as fd:
            walk(fd, "", 0, verify)
    return TreeDigests(digest.hexdigest(), package.hexdigest())


def checked_name(value: object) -> str:
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value) is None:
        raise ValueError("invalid native plugin name")
    return value


def manifest(package: Path, limit: int) -> tuple[str, object]:
    try:
        data = document(package / ".antigravity-plugin/plugin.json", limit)
    except FileNotFoundError:
        data = document(package / "plugin.json", limit)
    return checked_name(data["name"]), data.get("version")
