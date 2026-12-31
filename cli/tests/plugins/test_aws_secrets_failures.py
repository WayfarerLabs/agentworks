"""Structured AWS refusals retain their cause through preview and resolution."""

from __future__ import annotations

import pytest
from botocore.exceptions import ClientError

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    FailureReason,
    OperatorImpact,
    PreviewFailed,
    PreviewIntent,
    ResolutionIntent,
    TtyInteractionAccess,
)
from agentworks.errors import AuthorizationError
from agentworks.plugins.aws.secrets import AwsSecretsManagerBackend
from agentworks.plugins.aws.secrets_config import AwsSecretsSourceConfig
from agentworks.resources.graph import Readiness
from agentworks.schema import CapabilityBlock
from agentworks.secrets import SecretDecl, SecretSourceDecl
from agentworks.secrets.outcomes import ResolutionFailed
from agentworks.secrets.preview import preview_batch
from agentworks.secrets.resolve import ActiveSource, resolve_batch
from tests.plugins.test_aws_secrets import SDK, context, item, request


def refusal(code: str, operation: str, *, status: int = 400) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic-sensitive-provider-detail"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        operation,
    )


@pytest.mark.parametrize("code", ["AccessDeniedException", "NotAuthorized"])
@pytest.mark.parametrize("listing", [False, True])
@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("status", [400, 403])
def test_permission_denial_uses_native_code_and_operation(
    monkeypatch: pytest.MonkeyPatch, code: str, listing: bool, preview: bool, status: int
) -> None:
    sdk = SDK(monkeypatch, [{"SecretList": [item()]}])
    error = refusal(code, "ListSecrets" if listing else "GetSecretValue", status=status)
    if listing:
        sdk.list_error = error
    else:
        sdk.error = error
    lookups = (request({"tags": {"app": ""}} if listing else "token"),)
    with context(PreviewIntent(OperatorImpact.NONE) if preview else ResolutionIntent()) as client:
        result = client.preview(lookups) if preview else client.resolve(lookups)
    expected = (
        PreviewFailed(FailureReason.PERMISSION_DENIED) if preview else BackendFailed(FailureReason.PERMISSION_DENIED)
    )
    assert result == {"token": expected}
    assert len(sdk.calls) == 1
    assert sdk.closed == 1
    assert "synthetic-sensitive-provider-detail" not in repr(result)


@pytest.mark.parametrize(
    "code,operation,reason",
    [
        ("AccessDenied", "GetSecretValue", FailureReason.LOOKUP_REJECTED),
        ("DecryptionFailure", "GetSecretValue", FailureReason.LOOKUP_REJECTED),
        ("UnknownError", "GetSecretValue", FailureReason.EXTERNAL),
        ("AccessDeniedException", "GetRoleCredentials", FailureReason.LOOKUP_REJECTED),
        ("NotAuthorized", "GetRoleCredentials", FailureReason.EXTERNAL),
        ("ExpiredTokenException", "GetSecretValue", FailureReason.AUTHENTICATION),
        ("ResourceNotFoundException", "GetRoleCredentials", FailureReason.LOOKUP_REJECTED),
    ],
)
@pytest.mark.parametrize("preview", [False, True])
def test_ambiguous_refusal_and_credential_errors_do_not_become_permission_denial(
    monkeypatch: pytest.MonkeyPatch, code: str, operation: str, reason: FailureReason, preview: bool
) -> None:
    sdk = SDK(monkeypatch)
    sdk.error = refusal(code, operation, status=403)
    with context(PreviewIntent(OperatorImpact.NONE) if preview else ResolutionIntent()) as client:
        result = client.preview((request(),)) if preview else client.resolve((request(),))
    assert result == {"token": PreviewFailed(reason) if preview else BackendFailed(reason)}
    assert "synthetic-sensitive-provider-detail" not in repr(result)


@pytest.mark.parametrize("listing", [False, True])
@pytest.mark.parametrize("preview", [False, True])
def test_permission_denial_survives_core_normalization_and_stops_fallback(
    monkeypatch: pytest.MonkeyPatch, listing: bool, preview: bool
) -> None:
    sdk = SDK(monkeypatch)
    error = refusal("AccessDeniedException", "ListSecrets" if listing else "GetSecretValue")
    if listing:
        sdk.list_error = error
    else:
        sdk.error = error
    sources = [
        ActiveSource(
            source=SecretSourceDecl(name=name, backend=CapabilityBlock.of("aws-secrets-manager", region="us-east-1")),
            backend_class=AwsSecretsManagerBackend,
            config=AwsSecretsSourceConfig(name="aws-secrets-manager", region="us-east-1"),
            readiness=Readiness.ready(),
        )
        for name in ("first", "fallback")
    ]
    secret = SecretDecl(
        name="token",
        description="test credential",
        backend_mappings={source.name: {"tags": {"app": ""}} if listing else "token" for source in sources},
    )
    if preview:
        result = preview_batch(
            [secret],
            sources,
            impact=OperatorImpact.NONE,
            tty_access=TtyInteractionAccess.DISABLED,
            interaction_broker=None,
        )["token"]
        assert result.result == PreviewFailed(FailureReason.PERMISSION_DENIED)
        assert result.source == "first"
        assert len(result.attempts) == 1
    else:
        batch = resolve_batch([secret], sources, tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None)
        assert batch.outcomes[0].result == ResolutionFailed(FailureReason.PERMISSION_DENIED)
        assert batch.outcomes[0].source == "first"
        assert batch.selected_identifiers == {}
        with pytest.raises(AuthorizationError) as caught:
            batch.complete_or_raise()
        assert caught.value.__cause__ is None
        assert "synthetic-sensitive-provider-detail" not in str(caught.value)
        assert "synthetic-sensitive-provider-detail" not in (caught.value.hint or "")
    assert len(sdk.calls) == 1
    assert sdk.opened == sdk.closed == 1
