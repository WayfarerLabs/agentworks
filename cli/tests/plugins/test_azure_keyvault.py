"""Key Vault source behavior through the real Azure SDK and resolver."""

from __future__ import annotations

import concurrent.futures
import io
import logging

import azure.identity
import azure.keyvault.secrets
import pytest
import requests
from azure.core.exceptions import ClientAuthenticationError
from pydantic import ValidationError

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendResolved,
    FailureReason,
    IndeterminateReason,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    PreviewIndeterminate,
    PreviewIntent,
    ResolutionIntent,
    TtyInteractionAccess,
)
from agentworks.errors import UserAbort
from agentworks.plugins.azure.keyvault import AzureKeyVaultBackend
from agentworks.plugins.azure.keyvault_config import (
    AzureKeyVaultMapping,
    AzureKeyVaultSourceConfig,
    vault_authority,
)
from agentworks.secrets import SecretDecl
from agentworks.secrets.outcomes import ResolutionStatus
from agentworks.secrets.resolve import resolve_batch
from tests.plugins._keyvault_sdk_support import (
    _CHALLENGE,
    _SDK,
    _VAULT,
    _VERSION,
    _context,
    _Credential,
    _forbidden,
    _request,
    _resolve_with_fallback,
    _source,
)


def _principal_config(variable: str | None = None) -> AzureKeyVaultSourceConfig:
    auth = {"mode": "service-principal", "tenant_id": "tenant-id", "client_id": "client-id"}
    if variable is not None:
        auth["client_secret_env"] = variable
    return AzureKeyVaultSourceConfig.model_validate({"name": "azure-keyvault", "vault_url": _VAULT, "auth": auth})


@pytest.mark.parametrize("preview", [False, True])
def test_explicit_principal_reads_its_environment_only_during_operation(
    monkeypatch: pytest.MonkeyPatch, preview: bool
) -> None:
    sdk = _SDK(monkeypatch, [(200, {}, {"value": "resolved"})])
    config = _principal_config("AGW_KEYVAULT_BOOTSTRAP")
    monkeypatch.setenv("AGW_KEYVAULT_BOOTSTRAP", "old-value")
    intent = PreviewIntent(OperatorImpact.NONE) if preview else ResolutionIntent()
    with _context(intent, config=config) as client:
        monkeypatch.setenv("AGW_KEYVAULT_BOOTSTRAP", "selected-value")
        if preview:
            assert client.preview((_request(),)) == {"token": PreviewAvailable()}
        else:
            assert client.resolve((_request(),)) == {"token": BackendResolved("resolved")}
    assert sdk.principal_inputs == [("tenant-id", "client-id", "selected-value")]
    assert sdk.credential_options == []
    assert sdk.credentials[0].closed
    assert "selected-value" not in repr(config)


@pytest.mark.parametrize("value", [None, ""])
@pytest.mark.parametrize("preview", [False, True])
def test_missing_explicit_principal_credentials_fail_without_fallback(
    monkeypatch: pytest.MonkeyPatch, value: str | None, preview: bool
) -> None:
    sdk = _SDK(monkeypatch, [(200, {}, {"value": "unused"})])
    if value is None:
        monkeypatch.delenv("AZURE_CLIENT_SECRET", raising=False)
    else:
        monkeypatch.setenv("AZURE_CLIENT_SECRET", value)
    intent = PreviewIntent(OperatorImpact.NONE) if preview else ResolutionIntent()
    with _context(intent, config=_principal_config()) as client:
        if preview:
            assert client.preview((_request(),)) == {"token": PreviewFailed(FailureReason.AUTHENTICATION)}
        else:
            assert client.resolve((_request(),)) == {"token": BackendFailed(FailureReason.AUTHENTICATION)}
    assert sdk.principal_inputs == []
    assert sdk.credential_options == []
    assert sdk.adapter.urls == []


