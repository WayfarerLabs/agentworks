"""The operation log file: its one redacting sink, its close and its sharing, and how a VM's logs are found.

When ``close()`` is called from inside an ``except`` block (the pattern
every operation-level handler uses), the in-flight exception's traceback is
appended to the per-operation log, which keeps operation-level errors out of
the shared ``error.log`` at the top of the config dir.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from agentworks.execution import oplog
from agentworks.execution.oplog import OperationLogFile

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import tzinfo
    from typing import Any


@pytest.fixture
def logger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[OperationLogFile]:
    """A fresh log rooted in ``tmp_path``, not the user's real config dir."""
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    yield OperationLogFile("vm1", "test-op")


def test_close_appends_traceback_when_called_inside_except(logger: OperationLogFile) -> None:
    """``close()`` introspects ``sys.exc_info()``. An exception in flight
    at close time gets its traceback appended to the log file before the
    footer. This is what routes operation-level errors away from the
    central ``error.log`` and into the per-op log instead."""
    try:
        raise RuntimeError("synthetic operation failure")
    except RuntimeError:
        logger.close()

    text = logger.path.read_text()
    assert "EXCEPTION:" in text
    assert "RuntimeError: synthetic operation failure" in text
    # Footer still emits after the traceback.
    assert "# Finished:" in text


def test_close_without_exception_omits_traceback_block(logger: OperationLogFile) -> None:
    """A bare ``close()`` (no exception in flight) writes the footer
    only: the traceback block is gated on ``sys.exc_info()``."""
    logger.close()

    text = logger.path.read_text()
    assert "EXCEPTION:" not in text
    assert "# Finished:" in text


