"""The pump, driven against synthetic children that speak the marker protocol.

The pump never learns what it is driving, so a Python child that writes the
guest's markers stands in for ssh here: no network, credentials or guest.
"""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
import time
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest

from agentworks.deadline import Deadline
from agentworks.execution import envelope, pump, ssh_process
from agentworks.execution.errors import ClientUnsupported
from agentworks.execution.pump import Capture, PipeSession, StopReason
from agentworks.execution.results import Completed, Unknown, UnknownReason

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.windows

NONCE = "cd" * 16
# The pump reaps a client it killed for at most 0.5 s, which a loaded host can outlast. These tests
# give the pump's own reap this bound instead: far past that, and far short of the 30 s the sleeping
# clients here would otherwise run, so a client the pump left alive still fails.
EXIT_GUARD_SECONDS = 10

PRELUDE = f"""
import os, sys, time
P = b"\\x1e" + {NONCE!r}.encode() + b" "
out, err = sys.stdout.buffer, sys.stderr.buffer
def start():
    out.write(P + b"start\\n"); out.flush(); err.write(P + b"start\\n"); err.flush()
def finish(status=0):
    out.write(P + b"end\\n"); out.flush(); err.write(P + b"exit %d\\n" % status); err.flush()
"""


@pytest.fixture(autouse=True)
def _reap_within_the_exit_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pump, "_REAP_SECONDS", EXIT_GUARD_SECONDS)


class Run:
    def __init__(self, script: str, *, stdin: bytes | None = None, seconds: float | None = 10) -> None:
        self.out, self.err = Capture(), Capture()
        self.session = PipeSession(
            [sys.executable, "-c", PRELUDE + script],
            request=b"",
            nonce=NONCE,
            stdin=None if stdin is None else io.BytesIO(stdin),
            on_stdout=self.out,
            on_stderr=self.err,
            deadline=Deadline.after(seconds),
        )

    def go(self) -> StopReason:
        with self.session as session:
            reason = session.pump()
            session.end()
        return reason

    @property
    def completion(self) -> object:
        return envelope.classify(self.session.stdout, self.session.stderr, self.session.exit_status)

    def assert_closed(self) -> None:
        process = self.session._proc  # noqa: SLF001 - the point is that nothing is left behind
        assert process is not None
        assert process.returncode is not None  # the pump reaped it
        assert all(pipe is None or pipe.closed for pipe in (process.stdin, process.stdout, process.stderr))


@pytest.mark.parametrize("status", [0, 1, 23, 255])
def test_the_guests_status_comes_from_the_markers_not_from_the_client(status: int) -> None:
    run = Run(f"start(); out.write(b'\\x00\\xff\\r\\n\\n'); err.write(b'\\x80err\\n'); finish({status}); sys.exit(1)")

    assert run.go() is StopReason.DONE

    assert run.completion == Completed(status)
    assert bytes(run.out.data) == b"\x00\xff\r\n\n"
    assert bytes(run.err.data) == b"\x80err\n"
    run.assert_closed()


def test_duplex_pressure_delivers_all_input_once() -> None:
    data = bytes(range(256)) * 8192
    run = Run(
        "import hashlib\n"
        "start()\n"
        "out.write(b'o'*200000); out.flush(); err.write(b'e'*200000); err.flush()\n"
        "data = sys.stdin.buffer.read()\n"
        "out.write(hashlib.sha256(data).hexdigest().encode()); finish()\n",
        stdin=data,
    )
    run.go()

    assert bytes(run.out.data) == b"o" * 200_000 + hashlib.sha256(data).hexdigest().encode()
    assert bytes(run.err.data) == b"e" * 200_000
    assert run.completion == Completed(0)
    run.assert_closed()


@pytest.mark.parametrize("with_stdin", [False, True])
def test_a_child_reading_input_sees_end_of_file_when_there_is_none(with_stdin: bool) -> None:
    run = Run(
        "start(); out.write(b'[' + sys.stdin.buffer.read() + b']'); finish()",
        stdin=b"" if with_stdin else None,
    )

    run.go()

    assert bytes(run.out.data) == b"[]"
    run.assert_closed()


