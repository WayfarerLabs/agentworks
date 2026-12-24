"""Build the ssh client's argv and start the client.

This is the only module that spawns ``ssh``. It holds the VM policy, stage 0
(the constant command line every request starts with), the client log and
:func:`spawn`, the one place a client process is started. The pump that drives
a client through pipes is in ``pump.py``.
"""

from __future__ import annotations

import contextlib
import enum
import math
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from ipaddress import IPv6Address
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from agentworks import network_latency
from agentworks.errors import ConnectivityError, ValidationError
from agentworks.execution import trust
from agentworks.execution.client import install_guidance
from agentworks.execution.envelope import classify
from agentworks.execution.errors import ClientUnsupported
from agentworks.execution.results import Completion, Result, Unknown
from agentworks.programs import resolve_program

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from agentworks.execution.client import SSHClient
    from agentworks.execution.pump import PipeSession, StopReason
    from agentworks.execution.requests import Forward
    from agentworks.execution.trust import TrustBinding

# Stage 0, the program every request's connection starts with. `f` is stdin, or
# the connected socket on the handover form (`a` is the socket path); `r(n)`
# reads exactly n bytes with os.read, so stdin is left at the next byte and no
# buffered reader touches it; `g` is the launcher source, which exec then runs.
# End of file raises, so any short or empty input is a traceback and exit 1
# before a marker. The program has no single quote (which would end the account
# shell's quoting), no `!` (csh expands it even inside single quotes), no double
# quote, no backslash and no newline, so Windows argument quoting has nothing
# to escape.
STAGE0_PROGRAM = (
    "import os,sys,socket as S;a=sys.argv[1:];s=a and S.socket(1);a and s.connect(a[0]);"
    "f=a and s.fileno()or 0;r=lambda n:n and(lambda c:c+r(n-len(c)))(os.read(f,n)or 1/0)or bytes();"
    "exec(g:=r(int(r(10))))"
)
DEFAULT_PYTHON = "/usr/bin/python3"

CONNECT_TIMEOUT_SECONDS = 30
SERVER_ALIVE_INTERVAL_SECONDS = 15
SERVER_ALIVE_COUNT_MAX = 4

CLIENT_LOG_TAIL_LINES = 20
CLIENT_LOG_READ_BYTES = 65_536
HOST_KEY_FAILURE = "Host key verification failed"
# What the client logs when the server refused every key it offered, whatever follows the
# parenthesis (a server that also allows other methods lists them there).
AUTH_FAILURE = "Permission denied (publickey"
# What the client logs when the address answered and nothing listens on the port: ssh's
# "connect to host H port P: Connection refused", from the operating system's own text.
CONNECTION_REFUSED = "Connection refused"

_HOST = re.compile(r"[A-Za-z0-9_:][A-Za-z0-9_.:-]*")
_USER = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\$?")


def connect_timeout() -> int:
    """ssh's ``ConnectTimeout``: :data:`CONNECT_TIMEOUT_SECONDS` plus the network-latency allowance.

    Rounded up, since ssh takes whole seconds. The keepalives stay as they
    are: they detect a dead connection, which a slow link is not.
    """
    return math.ceil(network_latency.with_allowance(CONNECT_TIMEOUT_SECONDS))


def stage0_command(handover_socket: str | None = None, *, python: str = DEFAULT_PYTHON, elevated: bool = False) -> str:
    """The remote command: ``python3 -I -S -c '<stage 0>'``, plus the socket path for a handover.

    ``-I`` ignores Python's environment variables and the user site directory,
    and ``-S`` skips site packages, so no Python startup applies. ``elevated``
    puts ``sudo -n`` in front, so the whole operation runs as root; the
    launcher rebuilds the payload's environment from root's passwd entry, so
    nothing has to survive ``sudo``'s ``env_reset``. Only a pipe request
    elevates: the attach path never passes it.
    """
    command = f"{python} -I -S -c '{STAGE0_PROGRAM}'"
    if elevated:
        command = f"sudo -n {command}"
    return command if handover_socket is None else f"{command} {handover_socket}"


_NUL_FIRST = "printf '\\000'; "


