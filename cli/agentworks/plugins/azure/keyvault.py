"""Read Azure Key Vault secrets through operation-local SDK clients."""

from __future__ import annotations

import concurrent.futures
import logging
import os
import re
from contextlib import AbstractContextManager, ExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendPreview,
    BackendResolution,
    BackendResolved,
    FailureReason,
    IndeterminateReason,
    InteractionBroker,
    LookupDescription,
    LookupDisposition,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    PreviewIndeterminate,
    PreviewIntent,
    PreviewMissing,
    ResolutionIntent,
    SecretBackend,
    SecretClientIntent,
    SecretLookupRequest,
    SecretSourceClient,
    TtyInteractionAccess,
)
from agentworks.errors import ConfigError, StateError, UserAbort
from agentworks.plugins.azure.keyvault_auth import ambient_credential
from agentworks.plugins.azure.keyvault_config import (
    SECRET_NAME_PATTERN,
    AzureKeyVaultMapping,
    AzureKeyVaultServicePrincipalAuth,
    AzureKeyVaultSourceConfig,
    AzureKeyVaultTagLookup,
    vault_authority,
)
from agentworks.topics import TopicProse

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping
    from types import TracebackType

    from azure.core.credentials import TokenCredential
    from azure.core.exceptions import HttpResponseError
    from azure.keyvault.secrets import SecretClient, SecretProperties
    from pydantic import BaseModel

    from agentworks.resources.graph import Readiness
    from agentworks.schema import AgwModel, AgwRootModel


_INTERACTION_ONLY_SELECTORS = frozenset(
    {
        "dev",
        "azureclicredential",
        "azurepowershellcredential",
        "azuredeveloperclicredential",
        "visualstudiocodecredential",
        "interactivebrowsercredential",
    }
)
"""Documented Azure Identity selectors whose credentials can require operator action."""


@contextmanager
def _quiet_provider_logging() -> Iterator[None]:
    """Contain Azure/MSAL diagnostics during this synchronous provider operation.

    HTTP logging is also disabled per client. Identity emits independent
    credential failure logs, and caller-installed child handlers must not
    expose those diagnostics even when Agentworks debug mode is enabled.
    """
    names = {"azure", "msal", "msal_extensions"}
    names.update(
        name for name in logging.Logger.manager.loggerDict if name.startswith(("azure.", "msal.", "msal_extensions."))
    )
    saved: list[tuple[logging.Logger, list[logging.Handler], bool]] = []
    for name in names:
        logger = logging.getLogger(name)
        saved.append((logger, logger.handlers, logger.propagate))
        logger.handlers = [logging.NullHandler()]
        logger.propagate = False
    try:
        yield
    finally:
        for logger, handlers, propagate in saved:
            logger.handlers = handlers
            logger.propagate = propagate


_PERMISSION_CODES = frozenset({"AccessDenied", "ForbiddenByRbac"})
"""Inner error codes of a 403 that report a missing permission.

A Key Vault 403 carries the code ``Forbidden`` and names its cause in
``innererror``: ``AccessDenied`` under an access policy and
``ForbiddenByRbac`` under Azure RBAC. The others it is known to send are not
about the identity's permissions: ``SecretDisabled`` for a disabled secret,
``ForbiddenByFirewall`` and ``ForbiddenByConnection`` for a network rule.
"""


def _provider_failure(exc: Exception) -> BackendFailed | BackendMissing:
    """Project structured provider input without retaining diagnostic text.

    A 403 is a missing permission only when its inner code says so. Any
    other, including one with no inner code or an unknown one, is a rejected
    lookup: the cause is unproven, and naming a permission would send the
    operator to grant access that may not be missing.
    """
    from azure.core.exceptions import (
        ClientAuthenticationError,
        HttpResponseError,
        ServiceRequestError,
        ServiceResponseError,
    )

    if isinstance(exc, ClientAuthenticationError):
        return BackendFailed(FailureReason.AUTHENTICATION)
    if isinstance(exc, (ServiceRequestError, ServiceResponseError)):
        return BackendFailed(FailureReason.CONNECTIVITY)
    if isinstance(exc, HttpResponseError):
        code = exc.error.code if exc.error is not None else None
        if exc.status_code == 404 and code == "SecretNotFound":
            return BackendMissing()
        if exc.status_code == 401:
            return BackendFailed(FailureReason.AUTHENTICATION)
        if exc.status_code == 403 and _inner_code(exc) in _PERMISSION_CODES:
            return BackendFailed(FailureReason.PERMISSION_DENIED)
        if exc.status_code in (400, 403, 404):
            return BackendFailed(FailureReason.LOOKUP_REJECTED)
    return BackendFailed(FailureReason.EXTERNAL)


