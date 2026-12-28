"""The platform calls: open a lock file, try a shared or exclusive lock without waiting, unlock, check a process.

POSIX (Linux and macOS) uses ``flock``, which locks the whole open file
description. Windows uses ``LockFileEx`` through ``ctypes``, because
``msvcrt.locking`` has no shared mode, on byte 0, the byte 0.19 locks
exclusive with ``msvcrt.locking``, so a 0.19 process and a new one refuse
each other in either order.

Within one process two opens of one file conflict like two processes on
both platforms, so a nested operation must reuse its caller's handle rather
than open the file again.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import sys
from typing import TYPE_CHECKING, Any

from ._entities import LockMode

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from typing import BinaryIO

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5


def open_lock_file(path: Path) -> BinaryIO:
    """Open ``path`` as an entity lock file, creating it with its one byte when new.

    The file is opened non-inheritable (Python's default), so no child
    process can keep its lock alive.

    Locking does not need the byte, but every release since v0.19.0 writes
    it when the file is empty, and on Windows that write fails while another
    process holds the lock, so writing it here first keeps older releases
    working. This write can be refused the same way. The open already proved
    the file writable, so a refusal is ignored and the caller's
    :func:`try_lock` decides.
    """
    lock_file = path.open("a+b", buffering=0)  # A buffered byte that was refused would raise again at close.
    try:
        if lock_file.seek(0, os.SEEK_END) == 0:
            with contextlib.suppress(PermissionError):
                lock_file.write(b"\0")
        lock_file.seek(0)
    except BaseException:
        lock_file.close()
        raise
    return lock_file


def windows_process_alive(kernel32: Any, last_error: Callable[[], int], pid: int) -> bool:
    """Whether process ``pid`` is running, through Windows' ``kernel32`` calls and its last-error reader.

    On Windows ``os.kill(pid, 0)`` sends the process a Ctrl+C rather than
    checking it, so this asks ``OpenProcess`` for a query handle and
    ``GetExitCodeProcess`` for its status instead. A process another user owns refuses the handle with
    access denied and counts as running; any other refusal means no such
    process. A process that exited with status ``STILL_ACTIVE`` reads as
    running, and so does one whose status cannot be read.
    """
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return last_error() == _ERROR_ACCESS_DENIED
    try:
        status = ctypes.c_ulong()
        return not kernel32.GetExitCodeProcess(handle, ctypes.byref(status)) or status.value == _STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


if sys.platform == "win32":
    import msvcrt
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _OVERLAPPED(ctypes.Structure):
        _fields_ = [  # noqa: RUF012  # ctypes reads the class attribute.
            ("Internal", ctypes.c_size_t),
            ("InternalHigh", ctypes.c_size_t),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    _LPOVERLAPPED = ctypes.POINTER(_OVERLAPPED)
    _kernel32.LockFileEx.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        _LPOVERLAPPED,
    )
    _kernel32.LockFileEx.restype = wintypes.BOOL
    _kernel32.UnlockFileEx.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, _LPOVERLAPPED)
    _kernel32.UnlockFileEx.restype = wintypes.BOOL
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel32.CloseHandle.restype = wintypes.BOOL

    _LOCKFILE_FAIL_IMMEDIATELY = 0x1
    _LOCKFILE_EXCLUSIVE_LOCK = 0x2
    _ERROR_LOCK_VIOLATION = 33

    def try_lock(fd: int, mode: LockMode) -> bool:
        """Lock byte 0 of ``fd`` in ``mode`` without waiting; ``False`` when another holds it."""
        flags = _LOCKFILE_FAIL_IMMEDIATELY | (_LOCKFILE_EXCLUSIVE_LOCK if mode is LockMode.EXCLUSIVE else 0)
        overlapped = _OVERLAPPED()
        if _kernel32.LockFileEx(msvcrt.get_osfhandle(fd), flags, 0, 1, 0, ctypes.byref(overlapped)):
            return True
        code = ctypes.get_last_error()
        if code == _ERROR_LOCK_VIOLATION:
            return False
        raise ctypes.WinError(code)

    def unlock(fd: int) -> None:
        """Release the byte :func:`try_lock` took. Unlock before closing: Windows frees locks left at close lazily."""
        overlapped = _OVERLAPPED()
        if not _kernel32.UnlockFileEx(msvcrt.get_osfhandle(fd), 0, 1, 0, ctypes.byref(overlapped)):
            raise ctypes.WinError(ctypes.get_last_error())

    def process_alive(pid: int) -> bool:
        """Whether process ``pid`` is running (:func:`windows_process_alive`)."""
        return windows_process_alive(_kernel32, ctypes.get_last_error, pid)

else:
    import fcntl

    def try_lock(fd: int, mode: LockMode) -> bool:
        """Lock ``fd`` in ``mode`` without waiting; ``False`` when another holds it."""
        operation = fcntl.LOCK_EX if mode is LockMode.EXCLUSIVE else fcntl.LOCK_SH
        try:
            fcntl.flock(fd, operation | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno != errno.EWOULDBLOCK:
                raise
            return False
        return True

    def unlock(fd: int) -> None:
        """Release the lock :func:`try_lock` took."""
        fcntl.flock(fd, fcntl.LOCK_UN)

    def process_alive(pid: int) -> bool:
        """Whether process ``pid`` exists: signal 0 checks without sending, and another user's process refuses it.

        A ``pid`` no process can have (one ``os.kill`` cannot take) is gone.
        Records bound their process IDs already; the catch serves direct callers.
        """
        try:
            os.kill(pid, 0)
        except (ProcessLookupError, OverflowError, ValueError):
            return False
        except PermissionError:
            return True
        return True