def nul_first_on_a_windows_console(command: str) -> str:
    """The remote command of an interactive ``ssh -t``, led by a NUL byte when that matters.

    Win32-OpenSSH searches its first raw-mode console write for ``ESC[2J`` and,
    when it is there, first moves the console so the cursor is at the top of
    the visible window:
    https://github.com/PowerShell/openssh-portable/blob/v9.5.0.0/contrib/win32/win32compat/tnnet.c#L75-L83
    Under ConPTY that move deletes the lines above the cursor, which never
    reach scrollback, and a full-screen program's first frame (tmux attaching,
    a ``clear`` in a startup file) carries ``ESC[2J``. The search is a
    ``strstr``, so a leading NUL ends it at the first byte; the write itself
    passes every byte on. Terminals discard the NUL: conhost and Windows Terminal
    (https://github.com/microsoft/terminal/blob/v1.25.3131.0/src/terminal/parser/OutputStateMachineEngine.cpp#L98-L102)
    and tmux (https://github.com/tmux/tmux/blob/3.8/input.c#L1320-L1321).

    Only a raw-mode console write makes the search, so the NUL is added only on
    Windows with stdin and stdout both on the terminal. Without a terminal on
    stdin the client allocates no pty and stays out of raw mode, and its console
    write ends at the first NUL:
    https://github.com/PowerShell/openssh-portable/blob/v9.5.0.0/contrib/win32/win32compat/termio.c#L202-L210
    Without one on stdout the NUL would land in the output.

    The result is ``printf '\\000'; <command>``, so ``command`` may be any shell
    command line, compound ones included, and the result's exit status is
    ``command``'s. The account shell's startup files still run before it.
    """
    try:
        on_console = sys.platform == "win32" and sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, OSError, ValueError):  # a missing, detached or closed stream
        on_console = False
    return _NUL_FIRST + command if on_console else command


# -- Policy and argv ---------------------------------------------------------------------


@dataclass(frozen=True)
class Destination:
    """Where the client connects. Validated at the boundary the values come from: the database.

    The port is 22 except in tests, which run a local sshd; it is never operator input.
    """

    host: str
    user: str
    port: int = 22

    def __post_init__(self) -> None:
        check_host(self.host)
        check_user(self.user)


def check_host(host: str) -> None:
    """Refuse a host a :class:`Destination` refuses; shared with the managed SSH entries, which write the same rows."""
    if not _HOST.fullmatch(host):
        raise ValidationError("SSH host must be a literal DNS name or unbracketed IP address")
    if ":" in host:
        try:
            IPv6Address(host)
        except ValueError:
            raise ValidationError("SSH IPv6 host must be an unbracketed address without a scope") from None


def check_user(user: str) -> None:
    """Refuse a user a :class:`Destination` refuses; shared with the managed SSH entries."""
    if not _USER.fullmatch(user):
        raise ValidationError("SSH user must be a literal POSIX account name")


@dataclass(frozen=True)
class VMPolicy:
    """The policy for every connection to a VM: the operator's key and the VM's host-key trust."""

    identity_file: Path
    trust: TrustBinding

    def options(self) -> list[str]:
        """The ``-o`` arguments, with the trust record read now so a missing one is ``TrustMissing``.

        ``-F none`` (set by :func:`build_argv`) leaves everything else at its
        default, so this says only what the defaults do not: the explicit
        identity, publickey-only batch authentication, the trust options, and
        connect and keepalive timing.
        """
        identity = trust.literal_path(self.identity_file, "SSH identity file")
        values = [
            f"IdentityFile={trust.option_value(identity)}",
            "IdentitiesOnly=yes",
            # OpenSSH 8.5 reads CertificateFile=none as a relative file name:
            # https://github.com/openssh/openssh-portable/blob/V_8_5_P1/ssh.c#L2312-L2320
            # A child of the regular identity file cannot exist, so no certificate
            # loads, including the automatic .pub probe.
            f"CertificateFile={trust.option_value(identity + '/disabled-certificate')}",
            "BatchMode=yes",
            "PreferredAuthentications=publickey",
            "SecurityKeyProvider=none",
            f"ConnectTimeout={connect_timeout()}",
            f"ServerAliveInterval={SERVER_ALIVE_INTERVAL_SECONDS}",
            f"ServerAliveCountMax={SERVER_ALIVE_COUNT_MAX}",
        ]
        return [arg for value in values for arg in ("-o", value)] + list(trust.ssh_options(self.trust))


class ArgvMode(enum.Enum):
    """Which shape of client argv to build."""

    PIPE = enum.auto()
    TERMINAL = enum.auto()
    FORWARD = enum.auto()