def _inner_code(exc: HttpResponseError) -> str | None:
    """The code of the error's ``innererror``, when the provider sent a well-formed one."""
    inner = exc.error.innererror if exc.error is not None else None
    code = inner.get("code") if isinstance(inner, dict) else None
    return code if isinstance(code, str) else None


# An undated candidate sorts older than every dated one.
_UNDATED = datetime.min.replace(tzinfo=UTC)
_UTC_NOW: Callable[[], datetime] = partial(datetime.now, UTC)


def _select_tagged(
    listed: Iterable[SecretProperties], tags: Mapping[str, str], now: datetime
) -> str | BackendFailed | BackendMissing:
    """Name the newest current secret carrying every given tag.

    Newest compares ``created_on``. The listing returns one entry per secret,
    describing its latest version, and Key Vault dates each version
    separately, so this is when that latest version was created and not when
    the secret's name first appeared: a new version of an old secret makes it
    the newest.

    Candidates are enabled and inside their validity window: a secret
    before its ``not_before`` is not current yet, and one at or past its
    ``expires_on`` is no longer current. Managed (certificate-backed)
    secrets are candidates like any other. Two candidates created at the
    same newest time are refused rather than guessed between. A selected
    name outside Key Vault's own name grammar is malformed provider output,
    never an address to read or an identifier to show.
    """
    candidates = [
        properties
        for properties in listed
        if properties.enabled is True
        and tags.items() <= (properties.tags or {}).items()
        and (properties.not_before is None or properties.not_before <= now)
        and (properties.expires_on is None or now < properties.expires_on)
    ]
    if not candidates:
        return BackendMissing()
    newest = max(properties.created_on or _UNDATED for properties in candidates)
    selected = [properties for properties in candidates if (properties.created_on or _UNDATED) == newest]
    if len(selected) != 1:
        return BackendFailed(FailureReason.LOOKUP_REJECTED)
    name = selected[0].name
    if name is None or re.fullmatch(SECRET_NAME_PATTERN, name) is None:
        return BackendFailed(FailureReason.EXTERNAL)
    return name


@dataclass(frozen=True, slots=True)
class _Read:
    """One lookup's result, and the secret a tag lookup selected for it."""

    result: BackendFailed | BackendMissing | BackendResolved
    selected_name: str | None = None


