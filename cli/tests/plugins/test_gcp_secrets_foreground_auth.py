"""Native universe and regional-boundary discovery stay inside foreground ownership."""

from __future__ import annotations

import threading
import urllib.request

import pytest
from google.auth.exceptions import DefaultCredentialsError

from agentworks.capabilities.secret_backend import BackendResolved
from agentworks.plugins.gcp import secrets_auth
from agentworks.plugins.gcp.secrets_http import AuthRequest
from tests.plugins._gcp_secret_support import NoHTTPRequest, Service, certificate, context, request
from tests.plugins.test_gcp_secrets_auth import HTTP, Response, federation, select, user
from tests.plugins.test_gcp_secrets_auth import inputs as inputs

_EMAIL = "synthetic@synthetic.iam.gserviceaccount.com"


class NativeHTTP(HTTP):
    def __init__(self, universe: str | None = "googleapis.com") -> None:
        super().__init__()
        self.universe = universe

    def open(self, request: urllib.request.Request, timeout: float) -> Response:
        if "universe/universe-domain" in request.full_url:
            result = Response(self.universe, status=404 if self.universe is None else 200)
        elif "default/?" in request.full_url:
            result = Response({"email": _EMAIL, "scopes": ["https://www.googleapis.com/auth/cloud-platform"]})
        elif "allowedLocations" in request.full_url:
            result = Response({"encodedLocations": "0xA30"})
        else:
            return super().open(request, timeout)
        self.requests.append((request, timeout, threading.get_ident()))
        self.responses.append(result)
        return result


@pytest.mark.parametrize(
    ("location", "universe"),
    [(None, "googleapis.com"), (None, None), (None, "synthetic-universe.invalid"), ("us-central1", "googleapis.com")],
)
def test_attached_native_full_rpc_owns_universe_token_and_boundary_http(
    inputs, monkeypatch, location, universe
) -> None:
    import google.auth.transport.requests

    from agentworks.plugins.gcp.secrets_config import GcpSecretSourceConfig

    http = NativeHTTP(universe)
    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: http)

    def separate_transport(*args, **kwargs):
        pytest.fail("native auth constructed a separate HTTP transport")

    monkeypatch.setattr(google.auth.transport.requests, "Request", separate_transport)
    owners: list[AuthRequest] = []
    native_call = AuthRequest.__call__

    def observe_owner(self, *args, **kwargs):
        owners.append(self)
        return native_call(self, *args, **kwargs)

    monkeypatch.setattr(AuthRequest, "__call__", observe_owner)
    service = Service(monkeypatch)
    # Keep real ADC selection, native credentials and backend-owned request.
    monkeypatch.setattr("agentworks.plugins.gcp.secrets.ambient_credentials", secrets_auth.ambient_credentials)
    config = GcpSecretSourceConfig(name="gcp-secret-manager", project="synthetic-project", location=location)
    try:
        with context(config=config) as client:
            assert client.resolve((request(),))["token"] == BackendResolved("synthetic-value")
            urls = [req.full_url for req, _, _ in http.requests]
            assert sum("universe/universe-domain" in url for url in urls) == (0 if location else 1)
            assert sum("allowedLocations" in url for url in urls) == (
                1 if not location and universe in (None, "googleapis.com") else 0
            )
            count = len(http.requests)
        assert len(http.requests) == count
        assert len(owners) == count and len({id(owner) for owner in owners}) == 1
        assert all(thread == threading.get_ident() and 0 < timeout <= 30 for _, timeout, thread in http.requests)
        assert all(response.closed for response in http.responses)
        if not location and universe in (None, "googleapis.com"):
            assert service.calls[0][2]["x-allowed-locations"] == "0xA30"
        else:
            assert "x-allowed-locations" not in service.calls[0][2]
    finally:
        service.close()