def build_argv(
    client: SSHClient,
    policy: VMPolicy,
    destination: Destination,
    mode: ArgvMode,
    remote_command: str | None = None,
    forwards: Sequence[Forward] = (),
    *,
    client_log: Path | None = None,
    verbose: bool = False,
) -> list[str]:
    """The client's argument list. ``client`` is required, so no caller can launch a bare name.

    - ``PIPE``: ``-T`` (also beating an operator's ``RequestTTY force``), the
      remote command last, and ``-E`` when a client log is given.
    - ``TERMINAL``: ``-t`` and ssh's diagnostics on the operator's terminal.
      ``-tt`` would force a pty when stdin is not a terminal, which breaks
      ``echo ls | agw vm shell``.
    - ``FORWARD``: ``-N -n`` (no request, so no stdin to keep), ``-E`` or
      ``-v`` when ``verbose`` (only a forward may be verbose),
      ``ExitOnForwardFailure`` and one ``-L`` per forward.

    No ``-n`` on a request-bearing connection: it would replace the request's
    stdin with the null device.
    """
    if verbose and mode is not ArgvMode.FORWARD:
        # In a pipe mode ssh's debug lines would reach the guest's stderr after the marker.
        raise ValueError("verbose output is only for a forward")
    argv = [client.path, "-F", "none"]
    if mode is ArgvMode.PIPE:
        argv.append("-T")
    elif mode is ArgvMode.TERMINAL:
        argv.append("-t")
    else:
        argv += ["-N", "-n"]
    if mode is not ArgvMode.TERMINAL:
        if verbose:
            argv.append("-v")
        elif client_log is not None:
            argv += ["-E", str(client_log)]
    argv += policy.options()
    if mode is ArgvMode.FORWARD:
        argv += ["-o", "ExitOnForwardFailure=yes"]
        for forward in forwards:
            argv += ["-L", f"{forward.bind_address}:{forward.local_port}:localhost:{forward.remote_port}"]
    if destination.port != 22:
        argv += ["-p", str(destination.port)]
    argv += ["-l", destination.user, "--", destination.host]
    if remote_command is not None:
        argv.append(remote_command)
    return argv


def build_host_argv(
    client: SSHClient,
    host: str,
    mode: Literal[ArgvMode.PIPE, ArgvMode.TERMINAL],
    remote_command: str | None = None,
) -> list[str]:
    """The argv for a platform's own connection to its host (Remote Lima's), under the host policy.

    Unlike a VM connection it honors the operator's SSH configuration (no
    ``-F none``) and trusts the host through :data:`trust.HOST_TRUST`. It
    adds the VM policy's connect timeout and keepalives, ``BatchMode`` in
    ``PIPE`` mode only (an interactive hop may prompt), ``-T`` or ``-t``, and
    the host after ``--``. ``host`` is operator configuration, refused at its
    boundary when it holds whitespace or a control character. There is no
    identity: the host's keys come from that configuration.
    """
    values = [
        f"ConnectTimeout={connect_timeout()}",
        f"ServerAliveInterval={SERVER_ALIVE_INTERVAL_SECONDS}",
        f"ServerAliveCountMax={SERVER_ALIVE_COUNT_MAX}",
    ]
    if mode is ArgvMode.PIPE:
        values.append("BatchMode=yes")
    argv = [client.path, "-T" if mode is ArgvMode.PIPE else "-t", *trust.ssh_options(trust.HOST_TRUST)]
    argv += [arg for value in values for arg in ("-o", value)]
    argv += ["--", host]
    if remote_command is not None:
        argv.append(remote_command)
    return argv


# -- The client log -----------------------------------------------------------------------


@contextlib.contextmanager
def client_log() -> Iterator[Path]:
    """A private file for ssh's own diagnostics (``-E``), removed on every exit.

    ``mkstemp`` creates it 0600 in the system temporary directory, and the
    descriptor is closed before the spawn because a Windows unlink fails while a
    handle is open. The file never holds the remote's output.
    """
    descriptor, name = tempfile.mkstemp(prefix="agw-ssh-", suffix=".log")
    path = Path(name)
    try:
        os.close(descriptor)
        yield path
    finally:
        with contextlib.suppress(OSError):
            path.unlink()


def client_log_text(path: Path) -> str:
    """The end of the client log (its last 64 KiB), empty when unreadable.

    ssh's diagnostics are short, but ``-v`` or a long-lived forward can grow the
    file, and only its end is ever shown.
    """
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - CLIENT_LOG_READ_BYTES))
            return handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def tail_lines(text: str, count: int = CLIENT_LOG_TAIL_LINES) -> str:
    """The last ``count`` non-empty lines of ``text``, safe to show on a terminal.

    ssh quotes strings the server chose (a pre-authentication banner), so
    control characters are neutralized.
    """
    from agentworks.terminal import sanitize_terminal_output

    lines = [line for line in text.splitlines() if line.strip()]
    return sanitize_terminal_output("\n".join(lines[-count:]))


