"""Native Google credentials over synthetic checked files and HTTP responses."""

from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import threading
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import pytest
from google.auth import aws, compute_engine, external_account_authorized_user, identity_pool, impersonated_credentials
from google.auth.exceptions import DefaultCredentialsError, RefreshError, TransportError
from google.oauth2 import credentials, service_account

from agentworks.plugins.gcp.secrets_auth import ambient_credentials
from agentworks.plugins.gcp.secrets_http import AuthRequest
from tests.plugins._gcp_secret_support import NoHTTPRequest, certificate


class Response(io.BytesIO):
    def __init__(self, value: object, status: int = 200, headers: dict[str, str] | None = None) -> None:
        super().__init__(json.dumps(value).encode())
        self.status = status
        self.headers = headers or {"Content-Type": "application/json", "Metadata-Flavor": "Google"}


class HTTP:
    def __init__(self) -> None:
        self.requests: list[tuple[urllib.request.Request, float, int]] = []
        self.responses: list[Response] = []
        self.error: BaseException | None = None

    def open(self, request: urllib.request.Request, timeout: float) -> Response:
        self.requests.append((request, timeout, threading.get_ident()))
        if self.error:
            raise self.error
        value: object
        if "instance/service-accounts/default/?" in request.full_url:
            value = {"email": "synthetic@example.invalid", "scopes": ["https://www.googleapis.com/auth/cloud-platform"]}
        elif "generateAccessToken" in request.full_url:
            value = {"accessToken": "synthetic-impersonated", "expireTime": "2099-01-01T00:00:00Z"}
        else:
            value = {
                "access_token": "synthetic-token",
                "expires_in": 3600,
                "token_type": "Bearer",
                "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
            }
        result = Response(value)
        if "universe/universe-domain" in request.full_url:
            result = Response(
                "googleapis.com", headers={"Content-Type": "application/json", "Metadata-Flavor": "Google"}
            )
        self.responses.append(result)
        return result


@pytest.fixture
def inputs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> HTTP:
    for name in (
        "GOOGLE_APPLICATION_CREDENTIALS",
        "GOOGLE_CLOUD_QUOTA_PROJECT",
        "GOOGLE_EXTERNAL_ACCOUNT_ALLOW_EXECUTABLES",
        "GOOGLE_API_USE_CLIENT_CERTIFICATE",
        "GCE_METADATA_HOST",
        "GCE_METADATA_IP",
        "GCE_METADATA_ROOT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(tmp_path / "isolated-sdk"))
    monkeypatch.setenv("HOME", str(tmp_path))

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("unexpected process or real network use")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    http = HTTP()
    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: http)
    return http


def body(request: urllib.request.Request) -> str:
    assert isinstance(request.data, bytes)
    return request.data.decode()


def select(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, info: object) -> Path:
    path = tmp_path / "selected.json"
    path.write_text(json.dumps(info))
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(path))
    return path


def user() -> dict[str, Any]:
    return {
        "type": "authorized_user",
        "client_id": "synthetic-client",
        "client_secret": "synthetic-secret",
        "refresh_token": "synthetic-refresh",
    }


def federation(source: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "external_account",
        "audience": "//iam.googleapis.com/projects/123/locations/global/workloadIdentityPools/test/providers/test",
        "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
        "token_url": "https://sts.googleapis.com/v1/token",
        "credential_source": source,
    }


def test_stored_user_native_refresh_quota_checked_once_and_finite_http(inputs: HTTP, monkeypatch, tmp_path) -> None:
    path = select(monkeypatch, tmp_path, user())
    monkeypatch.setenv("GOOGLE_CLOUD_QUOTA_PROJECT", "quota-project")
    credential = ambient_credentials(request=NoHTTPRequest())
    assert isinstance(credential, credentials.Credentials)
    path.write_text("replaced-invalid-document")
    headers: dict[str, str] = {}
    credential.before_request(AuthRequest(), "AccessSecretVersion", "https://service.invalid/path", headers)  # type: ignore[no-untyped-call]
    assert headers["authorization"] == "Bearer synthetic-token"
    assert headers["x-goog-user-project"] == "quota-project"
    assert all(0 < timeout <= 30 and thread == threading.get_ident() for _, timeout, thread in inputs.requests)
    assert all(response.closed for response in inputs.responses)
    form = parse_qs(body(inputs.requests[0][0]))
    assert form["grant_type"] == ["refresh_token"]
    assert form["scope"] == ["https://www.googleapis.com/auth/cloud-platform"]


