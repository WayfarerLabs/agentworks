"""Google Secret Manager operations with foreground authentication and exact text."""

from __future__ import annotations

import concurrent.futures
import logging
import threading
from contextlib import AbstractContextManager, ExitStack, contextmanager
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import urlencode

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendPreview,
    BackendResolution,
    BackendResolved,
    FailureReason,
    InteractionBroker,
    LookupDescription,
    LookupDisposition,
    PreviewAvailable,
    PreviewFailed,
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
from agentworks.plugins.gcp.secrets_auth import ambient_credentials
from agentworks.plugins.gcp.secrets_config import GcpSecretLabelLookup, GcpSecretMapping, GcpSecretSourceConfig
from agentworks.plugins.gcp.secrets_http import AuthRequest
from agentworks.topics import TopicProse

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from types import TracebackType

    import grpc  # type: ignore[import-untyped]
    from google.auth.credentials import Credentials
    from google.cloud.secretmanager_v1.services.secret_manager_service.transports.grpc import (
        SecretManagerServiceGrpcTransport,
    )
    from google.cloud.secretmanager_v1.types import AccessSecretVersionResponse, Secret
    from pydantic import BaseModel

    from agentworks.resources.graph import Readiness
    from agentworks.schema import AgwModel, AgwRootModel

_LOG_LOCK = threading.RLock()
_RPC_TIMEOUT = 30.0