class _AzureKeyVaultClient:
    def __init__(self, config: AzureKeyVaultSourceConfig, intent: SecretClientIntent) -> None:
        self._config = config
        self._intent = intent
        self._resources = ExitStack()
        self._sdk_client: SecretClient | None = None
        self._browser_fallback = False

    def _client(self) -> SecretClient:
        """Open provider resources only after the selected method starts."""
        from azure.core.exceptions import ClientAuthenticationError
        from azure.identity import ClientSecretCredential, InteractiveBrowserCredential
        from azure.keyvault.secrets import SecretClient

        if self._sdk_client is None:
            allow_impact = not isinstance(self._intent, PreviewIntent) or self._intent.impact is OperatorImpact.ALLOW
            auth = self._config.auth
            selector = ""
            if not isinstance(auth, AzureKeyVaultServicePrincipalAuth):
                selector = os.environ.get("AZURE_TOKEN_CREDENTIALS", "").strip().lower()
                if not allow_impact and selector in _INTERACTION_ONLY_SELECTORS:
                    raise ClientAuthenticationError(
                        "selected ambient Azure credential requires broader operator impact"
                    )
            credential: TokenCredential
            if isinstance(auth, AzureKeyVaultServicePrincipalAuth):
                secret = os.environ.get(auth.client_secret_env)
                if not secret or "\0" in secret:
                    raise ClientAuthenticationError("explicit Azure service-principal credential unavailable")
                try:
                    credential = ClientSecretCredential(
                        auth.tenant_id,
                        auth.client_id,
                        secret,
                        authority=vault_authority(self._config.vault_url),
                        connection_timeout=10,
                        read_timeout=30,
                        retry_total=2,
                        logging_enable=False,
                    )
                except ValueError:
                    raise ClientAuthenticationError("explicit Azure service-principal credential invalid") from None
                self._resources.callback(credential.close)
            elif self._browser_fallback or selector == "interactivebrowsercredential":
                self._browser_fallback = True
                credential = InteractiveBrowserCredential(
                    authority=vault_authority(self._config.vault_url),
                    connection_timeout=10,
                    read_timeout=30,
                    retry_total=2,
                    logging_enable=False,
                )
                self._resources.callback(credential.close)
            else:
                exclusions = {"exclude_interactive_browser_credential": True}
                if not allow_impact:
                    exclusions.update(
                        exclude_shared_token_cache_credential=True,
                        exclude_visual_studio_code_credential=True,
                        exclude_broker_credential=True,
                        exclude_cli_credential=True,
                        exclude_powershell_credential=True,
                        exclude_developer_cli_credential=True,
                    )
                credential = ambient_credential(
                    authority=vault_authority(self._config.vault_url),
                    selector=selector,
                    exclusions=exclusions,
                    resources=self._resources,
                )
            self._sdk_client = SecretClient(
                self._config.vault_url,
                credential,
                verify_challenge_resource=True,
                connection_timeout=10,
                read_timeout=30,
                retry_total=2,
                logging_enable=False,
            )
            self._resources.callback(self._sdk_client.close)
        return self._sdk_client

    def _read(self, request: SecretLookupRequest) -> _Read:
        from azure.core.exceptions import ClientAuthenticationError

        mapping = request.mapping
        if not isinstance(mapping, AzureKeyVaultMapping):
            return _Read(BackendFailed(FailureReason.INVALID_MAPPING))
        lookup = mapping.root
        authentication_failed = False
        value: object = None
        selected: str | BackendFailed | BackendMissing | None = None
        try:
            if isinstance(lookup, AzureKeyVaultTagLookup):
                selected = _select_tagged(self._client().list_properties_of_secrets(), lookup.tags, _UTC_NOW())
                if not isinstance(selected, str):
                    return _Read(selected)
                value = self._client().get_secret(selected).value
            else:
                value = self._client().get_secret(lookup.name, lookup.version).value
        except (UserAbort, concurrent.futures.CancelledError):
            raise
        except ClientAuthenticationError:
            authentication_failed = True
        except Exception as exc:
            failure = _provider_failure(exc)
            if isinstance(failure, BackendMissing) and isinstance(lookup, AzureKeyVaultTagLookup):
                # Only "no candidate" proves a tag lookup absent. A not-found
                # answer to the listing, or to the read of a selected secret
                # deleted since, leaves an older candidate possibly current.
                return _Read(BackendFailed(FailureReason.LOOKUP_REJECTED))
            return _Read(failure)
        if authentication_failed:
            allow_impact = not isinstance(self._intent, PreviewIntent) or self._intent.impact is OperatorImpact.ALLOW
            if (
                allow_impact
                and not isinstance(self._config.auth, AzureKeyVaultServicePrincipalAuth)
                and not self._browser_fallback
            ):
                # A deployed DAC credential can stop its chain before browser
                # auth. Keep the browser fallback explicit and once per turn.
                self._browser_fallback = True
                self._sdk_client = None
                return self._read(request)
            return _Read(BackendFailed(FailureReason.AUTHENTICATION))
        if type(value) is not str or "\0" in value:
            return _Read(BackendFailed(FailureReason.MALFORMED_VALUE))
        return _Read(BackendResolved(value), selected if isinstance(selected, str) else None)

    def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
        if not isinstance(self._intent, PreviewIntent):
            raise StateError("resolution client cannot perform preview")
        results: dict[str, BackendPreview] = {}
        with _quiet_provider_logging():
            for request in requests:
                read = self._read(request)
                result = read.result
                if isinstance(result, BackendResolved):
                    results[request.name] = PreviewAvailable(read.selected_name)
                elif isinstance(result, BackendMissing):
                    results[request.name] = PreviewMissing()
                else:
                    if (
                        self._intent.impact is OperatorImpact.NONE
                        and not isinstance(self._config.auth, AzureKeyVaultServicePrincipalAuth)
                        and result.reason is FailureReason.AUTHENTICATION
                    ):
                        results[request.name] = PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)
                    else:
                        results[request.name] = PreviewFailed(result.reason)
        return results

    def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
        if not isinstance(self._intent, ResolutionIntent):
            raise StateError("preview client cannot perform resolution")
        with _quiet_provider_logging():
            return {request.name: self._read(request).result for request in requests}

    def close(self) -> None:
        with _quiet_provider_logging():
            self._resources.close()