def test_service_account_public_loader_and_native_refresh(inputs: HTTP, monkeypatch, tmp_path) -> None:
    key, _ = certificate()
    select(
        monkeypatch,
        tmp_path,
        {
            "type": "service_account",
            "project_id": "synthetic-project",
            "private_key": key.decode(),
            "client_email": "synthetic@example.invalid",
            "token_uri": "https://oauth2.googleapis.com/token",
        },
    )
    credential = ambient_credentials(request=NoHTTPRequest())
    assert isinstance(credential, service_account.Credentials)
    credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert credential.token == "synthetic-token"
    form = parse_qs(body(inputs.requests[0][0]))
    assert form["grant_type"] == ["urn:ietf:params:oauth:grant-type:jwt-bearer"]


@pytest.mark.parametrize("override", [None, ""])
def test_native_local_adc_path_with_unselected_override(
    inputs: HTTP, monkeypatch, tmp_path, override: str | None
) -> None:
    directory = tmp_path / "sdk"
    directory.mkdir()
    (directory / "application_default_credentials.json").write_text(json.dumps(user()))
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(directory))
    if override is not None:
        monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", override)
    assert isinstance(ambient_credentials(request=NoHTTPRequest()), credentials.Credentials)
    assert inputs.requests == []


@pytest.mark.parametrize("kind", ["unsupported", "missing", "malformed"])
def test_selected_invalid_never_falls_back(inputs: HTTP, monkeypatch, tmp_path, kind: str) -> None:
    directory = tmp_path / "sdk"
    directory.mkdir()
    (directory / "application_default_credentials.json").write_text(json.dumps(user()))
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(directory))
    path = select(monkeypatch, tmp_path, {"type": "unknown"})
    if kind == "missing":
        path.unlink()
    elif kind == "malformed":
        path.write_text("not JSON")
    with pytest.raises(DefaultCredentialsError):
        ambient_credentials(request=NoHTTPRequest())
    assert inputs.requests == []


@pytest.mark.parametrize("override", [None, ""])
def test_attached_identity_native_metadata_refresh_uses_owned_request(
    inputs: HTTP, monkeypatch, override: str | None
) -> None:
    if override is not None:
        monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", override)
    credential = ambient_credentials(request=AuthRequest())
    assert isinstance(credential, compute_engine.Credentials)
    credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert credential.token == "synthetic-token"
    assert len(inputs.requests) == 3
    assert all("metadata.google.internal" in request.full_url for request, _, _ in inputs.requests)