@contextmanager
def _quiet_provider_logging() -> Iterator[None]:
    """Contain Python provider diagnostics, including existing child handlers."""
    with _LOG_LOCK:
        prefixes = ("google", "grpc", "urllib3")
        names = set(prefixes)
        names.update(
            name for name in logging.Logger.manager.loggerDict if name.startswith(tuple(p + "." for p in prefixes))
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


def _failure(error: Exception) -> BackendFailed | BackendMissing:
    """Project structured SDK input without retaining native diagnostic text."""
    import grpc
    from google.api_core import exceptions as api_errors
    from google.auth import exceptions as auth_errors

    if isinstance(error, (auth_errors.GoogleAuthError, api_errors.Unauthenticated)):
        return BackendFailed(FailureReason.AUTHENTICATION)
    if isinstance(error, grpc.RpcError):
        status = error.code()
        if status == grpc.StatusCode.NOT_FOUND:
            return BackendMissing()
        if status == grpc.StatusCode.UNAUTHENTICATED:
            return BackendFailed(FailureReason.AUTHENTICATION)
        if status == grpc.StatusCode.DEADLINE_EXCEEDED:
            return BackendFailed(FailureReason.DEADLINE_EXCEEDED)
        if status in (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.CANCELLED):
            return BackendFailed(FailureReason.CONNECTIVITY)
        if status in (
            grpc.StatusCode.PERMISSION_DENIED,
            grpc.StatusCode.INVALID_ARGUMENT,
            grpc.StatusCode.FAILED_PRECONDITION,
        ):
            return BackendFailed(FailureReason.LOOKUP_REJECTED)
    if isinstance(error, api_errors.NotFound):
        return BackendMissing()
    if isinstance(error, (api_errors.Forbidden, api_errors.BadRequest, api_errors.FailedPrecondition)):
        return BackendFailed(FailureReason.LOOKUP_REJECTED)
    if isinstance(error, api_errors.DeadlineExceeded):
        return BackendFailed(FailureReason.DEADLINE_EXCEEDED)
    if isinstance(error, (api_errors.ServiceUnavailable, OSError)):
        return BackendFailed(FailureReason.CONNECTIVITY)
    return BackendFailed(FailureReason.EXTERNAL)


def _payload(response: AccessSecretVersionResponse) -> BackendResolved | BackendFailed:
    """Validate the provider payload before availability or private delivery."""
    import google_crc32c
    from google.cloud.secretmanager_v1.types import AccessSecretVersionResponse

    if not isinstance(response, AccessSecretVersionResponse):
        return BackendFailed(FailureReason.MALFORMED_VALUE)
    protobuf = AccessSecretVersionResponse.pb(response)
    if not protobuf.HasField("payload") or not protobuf.payload.HasField("data_crc32c"):
        return BackendFailed(FailureReason.MALFORMED_VALUE)
    data = response.payload.data
    if google_crc32c.value(data) != response.payload.data_crc32c:
        return BackendFailed(FailureReason.MALFORMED_VALUE)
    try:
        value = data.decode("utf-8")
    except UnicodeError:
        return BackendFailed(FailureReason.MALFORMED_VALUE)
    if "\0" in value:
        return BackendFailed(FailureReason.MALFORMED_VALUE)
    return BackendResolved(value)


class _GcpSecretClient:
    def __init__(self, config: GcpSecretSourceConfig, intent: SecretClientIntent) -> None:
        self._config = config
        self._intent = intent
        self._resources = ExitStack()
        self._transport: SecretManagerServiceGrpcTransport | None = None
        self._credential: Credentials | None = None
        self._auth_request: AuthRequest | None = None
        self._listed: tuple[Secret, ...] | BackendFailed | None = None

    def _open(self) -> None:
        """Construct only operation-owned resources, without SDK discovery."""
        import grpc
        from google.cloud.secretmanager_v1.services.secret_manager_service.transports.grpc import (
            SecretManagerServiceGrpcTransport,
        )

        if self._transport is None:
            self._credential = ambient_credentials()
            self._auth_request = AuthRequest()
            channel = grpc.secure_channel(f"{self._config.endpoint}:443", grpc.ssl_channel_credentials())
            self._resources.callback(channel.close)
            self._transport = SecretManagerServiceGrpcTransport(host=self._config.endpoint, channel=channel)

    def _call(self, method: str, request: object, routing: tuple[str, str]) -> Any:
        """Refresh in the caller thread; each RPC callback owns immutable headers.

        A timed-out RPC can retain its callback, but that callback can neither
        refresh credentials nor observe a later request's mutable headers.
        Thus channel cleanup never races foreground auth HTTP/file resources.
        """
        import grpc

        self._open()
        assert self._credential is not None and self._auth_request is not None and self._transport is not None
        rpc: Callable[..., Any] = getattr(
            self._transport, "".join(("_" + char.lower()) if char.isupper() else char for char in method).lstrip("_")
        )
        for attempt in range(3):
            headers: dict[str, str] = {}
            self._credential.before_request(  # type: ignore[no-untyped-call]
                self._auth_request,
                method,
                f"https://{self._config.endpoint}/google.cloud.secretmanager.v1.SecretManagerService",
                headers,
            )
            snapshot = tuple(headers.items())

            def metadata(
                context: grpc.AuthMetadataContext,
                callback: grpc.AuthMetadataPluginCallback,
                captured: tuple[tuple[str, str], ...] = snapshot,
            ) -> None:
                callback(captured, None)

            try:
                return rpc(
                    request,
                    timeout=_RPC_TIMEOUT,
                    metadata=(("x-goog-request-params", urlencode({routing[0]: routing[1]})),),
                    credentials=grpc.metadata_call_credentials(metadata),
                )
            except grpc.RpcError as error:
                if attempt == 2 or error.code() != grpc.StatusCode.UNAVAILABLE:
                    raise
        raise StateError("unreachable Secret Manager retry state")

    def _list(self) -> tuple[Secret, ...] | BackendFailed:
        from google.cloud.secretmanager_v1.types import ListSecretsRequest

        if self._listed is not None:
            return self._listed
        found: list[Secret] = []
        page = ""
        tokens: set[str] = set()
        try:
            while True:
                response = self._call(
                    "ListSecrets",
                    ListSecretsRequest(parent=self._config.parent, page_token=page),
                    ("parent", self._config.parent),
                )
                found.extend(response.secrets)
                page = response.next_page_token
                if not page:
                    self._listed = tuple(found)
                    break
                if type(page) is not str or page in tokens:
                    self._listed = BackendFailed(FailureReason.EXTERNAL)
                    break
                tokens.add(page)
        except (UserAbort, concurrent.futures.CancelledError):
            raise
        except Exception as error:
            result = _failure(error)
            self._listed = (
                BackendFailed(FailureReason.LOOKUP_REJECTED) if isinstance(result, BackendMissing) else result
            )
        return self._listed

    def _select(self, lookup: GcpSecretLabelLookup) -> str | BackendFailed | BackendMissing:
        from google.cloud.secretmanager_v1.types import Secret

        listed = self._list()
        if isinstance(listed, BackendFailed):
            return listed
        matched: dict[str, tuple[int, int]] = {}
        for item in listed:
            if not isinstance(item, Secret):
                return BackendFailed(FailureReason.EXTERNAL)
            if not lookup.labels.items() <= item.labels.items():
                continue
            if not self._config.accepts_resource(item.name):
                return BackendFailed(FailureReason.EXTERNAL)
            protobuf = Secret.pb(item)
            if not protobuf.HasField("create_time"):
                return BackendFailed(FailureReason.EXTERNAL)
            timestamp = protobuf.create_time
            if not -62135596800 <= timestamp.seconds <= 253402300799 or not 0 <= timestamp.nanos < 1_000_000_000:
                return BackendFailed(FailureReason.EXTERNAL)
            created = (timestamp.seconds, timestamp.nanos)
            if item.name in matched and matched[item.name] != created:
                return BackendFailed(FailureReason.EXTERNAL)
            matched[item.name] = created
        if not matched:
            return BackendMissing()
        newest = max(matched.values())
        winners = [name for name, created in matched.items() if created == newest]
        return winners[0] if len(winners) == 1 else BackendFailed(FailureReason.LOOKUP_REJECTED)

    def _read(self, request: SecretLookupRequest) -> BackendResolution:
        from google.cloud.secretmanager_v1.types import AccessSecretVersionRequest

        if not isinstance(request.mapping, GcpSecretMapping):
            return BackendFailed(FailureReason.INVALID_MAPPING)
        lookup = request.mapping.root
        selected = None
        try:
            if isinstance(lookup, GcpSecretLabelLookup):
                winner = self._select(lookup)
                if not isinstance(winner, str):
                    return winner
                selected = winner
                resource = f"{winner}/versions/latest"
            else:
                resource = f"{self._config.parent}/secrets/{lookup.name}/versions/{lookup.version}"
            response = self._call("AccessSecretVersion", AccessSecretVersionRequest(name=resource), ("name", resource))
            result = _payload(response)
            if isinstance(result, BackendResolved):
                return BackendResolved(result.value, selected)
            return result
        except (UserAbort, concurrent.futures.CancelledError):
            raise
        except Exception as error:
            failure = _failure(error)
            return (
                BackendFailed(FailureReason.LOOKUP_REJECTED)
                if selected is not None and isinstance(failure, BackendMissing)
                else failure
            )

    def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
        if not isinstance(self._intent, PreviewIntent):
            raise StateError("resolution client cannot perform preview")
        results: dict[str, BackendPreview] = {}
        with _quiet_provider_logging():
            for request in requests:
                result = self._read(request)
                if isinstance(result, BackendResolved):
                    results[request.name] = PreviewAvailable(result.selected_identifier)
                elif isinstance(result, BackendMissing):
                    results[request.name] = PreviewMissing()
                elif isinstance(result, BackendFailed):
                    results[request.name] = PreviewFailed(result.reason)
                else:
                    raise StateError("unreachable noninteractive Secret Manager result")
        return results

    def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
        if not isinstance(self._intent, ResolutionIntent):
            raise StateError("preview client cannot perform resolution")
        with _quiet_provider_logging():
            return {request.name: self._read(request) for request in requests}

    def close(self) -> None:
        failed = False
        with _quiet_provider_logging():
            try:
                self._resources.close()
            except (UserAbort, concurrent.futures.CancelledError):
                raise
            except Exception:
                failed = True
        if failed:
            raise StateError("Google Secret Manager resources could not be closed") from None


class _GcpSecretContext(AbstractContextManager[SecretSourceClient]):
    def __init__(self, config: GcpSecretSourceConfig, intent: SecretClientIntent) -> None:
        self._config = config
        self._intent = intent
        self._client: _GcpSecretClient | None = None

    def __enter__(self) -> SecretSourceClient:
        self._client = _GcpSecretClient(self._config, self._intent)
        return self._client

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except (UserAbort, concurrent.futures.CancelledError):
                raise
            except Exception:
                if exc_type is None:
                    raise


class GcpSecretManagerBackend(SecretBackend):
    """Read exact text from global or regional Google Secret Manager."""

    name: ClassVar[str] = "gcp-secret-manager"
    description: ClassVar[str] = "reads Google Secret Manager values using unattended Google credentials"
    contract_version: ClassVar[int] = 3
    supports_tty_interaction: ClassVar[bool] = False
    config_model: ClassVar[type[AgwModel]] = GcpSecretSourceConfig
    mapping_model: ClassVar[type[AgwRootModel[Any]]] = GcpSecretMapping
    prose: ClassVar[TopicProse | None] = TopicProse(
        title="Google Secret Manager",
        overview="""A bare mapping string reads that secret at latest; a name/version table pins a
        numeric version or alias. A labels-only table selects the unique newest secret item carrying
        every exact label pair and reads its latest version. Listing needs secrets.list in addition
        to versions.access, can lag changes, and is not an atomic snapshot. Ties and selected-read
        failures stop lookup. Available preview names the selected item and returns no plaintext.
        Sources select one project and optional region. Authentication uses the documented unattended
        ADC forms; executable/certificate helpers and login challenges are unsupported. Values retain
        exact UTF-8 text and must pass native CRC32C integrity validation.""",
    )

    @classmethod
    def backend_readiness(cls) -> Readiness:
        from agentworks.resources.graph import Readiness

        return Readiness.ready()

    @classmethod
    def describe_lookup(cls, secret_name: str, mapping: BaseModel | None) -> LookupDescription:
        if not isinstance(mapping, GcpSecretMapping):
            return LookupDescription(LookupDisposition.NOT_APPLICABLE, None)
        lookup = mapping.root
        identifier = (
            "labels " + ",".join(f"{key}={value}" for key, value in sorted(lookup.labels.items()))
            if isinstance(lookup, GcpSecretLabelLookup)
            else f"{lookup.name}/versions/{lookup.version}"
        )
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
        if not isinstance(config, GcpSecretSourceConfig):
            raise ConfigError("gcp-secret-manager received the wrong source config model")
        return _GcpSecretContext(config, intent)
