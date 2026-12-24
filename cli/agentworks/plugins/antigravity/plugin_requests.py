"""Antigravity's native plugin request and manifest name grammar."""

from __future__ import annotations

import posixpath
import re
from typing import Annotated

from pydantic import AfterValidator

_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"
_CATALOG = re.compile(rf"({_NAME})(?:@(antigravity-plugins-(?:official|partners)))?")
_GITHUB = re.compile(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9_.-]+)")


def plugin_name(value: str) -> str:
    if not re.fullmatch(_NAME, value):
        raise ValueError("invalid native plugin name")
    return value


def _directory(value: str) -> str:
    # A tilde anchors even a redundant separator at the guest home.
    path = value[2:].lstrip("/") if value.startswith("~/") else value
    named = False
    for part in path.split("/"):
        if part == "..":
            if named:
                # Collapsing a missing directory or link followed by ".." can
                # change which native package owns the existing configuration.
                raise ValueError("guest plugin paths accept '..' only before named components")
        elif part not in ("", "."):
            named = True
    return path


def plugin_request(value: str) -> str:
    """Validate operator declarations before persistence, without quoting their contents."""
    if value.isprintable() and value == value.strip() and len(value) <= 4096:
        repo = _GITHUB.fullmatch(value)
        if repo:
            name = repo[2].lower().removesuffix(".git")
            if name not in ("", ".", "..") and not name.endswith(".git"):
                return value
        if value.startswith(("/", "./", "../", "~/")) and not value.startswith("//") and "://" not in value:
            _directory(value)
            return value
        selector = _CATALOG.fullmatch(value)
        if selector:
            return selector[1] + "@" + (selector[2] or "antigravity-plugins-official")
    raise ValueError("expected a guest directory, credential-free HTTPS GitHub repository, or built-in plugin selector")


def account_request(request: str, home: str) -> str:
    """Anchor local acquisition paths at the actual account home."""
    if request.startswith(("/", "./", "../", "~/")):
        # The absolute spelling must still fit the persisted request field.
        return plugin_request(posixpath.normpath(posixpath.join(home, _directory(request))))
    return request


def request_identity(source: str) -> str:
    """Compare validated GitHub aliases independently of the account's Git transport spelling."""
    return source.lower().removesuffix(".git") if source.startswith("https://") else source


PluginRequest = Annotated[str, AfterValidator(plugin_request)]