@pytest.mark.parametrize("nested", ["authorized_user", "service_account", "external_account_authorized_user"])
def test_impersonation_uses_only_publicly_supported_source_forms(
    inputs: HTTP, monkeypatch, tmp_path, nested: str
) -> None:
    source = user()
    if nested == "service_account":
        key, _ = certificate()
        source = {
            "type": nested,
            "private_key": key.decode(),
            "client_email": "synthetic@example.invalid",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    if nested == "external_account_authorized_user":
        source = {
            "type": nested,
            "audience": "//iam.googleapis.com/locations/global/workforcePools/test/providers/test",
            "refresh_token": "synthetic-refresh",
            "token_url": "https://sts.googleapis.com/v1/oauthtoken",
            "client_id": "synthetic",
            "client_secret": "synthetic",
        }
    select(
        monkeypatch,
        tmp_path,
        {
            "type": "impersonated_service_account",
            "source_credentials": source,
            "service_account_impersonation_url": "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/synthetic@example.invalid:generateAccessToken",
        },
    )
    credential = ambient_credentials(request=NoHTTPRequest())
    assert isinstance(credential, impersonated_credentials.Credentials)
    credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert credential.token == "synthetic-impersonated"
    assert any("generateAccessToken" in request.full_url for request, _, _ in inputs.requests)


def test_workforce_stored_user_native_refresh(inputs: HTTP, monkeypatch, tmp_path) -> None:
    select(
        monkeypatch,
        tmp_path,
        {
            "type": "external_account_authorized_user",
            "audience": "//iam.googleapis.com/locations/global/workforcePools/test/providers/test",
            "refresh_token": "synthetic-refresh",
            "token_url": "https://sts.googleapis.com/v1/oauthtoken",
            "client_id": "synthetic",
            "client_secret": "synthetic",
        },
    )
    credential = ambient_credentials(request=NoHTTPRequest())
    assert isinstance(credential, external_account_authorized_user.Credentials)
    credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert credential.token == "synthetic-token"


@pytest.mark.parametrize("format_type", ["text", "json"])
def test_federation_native_sts_and_checked_file_at_every_refresh(
    inputs: HTTP, monkeypatch, tmp_path, format_type: str
) -> None:
    token = tmp_path / "assertion"
    token.write_text("synthetic-subject" if format_type == "text" else '{"token":"synthetic-subject"}')
    source = {"file": str(token), "format": {"type": format_type, "subject_token_field_name": "token"}}
    select(monkeypatch, tmp_path, federation(source))
    credential = ambient_credentials(request=NoHTTPRequest())
    assert isinstance(credential, identity_pool.Credentials)
    credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    form = parse_qs(body(inputs.requests[0][0]))
    assert form["subject_token"] == ["synthetic-subject"]
    token.unlink()
    token.mkdir()
    with pytest.raises((RefreshError, DefaultCredentialsError)):
        credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert len(inputs.requests) == 1


def test_federation_url_and_aws_are_public_native_credential_forms(inputs: HTTP, monkeypatch, tmp_path) -> None:
    select(
        monkeypatch,
        tmp_path,
        federation(
            {
                "url": "https://supplier.invalid/token",
                "format": {"type": "json", "subject_token_field_name": "access_token"},
            }
        ),
    )
    credential = ambient_credentials(request=NoHTTPRequest())
    credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert credential.token == "synthetic-token"
    info = federation(
        {
            "environment_id": "aws1",
            "region_url": "http://169.254.169.254/latest/meta-data/placement/availability-zone",
            "url": "http://169.254.169.254/latest/meta-data/iam/security-credentials",
            "regional_cred_verification_url": "https://sts.{region}.amazonaws.com?Action=GetCallerIdentity&Version=2011-06-15",
        }
    )
    info["subject_token_type"] = "urn:ietf:params:aws:token-type:aws4_request"
    select(monkeypatch, tmp_path, info)
    assert isinstance(ambient_credentials(request=NoHTTPRequest()), aws.Credentials)


@pytest.mark.parametrize(
    "info",
    [
        {"type": "gdch_service_account"},
        {"type": "unknown"},
        [],
        federation({"executable": {"command": "never-execute"}}),
        federation({"certificate": {"certificate_config_location": "never-read"}}),
        federation({"file": "one", "url": "https://two.invalid"}),
        {"type": "impersonated_service_account", "source_credentials": federation({"url": "https://supplier.invalid"})},
    ],
)
def test_unsupported_selected_forms_fail_before_loader_or_helpers(
    inputs: HTTP, monkeypatch, tmp_path, info: object
) -> None:
    monkeypatch.setenv("GOOGLE_EXTERNAL_ACCOUNT_ALLOW_EXECUTABLES", "1")
    select(monkeypatch, tmp_path, info)
    with pytest.raises(DefaultCredentialsError):
        ambient_credentials(request=NoHTTPRequest())
    assert inputs.requests == []


@pytest.mark.parametrize("kind", ["missing", "directory", "fifo", "descriptor", "symlink-descriptor"])
def test_selected_credentials_reject_unsafe_inputs_without_stdin(
    inputs: HTTP, monkeypatch, tmp_path, kind: str
) -> None:
    path = tmp_path / "input"
    if kind == "directory":
        path.mkdir()
    elif kind == "fifo":
        if not hasattr(os, "mkfifo"):
            pytest.skip("FIFO input requires POSIX")
        os.mkfifo(path)
    elif kind == "descriptor":
        path = Path("/dev/stdin")
    elif kind == "symlink-descriptor":
        path.symlink_to("/dev/stdin")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(path))
    with pytest.raises(DefaultCredentialsError):
        ambient_credentials(request=NoHTTPRequest())
    assert inputs.requests == []


def test_http_errors_are_opaque_native_transport_errors_and_interrupts_survive(inputs: HTTP) -> None:
    inputs.error = OSError("synthetic-sensitive-http-detail")
    with pytest.raises(TransportError) as error:
        AuthRequest()("https://synthetic.invalid/token", timeout=900)
    assert "synthetic-sensitive-http-detail" not in str(error.value)
    assert error.value.__context__ is None
    assert inputs.requests[0][1] == 30
    inputs.error = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        AuthRequest()("https://synthetic.invalid/token")


def test_native_refresh_runs_foreground_through_real_tls_rpc(inputs: HTTP, monkeypatch, tmp_path) -> None:
    import grpc  # type: ignore[import-untyped]

    from agentworks.capabilities.secret_backend import BackendResolved
    from tests.plugins._gcp_secret_support import Service, context, payload, request

    select(monkeypatch, tmp_path, user())
    monkeypatch.setenv("GOOGLE_CLOUD_QUOTA_PROJECT", "native-quota")
    credential = ambient_credentials(request=NoHTTPRequest())
    native_refresh = credential.refresh
    refresh_threads: list[int] = []

    def refresh(http):
        refresh_threads.append(threading.get_ident())
        native_refresh(http)  # type: ignore[no-untyped-call]

    monkeypatch.setattr(credential, "refresh", refresh)
    # The service uses only loopback TLS, whose grpc C transport bypasses the
    # Python HTTP boundary guarded by inputs. Native auth still uses that boundary.
    service = Service(monkeypatch)
    monkeypatch.setattr("agentworks.plugins.gcp.secrets.ambient_credentials", lambda **kwargs: credential)
    service.access[:] = [grpc.StatusCode.UNAVAILABLE, payload()]
    try:
        with context() as client:
            assert client.resolve((request(),))["token"] == BackendResolved("synthetic-value")
        assert refresh_threads == [threading.get_ident()]
        assert len(service.callbacks) == 2
        assert all(thread != threading.get_ident() for _, thread in service.callbacks)
        assert all(call[2]["authorization"] == "Bearer synthetic-token" for call in service.calls)
        assert all(call[2]["x-goog-user-project"] == "native-quota" for call in service.calls)
        assert all(thread == threading.get_ident() for _, _, thread in inputs.requests)
        assert all(response.closed for response in inputs.responses)
    finally:
        service.close()


