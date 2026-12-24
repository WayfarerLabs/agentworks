"""AWS Secrets Manager reads with operation-local credentials and tag selection."""

from __future__ import annotations

import concurrent.futures
import logging
import subprocess
from contextlib import AbstractContextManager, ExitStack, contextmanager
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
from agentworks.plugins.aws.secrets_config import AwsSecretsMapping, AwsSecretsSourceConfig, AwsSecretTagLookup
from agentworks.plugins.aws.secrets_tags import select_tagged
from agentworks.topics import TopicProse

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from types import TracebackType

    from pydantic import BaseModel

    from agentworks.resources.graph import Readiness
    from agentworks.schema import AgwModel, AgwRootModel


@contextmanager
def _quiet_provider_logging() -> Iterator[None]:
    """Contain native SDK, transport and credential diagnostics, including children."""
    roots = ("botocore", "boto3", "urllib3", "s3transfer", "awscrt")
    names = set(roots)
    names.update(
        name for name in logging.Logger.manager.loggerDict if name.startswith(tuple(root + "." for root in roots))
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


def _provider_failure(exc: Exception, *, reading_value: bool) -> BackendFailed | BackendMissing:
    """Project structured native errors without retaining provider diagnostic text."""
    from botocore.exceptions import (
        ClientError,
        ConfigParseError,
        ConnectionError,
        CredentialRetrievalError,
        HTTPClientError,
        InvalidConfigError,
        NoCredentialsError,
        ParamValidationError,
        PartialCredentialsError,
        ProfileNotFound,
        SSOTokenLoadError,
        TokenRetrievalError,
        UnauthorizedSSOTokenError,
    )

    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code")
        if code == "ResourceNotFoundException":
            if reading_value and exc.operation_name == "GetSecretValue":
                return BackendMissing()
            return BackendFailed(FailureReason.LOOKUP_REJECTED)
        if code in {"UnrecognizedClientException", "InvalidClientTokenId", "ExpiredTokenException", "ExpiredToken"}:
            return BackendFailed(FailureReason.AUTHENTICATION)
        if code in {
            "AccessDeniedException",
            "AccessDenied",
            "DecryptionFailure",
            "InvalidParameterException",
            "InvalidRequestException",
        }:
            return BackendFailed(FailureReason.LOOKUP_REJECTED)
    if isinstance(exc, (ConnectionError, HTTPClientError)):
        return BackendFailed(FailureReason.CONNECTIVITY)
    if isinstance(
        exc,
        (
            CredentialRetrievalError,
            NoCredentialsError,
            PartialCredentialsError,
            UnauthorizedSSOTokenError,
            SSOTokenLoadError,
            TokenRetrievalError,
            ProfileNotFound,
            InvalidConfigError,
            ConfigParseError,
            OSError,
            subprocess.SubprocessError,
        ),
    ):
        return BackendFailed(FailureReason.AUTHENTICATION)
    if isinstance(exc, ParamValidationError):
        return BackendFailed(FailureReason.LOOKUP_REJECTED)
    return BackendFailed(FailureReason.EXTERNAL)


def _value(response: object) -> BackendFailed | str:
    """Accept the SDK's whole UTF-8 payload exactly once, never JSON extraction."""
    if type(response) is not dict or ("SecretString" in response) == ("SecretBinary" in response):
        return BackendFailed(FailureReason.MALFORMED_VALUE)
    value = response.get("SecretString") if "SecretString" in response else response.get("SecretBinary")
    if "SecretBinary" in response and type(value) is not bytes:
        return BackendFailed(FailureReason.MALFORMED_VALUE)
    if "SecretString" in response and type(value) is not str:
        return BackendFailed(FailureReason.MALFORMED_VALUE)
    try:
        if type(value) is bytes:
            value = value.decode("utf-8")
        if type(value) is not str or "\0" in value:
            return BackendFailed(FailureReason.MALFORMED_VALUE)
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        return BackendFailed(FailureReason.MALFORMED_VALUE)
    return value


class _AwsSecretsClient:
    def __init__(self, config: AwsSecretsSourceConfig, intent: SecretClientIntent) -> None:
        self._config = config
        self._intent = intent
        self._resources = ExitStack()
        self._sdk_client: Any = None
        self._listed: list[object] | None = None

    def _client(self) -> Any:
        from agentworks.plugins.aws.secrets_auth import secrets_client

        if self._sdk_client is None:
            allow_process = not isinstance(self._intent, PreviewIntent) or self._intent.impact is OperatorImpact.ALLOW
            self._sdk_client = secrets_client(
                region=self._config.region,
                profile=self._config.profile,
                allow_process=allow_process,
                resources=self._resources,
            )
        return self._sdk_client

    def _listing(self) -> list[object]:
        if self._listed is None:
            entries: list[object] = []
            seen: set[str] = set()
            token: str | None = None
            while True:
                arguments: dict[str, object] = {"IncludePlannedDeletion": False}
                if token is not None:
                    arguments["NextToken"] = token
                page = self._client().list_secrets(**arguments)
                if type(page) is not dict or type(page.get("SecretList")) is not list:
                    raise ValueError("malformed AWS listing")
                entries.extend(page["SecretList"])
                token = page.get("NextToken")
                if token is None:
                    break
                if type(token) is not str or not token or token in seen:
                    raise ValueError("malformed AWS pagination")
                seen.add(token)
            self._listed = entries
        return self._listed

    def _read(self, request: SecretLookupRequest) -> BackendResolved | BackendMissing | BackendFailed:
        from agentworks.plugins.aws.secrets_auth import OperatorImpactRequired

        if not isinstance(request.mapping, AwsSecretsMapping):
            return BackendFailed(FailureReason.INVALID_MAPPING)
        lookup = request.mapping.root
        selected: str | None = None
        reading_value = False
        try:
            if isinstance(lookup, AwsSecretTagLookup):
                selection = select_tagged(self._listing(), lookup.tags)
                if not isinstance(selection, str):
                    return selection
                selected = selection
                arguments = {"SecretId": selected}
            else:
                arguments = {"SecretId": lookup.name}
                if lookup.version_id is not None:
                    arguments["VersionId"] = lookup.version_id
                elif lookup.version_stage is not None:
                    arguments["VersionStage"] = lookup.version_stage
            client = self._client()
            reading_value = True
            payload = client.get_secret_value(**arguments)
        except (UserAbort, concurrent.futures.CancelledError, OperatorImpactRequired):
            raise
        except Exception as exc:
            failure = _provider_failure(exc, reading_value=reading_value)
            if isinstance(failure, BackendMissing) and isinstance(lookup, AwsSecretTagLookup):
                return BackendFailed(FailureReason.LOOKUP_REJECTED)
            return failure
        value = _value(payload)
        if isinstance(value, BackendFailed):
            return value
        return BackendResolved(value, selected)

    def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
        from agentworks.plugins.aws.secrets_auth import OperatorImpactRequired

        if not isinstance(self._intent, PreviewIntent):
            raise StateError("resolution client cannot perform preview")
        self._listed = None
        results: dict[str, BackendPreview] = {}
        with _quiet_provider_logging():
            for request in requests:
                try:
                    result = self._read(request)
                except OperatorImpactRequired:
                    results[request.name] = PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)
                    continue
                if isinstance(result, BackendResolved):
                    results[request.name] = PreviewAvailable(result.selected_identifier)
                elif isinstance(result, BackendMissing):
                    results[request.name] = PreviewMissing()
                else:
                    results[request.name] = PreviewFailed(result.reason)
        return results

    def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
        if not isinstance(self._intent, ResolutionIntent):
            raise StateError("preview client cannot perform resolution")
        self._listed = None
        with _quiet_provider_logging():
            return {request.name: self._read(request) for request in requests}

    def close(self) -> None:
        with _quiet_provider_logging():
            self._resources.close()


