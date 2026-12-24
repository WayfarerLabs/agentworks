"""Normalize declared artifact packages into immutable pipeline inputs."""

from __future__ import annotations

import fnmatch
import json
import re
from contextlib import nullcontext
from dataclasses import replace
from itertools import chain
from pathlib import PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.artifacts.declarations import HintArtifactSpec, MCPServerArtifactSpec, RuleArtifactSpec
from agentworks.artifacts.frontmatter import parse_metadata
from agentworks.artifacts.mcp import content_from_definition, content_from_source
from agentworks.artifacts.model import (
    ArtifactContent,
    ArtifactGroup,
    ArtifactInput,
    ArtifactMember,
    ArtifactOrigin,
    ArtifactProvenance,
    ArtifactReplacement,
    ArtifactType,
)
from agentworks.artifacts.names import is_artifact_name
from agentworks.package_sources import (
    CaptureLimits,
    PackageCapture,
    validate_artifact_source,
)
from agentworks.sources import SourceRefError

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from agentworks.artifacts.bundle import ArtifactBundle
    from agentworks.artifacts.collection_evidence import CollectionEvidence
    from agentworks.artifacts.declarations import ArtifactDefinitions
    from agentworks.package_sources import CapturedPackage

_TEXT_SUFFIXES = frozenset(
    {
        ".md",
        ".txt",
        ".py",
        ".sh",
        ".bash",
        ".zsh",
        ".ps1",
        ".js",
        ".mjs",
        ".cjs",
        ".ts",
        ".json",
        ".jsonc",
        ".yaml",
        ".yml",
        ".toml",
    }
)


def capture_artifacts(
    bundles: Sequence[tuple[str, ArtifactBundle]],
    origin: ArtifactOrigin,
    *,
    declare: ArtifactDefinitions | None = None,
    limits: CaptureLimits | None = None,
    operation: PackageCapture | None = None,
    evidence: list[CollectionEvidence] | None = None,
) -> ArtifactGroup:
    """Capture selected bundles in order, then the owner's direct declarations.

    Source errors omit source strings and content. The declaration and entry address
    identify the declaration to repair without repeating possibly secret input.
    No previous snapshot can substitute for a failed operation.
    A borrowed operation shares revision resolution and bounds across components;
    its caller owns cleanup and its configured limits remain authoritative.
    """
    if operation is not None and limits is not None:
        raise ValueError("a borrowed capture operation already defines its limits")
    result: dict[str, dict[str, ArtifactInput]] = {kind.map_name: {} for kind in ArtifactType}
    changed: list[tuple[str, str, str]] = []
    with nullcontext(operation) if operation is not None else PackageCapture(limits or CaptureLimits()) as active:
        declarations = chain(bundles, (("", declare),) if declare is not None else ())
        for bundle_name, declaration in declarations:
            try:
                from agentworks.artifacts.bundle import ArtifactBundle
                from agentworks.artifacts.collections import capture_collection

                prepared: list[tuple[ArtifactContent, ArtifactProvenance]] = []
                if isinstance(declaration, ArtifactBundle) and declaration.source is not None:
                    discovered, record = capture_collection(bundle_name, declaration, active)
                    prepared.extend((item.content, item.provenance) for item in discovered)
                    if evidence is not None:
                        evidence.append(record)
                prepared.extend(capture_explicit(declaration, active))
                for content, provenance in prepared:
                    artifact_type, entry = content.type, content.name
                    selected = result[artifact_type.map_name]
                    previous = selected.get(entry)
                    replacements: tuple[ArtifactReplacement, ...] = ()
                    if previous is not None:
                        replacements = (
                            *previous.replacements,
                            ArtifactReplacement(previous.origin, previous.provenance, previous.content.digest),
                        )
                        if previous.content.digest != content.digest:
                            changed.append((artifact_type.value, entry, bundle_name))
                    selected[entry] = ArtifactInput(
                        content, provenance, replace(origin, bundle=bundle_name, entry=entry), replacements
                    )
            except SourceRefError as error:
                label = replace(origin, bundle=bundle_name).declaration_label
                raise SourceRefError(
                    f"artifacts in {label} for {origin.component} {origin.resource_name}: {error}"
                ) from None
    for artifact_type_name, entry, bundle_name in changed:
        label = replace(origin, bundle=bundle_name).declaration_label
        output.warn(
            f"Artifact {artifact_type_name} '{entry}' for {origin.component} {origin.resource_name} "
            f"was replaced by {label}."
        )
    return ArtifactGroup(origin.owner, **result)


