"""Native federation enforces token formats and preserves text-mode semantics."""

from __future__ import annotations

from urllib.parse import parse_qs

import pytest
from google.auth.exceptions import DefaultCredentialsError, RefreshError

from agentworks.plugins.gcp.secrets_auth import ambient_credentials
from agentworks.plugins.gcp.secrets_http import AuthRequest
from tests.plugins._gcp_secret_support import NoHTTPRequest
from tests.plugins.test_gcp_secrets_auth import HTTP, body, federation, select
from tests.plugins.test_gcp_secrets_auth import inputs as inputs


@pytest.mark.parametrize(
    "format_info", [{"type": "yaml"}, {"type": "json"}, {"type": "json", "subject_token_field_name": 1}]
)
def test_invalid_file_token_formats_fail_before_http(inputs: HTTP, monkeypatch, tmp_path, format_info) -> None:
    token = tmp_path / "assertion"
    token.write_text("synthetic-token")
    select(monkeypatch, tmp_path, federation({"file": str(token), "format": format_info}))
    with pytest.raises(DefaultCredentialsError):
        ambient_credentials(request=NoHTTPRequest())
    assert inputs.requests == []


@pytest.mark.parametrize("document", ["{}", '{"token":1}', '{"token":""}', "[]", "not json"])
def test_invalid_json_subject_field_fails_before_sts(inputs: HTTP, monkeypatch, tmp_path, document: str) -> None:
    token = tmp_path / "assertion"
    token.write_text(document)
    select(
        monkeypatch,
        tmp_path,
        federation({"file": str(token), "format": {"type": "json", "subject_token_field_name": "token"}}),
    )
    credential = ambient_credentials(request=NoHTTPRequest())
    with pytest.raises(RefreshError):
        credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert inputs.requests == []


def test_file_token_refresh_normalizes_native_universal_newlines(inputs: HTTP, monkeypatch, tmp_path) -> None:
    token = tmp_path / "assertion"
    token.write_bytes(b"synthetic\r\nsubject\rfinal\n")
    select(monkeypatch, tmp_path, federation({"file": str(token)}))
    credential = ambient_credentials(request=NoHTTPRequest())
    credential.refresh(AuthRequest())  # type: ignore[no-untyped-call]
    assert parse_qs(body(inputs.requests[0][0]))["subject_token"] == ["synthetic\nsubject\nfinal\n"]


def test_aws_federation_cannot_add_an_unchecked_file_supplier(inputs: HTTP, monkeypatch, tmp_path) -> None:
    select(monkeypatch, tmp_path, federation({"environment_id": "aws1", "file": "/synthetic/unreadable"}))
    with pytest.raises(DefaultCredentialsError):
        ambient_credentials(request=NoHTTPRequest())
    assert inputs.requests == []
