"""Where the network-latency allowance meets a timer: each place a remote deadline starts one adds it once."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from agentworks import network_latency
from agentworks.capabilities.vm_platform.lima_host import LimaHost
from agentworks.capabilities.vm_platform.public_ssh import PublicSSH
from agentworks.execution import attach as attach_module
from agentworks.execution import client, envelope, pump, root_script, ssh_process
from agentworks.execution.access import Admin, vm_access
from agentworks.execution.client import SSHClient
from agentworks.execution.pump import StopReason
from agentworks.execution.requests import Command, LoginShell
from agentworks.execution.root_script import RawRun
from agentworks.execution.trust import TrustBinding, TrustMode
from tests.conftest import seed_vm_trust

if TYPE_CHECKING:
    from agentworks.deadline import Deadline

ALLOWANCE = 30.0


class _Stop(Exception):
    """Ends a request once its timer has been recorded."""


@pytest.fixture(autouse=True)
def _slow_link(monkeypatch: pytest.MonkeyPatch) -> None:
    network_latency.set_allowance(ALLOWANCE)
    found = SSHClient("/usr/bin/ssh", (9, 2))
    monkeypatch.setattr(client, "resolve_ssh", lambda: found)
    monkeypatch.setattr("agentworks.execution.resolve_ssh", lambda: found)


# -- Guest SSH requests (VMAccess.run, and with it every probe and observation) ------------


@pytest.mark.parametrize(("deadline", "seconds"), [(10, 10 + ALLOWANCE), (None, None)], ids=["bounded", "unbounded"])
def test_a_guest_request_waits_its_deadline_plus_the_allowance(
    deadline: float | None, seconds: float | None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seed_vm_trust("box")
    timers: list[Deadline] = []

    def session(*args: object, deadline: Deadline, **kwargs: object) -> None:
        timers.append(deadline)
        raise _Stop

    monkeypatch.setattr(pump, "PipeSession", session)
    vm = SimpleNamespace(name="box", tailscale_host="100.64.0.9", admin_username="agentworks")
    config = SimpleNamespace(operator=SimpleNamespace(ssh_private_key=tmp_path / "key"))

    with pytest.raises(_Stop):
        vm_access(vm, config, Admin()).run(Command(("true",), deadline=deadline))  # type: ignore[arg-type]

    assert [timer.seconds for timer in timers] == [seconds]


# -- The attach handover's parking connection -----------------------------------------------


def test_each_wait_on_the_parking_connection_takes_the_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    budgets: list[float | None] = []

    class Session:
        stdout = SimpleNamespace(parked=True)
        stderr = SimpleNamespace(closing="exit 0")

        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def __enter__(self) -> Session:
            return self

        def __exit__(self, *exc: object) -> None:
            pass

        def pump(self, stop: object = None, *, budget: Deadline | None = None) -> StopReason:
            assert budget is not None
            budgets.append(budget.seconds)
            return StopReason.DONE

        def close_stdin(self) -> None:
            pass

        def end(self) -> None:
            pass

    monkeypatch.setattr(attach_module, "PipeSession", Session)

    with attach_module.Parked(vm_name="box", wire=b"", nonce="n", argv=["ssh"], log=Path("log")):
        pass
    with attach_module.Parked(vm_name="box", wire=b"", nonce="n", argv=["ssh"], log=Path("log")) as parked:
        parked.collect()

    assert budgets == [
        attach_module.PARKING_WAIT_SECONDS + ALLOWANCE,
        attach_module.PARKING_SHUTDOWN_SECONDS + ALLOWANCE,
        attach_module.PARKING_WAIT_SECONDS + ALLOWANCE,
        attach_module.HANDOVER_WAIT_SECONDS + ALLOWANCE + attach_module.HANDOVER_COLLECT_MARGIN_SECONDS,
    ]


# -- A Lima placement host: remote takes the allowance, local does not ----------------------


def _record_communicate(monkeypatch: pytest.MonkeyPatch) -> list[float | None]:
    timeouts: list[float | None] = []

    class Process:
        returncode = 0

        def communicate(self, input: bytes | None = None, timeout: float | None = None) -> tuple[bytes, bytes]:
            timeouts.append(timeout)
            return b"", b""

    monkeypatch.setattr(
        "agentworks.capabilities.vm_platform.lima_host.ssh_process.spawn", lambda argv, **kwargs: Process()
    )
    return timeouts


@pytest.mark.parametrize(
    ("host", "timeout", "seconds"),
    [("me@gpu-box", 10, 10 + ALLOWANCE), (None, 10, 10), ("me@gpu-box", None, None)],
    ids=["remote", "local", "remote-unbounded"],
)
def test_a_limactl_command_on_a_remote_host_takes_the_allowance(
    host: str | None, timeout: float | None, seconds: float | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    timeouts = _record_communicate(monkeypatch)

    LimaHost(host).run("limactl list --json vm1", check=False, timeout=timeout)

    assert timeouts == [seconds]


@pytest.mark.parametrize(("host", "seconds"), [("me@gpu-box", 30 + ALLOWANCE), (None, 30)], ids=["remote", "local"])
def test_the_lima_root_channel_takes_the_allowance_only_through_a_remote_host(
    host: str | None, seconds: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    deadlines: list[float] = []

    def run_process(argv: list[str], script: bytes, deadline: float) -> RawRun:
        deadlines.append(deadline)
        return RawRun(b"", b"")

    monkeypatch.setattr(root_script, "run_process", run_process)

    LimaHost(host).run_as_root("vm1", b"true\n", 30)

    assert deadlines == [seconds]


def test_a_detached_command_on_the_placement_host_takes_the_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    host = LimaHost("me@gpu-box")
    timeouts: list[float] = []
    monkeypatch.setattr(host, "_private_directory", lambda prefix: f"{prefix}.private")
    monkeypatch.setattr(host, "upload", lambda path, content: None)
    monkeypatch.setattr(host, "_returncode", lambda command: 0)
    monkeypatch.setattr(host, "_poll_until_done", lambda files, *, timeout: timeouts.append(timeout))
    monkeypatch.setattr(host, "_read_with_retries", lambda command: "0")
    monkeypatch.setattr("agentworks.capabilities.vm_platform.lima_host.time.sleep", lambda seconds: None)

    host.run_detached("limactl start vm1", prefix="/var/tmp/agw-create-vm1", timeout=600)

    assert timeouts == [600 + ALLOWANCE]


# -- A cloud VM's root channel over its public address ---------------------------------------


def test_a_root_script_over_the_public_address_takes_the_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    deadlines: list[float] = []

    def run_process(argv: list[str], script: bytes, deadline: float) -> RawRun:
        deadlines.append(deadline)
        raise _Stop

    monkeypatch.setattr(root_script, "run_process", run_process)
    seed_vm_trust("box")
    target = PublicSSH("203.0.113.7", "agw", Path("/k"), TrustBinding(TrustMode.VM, "box"))

    with pytest.raises(_Stop):
        target.run_as_root(b"true\n", 10)

    assert deadlines == [10 + ALLOWANCE]


# -- The guest's handover wait, carried in the envelope --------------------------------------


def test_an_attach_and_a_park_send_the_guests_wait_plus_the_allowance(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seed_vm_trust("box")
    waits: list[float | None] = []

    def message(request: object, *, handover_wait: float | None = None, **kwargs: object) -> bytes:
        waits.append(handover_wait)
        raise _Stop

    monkeypatch.setattr(envelope, "message", message)
    vm = SimpleNamespace(name="box", tailscale_host="100.64.0.9", admin_username="agentworks")
    config = SimpleNamespace(operator=SimpleNamespace(ssh_private_key=tmp_path / "key"))
    access = vm_access(vm, config, Admin())  # type: ignore[arg-type]

    with pytest.raises(_Stop):
        access.attach(LoginShell())
    with pytest.raises(_Stop), access.park(LoginShell()):
        pass

    assert waits == [attach_module.HANDOVER_WAIT_SECONDS + ALLOWANCE] * 2


# -- ssh's own connect timeout -----------------------------------------------------------------


@pytest.mark.parametrize(("allowance", "seconds"), [(30.0, 60), (2.5, 33), (0.0, 30)])
def test_the_connect_timeout_takes_the_allowance_in_whole_seconds(
    allowance: float, seconds: int, tmp_path: Path
) -> None:
    network_latency.set_allowance(allowance)
    seed_vm_trust("box")
    ssh = SSHClient("/usr/bin/ssh", (9, 2))
    policy = ssh_process.VMPolicy(tmp_path / "key", TrustBinding(TrustMode.VM, "box"))
    vm_argv = ssh_process.build_argv(
        ssh, policy, ssh_process.Destination("100.64.0.9", "agw"), ssh_process.ArgvMode.PIPE
    )
    host_argv = ssh_process.build_host_argv(ssh, "me@gpu-box", ssh_process.ArgvMode.PIPE)

    for argv in (vm_argv, host_argv):
        assert f"ConnectTimeout={seconds}" in argv
        assert f"ServerAliveInterval={ssh_process.SERVER_ALIVE_INTERVAL_SECONDS}" in argv