@pytest.mark.parametrize("kind", ["service-account", "file-federation", "stored-user"])
def test_selected_file_credentials_keep_precedence_and_native_foreground_boundary(
    inputs, monkeypatch, tmp_path, kind
) -> None:
    http = NativeHTTP()
    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: http)
    if kind == "service-account":
        key, _ = certificate()
        info = {
            "type": "service_account",
            "private_key": key.decode(),
            "client_email": _EMAIL,
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    elif kind == "file-federation":
        token = tmp_path / "assertion"
        token.write_text("synthetic-subject")
        info = federation({"file": str(token)})
    else:
        info = user()
    select(monkeypatch, tmp_path, info)
    monkeypatch.setenv("GOOGLE_CLOUD_QUOTA_PROJECT", "synthetic-quota")
    owned = AuthRequest()
    credential = secrets_auth.ambient_credentials(request=owned)
    headers: dict[str, str] = {}
    credential.before_request(
        owned,
        "AccessSecretVersion",
        "https://secretmanager.googleapis.com/google.cloud.secretmanager.v1.SecretManagerService",
        headers,
    )  # type: ignore[no-untyped-call]
    assert all("universe/universe-domain" not in req.full_url for req, _, _ in http.requests)
    assert all(thread == threading.get_ident() for _, _, thread in http.requests)
    assert headers["x-goog-user-project"] == "synthetic-quota"
    if kind == "service-account":
        assert headers["x-allowed-locations"] == "0xA30"
    assert all(response.closed for response in http.responses)


def test_selected_unsupported_native_boundary_control_fails_without_identity_fallback(
    inputs, monkeypatch, tmp_path
) -> None:
    from google.oauth2.credentials import Credentials

    select(monkeypatch, tmp_path, user())
    monkeypatch.setattr(Credentials, "_set_blocking_regional_access_boundary_lookup", None)
    with pytest.raises(DefaultCredentialsError):
        secrets_auth.ambient_credentials(request=AuthRequest())
    assert inputs.requests == []


@pytest.mark.parametrize("mode", ["missing", "unsupported"])
def test_attached_unavailable_native_foreground_control_is_opaque_auth_failure(inputs, monkeypatch, mode) -> None:
    from google.auth.compute_engine import Credentials

    def unsupported(self):
        raise NotImplementedError("synthetic-sensitive-sdk-detail")

    monkeypatch.setattr(
        Credentials, "_set_blocking_regional_access_boundary_lookup", None if mode == "missing" else unsupported
    )
    with pytest.raises(DefaultCredentialsError) as error:
        secrets_auth.ambient_credentials(request=NoHTTPRequest(), regional=True)
    assert "synthetic-sensitive-sdk-detail" not in str(error.value)
    assert error.value.__context__ is None
    assert inputs.requests == []


def test_native_clone_returning_control_selects_foreground_configured_credential(inputs, monkeypatch) -> None:
    from google.auth.compute_engine import Credentials

    http = NativeHTTP()
    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: http)
    native_blocking = Credentials._set_blocking_regional_access_boundary_lookup
    configured: list[Credentials] = []

    def clone_control(self):
        clone = self.with_quota_project("synthetic-quota")
        native_blocking(clone)  # type: ignore[no-untyped-call]
        configured.append(clone)
        return clone

    monkeypatch.setattr(Credentials, "_set_blocking_regional_access_boundary_lookup", clone_control)
    owned = AuthRequest()
    selected = secrets_auth.ambient_credentials(request=owned)
    assert selected is configured[0]
    headers: dict[str, str] = {}
    selected.before_request(
        owned,
        "AccessSecretVersion",
        "https://secretmanager.googleapis.com/google.cloud.secretmanager.v1.SecretManagerService",
        headers,
    )  # type: ignore[no-untyped-call]
    assert headers["x-allowed-locations"] == "0xA30"
    assert headers["x-goog-user-project"] == "synthetic-quota"
    assert all(thread == threading.get_ident() for _, _, thread in http.requests)
    assert all(response.closed for response in http.responses)