def test_native_aws_federation_refresh_uses_synthetic_environment_and_owned_http(
    inputs: HTTP, monkeypatch, tmp_path
) -> None:
    info = federation(
        {
            "environment_id": "aws1",
            "region_url": "http://169.254.169.254/latest/meta-data/placement/availability-zone",
            "url": "http://169.254.169.254/latest/meta-data/iam/security-credentials",
            "regional_cred_verification_url": "https://sts.{region}.amazonaws.com?Action=GetCallerIdentity&Version=2011-06-15",
        }
    )
    info["subject_token_type"] = "urn:ietf:params:aws:token-type:aws4_request"
    select(monkeypatch, tmp_path, info)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "synthetic-access")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "synthetic-secret")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "synthetic-session")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    credential = ambient_credentials(request=NoHTTPRequest())
    credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert credential.token == "synthetic-token"
    assert len(inputs.requests) == 1
    assert inputs.requests[0][0].full_url == "https://sts.googleapis.com/v1/token"
    assert "subject_token" in parse_qs(body(inputs.requests[0][0]))


@pytest.mark.parametrize("kind", ["keyboard", "exit", "abort", "cancelled"])
def test_selected_file_read_preserves_cancellation(inputs: HTTP, monkeypatch, tmp_path, kind: str) -> None:
    import concurrent.futures

    from agentworks.errors import UserAbort

    select(monkeypatch, tmp_path, user())
    error = {
        "keyboard": KeyboardInterrupt(),
        "exit": SystemExit(),
        "abort": UserAbort("cancelled"),
        "cancelled": concurrent.futures.CancelledError(),
    }[kind]

    def cancelled(path):
        raise error

    monkeypatch.setattr("agentworks.capabilities.secret_backend.files.read_regular_file", cancelled)
    with pytest.raises(type(error)):
        ambient_credentials(request=NoHTTPRequest())


@pytest.mark.parametrize("kind", ["dangling", "malformed", "unreadable"])
def test_present_local_adc_never_switches_to_attached_identity(inputs: HTTP, monkeypatch, tmp_path, kind: str) -> None:
    directory = tmp_path / "local-sdk"
    directory.mkdir()
    local = directory / "application_default_credentials.json"
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(directory))
    if kind == "dangling":
        local.symlink_to(directory / "missing-target.json")
    else:
        local.write_text("not JSON" if kind == "malformed" else json.dumps(user()))
    if kind == "unreadable":
        native_lstat = Path.lstat

        def lstat(path):
            if path == local:
                raise PermissionError("synthetic-sensitive-inspection-detail")
            return native_lstat(path)

        monkeypatch.setattr(Path, "lstat", lstat)

    def attached(*args, **kwargs):
        pytest.fail("selected local ADC fell through to attached identity")

    monkeypatch.setattr(compute_engine, "Credentials", attached)
    with pytest.raises(DefaultCredentialsError) as error:
        ambient_credentials(request=NoHTTPRequest())
    assert error.value.__context__ is None
    assert "synthetic-sensitive-inspection-detail" not in str(error.value)
    assert inputs.requests == []


def test_genuinely_absent_local_adc_selects_native_regional_attached_without_metadata_io(inputs: HTTP) -> None:
    assert isinstance(ambient_credentials(request=NoHTTPRequest(), regional=True), compute_engine.Credentials)
    assert inputs.requests == []


def test_present_local_adc_symlink_uses_native_stored_user_loader(inputs: HTTP, monkeypatch, tmp_path) -> None:
    target = tmp_path / "adc-target.json"
    target.write_text(json.dumps(user()))
    directory = tmp_path / "local-sdk"
    directory.mkdir()
    (directory / "application_default_credentials.json").symlink_to(target)
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(directory))
    assert isinstance(ambient_credentials(request=NoHTTPRequest()), credentials.Credentials)
    assert inputs.requests == []