@pytest.mark.windows
def test_write_error_propagates_and_closes_handler(
    logger: OperationLogFile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The logging adapter must not swallow filesystem failures, and its
    transient descriptor must close on the exceptional path."""
    captured: list[tuple[Any, Any]] = []

    def failing_emit(handler: object, record: object) -> None:
        captured.append((handler, handler.stream))  # type: ignore[attr-defined]
        try:
            raise OSError("disk full")
        except OSError:
            handler.handleError(record)  # type: ignore[attr-defined]

    monkeypatch.setattr(oplog._PropagatingFileHandler, "emit", failing_emit)

    with pytest.raises(OSError, match="disk full"):
        logger.output("payload")

    [(handler, stream)] = captured
    assert handler.stream is None
    assert stream.closed is True


def test_write_sink_sanitizes_every_persistent_surface(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sink is the single sanitizing choke point: a registered
    redaction never reaches the file even when a caller hands raw,
    unsanitized text to any surface, including ``step`` and ``_write``
    itself (no public method pre-sanitizes; correctness must not
    depend on caller discipline)."""
    secret = "tskey-auth-supersecret-12345"
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("vm1", "test-op", redactions=(secret,))

    from agentworks.execution.requests import Command
    from agentworks.execution.results import Completed, Result

    logger.step(f"joining with {secret}")
    logger.output(f"raw output {secret}")
    logger.warning(f"warn {secret}")
    logger.log_error(f"error {secret}")
    logger.record(
        Command(("tailscale", "up", f"--auth-key={secret}")),
        Result(Completed(1), f"out {secret}".encode(), f"err {secret}".encode()),
    )
    logger._write(f"caller bypassed every public surface: {secret}\n")
    logger.close()

    text = logger.path.read_text()
    assert secret not in text
    assert text.count("[REDACTED]") >= 8


def test_warning_text_is_sanitized_before_durable_logging(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Durable warnings retain their diagnosis without leaking known secrets."""
    secret = "ghp-supersecret-token"
    warning = f"credential rejected: {secret}"
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("vm1", "test-op", redactions=(secret,))
    logger.warning(warning)

    initial_text = logger.path.read_text()
    assert warning not in initial_text
    assert secret not in initial_text
    assert "WARNING: credential rejected: [REDACTED]" in initial_text
    assert logger.warnings == [warning]

    logger.close()

    text = logger.path.read_text()
    assert warning not in text
    assert secret not in text
    assert "WARNING: credential rejected: [REDACTED]" in text
    assert "# Warnings: 1" in text
    assert logger.warnings == [warning]


def test_shell_quoted_secret_is_redacted_from_command(logger: OperationLogFile) -> None:
    """Shell quoting rewrites embedded single quotes, so the transformed
    representation must be registered alongside the raw secret."""
    import shlex

    secret = "password-with-'quote"
    logger = OperationLogFile("vm1", "test-op", redactions=(secret,))
    quoted = shlex.quote(secret)

    logger.output(f"example --password {quoted}")
    logger.close()

    text = logger.path.read_text()
    assert secret not in text
    assert quoted not in text
    assert "example --password [REDACTED]" in text


def test_close_redacts_secrets_from_traceback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Secrets supplied at construction must not leak into the appended
    traceback (the operator's Tailscale auth key or git PAT
    might appear in a ``str(exc)`` payload, which would otherwise hit
    the per-op log as plaintext)."""
    secret = "tskey-auth-supersecret-12345"
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("vm1", "test-op", redactions=(secret,))
    try:
        raise RuntimeError(f"tailscale up failed with key={secret}")
    except RuntimeError:
        logger.close()

    text = logger.path.read_text()
    assert secret not in text
    assert "[REDACTED]" in text


# -- The record of an agentworks.execution request -------------------------------------


def test_record_redacts_a_registered_secret_in_the_argv_the_streams_and_the_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shlex

    from agentworks.execution.requests import Command
    from agentworks.execution.results import Completed, Result

    secret = "tskey-auth with space"
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("vm1", "test-op", redactions=(secret,))

    logger.record(
        Command(("tailscale", "up", f"--auth-key={secret}")),
        Result(Completed(1), f"out {secret}".encode(), shlex.quote(secret).encode(), f"ssh: {secret}"),
    )

    text = logger.path.read_text()
    assert secret not in text
    assert shlex.quote(secret) not in text
    assert text.count("[REDACTED]") == 4


def test_record_redacts_a_secret_ending_in_line_breaks_at_the_end_of_a_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.execution.requests import Command
    from agentworks.execution.results import Completed, Result

    secret = "first-line-4c\nsecond-line-4c\n\n"
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("vm1", "test-op", redactions=(secret,))

    # The secret is the last of stdout, as `printf %s "$TOKEN"` leaves it, and stderr follows it in the record.
    logger.record(Command(("printenv", "TOKEN")), Result(Completed(1), f"TOKEN={secret}".encode(), b"warning\n"))

    text = logger.path.read_text()
    assert "first-line-4c" not in text
    assert "second-line-4c" not in text


@pytest.mark.parametrize(
    ("secret", "shown"),
    [
        # A message that quotes the value, or a command substitution, drops its line breaks.
        pytest.param("tok-abc-123\n", "error: token tok-abc-123 rejected", id="trailing-newline"),
        pytest.param("\r\ntok-abc-123\r\n", "token=tok-abc-123", id="surrounding-crlf"),
    ],
)
def test_record_redacts_a_secret_shown_without_its_line_breaks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, secret: str, shown: str
) -> None:
    from agentworks.execution.requests import Command
    from agentworks.execution.results import Completed, Result

    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("vm1", "test-op", redactions=(secret,))

    logger.record(Command(("tool",)), Result(Completed(1), b"", shown.encode()))

    assert "tok-abc-123" not in logger.path.read_text()


@pytest.mark.parametrize("tail", [b"", b"\n"])
def test_record_redacts_a_secret_that_is_not_utf8_in_a_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tail: bytes
) -> None:
    from agentworks.execution.requests import Command
    from agentworks.execution.results import Completed, Result

    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    data = b"tok-\xff\xfe-abc\xe2" + tail
    logger = OperationLogFile("vm1", "test-op", redactions=(data.decode("utf-8", "surrogateescape"),))

    logger.record(Command(("tool",)), Result(Completed(1), b"", b"token " + data.strip() + b" rejected"))

    text = logger.path.read_text(encoding="utf-8")
    assert "tok-" not in text
    assert "-abc" not in text


def _utf8_locale_available() -> bool:
    import subprocess

    try:
        listed = subprocess.run(["locale", "-a"], capture_output=True, check=False).stdout
    except OSError:
        return False
    return any(name.lower() in (b"c.utf8", b"c.utf-8") for name in listed.split())


