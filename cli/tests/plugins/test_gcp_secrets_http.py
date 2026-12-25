"""Real urllib dispatch preserves HTTP semantics and excludes other protocols."""

from __future__ import annotations

import io
import json
import urllib.request
from email.message import Message
from typing import Any
from urllib.response import addinfourl

import pytest
from google.auth.compute_engine import Credentials
from google.auth.exceptions import TransportError
from google.auth.identity_pool import Credentials as FederatedCredentials

from agentworks.plugins.gcp.secrets_http import AuthRequest


class ScriptedHTTP(urllib.request.BaseHandler):
    handler_order = 100

    def __init__(self, redirect: str | None = None) -> None:
        self.redirect = redirect
        self.urls: list[str] = []
        self.headers: list[dict[str, str]] = []

    def http_open(self, request: urllib.request.Request) -> Any:
        self.urls.append(request.full_url)
        self.headers.append(dict(request.header_items()))
        headers = Message()
        headers["Content-Type"] = "application/json"
        headers["Metadata-Flavor"] = "Google"
        code = 200
        if self.redirect:
            code = 302
            headers["Location"] = self.redirect
            self.redirect = None
        value = (
            {"email": "synthetic@example.invalid", "scopes": ["https://www.googleapis.com/auth/cloud-platform"]}
            if "default/?" in request.full_url
            else {"access_token": "synthetic-token", "expires_in": 3600, "token_type": "Bearer"}
        )
        response: Any = addinfourl(io.BytesIO(json.dumps(value).encode()), headers, request.full_url, code)
        response.msg = "synthetic HTTP response"
        return response

    https_open = http_open


def opener(monkeypatch: pytest.MonkeyPatch, handler: ScriptedHTTP, proxies: dict[str, str] | None = None) -> None:
    native = urllib.request.build_opener

    def build(*handlers: urllib.request.BaseHandler) -> urllib.request.OpenerDirector:
        return native(*handlers, urllib.request.ProxyHandler(proxies or {}), handler)

    monkeypatch.setattr(urllib.request, "build_opener", build)

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("non-HTTP handler or network I/O reached")

    for cls, method in (
        (urllib.request.FileHandler, "file_open"),
        (urllib.request.FTPHandler, "ftp_open"),
        (urllib.request.DataHandler, "data_open"),
        (urllib.request.HTTPHandler, "http_open"),
        (urllib.request.HTTPSHandler, "https_open"),
    ):
        monkeypatch.setattr(cls, method, forbidden)


def test_native_attached_refresh_accepts_realistic_header_casing(monkeypatch: pytest.MonkeyPatch) -> None:
    handler = ScriptedHTTP()
    opener(monkeypatch, handler)
    credential = Credentials(scopes=("https://www.googleapis.com/auth/cloud-platform",))  # type: ignore[no-untyped-call]
    credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert credential.token == "synthetic-token"
    assert len(handler.urls) == 2
    response = AuthRequest()("https://synthetic.invalid/token")
    assert response.headers["content-type"] == "application/json"
    assert response.headers["METADATA-FLAVOR"] == "Google"


@pytest.mark.parametrize("url", ["file:///synthetic/fifo", "ftp://synthetic.invalid/token", "data:,token"])
def test_non_http_refused_before_protocol_or_network_io(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    handler = ScriptedHTTP()
    opener(monkeypatch, handler)
    with pytest.raises(TransportError) as error:
        AuthRequest()(url)
    assert error.value.__context__ is None
    assert url not in str(error.value)
    assert handler.urls == []


def test_internal_redirect_rechecks_scheme_before_ftp_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    handler = ScriptedHTTP("ftp://synthetic.invalid/token")
    opener(monkeypatch, handler)
    with pytest.raises(TransportError) as error:
        AuthRequest()("https://synthetic.invalid/redirect")
    assert error.value.__context__ is None
    assert handler.urls == ["https://synthetic.invalid/redirect"]


def test_native_url_federation_cannot_dispatch_to_file_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    handler = ScriptedHTTP()
    opener(monkeypatch, handler)
    credential = FederatedCredentials.from_info(
        {  # type: ignore[no-untyped-call]
            "type": "external_account",
            "audience": "synthetic-audience",
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
            "token_url": "https://synthetic.invalid/token",
            "credential_source": {"url": "file:///synthetic/fifo"},
        }
    )
    with pytest.raises(TransportError):
        credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert handler.urls == []


def test_proxy_reentry_checks_scheme_before_ftp_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    handler = ScriptedHTTP()
    opener(monkeypatch, handler, {"http": "ftp://synthetic.invalid:21"})
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    with pytest.raises(TransportError):
        AuthRequest()("http://synthetic.invalid/token")
    assert handler.urls == []


@pytest.mark.parametrize(
    ("start", "target", "retained"),
    [
        ("https://source.invalid/start", "https://other.invalid/token", False),
        ("https://source.invalid/start", "http://source.invalid/token", False),
        ("http://source.invalid/start", "https://source.invalid/token", False),
        ("https://source.invalid/start", "https://source.invalid:444/token", False),
        ("https://source.invalid/start", "https://source.invalid/token", True),
        ("https://source.invalid/start", "https://SOURCE.invalid:443/token", True),
        ("http://source.invalid:80/start", "http://source.invalid/token", True),
    ],
)
def test_redirect_credentials_stay_on_their_origin(monkeypatch, caplog, capsys, start, target, retained) -> None:
    handler = ScriptedHTTP(target)
    opener(monkeypatch, handler)
    assert (
        AuthRequest()(
            start,
            headers={
                "Authorization": "Bearer synthetic-secret-token",
                "Cookie": "synthetic-cookie",
                "Proxy-Authorization": "synthetic-proxy-token",
                "X-Supplier": "public-context",
            },
        ).status
        == 200
    )
    assert handler.urls == [start, target]
    forwarded = handler.headers[1]
    assert (forwarded.get("Authorization") == "Bearer synthetic-secret-token") is retained
    assert "Cookie" not in forwarded
    assert "Proxy-authorization" not in forwarded
    assert forwarded["X-supplier"] == "public-context"
    output = capsys.readouterr()
    for value in ("synthetic-secret-token", "synthetic-cookie", "synthetic-proxy-token"):
        assert value not in caplog.text + output.out + output.err


def test_native_negative_socket_timeout_remains_opaque_before_connect(monkeypatch) -> None:
    import socket

    native = urllib.request.build_opener
    monkeypatch.setattr(
        urllib.request, "build_opener", lambda *handlers: native(*handlers, urllib.request.ProxyHandler({}))
    )
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *args: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 1))]
    )

    def forbidden(*args):
        pytest.fail("negative timeout reached a network connect")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    with pytest.raises(TransportError) as error:
        AuthRequest()("http://synthetic.invalid/token", timeout=-1)
    assert error.value.__context__ is None
    assert "synthetic.invalid" not in str(error.value)
