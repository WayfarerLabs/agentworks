"""Portable source and lookup declarations for native macOS Keychain."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, Field

from agentworks.capabilities.secret_backend.client import safe_identity
from agentworks.schema import AgwModel, AgwRootModel, NonEmptyStr


def _text(value: str) -> str:
    """Validate operator-authored identifiers before display or native encoding."""
    try:
        safe_identity(value)
        value.encode("utf-8")
    except (ValueError, UnicodeError):
        raise ValueError("expected nonempty UTF-8 text without control or format characters") from None
    return value


KeychainText = Annotated[NonEmptyStr, AfterValidator(_text)]


class MacOSKeychainSourceConfig(AgwModel):
    """One traditional file keychain, or the current user's default keychain."""

    name: Literal["macos-keychain"]
    keychain: KeychainText | None = None
    """Path to an existing file keychain; omitted selects the native default, not the search list."""
    timeout: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 300.0
    """Seconds for preparation and remaining child communication in one source turn.
    Process creation may delay cancellation.
    """


class MacOSKeychainLookup(AgwModel):
    """An explicit generic-password service and account in this source's keychain."""

    service: KeychainText
    """The exact native generic-password service name."""
    account: KeychainText
    """The exact native account name; both filters must be nonempty."""


class MacOSKeychainMapping(AgwRootModel[MacOSKeychainLookup]):
    """The service/account table for one native generic-password lookup."""
