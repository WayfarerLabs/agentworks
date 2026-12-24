"""Whether a holder record's process is still running, on this platform and through Windows' calls."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any

import pytest

from agentworks.native_locks._os import process_alive, windows_process_alive

from ._lock_support import exited_pid

pytestmark = pytest.mark.windows


def test_a_running_process_is_alive() -> None:
    process = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
    try:
        assert process_alive(os.getpid())
        assert process_alive(process.pid)
    finally:
        process.kill()
        process.wait(timeout=15)


def test_an_exited_process_is_not_alive() -> None:
    assert not process_alive(exited_pid())


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs a POSIX user that may not signal PID 1")
def test_a_process_this_user_may_not_signal_is_alive() -> None:
    # PID 1 (init or launchd) refuses signals from an unprivileged user.
    assert process_alive(1)


@pytest.mark.skipif(sys.platform == "win32", reason="os.kill takes a C int on POSIX")
def test_a_process_id_no_process_can_have_is_gone() -> None:
    assert not process_alive(2**40)


# -- Windows' calls, behind a stand-in kernel32 -----------------------------

_ERROR_ACCESS_DENIED = 5
_ERROR_INVALID_PARAMETER = 87
_STILL_ACTIVE = 259


@dataclass
class _Kernel32:
    """The three kernel32 calls the check makes: a process handle or 0, its exit status, and the handle's close."""

    handle: int
    status: int | None
    closed: list[int] = field(default_factory=list)

    def OpenProcess(self, access: int, inherit: bool, pid: int) -> int:  # noqa: N802  # kernel32's name.
        assert (access, inherit) == (0x1000, False)
        return self.handle

    def GetExitCodeProcess(self, handle: int, status: Any) -> int:  # noqa: N802  # kernel32's name.
        assert handle == self.handle
        if self.status is None:
            return 0
        status._obj.value = self.status
        return 1

    def CloseHandle(self, handle: int) -> int:  # noqa: N802  # kernel32's name.
        self.closed.append(handle)
        return 1


@pytest.mark.parametrize(
    ("status", "alive"),
    [(_STILL_ACTIVE, True), (0, False), (1, False), (None, True)],
    ids=["running", "exited", "failed", "status-unreadable"],
)
def test_windows_reads_an_open_process_by_its_exit_status(status: int | None, alive: bool) -> None:
    kernel32 = _Kernel32(handle=44, status=status)
    assert windows_process_alive(kernel32, lambda: 0, 1234) is alive
    assert kernel32.closed == [44]


@pytest.mark.parametrize(
    ("error", "alive"),
    [(_ERROR_ACCESS_DENIED, True), (_ERROR_INVALID_PARAMETER, False)],
    ids=["another-users-process", "no-such-process"],
)
def test_windows_reads_a_refused_handle_by_its_error(error: int, alive: bool) -> None:
    kernel32 = _Kernel32(handle=0, status=None)
    assert windows_process_alive(kernel32, lambda: error, 1234) is alive
    assert kernel32.closed == []
