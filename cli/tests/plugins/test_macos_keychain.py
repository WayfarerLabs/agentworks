"""Portable registration and the native worker's process boundary."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import AbstractContextManager
from pathlib import Path

import pytest
from pydantic import ValidationError

from agentworks.capabilities.secret_backend import (
    SECRET_BACKEND_REGISTRY,
    BackendFailed,
    BackendResolved,
    FailureReason,
    LookupDisposition,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    PreviewIntent,
    ResolutionIntent,
    SecretClientIntent,
    SecretLookupRequest,
    SecretSourceClient,
    TtyInteractionAccess,
)
from agentworks.errors import ConfigError, StateError, UserAbort
from agentworks.plugins import SYSTEM_PLUGINS
from agentworks.plugins.macos_keychain import backend
from agentworks.plugins.macos_keychain.backend import MacOSKeychainBackend
from agentworks.plugins.macos_keychain.config import MacOSKeychainMapping, MacOSKeychainSourceConfig

pytestmark = pytest.mark.windows


def _request(name: str = "token") -> SecretLookupRequest:
    return SecretLookupRequest(
        name, MacOSKeychainMapping.model_validate({"service": "test-service", "account": "test-user"})
    )


def _context(
    intent: SecretClientIntent | None = None,
    *,
    timeout: float = 300,
    tty: TtyInteractionAccess = TtyInteractionAccess.DISABLED,
) -> AbstractContextManager[SecretSourceClient]:
    return MacOSKeychainBackend.create_client(
        config=MacOSKeychainSourceConfig(name="macos-keychain", timeout=timeout),
        intent=intent or ResolutionIntent(),
        tty_access=tty,
        interaction_broker=None,
    )


def test_plugin_and_models_are_portable_and_mapping_is_explicit() -> None:
    assert SYSTEM_PLUGINS["macos-keychain"].capabilities["secret-backend"] == (MacOSKeychainBackend,)
    assert SECRET_BACKEND_REGISTRY["macos-keychain"] is MacOSKeychainBackend
    assert MacOSKeychainBackend.contract_version == 3
    assert MacOSKeychainBackend.supports_tty_interaction is False
    assert MacOSKeychainSourceConfig(name="macos-keychain").keychain is None
    assert MacOSKeychainBackend.describe_lookup("token", None).disposition is LookupDisposition.NOT_APPLICABLE
    mapping = MacOSKeychainMapping.model_validate(
        {
            "service": "s=雪",
            "account": " a ",
        }
    )
    assert mapping.root.account == " a "
    assert MacOSKeychainBackend.describe_lookup("token", mapping).disposition is LookupDisposition.CANDIDATE


@pytest.mark.parametrize(
    "mapping",
    [
        "service/account",
        {},
        {"service": "s"},
        {"service": "", "account": "a"},
        {"service": "s", "account": "a\0b"},
        {"service": "s\n", "account": "a"},
        {"service": "s", "account": "a", "password": "must-not-be-configured"},
        {"service": "\ud800", "account": "a"},
        {"service": 4, "account": "a"},
    ],
)
def test_mapping_rejects_missing_unsafe_or_unsupported_input(mapping: object) -> None:
    with pytest.raises(ValidationError):
        MacOSKeychainMapping.model_validate(mapping)


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_timeout_is_finite_and_positive(timeout: float) -> None:
    with pytest.raises(ValidationError):
        MacOSKeychainSourceConfig(name="macos-keychain", timeout=timeout)


def test_factory_static_inspection_and_context_entry_do_no_provider_work(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args, **kwargs):
        pytest.fail("provider started outside selected operation")

    monkeypatch.setattr(backend, "_execute_worker", forbidden)
    MacOSKeychainBackend.backend_readiness()
    MacOSKeychainBackend.describe_lookup("token", _request().mapping)
    with _context():
        pass


def test_wrong_config_is_rejected_without_starting_provider() -> None:
    from agentworks.plugins.azure.keyvault_config import AzureKeyVaultSourceConfig

    with pytest.raises(ConfigError):
        MacOSKeychainBackend.create_client(
            config=AzureKeyVaultSourceConfig(name="azure-keyvault", vault_url="https://example.vault.azure.net"),
            intent=ResolutionIntent(),
            tty_access=TtyInteractionAccess.DISABLED,
            interaction_broker=None,
        )


def test_non_macos_readiness_and_direct_invocation_are_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backend, "_native_available", lambda: False)
    assert not MacOSKeychainBackend.backend_readiness().is_ready
    with _context() as client:
        assert client.resolve((_request(),)) == {"token": BackendFailed(FailureReason.EXTERNAL)}
    with _context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((_request(),)) == {"token": PreviewFailed(FailureReason.EXTERNAL)}


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(backend, "_native_available", lambda: True)
    calls = []

    def install(stdout: bytes, *, stderr: bytes = b"", status: int = 0):
        def run(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, status, stdout, stderr)

        monkeypatch.setattr(backend, "_execute_worker", run)
        return calls

    return install


@pytest.mark.parametrize("tty", list(TtyInteractionAccess))
@pytest.mark.parametrize("preview,allow", [(False, True), (True, False), (True, True)])
def test_single_batch_private_input_and_native_ui_policy(runner, preview: bool, allow: bool, tty) -> None:
    reply = {"kind": "available"} if preview else {"kind": "resolved", "value": "synthetic\r\nvalue"}
    calls = runner(json.dumps({name: reply for name in ("token", "second")}).encode())
    intent = PreviewIntent(OperatorImpact.ALLOW if allow else OperatorImpact.NONE) if preview else ResolutionIntent()
    with _context(intent, tty=tty) as client:
        actual = (
            client.preview((_request(), _request("second")))
            if preview
            else client.resolve((_request(), _request("second")))
        )
    expected = PreviewAvailable() if preview else BackendResolved("synthetic\r\nvalue")
    assert actual == {"token": expected, "second": expected}
    assert len(calls) == 1
    command, options = calls[0]
    assert command == [sys.executable, "-I", "-m", "agentworks.plugins.macos_keychain.worker"]
    assert 0 < options["timeout"] <= 300
    assert "synthetic\r\nvalue" not in repr(command)
    request = json.loads(options["input"])
    assert request["preview"] is preview and request["allow"] is allow
    assert set(request["lookups"]) == {"token", "second"}


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"not json",
        b"[]",
        b"{}",
        b'{"other":{"kind":"missing"}}',
        b'{"token":{"kind":"missing","extra":"private"}}',
        b'{"token":{"kind":"available"}}',
        b'{"token":{"kind":"resolved","value":"bad\\u0000value"}}',
        b'{"token":{"kind":"resolved","value":"\\ud800"}}',
        b'{"token":{"kind":"failed","reason":"made-up"}}',
        b'{"token":{"kind":"failed","reason":"backend-protocol"}}',
        b'{"token":{"kind":"failed","reason":"unexpected"}}',
        b'{"token":{"kind":"missing"},"token":{"kind":"resolved","value":"private"}}',
        b'{"token":{"kind":"indeterminate","reason":"operator-impact-limited"}}',
    ],
)
def test_malformed_or_wrong_intent_replies_fail_closed(runner, raw: bytes, capsys) -> None:
    runner(raw, stderr=b"synthetic-private-error")
    with _context() as client:
        result = client.resolve((_request(),))
    assert result == {"token": BackendFailed(FailureReason.EXTERNAL)}
    assert "synthetic-private" not in repr(result)
    assert capsys.readouterr().out == ""


def test_preview_refuses_value_bearing_reply(runner) -> None:
    runner(b'{"token":{"kind":"resolved","value":"synthetic-private"}}')
    with _context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((_request(),)) == {"token": PreviewFailed(FailureReason.EXTERNAL)}


@pytest.mark.parametrize("status", [1, 9, -9])
def test_failed_child_discards_all_diagnostics(runner, status: int) -> None:
    runner(b"synthetic-private-stdout", stderr=b"synthetic-private-stderr", status=status)
    with _context() as client:
        assert client.resolve((_request(),)) == {"token": BackendFailed(FailureReason.EXTERNAL)}


def test_native_cancel_becomes_user_abort(runner) -> None:
    runner(b"synthetic-private", stderr=b"synthetic-private", status=2)
    with _context() as client, pytest.raises(UserAbort) as error:
        client.resolve((_request(),))
    assert "synthetic-private" not in str(error.value)


@pytest.mark.parametrize(
    "error", [OSError("synthetic-private"), subprocess.TimeoutExpired("worker", 1, output=b"private")]
)
def test_launch_and_timeout_failures_are_closed(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    monkeypatch.setattr(backend, "_native_available", lambda: True)

    def run(*args, **kwargs):
        raise error

    monkeypatch.setattr(backend, "_execute_worker", run)
    with _context() as client:
        result = client.resolve((_request(),))
    reason = (
        FailureReason.DEADLINE_EXCEEDED if isinstance(error, subprocess.TimeoutExpired) else FailureReason.CONNECTIVITY
    )
    assert result == {"token": BackendFailed(reason)}


@pytest.mark.parametrize("error", [KeyboardInterrupt(), UserAbort("cancel")])
def test_parent_cancellation_is_not_converted(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    monkeypatch.setattr(backend, "_native_available", lambda: True)

    def run(*args, **kwargs):
        raise error

    monkeypatch.setattr(backend, "_execute_worker", run)
    with _context() as client, pytest.raises(type(error)) as captured:
        client.resolve((_request(),))
    assert captured.value is error


def test_client_intent_cannot_be_reused_as_other_operation() -> None:
    with _context() as client, pytest.raises(StateError):
        client.preview((_request(),))
    with _context(PreviewIntent(OperatorImpact.NONE)) as client, pytest.raises(StateError):
        client.resolve((_request(),))


@pytest.mark.windows
@pytest.mark.parametrize("preview", [False, True])
def test_actual_child_protocol_with_synthetic_native_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, preview: bool
) -> None:
    original_popen = subprocess.Popen
    cli_root = Path(__file__).resolve().parents[2]
    bootstrap = (
        f"import sys; sys.path.insert(0, {str(cli_root)!r}); "
        "from tests.plugins._keychain_support import FakeKeychain; "
        "from agentworks.plugins.macos_keychain import worker; "
        "worker.NativeKeychain = FakeKeychain; worker.sys.platform = 'darwin'; raise SystemExit(worker.main())"
    )
    home = tmp_path / "home"
    home.mkdir()
    environment = {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "PATH": os.defpath,
        "KEYCHAIN_SYNTHETIC_VALUE": "synthetic-marker\r\n雪\n",
    }
    if sys.platform == "win32":
        environment["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    seen = []

    original_execute = backend._execute_worker

    def popen(command, **kwargs):
        return original_popen([sys.executable, "-I", "-c", bootstrap], env=environment, **kwargs)

    def execute(command, **kwargs):
        completed = original_execute(command, **kwargs)
        seen.append(completed)
        return completed

    monkeypatch.setattr(backend, "_native_available", lambda: True)
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(backend, "_execute_worker", execute)
    with _context(PreviewIntent(OperatorImpact.NONE) if preview else ResolutionIntent()) as client:
        result = client.preview((_request(),)) if preview else client.resolve((_request(),))
    assert seen[0].returncode == 0 and seen[0].stderr == b"", seen[0].stderr
    assert result == {"token": PreviewAvailable() if preview else BackendResolved("synthetic-marker\r\n雪\n")}
    assert (b"synthetic-marker" in seen[0].stdout) is not preview


@pytest.mark.parametrize("preview", [False, True])
def test_late_child_success_cannot_escape_the_source_deadline(runner, monkeypatch: pytest.MonkeyPatch, preview) -> None:
    reply = {"kind": "available"} if preview else {"kind": "resolved", "value": "synthetic"}
    runner(json.dumps({"token": reply}).encode())
    ticks = iter((0.0, 0.0, 301.0))
    monkeypatch.setattr(backend, "_MONOTONIC", lambda: next(ticks))
    with _context(PreviewIntent(OperatorImpact.NONE) if preview else ResolutionIntent()) as client:
        result = client.preview((_request(),)) if preview else client.resolve((_request(),))
    assert result == {
        "token": PreviewFailed(FailureReason.DEADLINE_EXCEEDED)
        if preview
        else BackendFailed(FailureReason.DEADLINE_EXCEEDED)
    }


@pytest.mark.parametrize("preview", [False, True])
def test_exhausted_preparation_budget_prevents_worker_launch(runner, monkeypatch: pytest.MonkeyPatch, preview) -> None:
    calls = runner(b"")
    ticks = iter((0.0, 3.0))
    monkeypatch.setattr(backend, "_MONOTONIC", lambda: next(ticks))
    with _context(PreviewIntent(OperatorImpact.NONE) if preview else ResolutionIntent(), timeout=3) as client:
        result = client.preview((_request(),)) if preview else client.resolve((_request(),))
    assert calls == []
    assert result == {
        "token": PreviewFailed(FailureReason.DEADLINE_EXCEEDED)
        if preview
        else BackendFailed(FailureReason.DEADLINE_EXCEEDED)
    }


def test_worker_receives_only_remaining_source_budget(runner, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = runner(b'{"token":{"kind":"resolved","value":"synthetic"}}')
    ticks = iter((0.0, 1.5, 2.0))
    monkeypatch.setattr(backend, "_MONOTONIC", lambda: next(ticks))
    with _context(timeout=3) as client:
        assert client.resolve((_request(),)) == {"token": BackendResolved("synthetic")}
    assert calls[0][1]["timeout"] == 1.5


def test_actual_child_timeout_kills_and_reaps_the_worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original_popen = subprocess.Popen
    environment = {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "PATH": os.defpath}
    if sys.platform == "win32":
        environment["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    children = []

    def popen(command, **kwargs):
        process = original_popen([sys.executable, "-I", "-c", "import time; time.sleep(30)"], env=environment, **kwargs)
        children.append(process)
        return process

    monkeypatch.setattr(backend, "_native_available", lambda: True)
    monkeypatch.setattr(subprocess, "Popen", popen)
    with _context(timeout=1) as client:
        assert client.resolve((_request(),)) == {"token": BackendFailed(FailureReason.DEADLINE_EXCEEDED)}
    assert len(children) == 1 and children[0].returncode is not None
    assert all(
        stream is not None and stream.closed for stream in (children[0].stdin, children[0].stdout, children[0].stderr)
    )
    if os.name == "posix":
        with pytest.raises(ChildProcessError):
            os.waitpid(children[0].pid, os.WNOHANG)
