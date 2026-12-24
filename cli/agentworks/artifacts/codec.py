"""Versioned, bounded JSON encoding for artifact inputs in instance state."""

from __future__ import annotations

import base64
import binascii
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, ValidationError

from agentworks.artifacts.capture import content_from_members, normalize_text, rule_content, validate_provenance
from agentworks.artifacts.mcp import content_from_definition, parse_definition
from agentworks.artifacts.model import (
    ArtifactComponent,
    ArtifactContent,
    ArtifactGroup,
    ArtifactInput,
    ArtifactMember,
    ArtifactOrigin,
    ArtifactOwner,
    ArtifactProvenance,
    ArtifactReplacement,
    ArtifactType,
)
from agentworks.artifacts.names import ARTIFACT_NAME_PATTERN, MAX_ARTIFACT_NAME_LENGTH
from agentworks.package_sources import MAX_MEMBER_PATH_LENGTH, CaptureLimits, validate_member_set
from agentworks.sources import SourceRefError

_LIMITS = CaptureLimits()
_MAX_ENCODED_MEMBER = ((_LIMITS.member_bytes + 2) // 3) * 4
SmallString = Annotated[StrictStr, Field(max_length=4096)]
MetadataString = Annotated[StrictStr, Field(max_length=65536)]
ArtifactName = Annotated[StrictStr, Field(pattern=ARTIFACT_NAME_PATTERN, max_length=MAX_ARTIFACT_NAME_LENGTH)]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Member(_Record):
    path: Annotated[StrictStr, Field(max_length=MAX_MEMBER_PATH_LENGTH)]
    data: Annotated[StrictStr, Field(max_length=_MAX_ENCODED_MEMBER)]
    executable: StrictBool
    text: StrictBool


class _Content(_Record):
    type: Literal["hint", "rule", "skill", "agent", "mcp-server"]
    name: ArtifactName
    description: SmallString
    text: Annotated[StrictStr, Field(max_length=_LIMITS.member_bytes)]
    members: Annotated[list[_Member], Field(max_length=_LIMITS.members)]
    metadata_json: Annotated[StrictStr, Field(max_length=_LIMITS.member_bytes)]
    native_options_json: MetadataString
    digest: Annotated[StrictStr, Field(pattern=r"^[a-f0-9]{64}$")]


class _Origin(_Record):
    component: ArtifactComponent
    resource_kind: SmallString
    resource_name: SmallString
    producer: SmallString
    bundle: SmallString
    entry: SmallString


class _Provenance(_Record):
    source: SmallString
    requested_ref: SmallString
    selected_path: SmallString
    commit: Annotated[StrictStr, Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})?$")]


class _Replacement(_Record):
    origin: _Origin
    provenance: _Provenance
    digest: Annotated[StrictStr, Field(pattern=r"^[a-f0-9]{64}$")]


class _Input(_Record):
    ordinal: Annotated[StrictInt, Field(ge=0, lt=_LIMITS.members)]
    content: _Content
    origin: _Origin
    provenance: _Provenance
    identity: Annotated[StrictStr, Field(pattern=r"^[a-f0-9]{64}$")]
    replacements: Annotated[list[_Replacement], Field(max_length=_LIMITS.members)]


class _Owner(_Record):
    component: ArtifactComponent
    resource_kind: SmallString
    resource_name: SmallString


class _Envelope(_Record):
    version: Annotated[StrictInt, Field(ge=2, le=3)]
    owner: _Owner
    hints: dict[ArtifactName, _Input]
    rules: dict[ArtifactName, _Input]
    skills: dict[ArtifactName, _Input]
    agents: dict[ArtifactName, _Input]

    def type_maps(self) -> tuple[tuple[ArtifactType, dict[str, _Input]], ...]:
        return (
            (ArtifactType.HINT, self.hints),
            (ArtifactType.RULE, self.rules),
            (ArtifactType.SKILL, self.skills),
            (ArtifactType.AGENT, self.agents),
        )


class _EnvelopeV4(_Envelope):
    version: Annotated[StrictInt, Field(ge=4, le=5)]
    mcp_servers: dict[ArtifactName, _Input]

    def type_maps(self) -> tuple[tuple[ArtifactType, dict[str, _Input]], ...]:
        return (*super().type_maps(), (ArtifactType.MCP_SERVER, self.mcp_servers))