@pytest.mark.parametrize("preview", [False, True])
def test_rejected_explicit_principal_is_definitive_and_never_falls_back(
    monkeypatch: pytest.MonkeyPatch, preview: bool
) -> None:
    sdk = _SDK(monkeypatch, [(401, _CHALLENGE, {})])
    sdk.credential_error = ClientAuthenticationError("sensitive-bootstrap-value")
    monkeypatch.setenv("AZURE_CLIENT_SECRET", "sensitive-bootstrap-value")
    intent = PreviewIntent(OperatorImpact.NONE) if preview else ResolutionIntent()
    with _context(intent, config=_principal_config()) as client:
        if preview:
            assert client.preview((_request(),)) == {"token": PreviewFailed(FailureReason.AUTHENTICATION)}
        else:
            assert client.resolve((_request(),)) == {"token": BackendFailed(FailureReason.AUTHENTICATION)}
    assert sdk.credential_options == []
    assert sdk.credentials[0].closed


@pytest.mark.parametrize("variable", ["AW_SECRET_AZURE_CLIENT_SECRET", "aw_secret_test", "bad-name", "", "NAME=VALUE"])
def test_invalid_or_reserved_bootstrap_variables_fail_configuration(variable: str) -> None:
    with pytest.raises(ValidationError):
        _principal_config(variable)


def test_missing_principal_bootstrap_stops_the_source_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AZURE_CLIENT_SECRET", raising=False)
    batch = _resolve_with_fallback(monkeypatch, "npm-token", config=_principal_config())
    assert batch.outcomes[0].status is ResolutionStatus.FAILED
    assert batch.outcomes[0].reason is FailureReason.AUTHENTICATION
    assert batch.outcomes[0].source == "work-kv"


@pytest.mark.parametrize("value", ["", "  text \r\n", "line1\nline2\n", "café 🔑"])
def test_exact_values_and_value_free_preview(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    sdk = _SDK(monkeypatch, [(200, {}, {"value": value})])
    with _context(ResolutionIntent()) as client:
        result = client.resolve((_request(),))
    assert result == {"token": BackendResolved(value)}
    assert sdk.credentials[0].closed
    assert sdk.adapter.closed
    with _context(PreviewIntent(OperatorImpact.NONE)) as client:
        preview = client.preview((_request(),))
    assert preview == {"token": PreviewAvailable()}
    assert sdk.credentials[-1].closed
    assert sdk.adapter.methods == ["GET", "GET"]


def test_version_selection_and_one_client_per_source_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    sdk = _SDK(monkeypatch, [(200, {}, {"value": "resolved"})])
    with _context(ResolutionIntent()) as client:
        client.resolve((_request(), _request({"name": "pinned", "version": _VERSION}, name="pinned")))
    assert len(sdk.credentials) == 1
    assert len(sdk.client_options) == 1
    assert "/secrets/npm-token/?" in sdk.adapter.urls[0]
    assert f"/secrets/pinned/{_VERSION}?" in sdk.adapter.urls[1]
    assert sdk.client_options[0]["verify_challenge_resource"] is True


@pytest.mark.parametrize(
    ("status", "code", "falls_through"),
    [(404, "SecretNotFound", True), (404, "VaultNotFound", False), (404, "Unknown", False), (403, "Forbidden", False)],
)
def test_only_proven_secret_absence_falls_through(
    monkeypatch: pytest.MonkeyPatch, status: int, code: str, falls_through: bool
) -> None:
    _SDK(monkeypatch, [(status, {}, {"error": {"code": code, "message": "sensitive-provider-text"}})])
    batch = _resolve_with_fallback(monkeypatch, "npm-token")
    if falls_through:
        assert batch.complete_or_raise() == {"token": "fallback-value"}
        assert batch.outcomes[0].source == "env-var"
    else:
        assert batch.outcomes[0].status is ResolutionStatus.FAILED
        assert batch.outcomes[0].reason is FailureReason.LOOKUP_REJECTED
        assert batch.outcomes[0].source == "work-kv"
    assert "sensitive-provider-text" not in repr(batch)


@pytest.mark.parametrize(
    ("inner_code", "reason"),
    [
        ("AccessDenied", FailureReason.PERMISSION_DENIED),
        ("ForbiddenByRbac", FailureReason.PERMISSION_DENIED),
        ("SecretDisabled", FailureReason.LOOKUP_REJECTED),
        ("ForbiddenByFirewall", FailureReason.LOOKUP_REJECTED),
        ("ForbiddenByConnection", FailureReason.LOOKUP_REJECTED),
        ("Unrecognized", FailureReason.LOOKUP_REJECTED),
        (None, FailureReason.LOOKUP_REJECTED),
    ],
)
def test_only_a_proven_permission_refusal_is_permission_denied(
    monkeypatch: pytest.MonkeyPatch, inner_code: str | None, reason: FailureReason
) -> None:
    _SDK(monkeypatch, [_forbidden(inner_code)])
    batch = _resolve_with_fallback(monkeypatch, "npm-token")
    assert batch.outcomes[0].status is ResolutionStatus.FAILED
    assert batch.outcomes[0].reason is reason
    assert batch.outcomes[0].source == "work-kv"
    assert "sensitive-provider-text" not in repr(batch)
    with _context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((_request(),)) == {"token": PreviewFailed(reason)}


@pytest.mark.parametrize("innererror", [None, "AccessDenied", {"code": ["AccessDenied"]}])
def test_a_malformed_inner_error_proves_no_missing_permission(
    monkeypatch: pytest.MonkeyPatch, innererror: object
) -> None:
    _SDK(monkeypatch, [(403, {}, {"error": {"code": "Forbidden", "message": "m", "innererror": innererror}})])
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request(),)) == {"token": BackendFailed(FailureReason.LOOKUP_REJECTED)}


