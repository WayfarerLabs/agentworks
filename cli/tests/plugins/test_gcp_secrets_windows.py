"""Native Windows ADC directory selection without touching a workstation profile."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agentworks.plugins.gcp import secrets_auth
from tests.plugins._gcp_secret_support import NoHTTPRequest

pytestmark = [pytest.mark.windows, pytest.mark.skipif(os.name != "nt", reason="native Windows ADC paths")]


@pytest.mark.parametrize(
    ("appdata", "expected"),
    [
        (r"W:\synthetic\appdata", r"W:\synthetic\appdata\gcloud\application_default_credentials.json"),
        (None, r"W:\gcloud\application_default_credentials.json"),
    ],
)
def test_native_windows_adc_directory_selection(
    monkeypatch: pytest.MonkeyPatch, appdata: str | None, expected: str
) -> None:
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("CLOUDSDK_CONFIG", raising=False)
    monkeypatch.setenv("SYSTEMDRIVE", "W:")
    if appdata is None:
        monkeypatch.delenv("APPDATA", raising=False)
    else:
        monkeypatch.setenv("APPDATA", appdata)
    inspected: list[Path] = []
    read: list[str] = []
    loaded: list[dict[str, str]] = []
    credential = object()

    def lstat(path: Path) -> os.stat_result:
        inspected.append(path)
        return os.stat_result((0,) * 10)

    def read_credential(path: str) -> bytes:
        read.append(path)
        return b'{"type":"authorized_user"}'

    def load(info: dict[str, str]):
        loaded.append(info)
        return credential

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "lstat", lstat)
        scoped.setattr(secrets_auth, "_credential_file", read_credential)
        scoped.setattr(secrets_auth, "_from_info", load)
        result = secrets_auth.ambient_credentials(request=NoHTTPRequest())
    assert result is credential
    assert inspected == [Path(expected)]
    assert read == [expected]
    assert loaded == [{"type": "authorized_user"}]