def inputs_version(inputs: ArtifactGroup) -> int:
    """Package-context MCP is the only content requiring the new group format."""
    return 5 if any("plugin" in item.content.metadata for item in inputs.mcp_servers.values()) else 4


def encode_inputs(inputs: ArtifactGroup, *, version: int | None = None) -> dict[str, object]:
    """Validate the persisted write boundary against the same schema used on read.

    No native state or source access is involved. Acquisition also calls this before
    handing a buffered capture to lifecycle operations that can have native effects.
    """
    from dataclasses import asdict

    if version is None:
        version = inputs_version(inputs)
    if version < inputs_version(inputs) and inputs_version(inputs) == 5:
        raise SourceRefError("packaged plugin MCP requires capture version 5")
    if version < 4 and inputs.mcp_servers:
        raise SourceRefError("MCP artifacts require capture version 4")
    result: dict[str, dict[str, object]] = {
        kind.map_name: {} for kind in ArtifactType if version >= 4 or kind != ArtifactType.MCP_SERVER
    }
    for item in inputs.items():
        content = item.content
        entries = result[content.type.map_name]
        entries[content.name] = {
            "ordinal": len(entries),
            "content": {
                "type": content.type.value,
                "name": content.name,
                "description": content.description,
                "text": content.text,
                "metadata_json": content.metadata_json,
                "native_options_json": content.native_options_json,
                "digest": content.digest,
                "members": [
                    {
                        "path": member.path,
                        "data": base64.b64encode(member.data).decode("ascii"),
                        "executable": member.executable,
                        "text": member.text,
                    }
                    for member in content.members
                ],
            },
            "origin": asdict(item.origin),
            "provenance": asdict(item.provenance),
            "identity": item.identity,
            "replacements": [asdict(value) for value in item.replacements],
        }
    payload: dict[str, object] = {"version": version, "owner": asdict(inputs.owner), **result}
    decode_inputs(payload)
    return payload


