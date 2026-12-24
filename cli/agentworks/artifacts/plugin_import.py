"""Import portable Agent Plugins skills and MCP without executing package code."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from typing import TYPE_CHECKING, Never

from agentworks import output
from agentworks.artifacts.capture import _is_text, normalize_text
from agentworks.artifacts.collection_evidence import CollectionEvidence, CollectionMember
from agentworks.artifacts.collections import DiscoveredArtifact, _entries, _slice, provenance
from agentworks.artifacts.model import ArtifactMember, ArtifactType
from agentworks.artifacts.names import is_artifact_name
from agentworks.artifacts.plugin_mcp import PLUGIN_VERSIONS, content_from_plugin
from agentworks.sources import SourceRefError

if TYPE_CHECKING:
    from agentworks.artifacts.source_selector import AgentPluginsSource
    from agentworks.package_sources import CapturedPackage, PackageCapture

_SCHEMA_ROOT = "https://agent-plugins.org/schemas/"
_MANIFEST_FIELDS = {
    "$schema",
    "name",
    "displayName",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "privacyPolicyUrl",
    "termsOfServiceUrl",
    "keywords",
    "extensions",
}
_NAMESPACE = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+\Z")


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def _nonfinite(_value: str) -> Never:
    raise ValueError("non-finite JSON constant")


def _json(package: CapturedPackage, operation: PackageCapture) -> dict[str, object]:
    if package.is_directory or len(package.members) != 1:
        raise SourceRefError("a plugin document must select a regular file")
    try:
        value = json.loads(
            normalize_text(package.members[0].data),
            object_pairs_hook=_unique,
            parse_constant=_nonfinite,
        )
        pending = [(value, 0)]
        count = 0
        while pending:
            current, depth = pending.pop()
            count += 1
            operation.check()
            if depth > operation.limits.depth or count > operation.limits.members * 16:
                raise ValueError
            if isinstance(current, dict):
                pending.extend((child, depth + 1) for child in current.values())
            elif isinstance(current, list):
                pending.extend((child, depth + 1) for child in current)
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (ValueError, UnicodeError, RecursionError):
        raise SourceRefError("invalid plugin JSON document") from None


def _extensions(value: object) -> None:
    if not isinstance(value, dict) or any(
        not isinstance(key, str) or not _NAMESPACE.fullmatch(key) or not isinstance(item, dict)
        for key, item in value.items()
    ):
        raise SourceRefError("invalid plugin extension namespaces")


def _manifest(value: dict[str, object]) -> str:
    schema = value.get("$schema")
    versions = {f"{_SCHEMA_ROOT}{version}/plugin.schema.json": version for version in PLUGIN_VERSIONS}
    if not isinstance(schema, str) or schema not in versions:
        raise SourceRefError("unsupported plugin manifest schema")
    name = value.get("name")
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,62}[a-z0-9])?", name)
        or "--" in name
        or ".." in name
    ):
        raise SourceRefError("invalid portable plugin name")
    for field in _MANIFEST_FIELDS - {"name", "$schema", "keywords", "extensions", "author"}:
        if field in value and not isinstance(value[field], str):
            raise SourceRefError("invalid plugin manifest metadata")
    if "keywords" in value and (
        not isinstance(value["keywords"], list) or any(not isinstance(item, str) for item in value["keywords"])
    ):
        raise SourceRefError("invalid plugin keyword metadata")
    if "author" in value:
        author = value["author"]
        if (
            not isinstance(author, dict)
            or set(author) - {"name", "email", "url"}
            or any(not isinstance(item, str) for item in author.values())
        ):
            raise SourceRefError("invalid plugin author metadata")
    if "extensions" in value:
        _extensions(value["extensions"])
    if value.keys() - _MANIFEST_FIELDS:
        output.warn("Ignored unknown portable plugin manifest metadata fields.")
    return versions[schema]


def _package_skills(package: CapturedPackage) -> CapturedPackage | None:
    members = tuple(
        replace(member, path=member.path[len("skills/") :])
        for member in package.members
        if member.path.startswith("skills/")
    )
    if not members:
        return None
    return _slice(package, "skills", members, directory=True)


def import_plugin(
    bundle_name: str,
    selector: AgentPluginsSource,
    operation: PackageCapture,
) -> tuple[tuple[DiscoveredArtifact, ...], CollectionEvidence]:
    root = operation.directory_children(selector.location)
    manifest = operation.capture_child(selector.location, "plugin.json", root.children)
    if manifest is None:
        raise SourceRefError("an Agent Plugins source requires root plugin.json")
    version = _manifest(_json(manifest, operation))
    mcp = operation.capture_child(selector.location, "mcp.json", root.children)
    servers: dict[str, object] = {}
    if mcp is not None:
        document = _json(mcp, operation)
        if (
            set(document) != {"$schema", "mcpServers"}
            or document.get("$schema") != f"{_SCHEMA_ROOT}{version}/mcp.schema.json"
            or not isinstance(document["mcpServers"], dict)
        ):
            raise SourceRefError("invalid or mismatched plugin MCP document")
        servers = document["mcpServers"]
    skill_aliases = [name for name in root.children if name.casefold() == "skills"]
    if skill_aliases and skill_aliases != ["skills"]:
        raise SourceRefError("plugin has a case-ambiguous skills location")
    packaged = any(isinstance(value, dict) and value.get("type") == "stdio" for value in servers.values())
    package = operation.capture(selector.location, exclude_root_git=True) if packaged else None
    if package is not None:
        captured_names = {member.path.split("/", 1)[0] for member in package.members}
        for fixed in ("plugin.json", "mcp.json", "skills"):
            if any(name.casefold() == fixed.casefold() and name != fixed for name in captured_names):
                raise SourceRefError("captured plugin has a case-ambiguous fixed location")
        if any(member.path == "skills" for member in package.members):
            raise SourceRefError("plugin skills location must select a directory")
        captured = {member.path: member.data for member in package.members}
        if captured.get("plugin.json") != manifest.members[0].data or (
            mcp is not None and captured.get("mcp.json") != mcp.members[0].data
        ):
            raise SourceRefError("plugin source changed during capture")
        skills = _package_skills(package)
    else:
        skills = operation.capture_child(selector.location, "skills", root.children)
    result = list(_entries(ArtifactType.SKILL, skills, operation)) if skills is not None else []
    members = (
        tuple(
            ArtifactMember(
                member.path,
                normalize_text(member.data).encode() if _is_text(member.path, ()) else member.data,
                member.executable,
                _is_text(member.path, ()),
            )
            for member in package.members
        )
        if package
        else ()
    )
    for name, value in sorted(servers.items()):
        operation.account_entry()
        if not is_artifact_name(name) or not isinstance(value, dict):
            raise SourceRefError("invalid plugin MCP server name or definition")
        external = dict(value)
        if "extensions" in external:
            _extensions(external.pop("extensions"))
        selected_members = members if external.get("type") == "stdio" else ()
        content = content_from_plugin(name, external, selected_members, version=version)
        assert mcp is not None
        result.append(DiscoveredArtifact(content, provenance(mcp)))
    return tuple(result), CollectionEvidence(
        bundle=bundle_name,
        selector=selector,
        collection=provenance(root),
        manifest_digest=hashlib.sha256(manifest.members[0].data).hexdigest(),
        profile_version=version,
        discovered=tuple(CollectionMember(type=item.content.type.value, name=item.content.name) for item in result),
    )