class _AwsSecretsContext(AbstractContextManager[SecretSourceClient]):
    def __init__(self, config: AwsSecretsSourceConfig, intent: SecretClientIntent) -> None:
        self._config, self._intent = config, intent
        self._client: _AwsSecretsClient | None = None

    def __enter__(self) -> SecretSourceClient:
        self._client = _AwsSecretsClient(self._config, self._intent)
        return self._client

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                if exc_type is None:
                    raise StateError("AWS secret resources could not be closed") from None


class AwsSecretsManagerBackend(SecretBackend):
    """Resolve whole secret values through native AWS credentials."""

    name: ClassVar[str] = "aws-secrets-manager"
    description: ClassVar[str] = "reads AWS Secrets Manager secrets using native AWS credentials"
    contract_version: ClassVar[int] = 3
    supports_tty_interaction: ClassVar[bool] = False
    config_model: ClassVar[type[AgwModel]] = AwsSecretsSourceConfig
    mapping_model: ClassVar[type[AgwRootModel[Any]]] = AwsSecretsMapping
    prose: ClassVar[TopicProse | None] = TopicProse(
        title="AWS Secrets Manager",
        overview="""
        Reads whole UTF-8 secrets in the source's explicit region using the
        native AWS credential chain and optional profile. A bare mapping names
        a secret; a name table may select version_id or version_stage. Omitted
        selectors read AWSCURRENT. A tags-only table selects the unique newest
        secret item carrying every exact tag pair, by item CreatedDate from a
        complete paginated listing, then reads its AWSCURRENT value. Equal
        newest creation times are rejected. An available preview identifies
        the selected complete ARN without disclosing its value.

        Tag listing needs secretsmanager:ListSecrets on Resource "*" separately
        from scoped secretsmanager:GetSecretValue and any kms:Decrypt grant.
        ListSecrets may lag changes from the preceding five minutes. A listing
        or selected read failure never falls back to an older candidate.

        Preview with no operator impact refuses a reached credential_process;
        allowed preview and resolution run it with closed stdin, a finite
        timeout and no inherited terminal. Native MFA prompts are unsupported
        for all intents. HTTP phases and retries are finite, without a total
        source deadline. Files use the same whole text and existing encoding
        transform as environment consumers.
        """,
    )

    @classmethod
    def backend_readiness(cls) -> Readiness:
        from agentworks.resources.graph import Readiness

        return Readiness.ready()

    @classmethod
    def describe_lookup(cls, secret_name: str, mapping: BaseModel | None) -> LookupDescription:
        if not isinstance(mapping, AwsSecretsMapping):
            return LookupDescription(LookupDisposition.NOT_APPLICABLE, None)
        lookup = mapping.root
        if isinstance(lookup, AwsSecretTagLookup):
            identifier = "tags " + ",".join(f"{key}={value}" for key, value in sorted(lookup.tags.items()))
        else:
            identifier = lookup.name
            if lookup.version_id is not None:
                identifier += " version_id=" + lookup.version_id
            elif lookup.version_stage is not None:
                identifier += " version_stage=" + lookup.version_stage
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
        if not isinstance(config, AwsSecretsSourceConfig):
            raise ConfigError("aws-secrets-manager received the wrong source config model")
        return _AwsSecretsContext(config, intent)