class _AzureKeyVaultContext(AbstractContextManager[SecretSourceClient]):
    def __init__(self, config: AzureKeyVaultSourceConfig, intent: SecretClientIntent) -> None:
        self._config = config
        self._intent = intent
        self._client: _AzureKeyVaultClient | None = None

    def __enter__(self) -> SecretSourceClient:
        self._client = _AzureKeyVaultClient(self._config, self._intent)
        return self._client

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._client is not None:
            self._client.close()


class AzureKeyVaultBackend(SecretBackend):
    """Resolve declared secrets from Azure Key Vault."""

    name: ClassVar[str] = "azure-keyvault"
    description: ClassVar[str] = "reads Azure Key Vault secrets using Azure credentials"
    contract_version: ClassVar[int] = 3
    supports_tty_interaction: ClassVar[bool] = False
    config_model: ClassVar[type[AgwModel]] = AzureKeyVaultSourceConfig
    mapping_model: ClassVar[type[AgwRootModel[Any]]] = AzureKeyVaultMapping
    prose: ClassVar[TopicProse | None] = TopicProse(
        title="Azure Key Vault",
        overview="""
        Reads declared secrets from a configured vault. In
        `backend_mappings.<source-name>`, a bare string selects the Azure secret
        name at its latest version. A table with `name` and `version` pins one
        version. A table with `tags` instead selects the newest enabled,
        currently valid secret carrying every given tag, including
        certificate-backed secrets, and reads its latest version; use it for a
        credential whose name changes at rotation. Newest means the secret
        whose latest version was created most recently, so adding a version to
        an old secret makes it the newest. Two matches whose latest versions
        were created at the same time are refused as a rejected lookup. An
        available preview names the selected secret.

        Only the absence of any match is ordinary absence. A not-found listing
        or read is a rejected lookup, and a permission the identity lacks is
        reported as denied. Reading by name needs `secrets/getSecret` under
        Azure RBAC or `get` under an access policy. A tag lookup also lists the
        vault, which needs `secrets/readMetadata` or `list`. The Key Vault
        Secrets User role on the vault grants both; Key Vault Reader grants
        only the listing.
        Authentication belongs to the source. Preview never returns the secret
        value.

        Ambient authentication tries the default credential chain, then browser
        login on authentication failure when operator impact is permitted.
        Explicit service-principal mode selects one identity and never falls
        back to another credential.

        See Microsoft's Azure Key Vault and Azure Identity documentation for
        vault permissions and provider authentication setup.
        """,
    )

    @classmethod
    def backend_readiness(cls) -> Readiness:
        from agentworks.resources.graph import Readiness

        return Readiness.ready()

    @classmethod
    def describe_lookup(cls, secret_name: str, mapping: BaseModel | None) -> LookupDescription:
        if not isinstance(mapping, AzureKeyVaultMapping):
            return LookupDescription(LookupDisposition.NOT_APPLICABLE, None)
        lookup = mapping.root
        if isinstance(lookup, AzureKeyVaultTagLookup):
            # A secret name cannot contain a space, so this never reads as one.
            identifier = "tags " + ",".join(f"{key}={value}" for key, value in sorted(lookup.tags.items()))
        else:
            identifier = lookup.name
            if lookup.version is not None:
                identifier += "/" + lookup.version
        return LookupDescription(LookupDisposition.CANDIDATE, identifier)

    @classmethod
    def create_client(
        cls,
        *,
        config: AgwModel,
        intent: SecretClientIntent,
        tty_access: TtyInteractionAccess,
        interaction_broker: InteractionBroker | None,
    ) -> AbstractContextManager[SecretSourceClient]:
        if not isinstance(config, AzureKeyVaultSourceConfig):
            raise ConfigError("azure-keyvault received the wrong source config model")
        return _AzureKeyVaultContext(config, intent)
