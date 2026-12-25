"""Unattended ADC selection with checked credential and refreshed token files."""

from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from google.auth.identity_pool import SubjectTokenSupplier

from agentworks.errors import UserAbort

if TYPE_CHECKING:
    from google.auth.credentials import Credentials, CredentialsWithQuotaProject
    from google.auth.transport import Request

_SCOPES = ("https://www.googleapis.com/auth/cloud-platform",)


def _credential_file(path: str) -> bytes:
    """Translate shared checked-input failures to an opaque native auth error."""
    from google.auth.exceptions import DefaultCredentialsError

    from agentworks.capabilities.secret_backend.files import read_regular_file

    try:
        return read_regular_file(path)
    except (OSError, ValueError, RuntimeError):
        pass
    raise DefaultCredentialsError("credential input could not be read") from None  # type: ignore[no-untyped-call]


class FileSubjectTokenSupplier(SubjectTokenSupplier):
    """Public subject-token supplier that rechecks the actual file on refresh."""

    def __init__(self, path: str, format_type: str, field: str | None) -> None:
        self._path = path
        self._format = format_type
        self._field = field

    def get_subject_token(self, context: object, request: object) -> str:
        from google.auth.exceptions import RefreshError

        invalid = False
        token: object = None
        try:
            content = _credential_file(self._path).decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            token = json.loads(content).get(self._field) if self._format == "json" else content
        except (OSError, ValueError, TypeError, AttributeError):
            invalid = True
        if invalid or type(token) is not str or not token:
            raise RefreshError("credential subject token could not be read") from None  # type: ignore[no-untyped-call]
        return token


def _validate(info: dict[str, Any]) -> None:
    """Refuse unsupported operator credential forms before invoking any loader."""
    from google.auth.exceptions import DefaultCredentialsError

    kind = info.get("type")
    if kind not in {
        "service_account",
        "authorized_user",
        "external_account_authorized_user",
        "impersonated_service_account",
        "external_account",
    }:
        raise DefaultCredentialsError("selected credential type is unsupported")  # type: ignore[no-untyped-call]
    if kind == "impersonated_service_account":
        nested = info.get("source_credentials")
        if type(nested) is not dict or nested.get("type") not in {
            "service_account",
            "authorized_user",
            "external_account_authorized_user",
        }:
            raise DefaultCredentialsError("selected impersonation source is unsupported")  # type: ignore[no-untyped-call]
    if kind == "external_account":
        source = info.get("credential_source")
        if type(source) is not dict or "executable" in source or "certificate" in source:
            raise DefaultCredentialsError("selected credential supplier is unsupported")  # type: ignore[no-untyped-call]
        if "environment_id" in source:
            if source.get("environment_id") != "aws1" or "file" in source:
                raise DefaultCredentialsError("selected AWS supplier is unsupported")  # type: ignore[no-untyped-call]
        elif sum(key in source for key in ("file", "url")) != 1:
            raise DefaultCredentialsError("selected credential supplier is ambiguous")  # type: ignore[no-untyped-call]


