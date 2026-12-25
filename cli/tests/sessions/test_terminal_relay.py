"""``tmux.terminal_relay`` between two real pseudo-terminals.

Each test runs the relay's own shell line on an outer terminal the test holds
the controlling side of, as sshd or a console's tmux would. The switch to
another account needs root, so the relayed command here is a probe run by the
test's account.
"""

from __future__ import annotations

import sys

import pytest

if sys.platform != "linux":
    # Skipped before ``fcntl`` and ``termios``, which Windows lacks, are imported.
    pytest.skip("the relay runs on a Linux guest", allow_module_level=True)

import contextlib
import fcntl
import json
import os
import select
import shlex
import shutil
import signal
import struct
import subprocess
import termios
import time
from pathlib import Path
from typing import TYPE_CHECKING

from agentworks.sessions.tmux import terminal_relay

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

TIMEOUT = 20

# Records what its raw terminal gives it, then the SIGHUP that ends it.
RECORDER = """
import os, signal, sys, tty
log = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_APPEND)
signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGHUP})
tty.setraw(0)
os.write(1, b"ready")
try:
    while data := os.read(0, 1024):
        os.write(log, data)
except OSError:
    pass
signal.sigwait({signal.SIGHUP})
os.write(log, b"<hangup>")
"""


def _python(program: str, *arguments: object) -> str:
    return shlex.join([sys.executable, "-c", program, *map(str, arguments)])


def _until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + TIMEOUT
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


class Outer:
    """The relay on an outer terminal, whose controlling side the test holds.

    Unless ``signalled``, the terminal is not the relay's controlling one, so the
    kernel sends the relay no signal when it closes.
    """

    def __init__(
        self, command: str, *, size: tuple[int, int] = (24, 80), prefix: str = "", signalled: bool = True
    ) -> None:
        self.controller, terminal = os.openpty()
        self.name = os.ttyname(terminal)
        self.resize(*size)
        self.modes = termios.tcgetattr(self.controller)
        self.process = subprocess.Popen(
            ["/bin/sh", "-c", f"{prefix}exec {terminal_relay(command)}"],
            stdin=terminal,
            stdout=terminal,
            stderr=terminal,
            start_new_session=True,
            preexec_fn=(lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0)) if signalled else None,
        )
        os.close(terminal)

    def resize(self, rows: int, columns: int) -> None:
        fcntl.ioctl(self.controller, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))

    def read_until(self, done: Callable[[bytes], bool], *, typing: bytes = b"") -> bytes:
        """Everything shown until ``done``, typing meanwhile whatever the relay will take."""
        shown = b""
        deadline = time.monotonic() + TIMEOUT
        while not done(shown):
            assert time.monotonic() < deadline, f"timed out after {shown[-200:]!r}"
            readable, writable, _ = select.select([self.controller], [self.controller] if typing else [], [], 1)
            if writable:
                typing = typing[os.write(self.controller, typing[:512]) :]
            if readable:
                try:
                    shown += os.read(self.controller, 65536)
                except OSError:
                    assert done(shown), f"the terminal closed after {shown[-200:]!r}"
        return shown

    def hang_up(self) -> None:
        os.close(self.controller)
        self.controller = -1

    def wait(self) -> int:
        return self.process.wait(TIMEOUT)


@pytest.fixture
def relay() -> Iterator[Callable[..., Outer]]:
    started: list[Outer] = []

    def start(command: str, **options: object) -> Outer:
        started.append(Outer(command, **options))  # type: ignore[arg-type]
        return started[-1]

    yield start
    for outer in started:
        if outer.controller >= 0:
            outer.hang_up()
        if outer.process.poll() is None:
            outer.process.kill()
        outer.wait()


@pytest.mark.parametrize("ending", ["closed", "closed without a signal", signal.SIGHUP, signal.SIGTERM])
def test_the_end_of_the_relay_hangs_the_command_up_and_types_nothing(
    relay: Callable[..., Outer], tmp_path: Path, ending: str | signal.Signals
) -> None:
    # Repeated, since the closing terminal sometimes discards a last byte before the command reads it.
    for attempt in range(5):
        log = tmp_path / f"log{attempt}"
        outer = relay(_python(RECORDER, log), signalled=ending != "closed without a signal")
        outer.read_until(lambda shown: shown.endswith(b"ready"))
        os.write(outer.controller, b"typed")
        _until(lambda log=log: log.read_bytes() == b"typed")  # type: ignore[misc]

        if isinstance(ending, signal.Signals):
            outer.process.send_signal(ending)
            assert outer.wait() == 128 + ending
            assert termios.tcgetattr(outer.controller) == outer.modes
        else:
            outer.hang_up()
            outer.wait()

        _until(lambda log=log: log.read_bytes().endswith(b"<hangup>"))  # type: ignore[misc]
        assert log.read_bytes() == b"typed<hangup>"


