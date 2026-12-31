"""Real Secret Manager transport against a synthetic TLS-only local service."""

from __future__ import annotations

import concurrent.futures
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import google_crc32c
import grpc  # type: ignore[import-untyped]
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from google.auth.credentials import Credentials
from google.auth.transport import Request
from google.cloud.secretmanager_v1.types import (
    AccessSecretVersionRequest,
    AccessSecretVersionResponse,
    ListSecretsRequest,
    ListSecretsResponse,
    Secret,
    SecretPayload,
)
from google.rpc import error_details_pb2, status_pb2  # type: ignore[import-untyped]

from agentworks.capabilities.secret_backend import (
    ResolutionIntent,
    SecretLookupRequest,
    TtyInteractionAccess,
)
from agentworks.plugins.gcp.secrets import GcpSecretManagerBackend
from agentworks.plugins.gcp.secrets_config import GcpSecretMapping, GcpSecretSourceConfig


class NoHTTPRequest(Request):
    """A file-selection fixture must never need HTTP discovery."""

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("unexpected HTTP during file credential selection")


PARENT = "projects/synthetic-project"
RESOURCE = f"{PARENT}/secrets/token"


def denial(reason: str = "IAM_PERMISSION_DENIED", domain: str = "iam.googleapis.com") -> Any:
    """Send provider ErrorInfo through actual gRPC trailing metadata."""
    status = status_pb2.Status(code=7, message="sensitive-provider-diagnostic")
    status.details.add().Pack(error_details_pb2.ErrorInfo(reason=reason, domain=domain))

    def reject(request: Any, rpc_context: Any) -> None:
        rpc_context.set_trailing_metadata((("grpc-status-details-bin", status.SerializeToString()),))
        rpc_context.abort(grpc.StatusCode.PERMISSION_DENIED, status.message)

    return reject


def payload(value: bytes = b"synthetic-value") -> AccessSecretVersionResponse:
    return AccessSecretVersionResponse(payload=SecretPayload(data=value, data_crc32c=google_crc32c.value(value)))


def secret(name: str, seconds: int = 1, nanos: int = 0, labels: dict[str, str] | None = None) -> Secret:
    result = Secret(name=f"{PARENT}/secrets/{name}", labels=labels if labels is not None else {"app": "bot"})
    Secret.pb(result).create_time.seconds = seconds
    Secret.pb(result).create_time.nanos = nanos
    return result


def request(mapping: object = "token", name: str = "token") -> SecretLookupRequest:
    return SecretLookupRequest(name, GcpSecretMapping.model_validate(mapping))


def context(intent: Any = None, config: GcpSecretSourceConfig | None = None) -> Any:
    return GcpSecretManagerBackend.create_client(
        config=config or GcpSecretSourceConfig(name="gcp-secret-manager", project="synthetic-project"),
        intent=intent or ResolutionIntent(),
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )


class Credential(Credentials):
    def __init__(self) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.calls: list[tuple[str, str, int]] = []
        self.error: BaseException | None = None

    def refresh(self, request: Any) -> None:
        raise AssertionError("synthetic credential does not refresh")

    def before_request(self, request: Any, method: str, url: str, headers: dict[str, str]) -> None:
        self.calls.append((method, url, threading.get_ident()))
        if self.error is not None:
            raise self.error
        headers.update({"authorization": f"Bearer synthetic-{len(self.calls)}", "x-goog-user-project": "quota-project"})


def certificate() -> tuple[bytes, bytes]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(datetime.now(UTC) - timedelta(days=1))
        .not_valid_after(datetime.now(UTC) + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.DNSName("secretmanager.googleapis.com"),
                    x509.DNSName("secretmanager.us-central1.rep.googleapis.com"),
                ]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return (
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        cert.public_bytes(serialization.Encoding.PEM),
    )


class Service:
    """Own all loopback service, channel and worker resources for one test."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.credential = Credential()
        self.access: list[Any] = [payload()]
        self.pages: list[Any] = [ListSecretsResponse()]
        self.calls: list[tuple[str, Any, dict[str, str]]] = []
        self.callbacks: list[tuple[Any, int]] = []
        self.channels: list[Any] = []
        self.closed: list[Any] = []
        key, cert = certificate()
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        self.server = grpc.server(self.executor)

        def handler(method: str, queue: list[Any]) -> Any:
            def call(request: Any, rpc_context: Any) -> Any:
                self.calls.append((method, request, dict(rpc_context.invocation_metadata())))
                answer = queue.pop(0) if len(queue) > 1 else queue[0]
                if isinstance(answer, grpc.StatusCode):
                    rpc_context.abort(answer, "sensitive-provider-diagnostic")
                return answer(request, rpc_context) if callable(answer) else answer

            return call

        self.server.add_generic_rpc_handlers(
            (
                grpc.method_handlers_generic_handler(
                    "google.cloud.secretmanager.v1.SecretManagerService",
                    {
                        "AccessSecretVersion": grpc.unary_unary_rpc_method_handler(
                            handler("AccessSecretVersion", self.access),
                            request_deserializer=AccessSecretVersionRequest.deserialize,
                            response_serializer=AccessSecretVersionResponse.serialize,
                        ),
                        "ListSecrets": grpc.unary_unary_rpc_method_handler(
                            handler("ListSecrets", self.pages),
                            request_deserializer=ListSecretsRequest.deserialize,
                            response_serializer=ListSecretsResponse.serialize,
                        ),
                    },
                ),
            )
        )
        port = self.server.add_secure_port("127.0.0.1:0", grpc.ssl_server_credentials(((key, cert),)))
        self.server.start()
        secure_channel = grpc.secure_channel
        metadata_credentials = grpc.metadata_call_credentials

        def channel(target: str, credentials: Any) -> Any:
            result = secure_channel(
                f"localhost:{port}",
                grpc.ssl_channel_credentials(root_certificates=cert),
                options=(("grpc.ssl_target_name_override", target.split(":")[0]), ("grpc.default_authority", target)),
            )
            original_close = result.close

            def close() -> None:
                self.closed.append(result)
                original_close()

            monkeypatch.setattr(result, "close", close)
            self.channels.append((target, result))
            return result

        def metadata(callback: Any) -> Any:
            def observe(ctx: Any, done: Any) -> None:
                self.callbacks.append((ctx, threading.get_ident()))
                callback(ctx, done)

            return metadata_credentials(observe)

        monkeypatch.setattr(grpc, "secure_channel", channel)
        monkeypatch.setattr(grpc, "metadata_call_credentials", metadata)
        monkeypatch.setattr("agentworks.plugins.gcp.secrets.ambient_credentials", lambda **kwargs: self.credential)

    def close(self) -> None:
        self.server.stop(0).wait(3)
        self.executor.shutdown(wait=True)