def test_the_request_precedes_the_callers_input_and_ends_where_the_caller_begins() -> None:
    out, err = Capture(), Capture()
    script = PRELUDE + "start(); out.write(sys.stdin.buffer.read(5) + b'|' + sys.stdin.buffer.read()); finish()"
    session = PipeSession(
        [sys.executable, "-c", script],
        request=b"REQ--",
        nonce=NONCE,
        stdin=io.BytesIO(b"caller-bytes"),
        on_stdout=out,
        on_stderr=err,
    )
    with session:
        session.pump()
        session.end()

    assert bytes(out.data) == b"REQ--|caller-bytes"


@pytest.mark.parametrize(("count", "cap"), [(0, 0), (8, 8), (9, 8), (100_000, 8)])
def test_a_capture_limit_stops_the_session_and_keeps_only_the_limit(count: int, cap: int) -> None:
    run = Run(f"start(); out.write(b'o'*{count}); out.flush(); finish()")
    run.out = Capture(cap)
    run.session._sinks["out"] = run.out  # noqa: SLF001 - swap the sink for a small limit

    reason = run.go()

    assert bytes(run.out.data) == b"o" * min(count, cap)
    assert reason is (StopReason.OUTPUT_LIMIT if count > cap else StopReason.DONE)
    run.assert_closed()


def test_short_writes_advance_without_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    real_write = os.write
    monkeypatch.setattr(os, "write", lambda fd, data: real_write(fd, data[:7]))
    data = b"binary\x00\xff\n" * 50
    run = Run("start(); out.write(sys.stdin.buffer.read()); finish()", stdin=data)

    run.go()

    assert bytes(run.out.data) == data
    run.assert_closed()


def test_a_failed_write_is_the_consumer_ending_early_not_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(fd: int, data: bytes) -> int:
        raise BrokenPipeError("secret-canary")

    monkeypatch.setattr(os, "write", refuse)
    run = Run("start(); out.write(b'still ran'); finish(4)", stdin=b"x" * 10)

    reason = run.go()

    assert reason is StopReason.DONE
    assert run.completion == Completed(4)
    assert bytes(run.out.data) == b"still ran"
    run.assert_closed()


def leaving_sink(after: int) -> pump.Sink:
    """An operator stream that takes ``after`` bytes and then reports its reader gone, as ``| head`` does."""
    taken = 0

    def sink(payload: bytes) -> None:
        nonlocal taken
        taken += len(payload)
        if taken >= after:
            raise BrokenPipeError

    return sink


def completion_of(session: PipeSession) -> object:
    return envelope.classify(
        session.stdout,
        session.stderr,
        session.exit_status,
        stdout_abandoned=session.stdout_abandoned,
        stderr_abandoned=session.stderr_abandoned,
    )


def leaving_session(script: str, *, stdout: pump.Sink | None = None, stderr: pump.Sink | None = None) -> PipeSession:
    return PipeSession(
        [sys.executable, "-c", PRELUDE + script],
        request=b"",
        nonce=NONCE,
        on_stdout=stdout or Capture(),
        on_stderr=stderr or Capture(),
        deadline=Deadline.after(20),
    )


def assert_reaped(session: PipeSession) -> None:
    process = session._proc  # noqa: SLF001 - the point is that nothing is left behind
    assert process is not None
    assert process.returncode is not None  # the pump reaped it
    assert all(pipe is None or pipe.closed for pipe in (process.stdin, process.stdout, process.stderr))


ENDLESS = (
    "start()\n"
    "try:\n"
    "    while True:\n"
    "        {stream}.write(b'x' * 65536); {stream}.flush()\n"
    "except BrokenPipeError:\n"
    "    sys.exit(0)\n"
)