def test_a_relay_whose_output_nobody_reads_still_ends_and_hangs_up(relay: Callable[..., Outer], tmp_path: Path) -> None:
    ended = tmp_path / "ended"
    program = (
        "import os, signal, sys; signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGHUP})\n"
        "try:\n"
        "    while True: os.write(1, b'z' * 4096)\n"
        "except OSError: pass\n"
        "signal.sigwait({signal.SIGHUP}); open(sys.argv[1], 'w').close()"
    )
    outer = relay(_python(program, ended))
    _until(lambda: bool(select.select([outer.controller], [], [], 0)[0]))
    time.sleep(0.5)  # the output fills every buffer up to the unread terminal

    outer.process.send_signal(signal.SIGTERM)

    assert outer.wait() == 128 + signal.SIGTERM
    _until(ended.exists)


def test_a_command_that_stopped_reading_is_still_hung_up(relay: Callable[..., Outer], tmp_path: Path) -> None:
    ended = tmp_path / "ended"
    program = (
        "import os, signal, sys, tty; signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGHUP}); tty.setraw(0);"
        "os.write(1, b'ready'); signal.sigwait({signal.SIGHUP}); open(sys.argv[1], 'w').close()"
    )
    outer = relay(_python(program, ended))
    outer.read_until(lambda shown: shown.endswith(b"ready"))
    # Type until the relay itself is stuck writing to the command's full terminal.
    os.set_blocking(outer.controller, False)
    for _ in range(4096):
        if not select.select([], [outer.controller], [], 1)[1]:
            break
        with contextlib.suppress(BlockingIOError):
            os.write(outer.controller, b"x" * 512)
    else:
        pytest.fail("the relay never stopped taking input")

    outer.hang_up()

    outer.wait()
    _until(ended.exists)


def test_bursts_cross_both_ways_whole_and_in_order(relay: Callable[..., Outer]) -> None:
    burst = b"".join(b"%07d " % number for number in range(100_000))
    program = (
        "import os, tty; tty.setraw(0); os.write(1, b'ready')\n"
        "while data := os.read(0, 65536):\n"
        "    while data: data = data[os.write(1, data):]"
    )
    outer = relay(_python(program))
    outer.read_until(lambda shown: shown == b"ready")

    assert outer.read_until(lambda shown: len(shown) >= len(burst), typing=burst) == burst


def test_typing_reaches_a_command_whose_output_nobody_reads(relay: Callable[..., Outer], tmp_path: Path) -> None:
    log = tmp_path / "log"
    flood = "head -c 1000000 /dev/zero | tr '\\0' z & "
    outer = relay(f"/bin/sh -c {shlex.quote(f'{flood} read line; echo "$line" > {log}; wait')}")
    # The flood has filled every buffer up to the unread outer terminal.
    _until(lambda: bool(select.select([outer.controller], [], [], 0)[0]))
    time.sleep(0.5)

    os.write(outer.controller, b"typed\n")

    _until(lambda: log.exists() and log.read_text() == "typed\n")
    outer.read_until(lambda shown: shown.count(b"z") == 1_000_000)
    assert outer.wait() == 0


def test_the_command_starts_at_the_terminals_size_and_follows_it(relay: Callable[..., Outer]) -> None:
    program = (
        "import os, signal; show = lambda *_: os.write(1, b'<%d %d>' % tuple(os.get_terminal_size(0)[::-1]))\n"
        "signal.signal(signal.SIGWINCH, show); show()\n"
        "while True: signal.pause()"
    )
    outer = relay(_python(program), size=(31, 97))
    assert outer.read_until(lambda shown: shown.endswith(b">")) == b"<31 97>"

    outer.resize(45, 160)

    assert outer.read_until(lambda shown: shown.endswith(b">")) == b"<45 160>"


def test_the_commands_terminal_has_the_callers_erase_key(relay: Callable[..., Outer]) -> None:
    outer = relay("stty -a", prefix="stty erase '^H'; ")

    outer.read_until(lambda shown: b"erase = ^H;" in shown)


