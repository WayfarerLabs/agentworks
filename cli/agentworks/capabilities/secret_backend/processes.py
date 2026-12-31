"""Private byte-pipe subprocess lifetime shared by secret backends.

No diagnostic output is emitted here; callers classify failures and validate results.
"""

from __future__ import annotations

import os
import subprocess
import sys


def run_private_process(
    command: list[str], *, timeout: float, input: bytes | None = None
) -> subprocess.CompletedProcess[bytes]:
    """Own the private child; process creation itself may not be interruptible."""
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=os.name == "posix",
        creationflags=creationflags,
    ) as process:
        try:
            stdout, stderr = process.communicate(input=input, timeout=timeout)
            return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        except BaseException:
            # Explicit wait reaps the killed child before KeyboardInterrupt escapes.
            process.kill()
            process.wait()
            raise