@pytest.mark.parametrize("stream", ["out", "err"])
def test_an_endless_writer_whose_consumer_leaves_ends_with_the_consumer_left(stream: str) -> None:
    """A departed stdout's writer stops on ``EPIPE`` once its read end closes; a departed stderr's, with the session."""
    leaving = leaving_session(
        ENDLESS.format(stream=stream),
        **{"stdout" if stream == "out" else "stderr": leaving_sink(3)},
    )
    started = time.monotonic()
    with leaving as session:
        reason = session.pump()
        session.end()

    assert reason is (StopReason.EOF if stream == "out" else StopReason.STDERR_CONSUMER_LEFT)
    assert time.monotonic() - started < 10
    assert completion_of(session) == Unknown(UnknownReason.CONSUMER_LEFT)
    assert (session.stdout_abandoned, session.stderr_abandoned) == (stream == "out", stream == "err")
    assert_reaped(session)


def test_a_quiet_payload_whose_stdout_consumer_leaves_still_reports_its_own_status() -> None:
    """The child plays ssh: once a write to its stdout fails, it writes none of the stderr still to come.

    That is OpenSSH's client, which stops writing a channel's stderr once both
    directions are closed, so the end marker must not meet a closed read end.
    """
    script = (
        "start(); out.write(b'hello'); out.flush(); time.sleep(.5)\n"
        "try:\n"
        "    out.write(P + b'end\\n'); out.flush()\n"
        "except OSError:  # BrokenPipeError on POSIX, EINVAL on Windows\n"
        "    sys.exit(0)\n"
        "err.write(P + b'exit 4\\n'); err.flush()\n"
    )
    leaving = leaving_session(script, stdout=leaving_sink(1))
    started = time.monotonic()
    with leaving as session:
        reason = session.pump()
        session.end()

    assert reason is StopReason.DONE
    assert time.monotonic() - started >= 0.5  # it waited for the guest to finish
    assert completion_of(session) == Completed(4)
    assert session.stdout_abandoned
    assert_reaped(session)


def test_a_stderr_consumer_that_leaves_ends_the_request_because_the_status_cannot_arrive() -> None:
    err_seen: list[bytes] = []

    def sink(payload: bytes) -> None:
        err_seen.append(payload)
        raise BrokenPipeError

    script = "start(); err.write(b'a'); err.flush(); time.sleep(30)"
    session = leaving_session(script, stderr=sink)
    with session:
        assert session.pump() is StopReason.STDERR_CONSUMER_LEFT
        session.end()

    assert err_seen == [b"a"]
    assert session.stderr_abandoned
    assert completion_of(session) == Unknown(UnknownReason.CONSUMER_LEFT)  # the trailer travels on stderr
    assert_reaped(session)


def test_stdout_held_for_a_slow_consumer_is_delivered_before_a_stderr_departure_ends_the_request() -> None:
    delivered: list[bytes] = []
    started = time.monotonic()

    def slow_stdout(payload: bytes) -> None:
        if time.monotonic() - started < 0.4:
            raise BlockingIOError(11, "would block", 0)
        delivered.append(payload)

    def gone_stderr(payload: bytes) -> None:
        raise BrokenPipeError

    # The pause lets the session read 'hello' and hold it before stderr's byte arrives: only output
    # already held for the slow consumer is delivered once stderr's consumer leaves.
    script = "start(); out.write(b'hello'); out.flush(); time.sleep(.2); err.write(b'x'); err.flush(); time.sleep(30)"
    session = leaving_session(script, stdout=slow_stdout, stderr=gone_stderr)
    with session:
        assert session.pump() is StopReason.STDERR_CONSUMER_LEFT
        session.end()

    assert b"".join(delivered) == b"hello"


