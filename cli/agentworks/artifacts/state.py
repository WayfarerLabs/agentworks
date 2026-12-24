"""Core-owned captures in the existing instance-state store."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from pydantic import ValidationError

from agentworks.artifacts.bundle import resolve_bundle
from agentworks.artifacts.capture import capture_artifacts
from agentworks.artifacts.codec import bound_payload, decode_inputs, encode_inputs, inputs_version
from agentworks.artifacts.collection_evidence import CollectionEvidence
from agentworks.artifacts.model import ArtifactComponent, ArtifactGroup, ArtifactOrigin, ArtifactType
from agentworks.db import AppliedStateKey, AppliedStateSlice, Database, VersionedPayload
from agentworks.errors import StateError
from agentworks.sources import SourceRefError

if TYPE_CHECKING:
    from agentworks.artifacts.bundle import ArtifactBundle
    from agentworks.artifacts.declarations import ArtifactsConfig
    from agentworks.db.instance_state import InstanceKind, JsonObject
    from agentworks.package_sources import PackageCapture
    from agentworks.resources.registry import Registry

_COMPONENTS: dict[InstanceKind, tuple[ArtifactComponent, ...]] = {
    "vm": ("vm", "admin"),
    "agent": ("agent",),
    "workspace": ("workspace",),
    "session": ("session",),
}


class UnsupportedArtifactCaptureVersionError(StateError):
    """This release cannot interpret the stored artifact capture domain payload."""


@dataclass(frozen=True)
class CapturedArtifacts:
    """An owning component's declaration fingerprint and immutable source snapshot."""

    declaration: str
    inputs: ArtifactGroup
    codec_version: int = 4
    collections: tuple[CollectionEvidence, ...] = ()


def _validate_owner(capture: CapturedArtifacts, kind: InstanceKind, name: str, component: ArtifactComponent) -> None:
    if component not in _COMPONENTS[kind] or re.fullmatch(r"[0-9a-f]{64}", capture.declaration) is None:
        raise ValueError
    if (capture.inputs.owner.component, capture.inputs.owner.resource_kind, capture.inputs.owner.resource_name) != (
        component,
        kind,
        name,
    ):
        raise ValueError
    if any(
        (item.origin.component, item.origin.resource_kind, item.origin.resource_name) != (component, kind, name)
        for item in capture.inputs.items()
    ):
        raise ValueError


def declaration_digest(registry: Registry, config: ArtifactsConfig) -> str:
    """Fingerprint effective declarations without opening their sources."""
    payload = []
    for name in config.bundles or ():
        bundle = resolve_bundle(registry, name).value
        maps: dict[str, object] = {
            kind.map_name: {key: spec.model_dump(mode="json") for key, spec in entries.items()}
            for kind, entries in bundle.type_maps()
            if kind != ArtifactType.MCP_SERVER or entries
        }
        if bundle.source is not None:
            maps["source"] = bundle.source.model_dump(mode="json")
        payload.append((name, maps))
    if config.declare:
        payload.append(
            (
                "",
                {
                    kind.map_name: {key: spec.model_dump(mode="json") for key, spec in entries.items()}
                    for kind, entries in config.declare.type_maps()
                },
            )
        )
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def capture_owner(
    registry: Registry,
    kind: InstanceKind,
    name: str,
    component: ArtifactComponent,
    config: ArtifactsConfig,
    *,
    operation: PackageCapture | None = None,
) -> CapturedArtifacts:
    """Acquire and validate persistence before buffered captures can cause native effects."""
    bundles = []
    for bundle_name in config.bundles or ():
        bundle: ArtifactBundle = resolve_bundle(registry, bundle_name).value
        bundles.append((bundle_name, bundle))
    collections: list[CollectionEvidence] = []
    try:
        inputs = capture_artifacts(
            bundles,
            ArtifactOrigin(component, kind, name),
            declare=config.declare,
            operation=operation,
            evidence=collections,
        )
        encode_inputs(inputs)
    except SourceRefError as error:
        raise StateError(str(error), entity_kind=kind, entity_name=name) from None
    return CapturedArtifacts(declaration_digest(registry, config), inputs, inputs_version(inputs), tuple(collections))