def _from_info(info: dict[str, Any]) -> Credentials:
    from google.auth import aws, external_account_authorized_user, identity_pool, impersonated_credentials
    from google.oauth2 import credentials, service_account

    _validate(info)
    kind = info["type"]
    result: Credentials
    if kind == "service_account":
        result = service_account.Credentials.from_service_account_info(info, scopes=_SCOPES)  # type: ignore[no-untyped-call]
    elif kind == "authorized_user":
        result = credentials.Credentials.from_authorized_user_info(info, scopes=_SCOPES)  # type: ignore[no-untyped-call]
    elif kind == "external_account_authorized_user":
        result = external_account_authorized_user.Credentials.from_info(info)  # type: ignore[no-untyped-call]
    elif kind == "impersonated_service_account":
        result = impersonated_credentials.Credentials.from_impersonated_service_account_info(info, scopes=_SCOPES)  # type: ignore[no-untyped-call]
    else:
        source = info["credential_source"]
        if source.get("environment_id") == "aws1":
            result = aws.Credentials.from_info(info, scopes=_SCOPES)  # type: ignore[no-untyped-call]
        elif "file" in source:
            format_info = source.get("format", {})
            if type(format_info) is not dict or format_info.get("type", "text") not in ("text", "json"):
                raise ValueError("credential token format unsupported")
            format_type = format_info.get("type", "text")
            field = format_info.get("subject_token_field_name")
            if type(source["file"]) is not str or (format_type == "json" and type(field) is not str):
                raise ValueError("credential token format invalid")
            supplied = dict(info)
            supplied.pop("credential_source")
            result = identity_pool.Credentials.from_info(  # type: ignore[no-untyped-call]
                supplied,
                scopes=_SCOPES,
                subject_token_supplier=FileSubjectTokenSupplier(source["file"], format_type, field),
            )
        else:
            result = identity_pool.Credentials.from_info(info, scopes=_SCOPES)  # type: ignore[no-untyped-call]
    quota = os.environ.get("GOOGLE_CLOUD_QUOTA_PROJECT")
    if quota:
        result = cast("CredentialsWithQuotaProject", result).with_quota_project(quota)  # type: ignore[no-untyped-call]
    return _foreground_credential(result)


def _foreground_credential(credential: Credentials) -> Credentials:
    """Select native blocking RAB lookup without owning a background worker.

    This narrow SDK compatibility seam preserves native eligibility, headers,
    cooldown and failure handling. An SDK without the control is unsupported.
    """
    from google.auth.exceptions import DefaultCredentialsError

    blocking = getattr(credential, "_set_blocking_regional_access_boundary_lookup", None)
    if callable(blocking):
        try:
            blocking()
        except (UserAbort, concurrent.futures.CancelledError):
            raise
        except Exception:
            pass
        else:
            return credential
    raise DefaultCredentialsError("selected credential has no foreground boundary lookup control") from None  # type: ignore[no-untyped-call]


def ambient_credentials(*, request: Request, regional: bool = False) -> Credentials:
    """Preserve ADC file/metadata precedence without invoking project discovery."""
    from google.auth.compute_engine import Credentials
    from google.auth.exceptions import DefaultCredentialsError

    selected = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if selected is None:
        sdk_dir = os.environ.get("CLOUDSDK_CONFIG")
        if sdk_dir is None:
            if os.name == "nt":
                appdata = os.environ.get("APPDATA")
                sdk_dir = (
                    str(Path(appdata) / "gcloud")
                    if appdata is not None
                    else os.path.join(os.environ.get("SYSTEMDRIVE", "C:"), "\\", "gcloud")
                )
            else:
                sdk_dir = str(Path.home() / ".config" / "gcloud")
        local = Path(sdk_dir) / "application_default_credentials.json"
        missing = False
        unreadable = False
        try:
            local.lstat()
        except FileNotFoundError:
            missing = True
        except (OSError, ValueError):
            unreadable = True
        if unreadable:
            raise DefaultCredentialsError("local Application Default Credentials could not be inspected") from None  # type: ignore[no-untyped-call]
        if missing:
            # google-auth's lazy universe property otherwise creates its own HTTP
            # transport. Regional requests natively skip that discovery and RAB.
            universe = None
            if not regional:
                from google.auth.compute_engine import _metadata

                universe = _metadata.get_universe_domain(request)  # type: ignore[no-untyped-call]
            return _foreground_credential(
                Credentials(  # type: ignore[no-untyped-call]
                    scopes=_SCOPES,
                    quota_project_id=os.environ.get("GOOGLE_CLOUD_QUOTA_PROJECT"),
                    universe_domain=universe,
                )
            )
        selected = str(local)
    invalid = False
    result = None
    try:
        info = json.loads(_credential_file(selected))
        if type(info) is not dict:
            raise ValueError("credential document invalid")
        result = _from_info(cast("dict[str, Any]", info))
    except (UserAbort, concurrent.futures.CancelledError):
        raise
    except Exception:
        invalid = True
    if invalid or result is None:
        raise DefaultCredentialsError("selected Application Default Credentials are invalid or unsupported") from None  # type: ignore[no-untyped-call]
    return result