def test_a_stderr_status_already_in_hand_survives_the_stderr_consumer_leaving() -> None:
    """The failing stderr chunk carries ``exit 5`` while stdout's end marker waits behind a slow consumer."""
    started = time.monotonic()

    def slow_stdout(payload: bytes) -> None:
        if time.monotonic() - started < 0.5:
            raise BlockingIOError(11, "would block", 0)

    def gone_stderr(payload: bytes) -> None:
        raise BrokenPipeError

    script = (
        "start(); out.write(b'hello'); out.flush(); time.sleep(.2)\n"
        "err.write(b'e' + P + b'exit 5\\n'); err.flush(); time.sleep(.1)\n"
        "out.write(P + b'end\\n'); out.flush()\n"
    )
    session = leaving_session(script, stdout=slow_stdout, stderr=gone_stderr)
    with session:
        reason = session.pump()
        session.end()

    assert reason is StopReason.DONE
    assert session.stderr_abandoned
    assert completion_of(session) == Completed(5)


def test_a_stdout_pipe_whose_reader_closed_is_the_consumer_leaving() -> None:
    # CPython raises BrokenPipeError for this on POSIX and OSError(EINVAL) on Windows.
    reader, writer = os.pipe()
    os.close(reader)
    delivered: list[int] = []

    def sink(payload: bytes) -> None:
        delivered.append(os.write(writer, payload))

    script = (
        "start(); out.write(b'a'); out.flush(); time.sleep(.3)\n"
        "try:\n"
        "    out.write(P + b'end\\n'); out.flush()\n"
        "except OSError:  # BrokenPipeError on POSIX, EINVAL on Windows\n"
        "    pass\n"
        "err.write(P + b'exit 7\\n'); err.flush()\n"
    )
    session = leaving_session(script, stdout=sink)
    try:
        with session:
            session.pump()
            session.end()
    finally:
        os.close(writer)

    assert delivered == []
    assert completion_of(session) == Completed(7)


def test_a_deadline_keeps_partial_output_and_reaps_the_client() -> None:
    run = Run("start(); out.write(b'partial'); out.flush(); time.sleep(30)", seconds=0.5)

    started = time.monotonic()
    reason = run.go()

    assert time.monotonic() - started < 10  # far short of the client's 30 s sleep, as for its siblings
    assert reason is StopReason.DEADLINE
    assert bytes(run.out.data) == b"partial"
    assert run.session.exit_status is None
    run.assert_closed()


def test_a_deadline_does_not_wait_for_the_client_to_exit_on_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pump, "_NATURAL_EXIT_SECONDS", 60.0)
    run = Run("start(); out.write(b'partial'); out.flush(); time.sleep(30)", seconds=0.3)

    started = time.monotonic()
    run.go()

    assert time.monotonic() - started < 10
    run.assert_closed()


def test_an_output_limit_does_not_wait_for_the_client_to_exit_on_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pump, "_NATURAL_EXIT_SECONDS", 60.0)
    run = Run("start(); out.write(b'o' * 100); out.flush(); time.sleep(30)")
    run.session._sinks["out"] = Capture(8)  # noqa: SLF001 - swap the sink for a small limit

    started = time.monotonic()
    reason = run.go()

    assert reason is StopReason.OUTPUT_LIMIT
    assert time.monotonic() - started < 10
    run.assert_closed()


class _FullPipeSink:
    """A sink standing in for a non-blocking pipe: it takes a few bytes at a time, and refuses in between."""

    def __init__(self) -> None:
        self.data = bytearray()
        self.refusals = 0
        self._calls = 0

    def __call__(self, payload: bytes) -> None:
        self._calls += 1
        if self._calls % 3 == 0:
            self.refusals += 1
            raise BlockingIOError(11, "would block", 0)
        if len(payload) > 5:
            self.data += payload[:5]
            self.refusals += 1
            raise BlockingIOError(11, "would block", 5)
        self.data += payload


def test_a_sink_that_would_block_is_waited_on_and_no_output_is_dropped_or_repeated() -> None:
    payload = bytes(range(256)) * 40
    sink = _FullPipeSink()
    script = f"start(); out.write({payload!r}); out.flush(); finish(0)"
    session = PipeSession(
        [sys.executable, "-c", PRELUDE + script], request=b"", nonce=NONCE, on_stdout=sink, on_stderr=Capture()
    )
    with session:
        assert session.pump() is StopReason.DONE
        session.end()

    assert bytes(sink.data) == payload
    assert sink.refusals > 0
    assert envelope.classify(session.stdout, session.stderr, session.exit_status) == Completed(0)


