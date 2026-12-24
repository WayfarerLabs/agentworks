"""Bounded auth HTTP without Google's automatic client-certificate discovery."""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING

from google.auth.transport import Request, Response
from requests.structures import CaseInsensitiveDict

if TYPE_CHECKING:
    from collections.abc import Mapping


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


class AuthRequest(Request):
    """Operation-owned implementation of Google's public HTTP request protocol.

    urllib does not discover Google client-certificate commands or netrc
    credentials. Each response is consumed and closed before this returns.
    Socket connect/read phases are finite; they are not a source wall deadline.
    """

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(_HttpSchemesOnly())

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
