"""Where a Lima site's ``limactl`` runs: this machine, or the site's placement host over SSH.

:class:`LimaHost` runs ``limactl`` commands, the VM's root channel
(``limactl shell <instance> sudo -n /bin/bash -s``), its native shell and, on a placement host,
the detached create that must survive the workstation's connection. A remote
command runs under the host user's login shell (``$SHELL -lc``), which is
what puts Homebrew's ``limactl`` on its ``PATH``, through the host policy
argv, so the operator's SSH configuration for the host applies. A remote
command's timeout or deadline also gets the operator's network-latency
allowance (:mod:`agentworks.network_latency`); a local one crosses no network.
"""

from __future__ import annotations

import contextlib
import posixpath
import re
import shlex
import subprocess
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, overload

import agentworks.execution as execution
from agentworks import network_latency, output
from agentworks.errors import ExternalError, ValidationError
from agentworks.execution import root_script, ssh_process

if TYPE_CHECKING:
    from agentworks.execution.root_script import RawRun

_DETACHED_POLL_SECONDS = 3
_DETACHED_QUIET_SECONDS = 300
_DETACHED_READ_ATTEMPTS = 6
_DETACHED_READ_RETRY_SECONDS = 5
# The random part of a detached run's private directory name, as mktemp fills it.
_DETACHED_RANDOM_LENGTH = 10
# ssh's own status for a connection that failed. A remote command's 255 is indistinguishable,
# and none of the detached checks below exits 255 by itself.
_SSH_CONNECTION_FAILED = 255

# Writes the PID, runs the command, then writes its status. The brace group
# makes the redirection capture all of a compound command's output. The
# wrapper is started as its own process group's leader (_launch_wrapper), so
# its PID is also the group a kill signals, reaching the command it started.
_WRAPPER_TEMPLATE = """\
#!/bin/bash
echo $$ > {pid_file}
{{ {command} ; }} > {output_file} 2>&1
echo $? > {status_file}
"""


# Writes stdin to "$2" through a private temporary file in its directory "$1".
# ">|" because bash as /bin/sh (macOS) imports an exported SHELLOPTS, so a
# login shell's noclobber can reach it, and mktemp has already created "$tmp".
# "[ ! -d ]", which follows a link, because mv would move the file into a
# directory at "$2", and BSD mv has no -T to refuse that.
_UPLOAD_SCRIPT = (
    'tmp=$(mktemp "$1/.agw-upload.XXXXXX") && '
    '{ cat >| "$tmp" && [ ! -d "$2" ] && mv -f "$tmp" "$2" || { rm -f "$tmp"; false; }; }'
)


class LimaCommandFailed(ExternalError):
    """A ``limactl`` command, or the connection to the placement host that runs it, failed."""


@dataclass(frozen=True)
class DetachedResult:
    """A detached command's exit status (1 when it could not be read) and its whole output."""

    exit_code: int
    output: str


@dataclass(frozen=True)
class _Completed:
    returncode: int
    stdout: str
    stderr: str