def capture_explicit(
    declaration: ArtifactDefinitions,
    active: PackageCapture,
) -> Iterator[tuple[ArtifactContent, ArtifactProvenance]]:
    """Normalize explicit entries using the same operation as collection expansion."""
    for artifact_type, entries in declaration.type_maps():
        for entry, spec in entries.items():
            active.account_entry()
            source = spec.source
            if isinstance(spec, MCPServerArtifactSpec) and spec.definition is not None:
                content = content_from_definition(entry, spec.definition)
                active.account(len(content.metadata_json.encode("utf-8")))
                provenance = ArtifactProvenance()
            elif source is None:
                assert isinstance(spec, (HintArtifactSpec, RuleArtifactSpec))
                assert spec.text is not None
                encoded = spec.text.encode("utf-8")
                active.account(len(encoded))
                content = text_content(artifact_type, entry, normalize_text(encoded))
                provenance = ArtifactProvenance()
            else:
                package = active.capture(source)
                if isinstance(spec, MCPServerArtifactSpec):
                    if package.is_directory or len(package.members) != 1:
                        raise SourceRefError("an MCP source must select one JSON/JSONC file")
                    content = content_from_source(entry, normalize_text(package.members[0].data))
                    active.check()
                    if len(content.metadata_json.encode("utf-8")) > active.limits.member_bytes:
                        raise SourceRefError("normalized MCP definition exceeds its member size limit")
                else:
                    content = _content(artifact_type, entry, package, spec.preserve_bytes)
                provenance = ArtifactProvenance(
                    package.source, package.requested_ref, package.selected_path, package.commit
                )
            validate_provenance(provenance)
            yield content, provenance


def normalize_text(data: bytes) -> str:
    """Validate source or persisted designated text before computing identity."""
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise SourceRefError("artifact text must be UTF-8") from None
    if "\0" in text:
        raise SourceRefError("artifact text cannot contain NUL")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _content(
    artifact_type: ArtifactType, entry: str, package: CapturedPackage, preserve_bytes: Sequence[str]
) -> ArtifactContent:
    if artifact_type == ArtifactType.SKILL and any(
        fnmatch.fnmatchcase("SKILL.md", pattern) for pattern in preserve_bytes
    ):
        raise SourceRefError("preserve_bytes cannot disable SKILL.md normalization")
    required_text = artifact_type != ArtifactType.SKILL
    members = tuple(
        ArtifactMember(
            member.path,
            normalize_text(member.data).encode("utf-8")
            if required_text or _is_text(member.path, preserve_bytes)
            else member.data,
            member.executable,
            required_text or _is_text(member.path, preserve_bytes),
        )
        for member in package.members
    )
    return content_from_members(artifact_type, entry, members, package.selected_path or package.source)


def content_from_members(
    artifact_type: ArtifactType,
    entry: str,
    members: tuple[ArtifactMember, ...],
    selected_path: str,
    *,
    version: int = 3,
) -> ArtifactContent:
    """Parse source or persisted members; the version selects the capture interpretation."""
    for member in members:
        required_text = artifact_type != ArtifactType.SKILL or member.path == "SKILL.md"
        if required_text and (not member.text or normalize_text(member.data).encode() != member.data):
            raise SourceRefError("artifact entrypoint must contain normalized text")
    if artifact_type in (ArtifactType.HINT, ArtifactType.RULE):
        if len(members) != 1:
            raise SourceRefError("hints and rules require exactly one text file")
        return text_content(artifact_type, entry, normalize_text(members[0].data), members, version=version)
    if artifact_type == ArtifactType.SKILL:
        entrypoints = [member for member in members if member.path == "SKILL.md"]
        if len(entrypoints) != 1:
            raise SourceRefError("a skill source must select the package containing SKILL.md")
        metadata, body = _frontmatter(normalize_text(entrypoints[0].data))
        name, description = _identity(metadata)
        if name != entry:
            raise SourceRefError("skill name must match its artifact map key")
        selected_name = PurePosixPath(selected_path.replace("\\", "/")).name
        if selected_name != name:
            raise SourceRefError("skill name must match its selected package directory")
        _skill_metadata(metadata)
        return ArtifactContent(artifact_type, name, description, body, members, _json(metadata))
    if len(members) != 1:
        raise SourceRefError("an agent source must select one persona Markdown file")
    metadata, body = _frontmatter(normalize_text(members[0].data), unique_keys=version >= 3)
    if version >= 3 and metadata.keys() - {"name", "description", "native_options"}:
        raise SourceRefError(
            "agent frontmatter accepts only name, description and native_options; "
            "put supported integration-specific options under native_options"
        )
    name, description = _identity(metadata)
    if name != entry:
        raise SourceRefError("agent name must match its artifact map key")
    options = metadata.pop("native_options", {})
    if not isinstance(options, dict) or any(not isinstance(value, dict) for value in options.values()):
        raise SourceRefError("agent native_options must map integrations to option objects")
    _reject_execution_options(metadata)
    _reject_execution_options(options)
    return ArtifactContent(artifact_type, name, description, body, members, _json(metadata), _json(options))


def text_content(
    artifact_type: ArtifactType,
    name: str,
    text: str,
    members: tuple[ArtifactMember, ...] = (),
    *,
    version: int = 3,
) -> ArtifactContent:
    """Parse inline or file guidance identically without interpreting hints as metadata."""
    if not text.strip():
        raise SourceRefError("artifact instructions cannot be empty")
    if artifact_type == ArtifactType.RULE and version >= 3:
        metadata, body = _frontmatter(text, unique_keys=True) if text.splitlines()[0].strip() == "---" else ({}, text)
        return rule_content(name, body, metadata, members)
    return ArtifactContent(artifact_type, name, text=text, members=members)


