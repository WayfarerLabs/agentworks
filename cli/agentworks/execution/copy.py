"""Private archive staging over the existing VM execution channel."""

from __future__ import annotations

import os
import posixpath
import stat
import tarfile
import tempfile
import zlib
from pathlib import Path
from typing import TYPE_CHECKING

from agentworks.errors import AgentworksError, AuthorizationError, ExternalError, NotFoundError, ValidationError
from agentworks.execution import cancellation, copy_program
from agentworks.execution.errors import CommandFailed
from agentworks.execution.requests import FromFile, PythonProgram, ToFile
from agentworks.interrupts import termination_as_interrupt

if TYPE_CHECKING:
    from agentworks.execution.access import VMAccess
    from agentworks.scp import CopyOperands

_FAILURES: dict[int, tuple[type[AgentworksError], str, str]] = {
    copy_program.EXIT_RECURSIVE: (ValidationError, "directory copy requires recursive mode", "Use -r or --recursive."),
    copy_program.EXIT_MISSING: (
        NotFoundError,
        "copy source or destination parent is missing",
        "Check the paths and any source symbolic links.",
    ),
    copy_program.EXIT_DENIED: (
        AuthorizationError,
        "copy permission denied",
        "Check the selected account's file and directory permissions.",
    ),
    copy_program.EXIT_CYCLE: (
        ValidationError,
        "copy source contains a link cycle",
        "Remove the cycle or choose another source.",
    ),
    copy_program.EXIT_TYPE: (
        ValidationError,
        "copy path has an incompatible type",
        "Use regular files and directories; check destination links.",
    ),
    copy_program.EXIT_ARCHIVE: (
        ExternalError,
        "copy archive is invalid or unsupported",
        "Check source names and retry with a supported archive.",
    ),
    copy_program.EXIT_IO: (
        ExternalError,
        "copy source read or storage operation failed",
        "Check source size consistency, available disk space and storage access.",
    ),
}
_PARTIAL = "The destination may contain partial changes."


def _copy_failure(category: int, *, partial: bool = True) -> AgentworksError:
    error_type, message, hint = _FAILURES[category]
    return error_type(message, hint=f"{hint} {_PARTIAL}" if partial else hint)


def _download_source(remote: str, *, recursive: bool) -> tuple[str, bool]:
    """Derive placement and directory intent from a caller's literal POSIX guest operand."""
    spelling = remote.rstrip("/")
    if spelling == "~":
        raise ValidationError(
            "download source requires an explicit home path",
            hint="Use ~/. for home contents or an explicit named home path.",
        )
    name = posixpath.basename(spelling)
    root = "." if name in ("", ".", "..") else name
    require_directory = remote.endswith("/") or root == "."
    if require_directory and not recursive:
        raise _copy_failure(copy_program.EXIT_RECURSIVE, partial=False)
    return root, require_directory


def check_local_copy(operands: CopyOperands, *, recursive: bool) -> None:
    """Check caller-supplied upload roots or download parents before preparation, without walking them."""
    if not operands.upload:
        _download_source(operands.remote, recursive=recursive)
    try:
        if operands.upload:
            copy_program.source_metadata(operands.local, recursive)
        else:
            parent = os.stat(os.path.dirname(operands.local) or os.curdir)
            if not stat.S_ISDIR(parent.st_mode):
                raise copy_program.CopyError("destination parent is not a directory", copy_program.EXIT_TYPE)
    except (OSError, ValueError) as error:
        raise _copy_failure(copy_program.failure_category(error), partial=False) from None


def copy_paths(access: VMAccess, operands: CopyOperands, *, recursive: bool, cwd: str | None) -> int:
    """Stream file data with per-entry identity metadata and private local staging."""
    expected_root, require_directory = (
        (None, False) if operands.upload else _download_source(operands.remote, recursive=recursive)
    )
    cancellation.checkpoint()
    source = Path(copy_program.__file__).read_text(encoding="utf-8")
    try:
        with termination_as_interrupt(), tempfile.TemporaryDirectory(prefix="agw-scp-") as temporary:
            archive = Path(temporary) / "copy.tar.gz"
            args = ("receive" if operands.upload else "pack", operands.remote, "1" if recursive else "0")
            if operands.upload:
                staging = Path(temporary).stat()
                with archive.open("wb") as output:
                    copy_program.pack(
                        operands.local, output, recursive, excluded_directory=(staging.st_dev, staging.st_ino)
                    )
                access.run(PythonProgram(source, args, cwd=cwd, stdin=FromFile(archive), log_streams=False), check=True)
            else:
                access.run(PythonProgram(source, args, cwd=cwd, log_streams=False), stdout=ToFile(archive), check=True)
                cancellation.checkpoint()
                with archive.open("rb") as content:
                    copy_program.receive(
                        operands.local,
                        content,
                        recursive,
                        expected_root=expected_root,
                        require_directory=require_directory,
                    )
    except CommandFailed as error:
        if error.status in _FAILURES:
            raise _copy_failure(error.status) from None
        error.add_hint(_PARTIAL)
        raise
    except AgentworksError as error:
        error.add_hint(_PARTIAL)
        raise
    except (OSError, ValueError, EOFError, tarfile.TarError, zlib.error) as error:
        raise _copy_failure(copy_program.failure_category(error)) from None
    return 0
