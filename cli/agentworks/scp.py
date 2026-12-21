"""Operand interpretation shared by the VM and agent scp services."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from agentworks.errors import ValidationError


@dataclass(frozen=True)
class CopyOperands:
    name: str
    remote: str
    local: str
    upload: bool


def _remote(operand: str) -> tuple[str, str] | None:
    # Drive-relative syntax is a local path only on its native controller.
    if (os.name == "nt" and re.match(r"^[A-Za-z]:", operand)) or operand.startswith(
        ("/", "\\", "./", "../", ".\\", "..\\")
    ):
        return None
    prefix, colon, path = operand.partition(":")
    if not colon or "/" in prefix or "\\" in prefix:
        return None
    if not prefix:
        raise ValidationError("managed copy endpoint requires a resource name")
    return prefix, path or "."


def parse_operands(source: str, destination: str) -> CopyOperands:
    """Validate caller-supplied operands before activation or remote dispatch."""
    if not source or not destination or "\x00" in source or "\x00" in destination:
        raise ValidationError("copy requires two nonempty path operands without NUL bytes")
    source_remote, dest_remote = _remote(source), _remote(destination)
    if (source_remote is None) == (dest_remote is None):
        raise ValidationError("copy requires exactly one managed NAME:path endpoint and one local path")
    remote = source_remote or dest_remote
    assert remote is not None
    local = destination if source_remote else source
    return CopyOperands(remote[0], remote[1], os.path.expanduser(local), source_remote is None)
