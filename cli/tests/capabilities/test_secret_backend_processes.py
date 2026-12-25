"""The worker's lifetime ends before cancellation leaves its owning operation."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from agentworks.capabilities.secret_backend import processes

pytestmark = pytest.mark.windows


@pytest.mark.skipif(os.name != "posix", reason="SIGINT/waitpid regression requires POSIX process semantics")
@pytest.mark.parametrize("input", [None, b"private-request"])
def test_real_sigint_reaps_detached_worker_before_propagating(tmp_path: Path, input: bytes | None) -> None:
    script = tmp_path / "parent.py"
    cli_root = Path(__file__).resolve().parents[2]
    script.write_text(
        "import sys\nsys.path.insert(0, "
        + repr(str(cli_root))
        + ")\n"
        + textwrap.dedent("""
        import os, signal, subprocess, threading, time
        from pathlib import Path
        from agentworks.capabilities.secret_backend import processes
        home = Path(sys.argv[1])
        pid_file = home / "child.pid"
        real_popen = subprocess.Popen
        children = []
        def popen(command, **kwargs):
            code = ("import os,time; from pathlib import Path; Path(" + repr(str(pid_file))
                    + ").write_text(str(os.getpid())); time.sleep(30)")
            child = real_popen([sys.executable, "-I", "-c", code], **kwargs)
            children.append(child)
            return child
        subprocess.Popen = popen
        stopped = threading.Event()
        def interrupt():
            deadline = time.monotonic() + 5
            while not pid_file.exists() and time.monotonic() < deadline:
                if stopped.wait(0.01):
                    return
            os.kill(os.getpid(), signal.SIGINT)
        timer = threading.Thread(target=interrupt)
        timer.start()
        caught = False
        try:
            payload = None if sys.argv[2] == "none" else b"private-request"
            processes.run_private_process(["synthetic"], input=payload, timeout=10)
        except KeyboardInterrupt:
            caught = True
        finally:
            stopped.set()
            timer.join()
        try:
            assert caught and pid_file.exists() and len(children) == 1
            child = children[0]
            assert child.returncode is not None
            assert all(stream is None or stream.closed for stream in (child.stdin, child.stdout, child.stderr))
            try:
                os.waitpid(child.pid, os.WNOHANG)
            except ChildProcessError:
                pass
            else:
                raise AssertionError("worker remained waitable after cancellation")
            print("reaped-before-propagation")
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait()
        """),
        encoding="utf-8",
    )
    completed = subprocess.run(
        [sys.executable, "-I", str(script), str(tmp_path), "none" if input is None else "pipe"],
        env={"HOME": str(tmp_path), "PATH": os.defpath},
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr.decode()
    assert completed.stdout == b"reaped-before-propagation\n"


@pytest.mark.parametrize("input", [None, b"private-request"])
def test_real_child_receives_only_private_input_or_eof(input: bytes | None) -> None:
    result = processes.run_private_process(
        [sys.executable, "-I", "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
        input=input,
        timeout=5,
    )
    assert result.returncode == 0 and result.stderr == b""
    assert result.stdout == (input or b"")


@pytest.mark.parametrize("input", [None, b"private-request"])
def test_real_timeout_reaps_child_and_closes_owned_pipes(monkeypatch: pytest.MonkeyPatch, input: bytes | None) -> None:
    real_popen = subprocess.Popen
    children = []

    def popen(command, **kwargs):
        assert kwargs["stdin"] == (subprocess.PIPE if input is not None else subprocess.DEVNULL)
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.PIPE
        assert kwargs["start_new_session"] is (os.name == "posix")
        assert kwargs["creationflags"] == (0x208 if os.name == "nt" else 0)
        child = real_popen(command, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", popen)
    with pytest.raises(subprocess.TimeoutExpired):
        processes.run_private_process(
            [sys.executable, "-I", "-c", "import time; time.sleep(30)"], input=input, timeout=0.5
        )
    assert len(children) == 1 and children[0].returncode is not None
    assert all(
        stream is None or stream.closed for stream in (children[0].stdin, children[0].stdout, children[0].stderr)
    )
    if os.name == "posix":
        with pytest.raises(ChildProcessError):
            os.waitpid(children[0].pid, os.WNOHANG)
