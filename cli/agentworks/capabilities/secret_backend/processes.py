"""Private byte-pipe subprocess lifetime shared by secret backends.

No diagnostic output is emitted here; callers classify failures and validate results.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from contextlib import suppress

_MONOTONIC = time.monotonic


def run_private_process(
    command: list[str], *, timeout: float, input: bytes | None = None
) -> subprocess.CompletedProcess[bytes]:
    """Own the private child and reap it before propagating any exceptional exit."""
    started = _MONOTONIC()
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=os.name == "posix",
        creationflags=creationflags,
    )
    try:
        remaining = timeout - (_MONOTONIC() - started)
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, timeout)
        stdout, stderr = process.communicate(input=input, timeout=remaining)
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    except BaseException:
        # Popen's KeyboardInterrupt handling can return before waitpid has reaped
        # the killed child. Explicit wait completes ownership before cancellation.
        with suppress(Exception):
            process.kill()
        with suppress(Exception):
            process.wait()
        raise
    finally:
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                with suppress(Exception):
                    stream.close()
