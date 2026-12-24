"""Discover canonical artifacts from bounded immutable directory captures."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

import json5

from agentworks.artifacts.capture import _content, normalize_text, validate_provenance
from agentworks.artifacts.collection_evidence import CollectionEvidence, CollectionMember
from agentworks.artifacts.mcp import content_from_definition, parse_definition
from agentworks.artifacts.model import ArtifactContent, ArtifactProvenance, ArtifactType
from agentworks.artifacts.names import is_artifact_name
from agentworks.artifacts.source_selector import DirectorySource
from agentworks.sources import SourceRefError

if TYPE_CHECKING:
    from collections.abc import Iterator

    from agentworks.artifacts.bundle import ArtifactBundle
    from agentworks.package_sources import CapturedPackage, DirectoryMetadata, PackageCapture, PackageMember


@dataclass(frozen=True)
class DiscoveredArtifact:
    content: ArtifactContent
    provenance: ArtifactProvenance


def provenance(package: CapturedPackage | DirectoryMetadata) -> ArtifactProvenance:
    result = ArtifactProvenance(package.source, package.requested_ref, package.selected_path, package.commit)
    validate_provenance(result)
    return result


def _slice(
    package: CapturedPackage, path: str, members: tuple[PackageMember, ...], *, directory: bool
) -> CapturedPackage:
    if package.commit:
        selected = f"{package.selected_path}/{path}" if package.selected_path else path
        return replace(package, selected_path=selected, members=members, is_directory=directory)
    return replace(package, source=str(Path(package.source) / path), members=members, is_directory=directory)


def _entries(kind: ArtifactType, package: CapturedPackage, operation: PackageCapture) -> Iterator[DiscoveredArtifact]:
    if not package.is_directory:
        raise SourceRefError("an artifact type collection must select a directory")
    if kind == ArtifactType.MCP_SERVER:
        raise ValueError("MCP collections select their fixed document locations")
    if kind == ArtifactType.SKILL:
        names = sorted(
            {
                member.path.split("/")[0]
                for member in package.members
                if member.path.count("/") == 1 and member.path.endswith("/SKILL.md")
            }
        )
        for name in names:
            if not is_artifact_name(name):
                raise SourceRefError("discovered skill has an invalid artifact name")
            operation.account_entry()
            members = tuple(
                replace(member, path=member.path[len(name) + 1 :])
                for member in package.members
                if member.path.startswith(name + "/")
            )
            selected = _slice(package, name, members, directory=True)
            yield DiscoveredArtifact(_content(kind, name, selected, ()), provenance(selected))
        return
    suffix = ".txt" if kind == ArtifactType.HINT else ".md"
    for member in package.members:
        if "/" in member.path or member.path == "README.md" or not member.path.endswith(suffix):
            continue
        name = member.path[: -len(suffix)]
        if not is_artifact_name(name):
            raise SourceRefError("discovered artifact has an invalid name")
        operation.account_entry()
        selected = _slice(package, member.path, (member,), directory=False)
        yield DiscoveredArtifact(_content(kind, name, selected, ()), provenance(selected))


def _mcp_entries(package: CapturedPackage, operation: PackageCapture) -> Iterator[DiscoveredArtifact]:
    if package.is_directory or len(package.members) != 1:
        raise SourceRefError("an MCP collection document must be a regular file")
    try:
        value = json5.loads(normalize_text(package.members[0].data), allow_duplicate_keys=False)
    except (ValueError, RecursionError):
        raise SourceRefError("MCP collection requires valid JSON or JSONC") from None
    if (
        not isinstance(value, dict)
        or set(value) - {"mcpServers", "$schema"}
        or not isinstance(value.get("mcpServers"), dict)
        or ("$schema" in value and not isinstance(value["$schema"], str))
    ):
        raise SourceRefError("MCP collection requires mcpServers and optional string $schema")
    for name, definition in sorted(value["mcpServers"].items()):
        if not isinstance(name, str) or not is_artifact_name(name):
            raise SourceRefError("discovered MCP server has an invalid artifact name")
        operation.account_entry()
        yield DiscoveredArtifact(content_from_definition(name, parse_definition(definition)), provenance(package))


def discover_directory(
    selector: DirectorySource, operation: PackageCapture
) -> tuple[tuple[DiscoveredArtifact, ...], ArtifactProvenance]:
    root = operation.directory_children(selector.location)
    types = (selector.selected_type,) if selector.selected_type is not None else tuple(ArtifactType)
    result: list[DiscoveredArtifact] = []
    for kind in types:
        if kind == ArtifactType.MCP_SERVER:
            candidates = [
                operation.capture_child(selector.location, name, root.children) for name in ("mcp.json", "mcp.jsonc")
            ]
            selected = [package for package in candidates if package is not None]
            if len(selected) > 1:
                raise SourceRefError("an MCP collection cannot contain both mcp.json and mcp.jsonc")
            if selected:
                result.extend(_mcp_entries(selected[0], operation))
            continue
        package: CapturedPackage | None
        if selector.selected_type is not None:
            package = operation.capture(selector.location)
        else:
            package = operation.capture_child(selector.location, kind.map_name, root.children)
        if package is not None:
            result.extend(_entries(kind, package, operation))
    return tuple(result), provenance(root)


def capture_collection(
    bundle_name: str, bundle: ArtifactBundle, operation: PackageCapture
) -> tuple[tuple[DiscoveredArtifact, ...], CollectionEvidence]:
    selector = bundle.source
    assert selector is not None
    if isinstance(selector, DirectorySource):
        entries, collection = discover_directory(selector, operation)
        return entries, CollectionEvidence(
            bundle=bundle_name,
            selector=selector,
            collection=collection,
            discovered=tuple(
                CollectionMember(type=item.content.type.value, name=item.content.name) for item in entries
            ),
        )
    if selector.format == "definition":
        from agentworks.artifacts.definition_import import import_definition

        return import_definition(bundle_name, selector, operation)
    from agentworks.artifacts.plugin_import import import_plugin

    return import_plugin(bundle_name, selector, operation)