class LimaHost:
    """``limactl`` here (``host`` is ``None``) or on ``host``, the operator's SSH name for it."""

    def __init__(self, host: str | None) -> None:
        self.host = host

    @property
    def is_remote(self) -> bool:
        return self.host is not None

    def run(self, command: str, *, input: str | None = None, check: bool = True, timeout: float | None = None) -> str:
        """Run ``command`` once and return its stdout.

        A command given ``input`` exposes neither stream, in its result or
        its error, because an arbitrary program can reflect its input. A
        non-zero status raises :class:`LimaCommandFailed` under ``check``,
        and a timeout always does.
        """
        completed = self._execute(command, input=input, timeout=timeout)
        if check and completed.returncode != 0:
            where = f" on '{self.host}'" if self.is_remote else ""
            if input is not None:
                raise LimaCommandFailed(f"limactl stdin command failed{where} (exit {completed.returncode}): {command}")
            raise LimaCommandFailed(
                f"limactl command failed{where} (exit {completed.returncode}): {command}\n"
                f"stderr: {completed.stderr.strip()}"
            )
        return "" if input is not None else completed.stdout

    def run_as_root(self, instance: str, script: bytes, deadline: float) -> RawRun:
        """The VM's root channel: ``limactl shell <instance> sudo -n /bin/bash -s`` with ``script`` on stdin."""
        return root_script.run_process(
            self._argv(f"limactl shell {shlex.quote(instance)} sudo -n /bin/bash -s"), script, self._remote(deadline)
        )

    def shell(self, instance: str) -> int:
        """An interactive ``limactl shell <instance>`` on the operator's terminal; returns its exit status.

        Remotely the host connection asks for a terminal (``ssh -t``) and runs
        ``limactl`` under the host user's login shell, as every remote command
        does. On a Windows console that host command is led by a NUL
        (``ssh_process.nul_first_on_a_windows_console``).
        """
        command = f"limactl shell {shlex.quote(instance)}"
        return ssh_process.run_terminal(self._argv(command, mode=ssh_process.ArgvMode.TERMINAL))

    def upload(self, path: str, content: str) -> None:
        """Write ``content`` to ``path``, mode 0600, through stdin, never an argument.

        The content goes to a file ``mktemp`` creates beside ``path``, which
        passes mode 0600 to the create itself, so neither the umask nor a POSIX
        default ACL on the directory can widen it, and is then renamed over
        ``path``. The rename replaces a symlink at ``path`` rather than
        following it, and in a sticky directory such as ``/var/tmp`` is refused
        over a file another user owns. A directory at ``path``, or a symlink to
        one, is refused. The temporary file is removed if the write or the
        rename fails or is refused. Inherited macOS ACL entries are not masked
        by mode bits, so they still apply. The script runs under an explicit
        ``/bin/sh``, with the paths as its arguments, so beyond the
        ``$SHELL -lc`` layer every host command goes through, which needs a
        Bourne-family shell or fish, it does not depend on the login shell's
        syntax.
        """
        self.run(shlex.join(["/bin/sh", "-c", _UPLOAD_SCRIPT, "sh", posixpath.dirname(path), path]), input=content)

    # -- Detached commands, for work that must outlive the connection --------------------

    def run_detached(self, command: str, *, prefix: str, timeout: int) -> DetachedResult:
        """Run ``command`` under ``nohup`` on the placement host and poll it to completion.

        Its ``.sh``, ``.out``, ``.pid`` and ``.status`` files live in a
        directory of their own, ``prefix`` and a random suffix, that
        ``mktemp -d`` creates private to the host user, so no other account
        can plant or read them and no earlier run's files are ever consumed.
        At ``timeout`` seconds the command is killed and the result is exit 1
        with the output so far. The directory is removed at the end. A host
        that does not answer the launch, or never answers for the status,
        raises :class:`LimaCommandFailed` saying so rather than reporting an
        exit status nothing read; the directory is then the caller's to
        remove (:meth:`kill_detached` with the same ``prefix``).
        """
        directory = self._private_directory(prefix)
        files = _DetachedFiles(f"{directory}/run")
        self.upload(files.wrapper, _WRAPPER_TEMPLATE.format(command=command, **files.template_fields()))
        if self._returncode(_launch_wrapper(files)) == _SSH_CONNECTION_FAILED:
            raise LimaCommandFailed(f"the placement host '{self.host}' did not answer when starting: {command}")
        time.sleep(0.5)
        self._poll_until_done(files, timeout=self._remote(timeout))
        captured = self._read_with_retries(f"cat {files.output} 2>/dev/null")
        if captured is None:
            output.warn("unable to retrieve the detached command's output after repeated connection failures")
        status = self._read_with_retries(f"cat {files.status} 2>/dev/null")
        if status is None:
            raise LimaCommandFailed(
                f"the placement host '{self.host}' stopped answering, so the outcome is unknown: {command}"
            )
        try:
            exit_code = int(status.strip())
        except ValueError:
            exit_code = 1
        with contextlib.suppress(LimaCommandFailed):
            self._returncode(_remove_directory(directory))
        return DetachedResult(exit_code=exit_code, output=captured or "")

    def kill_detached(self, prefix: str) -> None:
        """Stop every command a :meth:`run_detached` with ``prefix`` started, then remove its directory.

        Each run's directory is found by its name and kept only when it is a
        directory the host user owns, which no other account can create in
        a sticky ``/var/tmp``. A no-op when none is left, and a warning when
        the listing itself fails, since a run it could not find keeps going
        alongside the caller's next step. Best-effort, so a caller unwinding
        from an earlier failure keeps that failure:
        ``nohup`` exists precisely so the command survives this process, so
        an interrupted caller must stop it before undoing what it built.
        The PID file may be days old by the time a later delete calls this,
        so the PID is killed only while it is still that run's wrapper.
        """
        parent, name = prefix.rsplit("/", 1)
        listing = self._ask(
            f'find {shlex.quote(parent)} -maxdepth 1 -type d -name {shlex.quote(name + ".*")} -user "$(id -u)" -print'
        )
        if listing is None or listing.returncode != 0:
            output.warn(
                f"could not list the detached runs '{prefix}.*' on the placement host '{self.host}', "
                "so any still running there were not stopped"
            )
            return
        for directory in listing.stdout.splitlines():
            if not _is_private_directory(directory, prefix):
                continue
            files = _DetachedFiles(f"{directory}/run")
            try:
                with contextlib.suppress(LimaCommandFailed):
                    self._returncode(_kill_wrapper(files))
            finally:
                with contextlib.suppress(Exception):
                    self._returncode(_remove_directory(directory))

    def _private_directory(self, prefix: str) -> str:
        """Create ``prefix`` plus a random suffix as a directory only the host user can enter."""
        directory = self.run(
            f"umask 077 && mktemp -d {shlex.quote(prefix + '.' + 'X' * _DETACHED_RANDOM_LENGTH)}"
        ).strip()
        if not _is_private_directory(directory, prefix):
            raise LimaCommandFailed(f"the placement host '{self.host}' returned an invalid temporary directory")
        return directory

    def _poll_until_done(self, files: _DetachedFiles, *, timeout: float) -> None:
        """Wait for the status file, warning on a long silence and killing the command at ``timeout``."""
        started = last_output = time.monotonic()
        size = 0
        warned_quiet = warned_unanswered = False

        def ask(command: str) -> _Completed | None:
            nonlocal warned_unanswered
            answer = self._ask(command)
            if answer is None and not warned_unanswered:
                output.warn(f"the placement host '{self.host}' is not answering; still polling")
                warned_unanswered = True
            return answer

        while True:
            time.sleep(_DETACHED_POLL_SECONDS)
            if time.monotonic() - started > timeout:
                output.warn(f"the detached command timed out after {timeout:g}s; killing it")
                with contextlib.suppress(LimaCommandFailed):
                    self._returncode(_kill_wrapper(files))
                return
            # The host may be briefly unreachable: an unanswered check is asked again at the next
            # poll, within the timeout, while the wrapper keeps running there.
            written = ask(f"wc -c < {files.output} 2>/dev/null")
            if written is not None and written.stdout.strip().isdigit() and int(written.stdout) > size:
                size, last_output, warned_quiet = int(written.stdout), time.monotonic(), False
            finished = ask(f"test -f {files.status}")
            if finished is None:
                continue
            if finished.returncode == 0:
                return
            alive = ask(f"ps -p $(cat {files.pid}) > /dev/null 2>&1")
            if alive is None:
                continue
            if alive.returncode != 0:
                return  # gone without a status: an unexpected end
            quiet = time.monotonic() - last_output
            if quiet > _DETACHED_QUIET_SECONDS and not warned_quiet:
                output.warn(f"the detached command printed nothing for {int(quiet)}s (still running)...")
                warned_quiet = True

    def _read_with_retries(self, command: str) -> str | None:
        """``command``'s stdout, asked up to six times while the host does not answer; ``None`` if it never does."""
        for _ in range(_DETACHED_READ_ATTEMPTS):
            answer = self._ask(command)
            if answer is not None:
                return answer.stdout
            time.sleep(_DETACHED_READ_RETRY_SECONDS)
        return None

    def _ask(self, command: str) -> _Completed | None:
        """``command``'s result, or ``None`` when the host did not answer: ssh's 255.

        Any output is ignored, so a login banner cannot make a dropped
        connection read as an answer.
        """
        completed = self._execute(command, input=None, timeout=None)
        if completed.returncode == _SSH_CONNECTION_FAILED:
            return None
        return completed

    # -- Processes ---------------------------------------------------------------------

    def _returncode(self, command: str) -> int:
        return self._execute(command, input=None, timeout=None).returncode

    def _argv(
        self,
        command: str,
        *,
        mode: Literal[ssh_process.ArgvMode.PIPE, ssh_process.ArgvMode.TERMINAL] = ssh_process.ArgvMode.PIPE,
    ) -> list[str]:
        if self.host is None:
            return shlex.split(command)
        remote = f"$SHELL -lc {shlex.quote(command)}"
        if mode is ssh_process.ArgvMode.TERMINAL:
            remote = ssh_process.nul_first_on_a_windows_console(remote)
        return ssh_process.build_host_argv(execution.resolve_ssh(), self.host, mode, remote)

    @overload
    def _remote(self, seconds: float) -> float: ...
    @overload
    def _remote(self, seconds: None) -> None: ...
    def _remote(self, seconds: float | None) -> float | None:
        """``seconds`` with the network-latency allowance when the host is remote, else as it is."""
        return network_latency.with_allowance(seconds) if self.is_remote else seconds

    def _execute(self, command: str, *, input: str | None, timeout: float | None) -> _Completed:
        """Run ``command`` once, here or on the host; the one place this module starts a process.

        A local command with no input inherits stdin, as ``limactl`` always
        has; a remote one reads the null device, so ssh never takes the
        operator's terminal input. ``input`` is encoded before anything
        starts, so a payload that cannot be sent starts nothing.
        """
        timeout = self._remote(timeout)
        payload = _stdin_bytes(input)
        if input is not None:
            stdin: int | None = subprocess.PIPE
        else:
            stdin = subprocess.DEVNULL if self.is_remote else None
        process = ssh_process.spawn(self._argv(command), stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            stdout, stderr = process.communicate(payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            where = f" on '{self.host}'" if self.is_remote else ""
            raise LimaCommandFailed(f"limactl command timed out{where} after {timeout:g}s: {command}") from None
        except BaseException:
            process.kill()
            process.wait()
            raise
        return _Completed(process.returncode, _decode_stream(stdout), _decode_stream(stderr))


def _stdin_bytes(input_text: str | None) -> bytes | None:
    """``input_text`` for a byte-mode stdin pipe, or ``None`` for no input.

    Text mode rewrites every LF to ``os.linesep`` on the way in, so on Windows
    a line-oriented payload would reach the child with a CR on every line;
    bytes are the only cure, since ``subprocess.Popen`` takes no ``newline``.
    ``surrogateescape`` sends a value that arrived as raw OS bytes back out as
    those bytes. A payload that still cannot be encoded raises a value-free
    ``ValidationError``: ``UnicodeEncodeError`` carries the whole string,
    which may be a secret.
    """
    if input_text is None:
        return None
    try:
        return input_text.encode("utf-8", errors="surrogateescape")
    except UnicodeEncodeError:
        pass
    # Raised clear of the except block on purpose: ``from None`` would still
    # leave the original exception, payload and all, on ``__context__``.
    raise ValidationError("stdin payload is not encodable as UTF-8")


def _decode_stream(raw: bytes) -> str:
    """One captured stream as text, decoded as ``text=True, encoding="utf-8", errors="replace"`` would.

    CRLF and lone CR fold to LF, as text mode's universal newlines did, so a
    caller comparing ``limactl``'s output reads the same text on every
    workstation.
    """
    return raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")


def _is_private_directory(directory: str, prefix: str) -> bool:
    """Whether ``directory`` has the name :meth:`LimaHost._private_directory` gives a run under ``prefix``."""
    return re.fullmatch(rf"{re.escape(prefix)}\.[A-Za-z0-9]{{{_DETACHED_RANDOM_LENGTH}}}", directory) is not None


def _remove_directory(directory: str) -> str:
    """The command that removes a detached run's directory and everything in it."""
    return f"rm -rf -- {shlex.quote(directory)}"


def _wrapper_invocation(files: _DetachedFiles) -> str:
    """The wrapper's whole command line once ``nohup`` has exec'd it, which :func:`_kill_wrapper` matches exactly."""
    return f"/bin/bash {files.wrapper}"


def _launch_wrapper(files: _DetachedFiles) -> str:
    """The command that starts ``files.wrapper`` under ``nohup``, in the background, as a process group leader.

    ``set -m`` turns on bash's job control, which gives each background job
    its own process group even with no terminal; ``nohup`` execs the
    wrapper, so the wrapper's PID is that group's ID. An explicit
    ``/bin/bash`` keeps this independent of the host user's login shell.
    """
    return shlex.join(["/bin/bash", "-c", f"set -m; nohup {_wrapper_invocation(files)} </dev/null >/dev/null 2>&1 &"])


def _kill_wrapper(files: _DetachedFiles) -> str:
    """The command that kills the wrapper the PID in ``files.pid`` names and the command it started.

    The PID file can be days old, so the PID is signalled only while its whole command line is exactly
    this run's :func:`_wrapper_invocation`; a reused PID whose arguments merely mention the wrapper's
    path (an editor or a ``tail`` of it) is left alone. While that wrapper leads its own process
    group, the group is signalled, reaching the command it started, which signalling the wrapper alone
    leaves running. A host bash that did not give the job its own group gets the wrapper alone, so
    the ``limactl`` it started keeps running on the host, and the caller's ``limactl delete`` of the
    instance then runs alongside it; nothing here stops that ``limactl``.
    ``-ww`` keeps ``ps`` from cutting the command line to ``COLUMNS``.
    """
    return (
        f"test -f {files.pid} && pid=$(cat {files.pid}) "
        f'&& test "$(ps -ww -p "$pid" -o args=)" = {shlex.quote(_wrapper_invocation(files))} '
        '&& if test "$(ps -p "$pid" -o pgid= | tr -d " ")" = "$pid"; '
        'then kill -- -"$pid"; else kill "$pid"; fi 2>/dev/null'
    )


@dataclass(frozen=True)
class _DetachedFiles:
    base_path: str

    @property
    def wrapper(self) -> str:
        return f"{self.base_path}.sh"

    @property
    def output(self) -> str:
        return f"{self.base_path}.out"

    @property
    def pid(self) -> str:
        return f"{self.base_path}.pid"

    @property
    def status(self) -> str:
        return f"{self.base_path}.status"

    def template_fields(self) -> dict[str, str]:
        return {"output_file": self.output, "pid_file": self.pid, "status_file": self.status}
