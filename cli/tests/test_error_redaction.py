"""What the CLI prints and logs about a failed command never shows a secret the command resolved."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Literal

import pytest
import typer

from agentworks import cli
from agentworks.capabilities.secret_backend import BackendResolved, TtyInteractionAccess
from agentworks.cli._errors import record_unhandled_error
from agentworks.errors import ConfigError, ExternalError, NotFoundError
from agentworks.execution import oplog
from agentworks.owner_setup.outcomes import sanitize_setup_diagnostic
from agentworks.secrets import SecretDecl
from agentworks.secrets.redaction import redact_resolved, remembering_resolved_secrets
from agentworks.secrets.resolve import resolve_batch
from agentworks.sessions.tmux import _trim_captured_output
from agentworks.vms.manager import operation_log
from tests.secret_support import FAILURE, SECRET
from tests.test_secrets_resolve import _Client, _source

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def _resolve(value: str, *, encoding: Literal["base64"] | None = None) -> str:
    """Resolve ``value`` as a command does, returning what the command is given."""

    class Client(_Client):
        resolution_results = {"token": BackendResolved(value)}
        calls = []

    batch = resolve_batch(
        [SecretDecl(name="token", description="token", encoding=encoding)],
        [_source("fixture", client_type=Client)],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    return batch.complete_or_raise()["token"]


def _external() -> Exception:
    error = ExternalError(FAILURE, hint=f"hint {SECRET}")
    error.__cause__ = RuntimeError(f"cause {SECRET}")
    return error


@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize(
    ("make_error", "traceback"),
    [
        (lambda: ConfigError(FAILURE, hint=f"hint {SECRET}"), False),
        (lambda: NotFoundError(FAILURE, hint=f"hint {SECRET}"), False),
        (_external, True),
        (lambda: RuntimeError(FAILURE), True),
    ],
    ids=["config", "domain", "external", "unexpected"],
)
def test_a_failed_command_shows_no_secret_it_resolved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    make_error: Callable[[], Exception],
    traceback: bool,
    debug: bool,
) -> None:
    app = typer.Typer()

    @app.callback()
    def _group() -> None:
        pass

    @app.command("fail")
    def fail() -> None:
        _resolve(SECRET)
        raise make_error()

    monkeypatch.setattr(cli, "app", app)
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    monkeypatch.setattr("sys.argv", ["agentworks", "fail"])
    monkeypatch.setenv("AGW_DEBUG", "1" if debug else "")

    with pytest.raises(SystemExit) as exited:
        cli.main()

    error_log = tmp_path / "error.log"
    logged = error_log.read_text(encoding="utf-8") if error_log.exists() else ""
    printed = capsys.readouterr()
    assert exited.value.code == 1
    assert "failure-sentinel" in printed.err
    assert ("Traceback" in printed.err) is (traceback and debug)
    assert ("Traceback" in logged) is (traceback and not debug)
    assert SECRET not in printed.out + printed.err + logged


def test_secrets_are_remembered_only_inside_the_block() -> None:
    with remembering_resolved_secrets():
        _resolve(SECRET)
        assert SECRET not in redact_resolved(FAILURE)
    assert redact_resolved(FAILURE) == FAILURE


def test_an_operation_log_hides_a_secret_its_command_did_not_register(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oplog, "LOG_DIR", tmp_path)
    with remembering_resolved_secrets(), pytest.raises(RuntimeError), operation_log("box", "fixture"):
        _resolve(SECRET)
        raise RuntimeError(FAILURE)

    (log,) = oplog.vm_logs("box")
    text = log.read_text(encoding="utf-8")
    assert "failure-sentinel" in text and SECRET not in text


@pytest.mark.parametrize("render", [sanitize_setup_diagnostic, _trim_captured_output])
@pytest.mark.parametrize(
    "quoted",
    ["first  part\nlast  part", "first  part\r\nlast  part", "first  \x1b[31mpart\nlast  part"],
    ids=["as-resolved", "crlf", "terminal-code"],
)
def test_a_guest_diagnostic_hides_a_secret_however_the_guest_quoted_it(
    render: Callable[[str], str], quoted: str
) -> None:
    with remembering_resolved_secrets():
        _resolve("first  part\nlast  part")
        shown = render(f"provider said {quoted}")
    assert "provider said" in shown and "first" not in shown and "last" not in shown


def test_an_encoded_secret_is_redacted_in_both_forms() -> None:
    with remembering_resolved_secrets():
        encoded = _resolve(SECRET, encoding="base64")
        assert encoded == base64.b64encode(SECRET.encode()).decode()
        assert redact_resolved(f"{SECRET} {encoded}") == "[REDACTED] [REDACTED]"


def test_an_error_log_takes_a_command_line_that_is_not_utf8(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Failing to write it would let Python print the original error, unredacted."""
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    monkeypatch.setattr("sys.argv", ["agentworks", "\udcff"])
    written = record_unhandled_error(RuntimeError("fixture failure"))
    assert written is not None and "fixture failure" in written.read_text(encoding="utf-8")


def test_a_blank_secret_leaves_messages_alone() -> None:
    with remembering_resolved_secrets():
        _resolve(" ")
        assert redact_resolved("a message with spaces") == "a message with spaces"