def test_a_sink_that_never_stops_blocking_ends_at_the_deadline_with_the_client_reaped() -> None:
    def blocked(_payload: bytes) -> None:
        raise BlockingIOError(11, "would block", 0)

    run = Run("start(); out.write(b'x'); out.flush(); finish(0)", seconds=0.5)
    run.session._sinks["out"] = blocked  # noqa: SLF001

    assert run.go() is StopReason.DEADLINE
    run.assert_closed()


def test_a_stop_condition_returns_with_the_client_still_running() -> None:
    run = Run("start(); out.write(b'ready'); out.flush(); time.sleep(30)")

    with run.session as session:
        reason = session.pump(lambda: bytes(run.out.data) == b"ready")
        assert reason is StopReason.CONDITION
        assert session._proc is not None  # noqa: SLF001
        assert session._proc.poll() is None  # noqa: SLF001


@pytest.mark.parametrize("interruption", [KeyboardInterrupt, SystemExit])
def test_an_interruption_cleans_the_client_before_propagating(interruption: type[BaseException]) -> None:
    def sink(payload: bytes) -> None:
        raise interruption

    session = PipeSession(
        [sys.executable, "-c", PRELUDE + "start(); out.write(b'x'); out.flush(); time.sleep(30)"],
        request=b"",
        nonce=NONCE,
        on_stdout=sink,
        on_stderr=Capture(),
    )
    with pytest.raises(interruption), session:
        session.pump()

    process = session._proc  # noqa: SLF001
    assert process is not None
    assert process.returncode is not None  # the pump reaped it


@pytest.mark.skipif(os.name == "nt", reason="POSIX process signals have no equivalent Windows return code")
def test_a_local_signal_is_not_a_guest_signal() -> None:
    run = Run("import signal; os.kill(os.getpid(), signal.SIGTERM); time.sleep(5)")

    run.go()

    assert run.session.exit_status == -15
    assert run.completion == Unknown(UnknownReason.CONNECTION)


@pytest.mark.parametrize("flood", [False, True])
def test_a_descendant_holding_the_streams_does_not_delay_completion(tmp_path: Path, flood: bool) -> None:
    # The descendant owns only synthetic handles and exits by itself after the
    # release file appears; the test never kills an unowned process tree.
    release = tmp_path / "release"
    descendant = (
        "import os,pathlib,time\n"
        f"release=pathlib.Path({str(release)!r})\n"
        "end=time.monotonic()+10\n"
        "while not release.exists() and time.monotonic()<end:\n"
        + (" try: os.write(2,b'e'*65536)\n except OSError: break\n" if flood else " time.sleep(.01)\n")
    )
    run = Run(
        "import subprocess\n"
        f"subprocess.Popen([sys.executable, '-c', {descendant!r}], stdin=subprocess.DEVNULL)\n"
        "start(); out.write(b'parent'); finish(0)\n"
        "time.sleep(0.2)\n",
        seconds=None,
    )
    try:
        started = time.monotonic()
        reason = run.go()
        assert time.monotonic() - started < 5
        assert reason is StopReason.DONE
        assert bytes(run.out.data) == b"parent"
        assert run.completion == Completed(0)
        run.assert_closed()
    finally:
        release.touch()


def test_output_after_the_closing_lines_is_dropped() -> None:
    run = Run("start(); out.write(b'real'); finish(0); out.write(b'late'); err.write(b'later')")

    run.go()

    assert (bytes(run.out.data), bytes(run.err.data)) == (b"real", b"")


def test_a_client_that_cannot_start_is_a_typed_refusal() -> None:
    session = PipeSession(["/nonexistent/bin/ssh"], request=b"", nonce=NONCE, on_stdout=Capture(), on_stderr=Capture())

    with pytest.raises(ClientUnsupported):
        session.start()


