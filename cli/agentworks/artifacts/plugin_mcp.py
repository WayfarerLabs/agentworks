"""Portable plugin MCP validation and immutable execution context."""

from __future__ import annotations

import ipaddress
import json
import posixpath
import re
from contextlib import suppress
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationError, field_validator

from agentworks.artifacts.mcp import MCPHTTPDefinition, _public_string, content_from_definition
from agentworks.artifacts.model import ArtifactContent, ArtifactMember, ArtifactType
from agentworks.package_sources import validate_member_path, validate_member_set
from agentworks.schema import AgwModel
from agentworks.sources import SourceRefError

PLUGIN_VERSIONS = frozenset({"1.0.0", "1.1.0"})


def plugin_path(value: str) -> str:
    """Normalize an untrusted package-relative path without crossing its root."""
    if not value.startswith("./") or "\\" in value:
        raise ValueError("plugin paths must begin with ./")
    normalized = posixpath.normpath(value[2:])
    if normalized in ("", "."):
        return "./"
    validate_member_path(normalized)
    return "./" + normalized


class PluginContext(AgwModel):
    version: Literal["1.0.0", "1.1.0"]
    cwd: str = "${PLUGIN_ROOT}"

    @field_validator("cwd")
    @classmethod
    def _cwd(cls, value: str) -> str:
        _public_string(value)
        if value.startswith("./"):
            return plugin_path(value)
        for root in ("${PLUGIN_ROOT}", "${PLUGIN_DATA}"):
            if value == root:
                return value
            if value.startswith(root + "/"):
                path = plugin_path("./" + value[len(root) + 1 :])
                return root if path == "./" else root + "/" + path[2:]
        raise ValueError("plugin cwd must stay within PLUGIN_ROOT or PLUGIN_DATA")


class _PluginStdio(AgwModel):
    type: Literal["stdio"]
    command: str
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)

    @field_validator("command")
    @classmethod
    def _command(cls, value: str) -> str:
        _public_string(value)
        if "=" in value:
            raise ValueError("plugin command cannot contain an assignment separator")
        if value.startswith("./"):
            normalized = plugin_path(value)
            if normalized == "./":
                raise ValueError("plugin command must name an executable")
            return normalized
        if (
            not value
            or any(character.isspace() for character in value)
            or any(part in value for part in ("/", "\\", ":", "${"))
        ):
            raise ValueError("plugin command must be one executable token")
        return value

    @field_validator("args")
    @classmethod
    def _args(cls, values: list[str]) -> list[str]:
        for value in values:
            _public_string(value)
        return values

    @field_validator("env")
    @classmethod
    def _env(cls, values: dict[str, str]) -> dict[str, str]:
        for name, value in values.items():
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None or name in {"PLUGIN_ROOT", "PLUGIN_DATA"}:
                raise ValueError("plugin env must use unreserved POSIX names")
            _public_string(value)
        return values


def content_from_plugin(
    name: str,
    value: object,
    members: tuple[ArtifactMember, ...],
    *,
    version: str = "1.1.0",
) -> ArtifactContent:
    """Validate imported or persisted plugin MCP without granting env references.

    Only stdio records carry package context. Remote portable connections map to
    ordinary canonical HTTP and require no installed package runtime.
    """
    if not isinstance(value, dict):
        raise SourceRefError("invalid plugin MCP definition")
    definition = dict(value)
    try:
        if definition.get("type") == "stdio":
            if "plugin" in definition and "cwd" in definition:
                raise ValueError("plugin context cannot be specified twice")
            context_value = (
                definition.pop("plugin")
                if "plugin" in definition
                else {
                    "version": version,
                    "cwd": definition.pop("cwd", "${PLUGIN_ROOT}"),
                }
            )
            context = PluginContext.model_validate(context_value)
            parsed = _PluginStdio.model_validate(definition)
            validate_member_set([member.path for member in members])
            if not members:
                raise ValueError("plugin MCP is missing its captured package")
            if parsed.command.startswith("./") and parsed.command[2:] not in {member.path for member in members}:
                raise ValueError("plugin MCP command is missing from its captured package")
            metadata = {**parsed.model_dump(mode="json"), "plugin": context.model_dump(mode="json")}
            return ArtifactContent(
                ArtifactType.MCP_SERVER,
                name,
                members=members,
                metadata_json=json.dumps(metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=True),
            )
        if definition.get("type") != "streamable-http":
            raise ValueError("unsupported plugin MCP transport")
        if members:
            raise ValueError("remote plugin MCP cannot carry package members")
        definition["type"] = "http"
        parsed_http = MCPHTTPDefinition.model_validate(definition)
        parts = urlsplit(parsed_http.url)
        loopback = parts.hostname == "localhost"
        with suppress(ValueError):
            loopback = loopback or ipaddress.ip_address(parts.hostname or "").is_loopback
        if parts.fragment or (parts.scheme == "http" and not loopback):
            raise ValueError("plugin HTTP endpoints require HTTPS except on loopback")
        if any("${" in value for value in parsed_http.headers.values()):
            raise ValueError("plugin HTTP headers cannot become environment references")
        return content_from_definition(name, parsed_http)
    except (ValidationError, ValueError, TypeError):
        raise SourceRefError("invalid or unsupported plugin MCP definition") from None