@pytest.mark.parametrize("locale", ["C", "C.UTF-8"])
@pytest.mark.parametrize(
    "secret",
    [
        pytest.param(
            "line-one-7e\r\n\t\x07\x08\x0b\x0c line-two-7e 'q' \\ \x01\x1b\x7f\udcff",
            id="controls-quotes-backslash-high-byte",
        ),
        pytest.param("line-one-7e caf\u00e9 na\u00efve 'q'\x01\nline-two-7e", id="letters"),
        pytest.param("line-one-7e \u65e5\u672c\u8a9e 'q'\x01\nline-two-7e", id="cjk"),
        pytest.param("line-one-7e \U0001f600 'q'\x01\nline-two-7e", id="emoji"),
        pytest.param("line-one-7e a\u00a0b\u00ad 'q'\x01\nline-two-7e", id="space-and-format"),
    ],
)
def test_sanitize_redacts_bash_ansi_c_quoting_of_a_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, secret: str, locale: str
) -> None:
    """``printf %q`` and ``declare -p`` spell such a value ``$'...'``; the spelling is bash's, so bash is the oracle.

    A guest payload runs under ``C.UTF-8``, where bash prints a printable
    non-ASCII character raw; in ``C`` it spells every non-ASCII byte.
    """
    import shutil
    import subprocess

    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash is not installed")
    if locale != "C" and not _utf8_locale_available():
        pytest.skip(f"the {locale} locale is not installed")
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("vm1", "test-op", redactions=(secret,))
    script = 'printf "%q\\n" "$1"; declare -p X'
    shown = subprocess.run(
        [bash, "-c", script, "bash", secret],
        env={"LC_ALL": locale, "X": secret},
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8", "surrogateescape")

    sanitized = logger.sanitize(shown)

    assert "line-one-7e" not in sanitized
    assert "line-two-7e" not in sanitized


def test_record_labels_a_request_with_the_latest_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agentworks.execution.requests import Command
    from agentworks.execution.results import Completed, Result

    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("vm1", "test-op")

    logger.step("first-step")
    logger.step("second-step")
    logger.record(Command(("true",)), Result(Completed(0)))

    (record_line,) = [line for line in logger.path.read_text().splitlines() if "request (" in line]
    assert "second-step" in record_line
    assert "first-step" not in record_line


def test_a_failed_request_is_recorded_before_its_error_is_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.execution.access import Admin, VMAccess
    from agentworks.execution.errors import ExecutionIncomplete
    from agentworks.execution.requests import Command
    from agentworks.execution.results import Result, Unknown, UnknownReason

    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("vm1", "test-op")
    access = VMAccess(
        vm_name="vm1",
        host="100.64.0.9",
        user="agw",
        identity=Admin(),
        identity_file=tmp_path / "key",
        log=logger.record,
    )
    monkeypatch.setattr(VMAccess, "_execute", lambda self, *a, **k: Result(Unknown(UnknownReason.DEADLINE)))
    monkeypatch.setattr(VMAccess, "passphrase_hint", lambda self: None)

    with pytest.raises(ExecutionIncomplete):
        access.run(Command(("true",)), check=True)

    assert [line for line in logger.path.read_text().splitlines() if "request (" in line] != []


def test_an_operation_log_given_a_path_writes_all_of_it_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Backup keeps its log beside the archive: the header, every record and the footer, none under the log dir."""
    from agentworks.vms.manager import operation_log

    log_dir, destination = tmp_path / "logs", tmp_path / "backup" / "backup.log"
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", log_dir)

    with operation_log("vm1", "vm-backup", path=destination) as log:
        log.step("Archive")

    assert destination.stat().st_size > 0
    assert not log_dir.exists() or list(log_dir.iterdir()) == []


def test_an_operation_log_shared_by_concurrent_threads_keeps_every_record_and_closes_every_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop-all's concurrent teardown plans share one log per VM: every record lands once, no write leaks its file."""
    import gc
    import sys
    import threading
    import warnings

    from agentworks.execution.requests import Command
    from agentworks.execution.results import Completed, Result
    from agentworks.vms.manager import operation_log

    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    threads, writes = 8, 200
    start = threading.Barrier(threads)
    previous = sys.getswitchinterval()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        # Switch threads as often as the interpreter allows, so unguarded writes would interleave.
        sys.setswitchinterval(1e-6)
        try:
            with operation_log("vm1", "session-stop-all") as log:

                def write(worker: int) -> None:
                    start.wait()
                    for index in range(writes):
                        log.record(Command(("probe", f"w{worker}-{index}")), Result(Completed(0)))

                workers = [threading.Thread(target=write, args=(number,)) for number in range(threads)]
                for thread in workers:
                    thread.start()
                for thread in workers:
                    thread.join()
        finally:
            sys.setswitchinterval(previous)
        gc.collect()

    # Only this test's own files count: from Python 3.13 an unclosed sqlite connection another test
    # leaked warns too, whenever the garbage collector happens to reach it during this body.
    leaked = [
        warning
        for warning in caught
        if issubclass(warning.category, ResourceWarning) and str(tmp_path) in str(warning.message)
    ]
    assert leaked == []
    text = Path(log.display_path).expanduser().read_text()
    for worker in range(threads):
        for index in range(writes):
            assert text.count(f"argv probe w{worker}-{index},") == 1


# -- Finding a VM's logs ----------------------------------------------------------------


def test_a_vms_logs_are_matched_by_their_exact_name_so_a_longer_name_never_shares_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    own = ["dev-20261101T090000Z-vm-create.log", "dev-20261102T090000Z-vm-reinit.log"]
    others = [
        "dev-2-20261103T090000Z-vm-create.log",
        "dev-20261104T090000Z.log",
        "dev-backup.log",
        "dev-20261105T090000Z-vm-create.txt",
        "error.log",
    ]
    for name in own + others:
        (tmp_path / name).write_text("")

    assert [path.name for path in oplog.vm_logs("dev")] == list(reversed(own))
    assert [path.name for path in oplog.vm_logs("dev", stem="vm-create")] == [own[0]]
    assert [path.name for path in oplog.vm_logs("dev-2")] == [others[0]]


def test_a_vms_setup_logs_leave_out_a_later_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed create stays the log to read after a delete that failed too."""
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    setup = ["dev-20261101T090000Z-vm-create.log", "dev-20261102T090000Z-vm-reinit.log"]
    for name in (*setup, "dev-20261103T090000Z-vm-delete.log"):
        (tmp_path / name).write_text("")

    assert [path.name for path in oplog.vm_setup_logs("dev")] == list(reversed(setup))


def test_a_directory_named_like_a_log_is_not_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    (tmp_path / "dev-20261101T090000Z-vm-create.log").mkdir()
    (tmp_path / "dev-20261102T090000Z-vm-create.log").write_text("")

    assert [path.name for path in oplog.vm_logs("dev")] == ["dev-20261102T090000Z-vm-create.log"]


def test_a_log_is_found_by_the_name_it_was_written_under(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    log = OperationLogFile("dev", "workspace-create")
    log.close()
    OperationLogFile("dev-2", "workspace-create").close()

    assert oplog.vm_logs("dev", stem="workspace-create") == [log.path]


def test_a_missing_log_directory_has_no_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path / "absent")

    assert oplog.vm_logs("dev") == []
    assert not os.path.exists(tmp_path / "absent")


def test_two_logs_for_one_vm_and_stem_opened_in_the_same_second_write_separate_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> FrozenClock:
            return cls(2026, 11, 2, 9, 0, 0, tzinfo=tz)

    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    monkeypatch.setattr("agentworks.execution.oplog.datetime", FrozenClock)
    first, second = OperationLogFile("dev", "session-start"), OperationLogFile("dev", "session-start")
    assert first.path.name.startswith("dev-20261102T090000Z-")
    assert second.path.name.startswith("dev-20261102T090000Z-")
    first.output("first's line")
    second.output("second's line")

    assert first.path != second.path
    assert "second's line" not in first.path.read_text()
    assert "first's line" not in second.path.read_text()


def test_a_taken_log_name_draws_another_suffix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    suffixes = iter(["aaaaaa", "aaaaaa", "bbbbbb"])
    monkeypatch.setattr("agentworks.execution.oplog._random_suffix", lambda: next(suffixes))

    first, second = OperationLogFile("dev", "workspace-create"), OperationLogFile("dev", "workspace-create")

    assert first.path.name.endswith("-aaaaaa-workspace-create.log")
    assert second.path.name.endswith("-bbbbbb-workspace-create.log")
    assert first.path.read_text().count("# Log:") == 1


def test_a_vms_logs_are_found_in_the_current_and_the_earlier_name_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    earlier = tmp_path / "dev-20261101T090000Z-vm-create.log"
    earlier.write_text("")
    current = OperationLogFile("dev", "vm-create")
    OperationLogFile("dev-2", "vm-create")

    assert oplog.vm_logs("dev") == [current.path, earlier]
    assert oplog.vm_logs("dev", stem="vm-create") == [current.path, earlier]