@pytest.mark.parametrize(("script", "status"), [("exit 0", 0), ("exit 7", 7), ("kill -TERM $$", 143)])
def test_the_relay_shows_all_output_then_exits_with_the_commands_status(
    relay: Callable[..., Outer], script: str, status: int
) -> None:
    lines = b"".join(b"%d\r\n" % number for number in range(1, 1001))
    durations = []
    # Repeated, since output still on its way when the command exits is lost only some of the time.
    for _ in range(20):
        started = time.monotonic()
        outer = relay(f"/bin/sh -c {shlex.quote(f'seq 1000; {script}')}")
        assert outer.wait() == status
        durations.append(time.monotonic() - started)
        assert termios.tcgetattr(outer.controller) == outer.modes
        assert outer.read_until(lambda shown: len(shown) >= len(lines)) == lines
    # The relay saw the output end rather than giving up on it after five seconds.
    assert min(durations) < 2.5


def test_a_stray_process_on_the_commands_terminal_does_not_hold_the_relay(relay: Callable[..., Outer]) -> None:
    outer = relay("/bin/sh -c 'trap \"\" HUP; sleep 60 & exit 3'")

    assert outer.wait() == 3


def test_the_relay_goes_on_resizing_after_its_command_stops(relay: Callable[..., Outer], tmp_path: Path) -> None:
    pid = tmp_path / "pid"
    outer = relay(f"/bin/sh -c {shlex.quote(f'echo $$ > {pid}; read line; exit 4')}")
    _until(lambda: pid.exists() and pid.read_text().endswith("\n"))
    command = int(pid.read_text())
    os.kill(command, signal.SIGSTOP)
    _until(lambda: Path(f"/proc/{command}/stat").read_text().rsplit(")", 1)[1].split()[0] == "T")

    outer.resize(50, 100)

    terminal = os.open(f"/proc/{command}/fd/0", os.O_RDWR | os.O_NOCTTY)
    try:
        _until(lambda: os.get_terminal_size(terminal) == (100, 50))
    finally:
        os.close(terminal)
        os.kill(command, signal.SIGCONT)
    os.write(outer.controller, b"\r")
    assert outer.wait() == 4


def test_the_command_holds_nothing_of_the_callers_terminal(relay: Callable[..., Outer], tmp_path: Path) -> None:
    report = tmp_path / "report"
    program = (
        "import json, os, stat, sys; name = os.ttyname(0); found = os.stat(name)\n"
        "fds = {}\n"
        "for fd in os.listdir('/proc/self/fd'):\n"
        "    try: fds[fd] = os.readlink(f'/proc/self/fd/{fd}')\n"
        "    except OSError: pass\n"
        "controlling = int(open('/proc/self/stat').read().rsplit(')', 1)[1].split()[4])\n"
        "facts = dict(name=name, fds=fds, controls=controlling == found.st_rdev,\n"
        "    others=found.st_mode & stat.S_IRWXO, session=os.getsid(0) == os.getpid())\n"
        "json.dump(facts, open(sys.argv[1], 'w'))"
    )
    # The caller also leaves its terminal open on a descriptor above the standard three.
    outer = relay(_python(program, report), prefix="exec 9<>/dev/tty 8<&0; ")
    assert outer.wait() == 0

    facts = json.loads(report.read_text())
    assert facts["name"] != outer.name
    assert facts["fds"] == dict.fromkeys("012", facts["name"])
    assert facts["controls"] and facts["session"] and facts["others"] == 0


@pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux is not installed")
def test_closing_a_console_leaves_the_session_it_showed(tmp_path: Path) -> None:
    environment = {"PATH": os.environ["PATH"], "TERM": "xterm-256color", "SHELL": "/bin/sh", "HOME": str(tmp_path)}

    def tmux(server: str, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["tmux", "-f", "/dev/null", "-S", str(tmp_path / server), *arguments],
            env=environment,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
        )

    attach = f"env -u TMUX tmux -S {shlex.quote(str(tmp_path / 'member'))} attach -t =member"
    try:
        # A shell at an empty prompt, which Ctrl-D would end.
        assert tmux("member", "new-session", "-d", "-s", "member", "/bin/sh").returncode == 0
        assert tmux("console", "new-session", "-d", "-s", "console", terminal_relay(attach)).returncode == 0
        _until(lambda: tmux("member", "list-clients").stdout != "")

        tmux("console", "kill-session", "-t", "console")

        _until(lambda: tmux("member", "list-clients").stdout == "")
        time.sleep(0.5)
        assert tmux("member", "has-session", "-t", "=member").returncode == 0
    finally:
        tmux("console", "kill-server")
        tmux("member", "kill-server")
