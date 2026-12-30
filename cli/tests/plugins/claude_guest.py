"""A launch guest for Claude Code sessions that keeps its files in a test's own directories."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from typing import TYPE_CHECKING

from agentworks.artifacts.session import HOME_PROBE
from agentworks.execution.requests import Bytes, PythonProgram, Script
from agentworks.execution.results import Completed, Result
from agentworks.plugins.claude.user_file import workspace_folder_request
from tests.vm_access_support import Admin, RecordingVMAccess, guest_result, run_file_program_locally

if TYPE_CHECKING:
    from pathlib import Path

    from tests.vm_access_support import Call


def answer_as_guest(call: Call, home: Path) -> Result | None:
    """Run a program request here as an account whose home is ``home``; ``None`` for a request of another kind.

    File operations run their real program. Any other program, and the request
    for the workspace folder, runs with the request's variables over ``HOME``
    alone, as after a startup that exports nothing.
    """
    request = call.request
    if request == HOME_PROBE:
        return guest_result(stdout=str(home))
    if (result := run_file_program_locally(call)) is not None:
        return result
    if isinstance(request, PythonProgram):
        argv = [sys.executable, "-I", "-S", "-c", request.source, *request.args]
    elif isinstance(request, Script) and _asks_for_a_workspace_folder(request):
        argv = ["/bin/sh", "-c", request.source]
    else:
        return None
    completed = subprocess.run(
        argv,
        input=request.stdin.data if isinstance(request.stdin, Bytes) else b"",
        env={"PATH": os.defpath, "HOME": str(home), **request.env},
        capture_output=True,
        timeout=60,
        check=False,
    )
    return Result(Completed(completed.returncode), completed.stdout, completed.stderr)


def _asks_for_a_workspace_folder(request: Script) -> bool:
    words = shlex.split(request.source)
    return len(words) > 1 and request == workspace_folder_request(words[1])


def guest_access(home: Path) -> RecordingVMAccess:
    """The admin's access to a guest answered by :func:`answer_as_guest`."""
    access = RecordingVMAccess([], Admin())
    access.answer = lambda call: answer_as_guest(call, home)
    return access