def decode_inputs(payload: object) -> tuple[int, ArtifactGroup]:
    """Return the validated capture version and inputs from persisted JSON.

    Errors intentionally omit Pydantic details because rejected inputs may contain
    source credentials or artifact bodies. The caller supplies owning-state context.
    """
    try:
        _bound_payload(payload)
        envelope = (
            _EnvelopeV4.model_validate(payload)
            if isinstance(payload, dict) and payload.get("version") in (4, 5)
            else _Envelope.model_validate(payload)
        )
        owner = ArtifactOwner(**envelope.owner.model_dump())
        result: dict[str, dict[str, ArtifactInput]] = {kind.map_name: {} for kind in ArtifactType}
        total_bytes = 0
        total_members = 0
        for artifact_type, entries in envelope.type_maps():
            ordered = sorted(entries.items(), key=lambda entry: entry[1].ordinal)
            if [record.ordinal for _, record in ordered] != list(range(len(ordered))):
                raise SourceRefError("persisted artifact map order is invalid")
            for name, record in ordered:
                members: list[ArtifactMember] = []
                for row in record.content.members:
                    if total_bytes + len(row.data) * 3 // 4 > _LIMITS.total_bytes + 2:
                        raise SourceRefError("persisted artifacts exceed their total content limit")
                    data = base64.b64decode(row.data, validate=True)
                    if len(data) > _LIMITS.member_bytes:
                        raise SourceRefError("persisted artifact exceeds its member size limit")
                    if row.text and normalize_text(data).encode() != data:
                        raise SourceRefError("persisted artifact text is not normalized")
                    members.append(ArtifactMember(row.path, data, row.executable, row.text))
                    total_bytes += len(data)
                    total_members += 1
                validate_member_set([member.path for member in members], depth=_LIMITS.depth)
                content_row = record.content
                if envelope.version < 4 and len(content_row.metadata_json) > 65536:
                    raise SourceRefError("persisted artifact metadata exceeds its size limit")
                if len(content_row.text.encode()) > _LIMITS.member_bytes:
                    raise SourceRefError("persisted artifact instructions exceed their size limit")
                if normalize_text(content_row.text.encode()) != content_row.text:
                    raise SourceRefError("persisted artifact text is not normalized")
                if not members:
                    total_bytes += len(
                        (content_row.metadata_json if content_row.type == "mcp-server" else content_row.text).encode()
                    )
                    total_members += 1
                if total_bytes > _LIMITS.total_bytes or total_members > _LIMITS.members:
                    raise SourceRefError("persisted artifacts exceed their total content limit")
                for value in (content_row.metadata_json, content_row.native_options_json):
                    _validate_metadata(value)
                content = ArtifactContent(
                    ArtifactType(content_row.type),
                    content_row.name,
                    content_row.description,
                    content_row.text,
                    tuple(members),
                    content_row.metadata_json,
                    content_row.native_options_json,
                )
                origin = ArtifactOrigin(**record.origin.model_dump())
                provenance = ArtifactProvenance(**record.provenance.model_dump())
                validate_provenance(provenance)
                if content.type == ArtifactType.MCP_SERVER:
                    if envelope.version < 4:
                        raise SourceRefError("MCP artifacts require capture version 4")
                    if "plugin" in content.metadata:
                        from agentworks.artifacts.plugin_mcp import content_from_plugin

                        if envelope.version < 5:
                            raise SourceRefError("packaged plugin MCP requires capture version 5")
                        expected = content_from_plugin(origin.entry, content.metadata, content.members)
                    else:
                        expected = content_from_definition(origin.entry, parse_definition(content.metadata))
                elif content.members:
                    expected = content_from_members(
                        content.type,
                        origin.entry,
                        content.members,
                        provenance.selected_path or provenance.source,
                        version=envelope.version,
                    )
                elif content.type in (ArtifactType.HINT, ArtifactType.RULE) and content.text.strip():
                    expected = (
                        rule_content(origin.entry, content.text, content.metadata)
                        if content.type == ArtifactType.RULE and envelope.version >= 3
                        else ArtifactContent(content.type, origin.entry, text=content.text)
                    )
                else:
                    raise SourceRefError("persisted artifact is missing its entrypoint")
                if expected != content:
                    raise SourceRefError("persisted artifact metadata does not match its entrypoint")
                if content.type != ArtifactType.MCP_SERVER and bool(content.members) != (provenance.source != "inline"):
                    raise SourceRefError("persisted artifact source does not match its content")
                replacements = tuple(
                    ArtifactReplacement(
                        ArtifactOrigin(**value.origin.model_dump()),
                        ArtifactProvenance(**value.provenance.model_dump()),
                        value.digest,
                    )
                    for value in record.replacements
                )
                for previous in replacements:
                    validate_provenance(previous.provenance)
                    if previous.origin.owner != owner or previous.origin.entry != name:
                        raise SourceRefError("persisted replacement does not match its artifact owner and name")
                if content.type != artifact_type or content.name != name:
                    raise SourceRefError("persisted artifact does not match its containing type map and key")
                item = ArtifactInput(content, provenance, origin, replacements)
                if item.identity != record.identity or content.digest != content_row.digest:
                    raise SourceRefError("persisted artifact identity does not match its content")
                result[artifact_type.map_name][name] = item
        return envelope.version, ArtifactGroup(owner, **result)
    except (ValidationError, ValueError, TypeError, binascii.Error, UnicodeError, RecursionError):
        raise SourceRefError("invalid or unsupported persisted artifact capture") from None


def _validate_metadata(text: str) -> None:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise SourceRefError("persisted artifact metadata must be an object")
    if json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) != text:
        raise SourceRefError("persisted artifact metadata is not canonical JSON")
    pending: list[tuple[object, int]] = [(value, 0)]
    while pending:
        current, depth = pending.pop()
        if depth > 32:
            raise SourceRefError("persisted artifact metadata exceeds its depth limit")
        if isinstance(current, dict):
            pending.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            pending.extend((child, depth + 1) for child in current)


def _bound_payload(payload: object) -> None:
    pending: list[tuple[object, int]] = [(payload, 0)]
    size = 0
    nodes = 0
    while pending:
        value, depth = pending.pop()
        nodes += 1
        if depth > 16 or nodes > _LIMITS.members * 64:
            raise SourceRefError("persisted artifact capture exceeds its structural limit")
        if isinstance(value, str):
            size += len(value)
        elif isinstance(value, dict):
            if len(value) > _LIMITS.members:
                raise SourceRefError("persisted artifact object exceeds its size limit")
            pending.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, list):
            if len(value) > _LIMITS.members:
                raise SourceRefError("persisted artifact list exceeds its size limit")
            pending.extend((child, depth + 1) for child in value)
        # JSON carries base64 members plus their extracted logical instruction text.
        if size > _LIMITS.total_bytes * 3:
            raise SourceRefError("persisted artifact capture exceeds its encoded size limit")