# -- Spawning, the terminal half and outcomes ------------------------------------------


def child_environment() -> dict[str, str] | None:
    """The client's environment: ``None`` (inherit) except on Windows.

    Windows OpenSSH reads two variables that describe its *parent's* handles,
    never our new pipes, so they are removed.
    https://github.com/PowerShell/openssh-portable/blob/v9.5.0.0/contrib/win32/win32compat/w32fd.c#L115-L128
    """
    if os.name != "nt":
        return None
    hidden = ("C28FC6F98A2C44ABBBD89D6A3037D0D9_POSIX_FD_STATE", "OPENSSH_STDIO_MODE")
    return {name: value for name, value in os.environ.items() if name.upper() not in hidden}


# Written out rather than read from ``subprocess``, which defines it only on
# Windows, so the flag's selection can be tested on any host.
# https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags
_CREATE_NO_WINDOW = 0x08000000


def spawn(
    argv: Sequence[str],
    *,
    stdin: int | None,
    stdout: int | None,
    stderr: int | None,
    bufsize: int = -1,
    share_console: bool = True,
) -> subprocess.Popen[bytes]:
    """Start the process, or raise a typed error naming what could not start.

    The one place a client process is started, so the environment strip, the
    program lookup and the error mapping exist once. A bare program name (local
    Lima's ``limactl``) is looked up by :func:`agentworks.programs.resolve_program`,
    never in the current directory. ``None`` for a stream inherits the
    operator's. The OpenSSH client that cannot start is
    :class:`ClientUnsupported`; any other program (a platform's ``limactl`` or
    ``wsl.exe``) is a ``ConnectivityError`` naming it.

    ``share_console=False`` is for a client that never uses the operator's
    terminal while another client does. Windows-only by design: there it starts
    the client with ``CREATE_NO_WINDOW``, off the operator's console. A parked
    client left on the console was measured to turn the terminal client's UTF-8
    into code-page glyphs (issue #889); the mechanism is not established, but
    Win32-OpenSSH opens ``CONIN$`` and ``CONOUT$`` itself whatever its stdio are.
    It also stops the console's Ctrl-C from reaching that client, which then
    ends when its remote command does, or when agw ends it. Elsewhere it changes nothing: with
    ``BatchMode=yes`` the client never opens the terminal.
    """
    console_free = not share_console and sys.platform == "win32"
    try:
        return subprocess.Popen(
            [resolve_program(argv[0]), *argv[1:]],
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            bufsize=bufsize,
            env=child_environment(),
            creationflags=_CREATE_NO_WINDOW if console_free else 0,
        )
    except OSError as error:
        reason = error.strerror or str(error)
        if _is_openssh_client(argv[0]):
            guidance = install_guidance(windows=sys.platform == "win32")
            raise ClientUnsupported(f"the OpenSSH client could not be started: {reason}\n{guidance}") from error
        program = os.path.basename(argv[0])
        raise ConnectivityError(
            f"'{program}' could not be started: {reason}",
            hint=f"Install '{program}' on this machine, or check that it is on PATH.",
        ) from error


def _is_openssh_client(program: str) -> bool:
    """Whether ``program`` is an OpenSSH client: the resolver only ever yields one named ``ssh``."""
    return os.path.basename(program).lower() in ("ssh", "ssh.exe")


def exit_status(returncode: int) -> int:
    """A process's exit status as a shell reports it: 128 plus the signal for a client killed by one."""
    return 128 - returncode if returncode < 0 else returncode


def run_terminal(argv: Sequence[str]) -> int:
    """Run ``argv`` (the client, or a platform's own shell program) on the operator's terminal; return its status."""
    process = spawn(argv, stdin=None, stdout=None, stderr=None)
    try:
        return exit_status(process.wait())
    except BaseException:
        process.kill()
        process.wait()
        raise


def outcome(session: PipeSession, stop: StopReason, log: Path) -> Result:
    """The typed outcome of a finished session: a local limit, or the markers and ssh's status.

    The result carries no stream bytes; the caller's sinks hold those.
    """
    text = client_log_text(log)
    limit = stop.limit
    if limit is not None:
        completion: Completion = Unknown(limit)
    else:
        completion = classify(
            session.stdout,
            session.stderr,
            session.exit_status,
            host_key_failed=HOST_KEY_FAILURE in text,
            auth_failed=AUTH_FAILURE in text,
            stdout_abandoned=session.stdout_abandoned,
            stderr_abandoned=session.stderr_abandoned,
        )
    return Result(completion, client_log_tail=tail_lines(text))
