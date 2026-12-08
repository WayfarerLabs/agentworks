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


def plugin_request(value: str) -> str:
    """Validate operator declarations before persistence, without quoting their contents."""
    if value.isprintable() and value == value.strip() and len(value) <= 4096:
        repo = _GITHUB.fullmatch(value)
        if repo and not value.endswith(".git.git") and repo[2].removesuffix(".git") not in ("", ".", ".."):
            return value.removesuffix(".git")
        if value.startswith(("/", "./", "../", "~/")) and not value.startswith(("//", "~//")) and "://" not in value:
            return value
        selector = _CATALOG.fullmatch(value)
        if selector:
            return selector[1] + "@" + (selector[2] or "antigravity-plugins-official")
    raise ValueError("expected a guest directory, credential-free HTTPS GitHub repository, or built-in plugin selector")


def account_request(request: str, home: str) -> str:
    """Give all spellings of one guest directory the same claim identity."""
    if request.startswith(("/", "./", "../", "~/")):
        # The absolute spelling must still fit the persisted request field.
        return plugin_request(posixpath.normpath(posixpath.join(home, request.removeprefix("~/"))))
    return request


PluginRequest = Annotated[str, AfterValidator(plugin_request)]
