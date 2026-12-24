"""The real Key Vault SDK client over a scripted HTTP adapter and synthetic credentials."""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Any

import azure.identity
import azure.keyvault.secrets
import pytest
import requests
from azure.core.credentials import AccessToken
from azure.core.pipeline.transport import RequestsTransport

from agentworks.capabilities.secret_backend import (
    EnvVarBackend,
    EnvVarSourceConfig,
    PreviewIntent,
    ResolutionIntent,
    SecretLookupRequest,
    SecretSourceClient,
    TtyInteractionAccess,
)
from agentworks.plugins.azure.keyvault import AzureKeyVaultBackend
from agentworks.plugins.azure.keyvault_config import AzureKeyVaultMapping, AzureKeyVaultSourceConfig
from agentworks.resources.graph import Readiness
from agentworks.schema import CapabilityBlock
from agentworks.secrets import SecretDecl, SecretSourceDecl
from agentworks.secrets.resolve import ActiveSource, ResolutionBatch, resolve_batch
from tests._azure_scripted_transport import _Answer, _ScriptedAdapter

_VAULT = "https://agw-test-kv.vault.azure.net"
_VERSION = "0123456789abcdef0123456789abcdef"
_CHALLENGE = {
    "WWW-Authenticate": 'Bearer authorization="https://login.microsoftonline.com/tenant", resource="https://vault.azure.net"'
}


def _forbidden(inner_code: str | None) -> _Answer:
    """A 403 as Key Vault sends it: always ``Forbidden``, with the cause in ``innererror``."""
    error: dict[str, Any] = {"code": "Forbidden", "message": "sensitive-provider-text"}
    if inner_code is not None:
        error["innererror"] = {"code": inner_code}
    return (403, {}, {"error": error})


class _Adapter(_ScriptedAdapter):
    def __init__(self, answers: list[_Answer]) -> None:
        super().__init__(answers)
        self.urls: list[str] = []
        self.closed = False

    def send(self, request: requests.PreparedRequest, *args: object, **kwargs: object) -> requests.Response:
        self.urls.append(str(request.url))
        return super().send(request, *args, **kwargs)

    def close(self) -> None:
        self.closed = True


class _Credential:
    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error
        self.closed = False

    def get_token(self, *scopes: str, **kwargs: object) -> AccessToken:
        if self.error is not None:
            raise self.error
        return AccessToken("test-token", 2**31)

    def close(self) -> None:
        self.closed = True


class _SDK:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, answers: list[_Answer]) -> None:
        monkeypatch.delenv("AZURE_TOKEN_CREDENTIALS", raising=False)
        monkeypatch.delenv("AZURE_CLIENT_CERTIFICATE_PATH", raising=False)
        monkeypatch.delenv("AZURE_FEDERATED_TOKEN_FILE", raising=False)
        self.adapter = _Adapter(answers)
        self.credential_error: BaseException | None = None
        self.credentials: list[_Credential] = []
        self.credential_options: list[dict[str, Any]] = []
        self.principal_inputs: list[tuple[str, str, str]] = []
        self.client_options: list[dict[str, Any]] = []
        self.client_error: BaseException | None = None
        real_client = azure.keyvault.secrets.SecretClient

        def credential(**kwargs: Any) -> _Credential:
            self.credential_options.append(kwargs)
            result = _Credential(self.credential_error)
            self.credentials.append(result)
            return result

        def client(*args: Any, **kwargs: Any) -> azure.keyvault.secrets.SecretClient:
            self.client_options.append(kwargs.copy())
            if self.client_error is not None:
                raise self.client_error
            session = requests.Session()
            session.mount("https://", self.adapter)
            kwargs["transport"] = RequestsTransport(session=session, session_owner=True)
            return real_client(*args, **kwargs)

        def principal(tenant_id: str, client_id: str, client_secret: str, **kwargs: Any) -> _Credential:
            self.principal_inputs.append((tenant_id, client_id, client_secret))
            result = _Credential(self.credential_error)
            self.credentials.append(result)
            return result

        monkeypatch.setattr(azure.identity, "DefaultAzureCredential", credential)
        monkeypatch.setattr(azure.identity, "InteractiveBrowserCredential", credential)
        monkeypatch.setattr(azure.identity, "ClientSecretCredential", principal)
        monkeypatch.setattr(azure.keyvault.secrets, "SecretClient", client)


def _request(mapping: object = "npm-token", *, name: str = "token") -> SecretLookupRequest:
    return SecretLookupRequest(name, AzureKeyVaultMapping.model_validate(mapping))


def _context(
    intent: PreviewIntent | ResolutionIntent,
    *,
    config: AzureKeyVaultSourceConfig | None = None,
) -> AbstractContextManager[SecretSourceClient]:
    return AzureKeyVaultBackend.create_client(
        config=config or AzureKeyVaultSourceConfig(name="azure-keyvault", vault_url=_VAULT),
        intent=intent,
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )


def _source(config: AzureKeyVaultSourceConfig | None = None) -> ActiveSource:
    config = config or AzureKeyVaultSourceConfig(name="azure-keyvault", vault_url=_VAULT)
    return ActiveSource(
        source=SecretSourceDecl(
            name="work-kv", backend=CapabilityBlock.of("azure-keyvault", **config.model_dump(exclude={"name"}))
        ),
        backend_class=AzureKeyVaultBackend,
        config=config,
        readiness=Readiness.ready(),
    )


def _resolve_with_fallback(
    monkeypatch: pytest.MonkeyPatch, mapping: str | dict[str, Any], *, config: AzureKeyVaultSourceConfig | None = None
) -> ResolutionBatch:
    """Resolve one secret mapped to the Key Vault source, then to an env-var source holding ``fallback-value``."""
    monkeypatch.setenv("AGW_KEYVAULT_FALLBACK", "fallback-value")
    fallback = ActiveSource(
        source=SecretSourceDecl(name="env-var", backend=CapabilityBlock.of("env-var")),
        backend_class=EnvVarBackend,
        config=EnvVarSourceConfig(name="env-var"),
        readiness=Readiness.ready(),
    )
    secret = SecretDecl(
        name="token",
        description="test",
        backend_mappings={"work-kv": mapping, "env-var": "AGW_KEYVAULT_FALLBACK"},
    )
    return resolve_batch(
        [secret], [_source(config), fallback], tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None
    )
