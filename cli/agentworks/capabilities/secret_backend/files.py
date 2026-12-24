"""Checked reads for file-backed native credential inputs."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path


def _descriptor_alias(path: Path) -> bool:
    return (
        re.fullmatch(
            r"/(?:dev/(?:stdin|stdout|stderr|fd/[0-9]+)|proc/(?:self|thread-self|[0-9]+)/fd/[0-9]+)", path.as_posix()
        )
        is not None
    )


def read_regular_file(path: str) -> bytes:
    """Read one checked descriptor, preserving absence and cancellation.

    Resolve ordinary symlinks for projected workload credentials. Reject direct
    and resolved descriptor aliases, then check the opened descriptor before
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
        resolved = configured.resolve(strict=True)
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
