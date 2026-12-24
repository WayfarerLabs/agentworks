"""The worker's lifetime ends before cancellation leaves its owning operation."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from agentworks.errors import UserAbort
from agentworks.plugins.macos_keychain import backend

pytestmark = pytest.mark.windows


@pytest.mark.parametrize("failure", [KeyboardInterrupt(), UserAbort("synthetic"), SystemExit(7), OSError("synthetic")])
@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_exception_kills_waits_and_closes_without_replacing_primary(
    monkeypatch: pytest.MonkeyPatch, failure: BaseException, cleanup_fails: bool
) -> None:
    calls = []

    class Process:
        stdin = io.BytesIO()
        stdout = io.BytesIO()
        stderr = io.BytesIO()

        def communicate(self, **kwargs):
            calls.append(("communicate", kwargs))
            raise failure

        def kill(self):
            calls.append(("kill", {}))
            if cleanup_fails:
                raise OSError("synthetic kill failure")

        def wait(self):
            calls.append(("wait", {}))
            if cleanup_fails:
                raise OSError("synthetic wait failure")

    process = Process()
    options = []

    def popen(command, **kwargs):
        options.append(kwargs)
        return process

    monkeypatch.setattr(subprocess, "Popen", popen)
    with pytest.raises(type(failure)) as caught:
        backend._execute_worker(["synthetic"], input=b"private-request", timeout=10)
    assert caught.value is failure
    assert [name for name, _ in calls] == ["communicate", "kill", "wait"]
    assert options == [
        {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "start_new_session": os.name == "posix",
        }
    ]
    assert all(stream.closed for stream in (process.stdin, process.stdout, process.stderr))


def test_launch_time_is_subtracted_from_communicate_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    class Process:
        stdin = stdout = stderr = None
        returncode = 0

        def communicate(self, *, input, timeout):
            assert input == b"request" and timeout == 2
            return b"reply", b"private-diagnostic"

    ticks = iter((0.0, 3.0))
    monkeypatch.setattr(backend, "_MONOTONIC", lambda: next(ticks))
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Process())
    result = backend._execute_worker(["synthetic"], input=b"request", timeout=5)
    assert result.stdout == b"reply" and result.returncode == 0


@pytest.mark.skipif(os.name != "posix", reason="SIGINT/waitpid regression requires POSIX process semantics")
def test_real_sigint_reaps_detached_worker_before_propagating(tmp_path: Path) -> None:
    script = tmp_path / "parent.py"
    cli_root = Path(__file__).resolve().parents[2]
    script.write_text(
        "import sys\nsys.path.insert(0, "
        + repr(str(cli_root))
        + ")\n"
        + textwrap.dedent("""
        import os, signal, subprocess, threading, time
        from pathlib import Path
        from agentworks.plugins.macos_keychain import backend
        from agentworks.plugins.macos_keychain.config import MacOSKeychainSourceConfig
        from agentworks.capabilities.secret_backend import ResolutionIntent, SecretLookupRequest
        from agentworks.plugins.macos_keychain.config import MacOSKeychainMapping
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
        backend._native_available = lambda: True
        stopped = threading.Event()
        def interrupt():
            deadline = time.monotonic() + 5
            while not pid_file.exists() and time.monotonic() < deadline:
                if stopped.wait(0.01):
                    return
            os.kill(os.getpid(), signal.SIGINT)
        timer = threading.Thread(target=interrupt)
        timer.start()
        mapping = MacOSKeychainMapping.model_validate({"service":"synthetic", "account":"synthetic"})
        request = SecretLookupRequest("token", mapping)
        caught = False
        try:
            config = MacOSKeychainSourceConfig(name="macos-keychain", timeout=10)
            client = backend._KeychainClient(config, ResolutionIntent())
            client.resolve((request,))
        except KeyboardInterrupt:
            caught = True
        finally:
            stopped.set()
            timer.join()
        try:
            assert caught and pid_file.exists() and len(children) == 1
            child = children[0]
            assert child.returncode is not None
            assert all(stream.closed for stream in (child.stdin, child.stdout, child.stderr))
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
        [sys.executable, "-I", str(script), str(tmp_path)],
        env={"HOME": str(tmp_path), "PATH": os.defpath},
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr.decode()
    assert completed.stdout == b"reaped-before-propagation\n"


def test_exhausted_launch_budget_kills_and_waits_without_communicating(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    class Process:
        stdin = stdout = stderr = None

        def communicate(self, **kwargs):
            pytest.fail("an exhausted budget must not start communication")

        def kill(self):
            calls.append("kill")

        def wait(self):
            calls.append("wait")

    ticks = iter((0.0, 6.0))
    monkeypatch.setattr(backend, "_MONOTONIC", lambda: next(ticks))
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Process())
    with pytest.raises(subprocess.TimeoutExpired):
        backend._execute_worker(["synthetic"], input=b"request", timeout=5)
    assert calls == ["kill", "wait"]
