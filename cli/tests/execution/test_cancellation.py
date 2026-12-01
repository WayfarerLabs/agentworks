"""Invocation cancellation refuses dispatch and drains only its owned client."""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from agentworks.errors import UserAbort
from agentworks.execution import cancellation, client, envelope, pump, ssh_process
from agentworks.execution.access import Admin, VMAccess
from agentworks.execution.client import SSHClient
from agentworks.execution.requests import Command
from agentworks.execution.results import Completed, Result, Unknown
from tests.conftest import seed_vm_trust

pytestmark = pytest.mark.windows


def access(tmp_path: Path, *, log=None) -> VMAccess:
    return VMAccess(
        vm_name="box", host="100.64.0.1", user="admin", identity=Admin(), identity_file=tmp_path / "key", log=log
    )


def test_bindings_restore_and_shield_only_the_current_flow() -> None:
    stopped, other = Event(), Event()
    stopped.set()
    assert not cancellation.requested()
    with cancellation.bind(stopped):
        with pytest.raises(UserAbort):
            cancellation.checkpoint()
        with cancellation.shield():
            cancellation.checkpoint()
        assert cancellation.requested()
        with cancellation.bind(other):
            cancellation.checkpoint()
        assert cancellation.requested()
    cancellation.checkpoint()


def test_canceled_flow_refuses_before_client_resolution(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def forbidden() -> SSHClient:
        raise AssertionError("client resolution must not run")

    monkeypatch.setattr(client, "resolve_ssh", forbidden)
    event = Event()
    event.set()
    with cancellation.bind(event), pytest.raises(UserAbort):
        access(tmp_path).run(Command(("true",)))
    assert not cancellation.requested()


def test_cancel_during_preparation_refuses_spawn(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seed_vm_trust("box")
    event = Event()
    monkeypatch.setattr(client, "resolve_ssh", lambda: SSHClient("ssh", (9, 2)))

    def argv(*args, **kwargs) -> list[str]:
        event.set()
        return ["must-not-spawn"]

    def forbidden(*args, **kwargs):
        raise AssertionError("a canceled request must not spawn")

    monkeypatch.setattr(ssh_process, "build_argv", argv)
    monkeypatch.setattr(ssh_process, "spawn", forbidden)
    with cancellation.bind(event), pytest.raises(UserAbort):
        access(tmp_path).run(Command(("true",)))


def test_cancel_active_io_logs_uncertainty_and_reaps_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seed_vm_trust("box")
    event, delivered = Event(), Event()
    children: list[subprocess.Popen[bytes]] = []
    logs: list[Result] = []
    monkeypatch.setattr(client, "resolve_ssh", lambda: SSHClient("ssh", (9, 2)))
    original_message, original_spawn = envelope.message, ssh_process.spawn
    nonces: list[str] = []

    def message(request, *, nonce, **kwargs):
        nonces.append(nonce)
        return original_message(request, nonce=nonce, **kwargs)

    def argv(*args, **kwargs) -> list[str]:
        start = b"\x1e" + nonces[-1].encode("ascii") + b" start\n"
        program = (
            "import sys,time\n"
            # Exercise Windows text translation on every controller; protocol
            # frames and payload bytes must bypass the text wrappers.
            "sys.stdout.reconfigure(newline='\\r\\n'); sys.stderr.reconfigure(newline='\\r\\n')\n"
            f"sys.stdout.buffer.write({start!r}); sys.stdout.buffer.flush()\n"
            f"sys.stderr.buffer.write({start!r}); sys.stderr.buffer.flush()\n"
            "sys.stdout.buffer.write(b'ready'); sys.stdout.buffer.flush(); time.sleep(30)\n"
        )
        return [getattr(sys, "_base_executable", sys.executable), "-c", program]

    def spawn(*args, **kwargs):
        child = original_spawn(*args, **kwargs)
        children.append(child)
        return child

    original_capture = pump.Capture.__call__

    def capture(self, payload):
        result = original_capture(self, payload)
        if b"ready" in self.data:
            delivered.set()
        return result

    monkeypatch.setattr(envelope, "message", message)
    monkeypatch.setattr(ssh_process, "build_argv", argv)
    monkeypatch.setattr(ssh_process, "spawn", spawn)
    monkeypatch.setattr(pump.Capture, "__call__", capture)
    monkeypatch.setattr(pump, "_REAP_SECONDS", 10)

    def run() -> None:
        with cancellation.bind(event):
            access(tmp_path, log=lambda request, result: logs.append(result)).run(Command(("true",)))

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(run)
        try:
            received = delivered.wait(10)
        finally:
            event.set()
        with pytest.raises(UserAbort):
            future.result(timeout=10)
    assert received
    assert len(logs) == 1 and isinstance(logs[0].completion, Unknown)
    assert len(children) == 1 and children[0].returncode is not None
    assert all(pipe is None or pipe.closed for pipe in (children[0].stdin, children[0].stdout, children[0].stderr))
    assert not cancellation.requested()


def test_completed_evidence_survives_a_late_cancellation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    event = Event()

    def execute(*args, **kwargs) -> Result:
        event.set()
        return Result(Completed(0))

    monkeypatch.setattr(VMAccess, "_execute", execute)
    with cancellation.bind(event):
        assert access(tmp_path).run(Command(("true",))).completion == Completed(0)
