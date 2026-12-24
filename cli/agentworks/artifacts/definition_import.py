"""Read one guarded bundle document and bind references to its captured source."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

import yaml
from pydantic import ValidationError
from yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent, DocumentStartEvent

from agentworks.artifacts.bundle import ArtifactBundle
from agentworks.artifacts.capture import capture_explicit, normalize_text
from agentworks.artifacts.collection_evidence import CollectionEvidence, CollectionMember
from agentworks.artifacts.collections import DiscoveredArtifact, capture_collection, provenance
from agentworks.artifacts.source_projection import project_definitions, relative_source
from agentworks.errors import ConfigError
from agentworks.manifests.decode import decode_document
from agentworks.manifests.envelope import validate_envelope
from agentworks.source_location import synthesized
from agentworks.sources import SourceRefError

if TYPE_CHECKING:
    from yaml.nodes import MappingNode

    from agentworks.artifacts.source_selector import DefinitionSource
    from agentworks.package_sources import PackageCapture


class _UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node: MappingNode, deep: bool = False) -> dict[object, object]:
        result: dict[object, object] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise SourceRefError("imported bundle mapping keys must be unique strings")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def _parse(text: str, operation: PackageCapture) -> ArtifactBundle:
    """Guard untrusted YAML before building values; never echo its parser errors."""
    try:
        depth = documents = 0
        for nodes, event in enumerate(yaml.parse(text), 1):
            operation.check()
            if isinstance(event, AliasEvent) or getattr(event, "anchor", None) is not None:
                raise SourceRefError("imported bundle YAML cannot contain aliases or anchors")
            if isinstance(event, CollectionStartEvent):
                depth += 1
            elif isinstance(event, CollectionEndEvent):
                depth -= 1
            elif isinstance(event, DocumentStartEvent):
                documents += 1
            if depth > operation.limits.depth or nodes > operation.limits.members * 16 or documents > 1:
                raise SourceRefError("imported bundle YAML exceeds its structural limit")
        raw: object = yaml.load(text, Loader=_UniqueLoader)
        document = validate_envelope(raw, synthesized())
        if document.kind != "artifact-bundle":
            raise SourceRefError("an imported definition must be one artifact-bundle manifest")
        bundle = decode_document(document, [], [])
        assert isinstance(bundle, ArtifactBundle)
        if bundle.inherits:
            raise SourceRefError("an imported definition cannot inherit registered bundles")
        if bundle.source is not None and bundle.source.format == "definition":
            raise SourceRefError("an imported definition cannot import another definition")
        return bundle
    except (yaml.YAMLError, ConfigError, ValidationError, RecursionError, TypeError, ValueError):
        raise SourceRefError("invalid imported artifact-bundle definition") from None


def import_definition(
    bundle_name: str,
    selector: DefinitionSource,
    operation: PackageCapture,
) -> tuple[tuple[DiscoveredArtifact, ...], CollectionEvidence]:
    package = operation.capture(selector.location)
    if package.is_directory or len(package.members) != 1:
        raise SourceRefError("an imported bundle definition must select one regular file")
    bundle = _parse(normalize_text(package.members[0].data), operation)
    projected = project_definitions(bundle, selector.location)
    if bundle.source is not None:
        projected = projected.model_copy(
            update={
                "source": bundle.source.model_copy(
                    update={
                        "location": relative_source(bundle.source.location, selector.location),
                    }
                )
            }
        )
    entries: tuple[DiscoveredArtifact, ...] = ()
    record: CollectionEvidence | None = None
    if projected.source is not None:
        entries, record = capture_collection(bundle_name, projected, operation)
    explicit = tuple(DiscoveredArtifact(content, source) for content, source in capture_explicit(projected, operation))
    return (*entries, *explicit), CollectionEvidence(
        bundle=bundle_name,
        selector=selector,
        definition=provenance(package),
        definition_digest=hashlib.sha256(package.members[0].data).hexdigest(),
        collection=record.collection if record else None,
        manifest_digest=record.manifest_digest if record else None,
        profile_version=record.profile_version if record else None,
        discovered=record.discovered if record else (),
        imported=tuple(CollectionMember(type=item.content.type.value, name=item.content.name) for item in explicit),
    )