@pytest.mark.parametrize("stage", ["first_pipe", "last_pipe", "feeder"])
@pytest.mark.parametrize("failure_type", [OSError, KeyboardInterrupt, SystemExit])
def test_failed_startup_cleans_up_the_owned_client(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stage: str, failure_type: type[BaseException]
) -> None:
    failure = failure_type("startup")
    caller_input = io.BytesIO(b"caller-owned")
    session = PipeSession(
        ["synthetic-client"],
        request=b"",
        nonce=NONCE,
        stdin=caller_input,
        on_stdout=Capture(),
        on_stderr=Capture(),
    )
    pipes = [(tmp_path / name).open("w+b") for name in ("stdin", "stdout", "stderr")]
    process = Mock(stdin=pipes[0], stdout=pipes[1], stderr=pipes[2])
    process.poll.return_value = None
    spawn = Mock(return_value=process)
    monkeypatch.setattr(ssh_process, "spawn", spawn)
    configure = Mock(
        side_effect=[failure] if stage == "first_pipe" else [None, None, failure] if stage == "last_pipe" else None
    )
    monkeypatch.setattr(os, "set_blocking", configure)
    feeder_start = Mock(side_effect=failure if stage == "feeder" else None)
    monkeypatch.setattr(pump._InputFeeder, "start", feeder_start)  # noqa: SLF001
    try:
        with pytest.raises(failure_type) as caught, session:
            pytest.fail("failed startup entered the context")

        assert caught.value is failure
        spawn.assert_called_once()
        assert all(pipe.closed for pipe in pipes)
        process.kill.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=EXIT_GUARD_SECONDS)
        assert not caller_input.closed
        assert feeder_start.call_count == (1 if stage == "feeder" else 0)
    finally:
        for pipe in pipes:
            pipe.close()
        caller_input.close()


