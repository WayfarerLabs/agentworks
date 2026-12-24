"""Bounded auth HTTP without Google's automatic client-certificate discovery."""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from google.auth.transport import Request, Response
from requests.structures import CaseInsensitiveDict

if TYPE_CHECKING:
    from collections.abc import Mapping
    from http.client import HTTPMessage
    from typing import IO


@dataclass(frozen=True, slots=True)
class AuthResponse(Response):
    """The public Google auth response protocol, with no live response handle."""

    _status: int
    _data: bytes
    _headers: Mapping[str, str]

    @property
    def status(self) -> int:
        return self._status

    @property
    def data(self) -> bytes:
        return self._data

    @property
    def headers(self) -> Mapping[str, str]:
        return self._headers


class _HttpSchemesOnly(urllib.request.BaseHandler):
    """Gate every opener dispatch, including redirect and proxy re-entry."""

    def default_open(self, request: urllib.request.Request) -> None:
        if request.type not in {"http", "https"}:
            raise ValueError("unsupported authentication HTTP scheme")


def _origin(url: str) -> tuple[str, str | None, int | None]:
    parsed = urlsplit(url)
    port = parsed.port
    if port is None:
        port = {"http": 80, "https": 443}.get(parsed.scheme)
    return parsed.scheme, parsed.hostname, port


class _AuthRedirects(urllib.request.HTTPRedirectHandler):
    """Keep origin credentials on their origin and discard carried cookies/proxy auth."""

    def redirect_request(
        self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage, newurl: str
    ) -> urllib.request.Request | None:
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            if _origin(req.full_url) != _origin(newurl):
                redirected.remove_header("Authorization")
            redirected.remove_header("Cookie")
            redirected.remove_header("Proxy-authorization")
        return redirected


class AuthRequest(Request):
    """Operation-owned implementation of Google's public HTTP request protocol.

    urllib does not discover Google client-certificate commands or netrc
    credentials. Each response is consumed and closed before this returns.
    Socket connect/read phases are finite; they are not a source wall deadline.
    """

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(_HttpSchemesOnly(), _AuthRedirects())

    def __call__(
        self,
        url: str,
        method: str = "GET",
        body: bytes | str | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
        **kwargs: object,
    ) -> AuthResponse:
        from google.auth.exceptions import TransportError

        try:
            request = urllib.request.Request(  # noqa: S310 - selected native credential URL
                url,
                data=body.encode("utf-8") if isinstance(body, str) else body,
                headers=dict(headers or {}),
                method=method,
            )
            bound = 30.0 if timeout is None else min(float(timeout), 30.0)
            if bound <= 0:
                raise ValueError("nonpositive HTTP timeout")
            try:
                response = self._opener.open(request, timeout=bound)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                return AuthResponse(
                    int(response.status or 0), response.read(), CaseInsensitiveDict(response.headers.items())
                )
        except (OSError, ValueError, TypeError):
            pass
        raise TransportError("authentication HTTP request failed") from None  # type: ignore[no-untyped-call]