def encode_captures(captures: dict[ArtifactComponent, CapturedArtifacts]) -> VersionedPayload:
    version = max((snapshot.codec_version for snapshot in captures.values()), default=4)
    has_collections = version >= 5 or any(snapshot.collections for snapshot in captures.values())
    payload = VersionedPayload(
        5 if has_collections else max((snapshot.codec_version for snapshot in captures.values()), default=4),
        cast(
            "JsonObject",
            {
                "components": {
                    component: {
                        "declaration": snapshot.declaration,
                        "content": encode_inputs(snapshot.inputs, version=snapshot.codec_version),
                        **(
                            {"collections": [item.model_dump(mode="json") for item in snapshot.collections]}
                            if has_collections
                            else {}
                        ),
                    }
                    for component, snapshot in captures.items()
                }
            },
        ),
    )

    bound_payload(payload.value)
    for capture in captures.values():
        if (
            len(capture.collections) > 4096
            or sum(len(item.discovered) + len(item.imported) for item in capture.collections) > 4096
            or len({item.bundle for item in capture.collections}) != len(capture.collections)
        ):
            raise SourceRefError("artifact capture exceeds its collection evidence limit")
        try:
            for collection in capture.collections:
                CollectionEvidence.model_validate_json(collection.model_dump_json())
        except ValidationError:
            raise SourceRefError("artifact capture has invalid collection evidence") from None
    return payload


def decode_captures(record: AppliedStateSlice) -> dict[ArtifactComponent, CapturedArtifacts]:
    """Validate persisted input content and its actual owner without echoing values."""
    if record.key is not AppliedStateKey.ARTIFACT_INPUTS:
        raise TypeError("artifact capture requires its matching applied slice")
    if record.payload.payload_version not in (2, 3, 4, 5):
        raise UnsupportedArtifactCaptureVersionError(
            "artifact captures require a different Agentworks version",
            hint="Use an Agentworks version that supports this capture. Stored data and file ownership were retained.",
        )
    try:
        payload = record.payload.value
        bound_payload(payload)
        components = payload["components"]
        if set(payload) != {"components"} or not isinstance(components, dict):
            raise ValueError
        result: dict[ArtifactComponent, CapturedArtifacts] = {}
        for component, value in components.items():
            if component not in _COMPONENTS[record.instance_kind] or not isinstance(value, dict):
                raise ValueError
            expected_keys = (
                {"declaration", "content", "collections"}
                if record.payload.payload_version == 5
                else {"declaration", "content"}
            )
            if set(value) != expected_keys:
                raise ValueError
            declaration = value["declaration"]
            if not isinstance(declaration, str):
                raise ValueError
            version, inputs = decode_inputs(value["content"])
            collection_rows = value.get("collections", [])
            if not isinstance(collection_rows, list) or len(collection_rows) > 4096:
                raise ValueError
            collections = tuple(CollectionEvidence.model_validate_json(json.dumps(row)) for row in collection_rows)
            if (
                len({item.bundle for item in collections}) != len(collections)
                or sum(len(item.discovered) + len(item.imported) for item in collections) > 4096
            ):
                raise ValueError
            snapshot = CapturedArtifacts(declaration, inputs, version, collections)
            _validate_owner(snapshot, record.instance_kind, record.instance_name, component)
            result[component] = snapshot
        return result
    except (KeyError, TypeError, ValueError, SourceRefError, ValidationError, RecursionError):
        raise StateError(
            "stored artifact capture is malformed",
            hint=(
                "Normal setup cannot safely replace this malformed saved capture. Restore a known-good state "
                "backup or repair the capture explicitly; native file ownership records were retained."
            ),
        ) from None


def read_captures(db: Database, kind: InstanceKind, name: str) -> dict[ArtifactComponent, CapturedArtifacts]:
    for record in db.instance_state.get_applied_slices(kind, name):
        if record.key is AppliedStateKey.ARTIFACT_INPUTS:
            return decode_captures(record)
    return {}


def write_capture(
    db: Database,
    kind: InstanceKind,
    name: str,
    component: ArtifactComponent,
    capture: CapturedArtifacts,
    *,
    operation: str,
) -> None:
    """Validate direct writer inputs before replacing any previously readable capture."""
    try:
        _validate_owner(capture, kind, name, component)
    except ValueError:
        raise StateError(
            "artifact capture does not match its owner declaration", entity_kind=kind, entity_name=name
        ) from None
    captures = read_captures(db, kind, name)
    captures[component] = capture
    try:
        payload = encode_captures(captures)
    except SourceRefError:
        raise StateError("artifact capture cannot be persisted", entity_kind=kind, entity_name=name) from None
    db.instance_state.replace_applied_slices(kind, name, operation, {AppliedStateKey.ARTIFACT_INPUTS: payload})


def canonicalize_captures(record: AppliedStateSlice) -> VersionedPayload:
    if record.payload.payload_version not in (2, 3, 4, 5):
        return record.payload
    return encode_captures(decode_captures(record))