@pytest.mark.parametrize("value", [None, "bad\0value"])
def test_malformed_values_fail_preview_and_resolution(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    _SDK(monkeypatch, [(200, {}, {"value": value})])
    with _context(ResolutionIntent()) as client:
        result = client.resolve((_request(),))
    assert result == {"token": BackendFailed(FailureReason.MALFORMED_VALUE)}
    with _context(PreviewIntent(OperatorImpact.ALLOW)) as client:
        preview = client.preview((_request(),))
    assert preview == {"token": PreviewFailed(FailureReason.MALFORMED_VALUE)}


@pytest.mark.parametrize("impact", [OperatorImpact.NONE, OperatorImpact.ALLOW])
def test_preview_authentication_obeys_impact_ceiling(monkeypatch: pytest.MonkeyPatch, impact: OperatorImpact) -> None:
    sdk = _SDK(monkeypatch, [(401, _CHALLENGE, {})])
    sdk.credential_error = ClientAuthenticationError("sensitive-auth-detail")
    with _context(PreviewIntent(impact)) as client:
        result = client.preview((_request(),))
    if impact is OperatorImpact.NONE:
        assert result == {"token": PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)}
    else:
        assert result == {"token": PreviewFailed(FailureReason.AUTHENTICATION)}
    assert sdk.credentials[0].closed


def test_construction_readiness_and_description_do_not_start_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("provider constructed before selected operation")

    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", forbidden)
    monkeypatch.setattr(azure.keyvault.secrets, "SecretClient", forbidden)
    with _context(ResolutionIntent()):
        pass
    assert AzureKeyVaultBackend.backend_readiness().is_ready
    assert AzureKeyVaultBackend.describe_lookup("token", None).identifier is None
    described = AzureKeyVaultBackend.describe_lookup("token", _request({"name": "pinned", "version": _VERSION}).mapping)
    assert described.identifier == f"pinned/{_VERSION}"
    tagged = _request({"tags": {"sponsor": "jane doe", "agent": "build-bot"}}).mapping
    assert AzureKeyVaultBackend.describe_lookup("token", tagged).identifier == "tags agent=build-bot,sponsor=jane doe"


def test_provider_logs_are_contained_and_logging_is_restored(monkeypatch: pytest.MonkeyPatch) -> None:
    sdk = _SDK(monkeypatch, [(200, {}, {"value": "secret-value"})])
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    logger = logging.getLogger("azure.identity.keyvault-test")
    monkeypatch.setattr(logger, "handlers", [handler])
    monkeypatch.setattr(logger, "level", logging.DEBUG)
    monkeypatch.setenv("AGW_DEBUG", "1")

    def noisy_credential(**kwargs: object) -> _Credential:
        logger.exception("sensitive-provider-message")
        logging.getLogger("msal.new.keyvault-test").warning("secret-value")
        credential = _Credential()
        sdk.credentials.append(credential)
        return credential

    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", noisy_credential)
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request(),)) == {"token": BackendResolved("secret-value")}
    assert output.getvalue() == ""
    assert logger.handlers == [handler]
    logger.warning("logging-restored")
    assert "logging-restored" in output.getvalue()


