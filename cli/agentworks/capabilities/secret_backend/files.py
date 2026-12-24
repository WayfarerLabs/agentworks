"""Checked reads for file-backed native credential inputs."""

from __future__ import annotations

import os
import re
import stat
from collections import deque
from pathlib import Path


def _descriptor_alias(path: Path) -> bool:
    return (
        re.fullmatch(
            r"/(?:dev/(?:stdin|stdout|stderr|fd/[0-9]+)|proc/(?:self|thread-self|[0-9]+)/fd/[0-9]+)",
            path.as_posix(),
            flags=re.IGNORECASE | re.ASCII,
        )
        is not None
    )


def _resolve_credential_path(configured: Path) -> Path:
    """On POSIX, reject descriptor components before following their symlinks."""
    if os.name != "posix":
        return configured.resolve(strict=True)
    pending = deque(configured.parts[1:])
    resolved = Path("/")
    followed = 0
    while pending:
        component = pending.popleft()
        if component == "..":
            resolved = resolved.parent
            continue
        candidate = resolved / component
        if _descriptor_alias(candidate):
            raise OSError
        metadata = candidate.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            followed += 1
            if followed > 40:
                raise OSError
            target = Path(os.readlink(candidate))
            if target.is_absolute():
                resolved = Path("/")
                parts = target.parts[1:]
            else:
                parts = target.parts
            pending.extendleft(reversed(parts))
        else:
            if pending and not stat.S_ISDIR(metadata.st_mode):
                raise OSError
            resolved = candidate
    return resolved


def read_regular_file(path: str) -> bytes:
    """Read one checked descriptor, preserving absence and cancellation.

    Resolve ordinary symlinks for projected workload credentials. Reject POSIX
    descriptor aliases before dereferencing them, then check the opened descriptor before
    reading. Nonblocking opens prevent FIFO inputs from hanging where supported.
    No standard-input descriptor is inspected or read. Unsafe inputs and ordinary
    read or close failures become opaque OSError instances; genuine absence keeps
    FileNotFoundError so native credential chains can retain their absence rules.
    """
    acquired = False
    try:
        configured = Path(path).absolute()
        if _descriptor_alias(configured):
            raise OSError
        resolved = _resolve_credential_path(configured)
        if _descriptor_alias(resolved):
            raise OSError
        flags = os.O_RDONLY
        for name in ("O_NONBLOCK", "O_NOCTTY", "O_CLOEXEC", "O_BINARY", "O_NOFOLLOW"):
            flags |= getattr(os, name, 0)
        descriptor = os.open(resolved, flags)
        acquired = True
        primary_failed = False
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise OSError
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                return stream.read()
        except BaseException:
            primary_failed = True
            raise
        finally:
            try:
                os.close(descriptor)
            except OSError:
                if not primary_failed:
                    raise
    except FileNotFoundError:
        if acquired:
            raise OSError("credential file could not be read") from None
        raise FileNotFoundError("credential file was not found") from None
    except (OSError, ValueError, RuntimeError):
        raise OSError("credential file could not be read") from None