def rule_content(
    name: str, body: str, metadata: dict[str, object], members: tuple[ArtifactMember, ...] = ()
) -> ArtifactContent:
    """Validate rule metadata from authored frontmatter or a persisted inline record."""
    if metadata.keys() - {"description"}:
        raise SourceRefError("rule frontmatter accepts only description")
    description = metadata.get("description", "")
    if (
        not isinstance(description, str)
        or ("description" in metadata and not description.strip())
        or len(description) > 1024
    ):
        raise SourceRefError("rule description must contain between 1 and 1024 characters")
    if not body.strip():
        raise SourceRefError("artifact instructions cannot be empty")
    return ArtifactContent(ArtifactType.RULE, name, description, body, members, _json(metadata))


def validate_provenance(provenance: ArtifactProvenance) -> None:
    """Validate source provenance crossing the persisted-state boundary.

    Reuse source-reference parsing without resolving paths or contacting a source.
    Local capture records absolute workstation paths; Git capture separates its
    credential-free repository, selection, requested ref and resolved commit.
    """
    source = provenance.source
    if any(
        not value.isprintable()
        for value in (source, provenance.selected_path, provenance.requested_ref, provenance.commit)
        if value
    ):
        raise SourceRefError("artifact provenance must contain printable values")
    if source.startswith(("https://", "git@")):
        reference = "git::" + source
        if provenance.selected_path:
            reference += "//" + provenance.selected_path
        if provenance.requested_ref:
            reference += "?ref=" + provenance.requested_ref
        parsed = validate_artifact_source(reference)
        if (
            parsed.path != source
            or parsed.subpath != provenance.selected_path
            or parsed.ref != provenance.requested_ref
            or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", provenance.commit)
        ):
            raise SourceRefError("artifact Git provenance is inconsistent")
    elif provenance.selected_path or provenance.requested_ref or provenance.commit:
        raise SourceRefError("local and inline artifact provenance cannot contain Git fields")
    elif source != "inline" and not (PurePosixPath(source).is_absolute() or PureWindowsPath(source).is_absolute()):
        raise SourceRefError("local artifact provenance requires an absolute workstation path")


def _is_text(path: str, preserve_bytes: Sequence[str]) -> bool:
    if path == "SKILL.md":
        return True
    return PurePosixPath(path).suffix.lower() in _TEXT_SUFFIXES and not any(
        fnmatch.fnmatchcase(path, pattern) for pattern in preserve_bytes
    )


def _frontmatter(text: str, *, unique_keys: bool = False) -> tuple[dict[str, object], str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise SourceRefError("artifact entrypoint requires YAML frontmatter")
    end = next((index for index, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
    if end is None:
        raise SourceRefError("artifact frontmatter is not terminated")
    header = "".join(lines[1:end])
    metadata = parse_metadata(header, unique_keys=unique_keys)
    _json(metadata)
    body = "".join(lines[end + 1 :])
    if not body.strip():
        raise SourceRefError("artifact instructions cannot be empty")
    return metadata, body


def _identity(metadata: dict[str, object]) -> tuple[str, str]:
    name = metadata.get("name")
    description = metadata.get("description")
    if not is_artifact_name(name):
        raise SourceRefError("artifact name must use at most 64 lowercase letters, digits and single hyphens")
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        raise SourceRefError("artifact description must contain between 1 and 1024 characters")
    return name, description


def _skill_metadata(metadata: dict[str, object]) -> None:
    for field in ("license", "compatibility", "allowed-tools"):
        if field in metadata and not isinstance(metadata[field], str):
            raise SourceRefError("standard skill text metadata must be strings")
    compatibility = metadata.get("compatibility", "")
    if isinstance(compatibility, str) and len(compatibility) > 500:
        raise SourceRefError("skill compatibility metadata exceeds 500 characters")
    extra = metadata.get("metadata", {})
    if not isinstance(extra, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in extra.items()
    ):
        raise SourceRefError("standard skill metadata must map strings to strings")
    _reject_execution_options(metadata)


def _reject_execution_options(value: object) -> None:
    if isinstance(value, dict):
        if any(key in value for key in ("hooks", "mcpServers", "mcp_servers")):
            raise SourceRefError("hooks and embedded MCP configuration are not supported in skill or persona metadata")
        for child in value.values():
            _reject_execution_options(child)
    elif isinstance(value, list):
        for child in value:
            _reject_execution_options(child)


def _json(value: object) -> str:
    try:
        result = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
        if len(result) > 65536:
            raise SourceRefError("artifact metadata exceeds its encoded size limit")
        return result
    except (TypeError, ValueError, RecursionError):
        raise SourceRefError("artifact metadata must contain finite JSON values") from None