@pytest.mark.parametrize(
    "error", [requests.ConnectionError("sensitive-network-detail"), requests.ReadTimeout("secret")]
)
def test_transport_failures_remain_value_free_failures(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    sdk = _SDK(monkeypatch, [error])
    with _context(ResolutionIntent()) as client:
        result = client.resolve((_request(),))
    assert result == {"token": BackendFailed(FailureReason.CONNECTIVITY)}
    assert sdk.credentials[0].closed


def test_partial_provider_construction_is_closed_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    sdk = _SDK(monkeypatch, [(200, {}, {"value": "unused"})])
    sdk.client_error = ValueError("sensitive-construction-detail")
    with _context(ResolutionIntent()) as client:
        result = client.resolve((_request(),))
    assert result == {"token": BackendFailed(FailureReason.EXTERNAL)}
    assert sdk.credentials[0].closed


def test_cleanup_failure_does_not_change_primary_resolution_or_leak(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sdk = _SDK(monkeypatch, [(200, {}, {"value": "resolved"})])

    def broken_close(self: _Credential) -> None:
        self.closed = True
        logging.getLogger("azure.identity").error("sensitive-cleanup-detail")
        raise ValueError("sensitive-cleanup-detail")

    monkeypatch.setattr(_Credential, "close", broken_close)
    batch = resolve_batch(
        [SecretDecl(name="token", description="test", backend_mappings={"work-kv": "npm-token"})],
        [_source()],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    assert batch.complete_or_raise() == {"token": "resolved"}
    assert sdk.credentials[0].closed
    assert sdk.adapter.closed
    captured = capsys.readouterr()
    assert "sensitive-cleanup-detail" not in captured.out + captured.err


@pytest.mark.parametrize("error", [KeyboardInterrupt(), UserAbort("cancelled"), concurrent.futures.CancelledError()])
def test_cancellation_closes_credentials_and_preserves_exit(
    monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    sdk = _SDK(monkeypatch, [(200, {}, {"value": "unused"})])
    sdk.client_error = error
    with pytest.raises(type(error)), _context(ResolutionIntent()) as client:
        client.resolve((_request(),))
    assert sdk.credentials[0].closed


@pytest.mark.parametrize(
    "url",
    [
        "http://safe-vault.vault.azure.net",
        "https://safe-vault.vault.azure.net.evil.test",
        "https://user@safe-vault.vault.azure.net",
        "https://safe-vault.vault.azure.net:8443",
        "https://safe-vault.vault.azure.net/secrets/token",
        "https://127.0.0.1",
        "https://safe--vault.vault.azure.net",
        "https://safe-vault.vault.azure.net?token=value",
    ],
)
def test_invalid_vault_endpoints_are_rejected_before_provider_work(url: str) -> None:
    with pytest.raises(ValidationError):
        AzureKeyVaultSourceConfig(name="azure-keyvault", vault_url=url)


@pytest.mark.parametrize(
    ("suffix", "authority"),
    [
        ("vault.azure.net", "login.microsoftonline.com"),
        ("vault.usgovcloudapi.net", "login.microsoftonline.us"),
        ("vault.azure.cn", "login.chinacloudapi.cn"),
    ],
)
def test_supported_vaults_select_their_authentication_authority(suffix: str, authority: str) -> None:
    config = AzureKeyVaultSourceConfig(name="azure-keyvault", vault_url=f"https://safe-vault.{suffix}/")
    assert vault_authority(config.vault_url) == authority


@pytest.mark.parametrize(
    "mapping", ["", "bad/name", {"name": "token", "version": "latest"}, {"name": "token", "unexpected": "value"}]
)
def test_invalid_mapping_input_is_rejected(mapping: object) -> None:
    with pytest.raises(ValidationError):
        AzureKeyVaultMapping.model_validate(mapping)