@pytest.mark.parametrize("failure_type", [OSError, KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("cleanup_type", [OSError, KeyboardInterrupt, SystemExit])
def test_failed_startup_preserves_the_original_failure_when_cleanup_raises(
    monkeypatch: pytest.MonkeyPatch, failure_type: type[BaseException], cleanup_type: type[BaseException]
) -> None:
    failure = failure_type("startup")
    session = Run("time.sleep(30)").session
    process = Mock()
    monkeypatch.setattr(ssh_process, "spawn", Mock(return_value=process))
    monkeypatch.setattr(os, "set_blocking", Mock(side_effect=failure))
    cleanup = Mock(side_effect=cleanup_type("cleanup"))
    monkeypatch.setattr(session, "_cleanup", cleanup)

    with pytest.raises(failure_type) as caught:
        session.start()

    assert caught.value is failure
    cleanup.assert_called_once_with()


def test_failed_spawn_has_no_owned_client_to_clean_up(monkeypatch: pytest.MonkeyPatch) -> None:
    failure = ClientUnsupported("synthetic-client")
    caller_input = io.BytesIO(b"caller-owned")
    session = PipeSession(
        ["synthetic-client"],
        request=b"",
        nonce=NONCE,
        stdin=caller_input,
        on_stdout=Capture(),
        on_stderr=Capture(),
    )
    monkeypatch.setattr(ssh_process, "spawn", Mock(side_effect=failure))
    cleanup = Mock()
    monkeypatch.setattr(session, "_cleanup", cleanup)

    with pytest.raises(ClientUnsupported) as caught, session:
        pytest.fail("failed spawn entered the context")

    assert caught.value is failure
    assert session._proc is None  # noqa: SLF001
    cleanup.assert_not_called()
    assert not caller_input.closed
    caller_input.close()


def test_failed_startup_closes_pipes_and_reaps_a_real_local_client(monkeypatch: pytest.MonkeyPatch) -> None:
    failure = OSError("pipe configuration")
    run = Run("time.sleep(30)")
    monkeypatch.setattr(os, "set_blocking", Mock(side_effect=failure))
    try:
        with pytest.raises(OSError) as caught, run.session:
            pytest.fail("failed startup entered the context")

        assert caught.value is failure
        run.assert_closed()
    finally:
        # Rescue only this test's child if a regression leaves it running.
        process = run.session._proc  # noqa: SLF001
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=EXIT_GUARD_SECONDS)
            for pipe in (process.stdin, process.stdout, process.stderr):
                if pipe is not None:
                    pipe.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows child descriptor environment")
def test_the_child_environment_hides_only_the_parents_handle_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    name = "c28fc6f98a2c44abbbd89d6a3037d0d9_POSIX_FD_STATE"
    monkeypatch.setenv(name, "metadata")
    monkeypatch.setenv("OPENSSH_STDIO_MODE", "nonsock")
    monkeypatch.setenv("AGW_PUMP_FIXTURE", "ordinary")

    environment = ssh_process.child_environment()

    assert environment is not None
    assert name.upper() not in {key.upper() for key in environment}
    assert "OPENSSH_STDIO_MODE" not in environment
    assert environment["AGW_PUMP_FIXTURE"] == "ordinary"
    assert os.environ[name] == "metadata"


def test_the_child_environment_is_inherited_off_windows() -> None:
    if os.name == "nt":
        pytest.skip("covered by the Windows test")
    assert ssh_process.child_environment() is None


@pytest.fixture
def popen_flags(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Record each spawn's ``creationflags`` instead of starting a process."""
    flags: list[int] = []

    class Started:
        def wait(self) -> int:
            return 0

    def record(*_args: object, creationflags: int = 0, **_kwargs: object) -> Started:
        flags.append(creationflags)
        return Started()

    monkeypatch.setattr(subprocess, "Popen", record)
    return flags


# The resolved client is always a path, which ``spawn`` starts without a PATH lookup.
_CLIENT = "/usr/bin/ssh"


@pytest.mark.parametrize(("platform", "expected"), [("win32", 0x08000000), ("linux", 0), ("darwin", 0)])
def test_a_client_that_does_not_share_the_console_gets_one_of_its_own_only_on_windows(
    monkeypatch: pytest.MonkeyPatch, popen_flags: list[int], platform: str, expected: int
) -> None:
    monkeypatch.setattr("sys.platform", platform)

    ssh_process.spawn([_CLIENT], stdin=None, stdout=None, stderr=None, share_console=False)

    assert popen_flags == [expected]


def test_clients_share_the_operators_console_by_default(
    monkeypatch: pytest.MonkeyPatch, popen_flags: list[int]
) -> None:
    monkeypatch.setattr("sys.platform", "win32")

    ssh_process.spawn([_CLIENT], stdin=None, stdout=None, stderr=None)
    ssh_process.run_terminal([_CLIENT])

    assert popen_flags == [0, 0]


def test_a_session_shares_the_console_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[bool] = []

    def spawn(*_args: object, share_console: bool, **_kwargs: object) -> None:
        asked.append(share_console)
        raise ClientUnsupported("recorded")

    monkeypatch.setattr(ssh_process, "spawn", spawn)
    session = PipeSession(["ssh"], request=b"", nonce=NONCE, on_stdout=Capture(), on_stderr=Capture())

    with pytest.raises(ClientUnsupported):
        session.start()
    assert asked == [True]


# Run in a child with a console of its own, so the check never depends on whether
# pytest has one. Prints whether the child and its client are on that console.
_CONSOLE_MEMBERSHIP = """
import ctypes, os, subprocess, sys
from ctypes import wintypes
from agentworks.execution import ssh_process

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetConsoleProcessList.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
kernel32.GetConsoleProcessList.restype = wintypes.DWORD

def attached():
    ids = (wintypes.DWORD * 1024)()
    count = kernel32.GetConsoleProcessList(ids, len(ids))
    return {ids[index] for index in range(min(count, len(ids)))}

client = ssh_process.spawn(
    [sys.executable, "-c", "import time; print('ready', flush=True); time.sleep(30)"],
    stdin=subprocess.DEVNULL,
    stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL,
    share_console=sys.argv[1] == "share",
)
try:
    assert client.stdout.readline().strip() == b"ready"
    members = attached()
    print(os.getpid() in members, client.pid in members)
finally:
    client.kill()
    client.wait()
"""


@pytest.mark.parametrize("share_console", [True, False])
def test_a_console_free_client_is_not_attached_to_the_operators_console(share_console: bool) -> None:
    if sys.platform != "win32":  # a statement, not a skipif mark, so the type checker narrows too
        pytest.skip("Win32 consoles")
    hidden = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=subprocess.SW_HIDE)

    probe = subprocess.run(
        [sys.executable, "-c", _CONSOLE_MEMBERSHIP, "share" if share_console else "own"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        startupinfo=hidden,
        check=False,
    )

    assert probe.returncode == 0, probe.stderr.decode(errors="replace")
    assert probe.stdout.split() == [b"True", str(share_console).encode()]


# Exits 0 when the remote command of an interactive ssh would be led by a NUL, 3 when not.
_NUL_LEAD = (
    "import sys; from agentworks.execution import ssh_process; "
    "sys.exit(0 if ssh_process.nul_first_on_a_windows_console('x') != 'x' else 3)"
)


@pytest.mark.parametrize("on_the_console", [True, False])
def test_only_a_client_whose_stdio_is_the_console_gets_the_nul_lead(on_the_console: bool) -> None:
    if sys.platform != "win32":  # a statement, not a skipif mark, so the type checker narrows too
        pytest.skip("Win32 consoles")
    hidden = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=subprocess.SW_HIDE)
    # None for all three leaves the child's standard handles on its new console.
    redirect = None if on_the_console else subprocess.PIPE

    probe = subprocess.run(
        [sys.executable, "-c", _NUL_LEAD],
        stdin=None if on_the_console else subprocess.DEVNULL,
        stdout=redirect,
        stderr=redirect,
        timeout=60,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        startupinfo=hidden,
        check=False,
    )

    assert probe.returncode == (0 if on_the_console else 3)


def test_binary_stdio_round_trips_every_byte_and_end_of_file() -> None:
    data = bytes(range(256)) * 64
    run = Run("start(); out.write(sys.stdin.buffer.read()); finish()", stdin=data)

    run.go()

    assert bytes(run.out.data) == data
    run.assert_closed()


class _FailingReader(io.RawIOBase):
    """A raw stream that yields ``data`` and then fails to read, as a file on failing storage does."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        if not self._data:
            raise OSError(5, "Input/output error")
        chunk, self._data = self._data[:size], self._data[size:]
        return chunk


ECHO_INPUT = "start(); out.write(sys.stdin.buffer.read()); finish()"


def test_a_read_error_in_file_input_ends_the_client_and_raises_the_error() -> None:
    out, err = Capture(), Capture()
    session = PipeSession(
        [sys.executable, "-c", PRELUDE + ECHO_INPUT],
        request=b"",
        nonce=NONCE,
        stdin=_FailingReader(b"partial"),  # type: ignore[arg-type]
        fail_on_input_error=True,
        on_stdout=out,
        on_stderr=err,
        deadline=Deadline.after(10),
    )

    with session, pytest.raises(OSError, match="Input/output error"):
        session.pump()

    # The pump raised instead of reporting the child's outcome, and ended the client.
    process = session._proc  # noqa: SLF001 - the point is that the client was ended
    assert process is not None and process.returncode is not None  # the pump reaped it


def test_a_read_error_in_the_operators_input_still_reads_as_its_end() -> None:
    out, err = Capture(), Capture()
    session = PipeSession(
        [sys.executable, "-c", PRELUDE + ECHO_INPUT],
        request=b"",
        nonce=NONCE,
        stdin=_FailingReader(b"partial"),  # type: ignore[arg-type]
        on_stdout=out,
        on_stderr=err,
        deadline=Deadline.after(10),
    )

    with session:
        assert session.pump() is StopReason.DONE
        session.end()

    assert bytes(out.data) == b"partial"
