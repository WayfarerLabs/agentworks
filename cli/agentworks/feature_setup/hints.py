"""Emitted hints as artifact inputs of the owner whose features emitted them."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks.artifacts.capture import text_content
from agentworks.artifacts.codec import encode_inputs
from agentworks.artifacts.model import (
    ArtifactInput,
    ArtifactOrigin,
    ArtifactProvenance,
    ArtifactReplacement,
    ArtifactType,
)
from agentworks.errors import StateError
from agentworks.sources import SourceRefError

if TYPE_CHECKING:
    from agentworks.artifacts.state import CapturedArtifacts
    from agentworks.feature_setup.model import FeatureRecord

PRODUCER_PREFIX = "feature/"
"""What starts the producer of an artifact input a feature emitted, followed by the feature's name."""


def capture_with_emitted_hints(capture: CapturedArtifacts, records: tuple[FeatureRecord, ...]) -> CapturedArtifacts:
    """``capture`` plus the hints ``records`` hold, each with its feature as producer.

    ``records`` are one owner component's, in declaration order, and
    ``capture`` is that component's declared capture. A declared hint of
    the same name wins, and between two features the later one does; the
    winner keeps a replacement record of what it replaced, as a declared
    replacement does. The capture's declaration fingerprint is unchanged:
    it describes what the operator declared. The result is the capture to
    persist and route from, so recorded inputs name nothing it lacks.
    """
    owner = capture.inputs.owner
    hints = dict(capture.inputs.hints)
    declared = frozenset(hints)
    for record in records:
        for name, text in record.emitted_hints.items():
            origin = ArtifactOrigin(
                owner.component,
                owner.resource_kind,
                owner.resource_name,
                producer=f"{PRODUCER_PREFIX}{record.feature}",
                entry=name,
            )
            emitted = ArtifactInput(text_content(ArtifactType.HINT, name, text), ArtifactProvenance(), origin)
            current = hints.get(name)
            if current is None:
                hints[name] = emitted
                continue
            winner, loser = (current, emitted) if name in declared else (emitted, current)
            replaced = ArtifactReplacement(loser.origin, loser.provenance, loser.content.digest)
            hints[name] = replace(winner, replacements=(*current.replacements, replaced))
    if len(hints) == len(capture.inputs.hints) and all(
        hints[name] is item for name, item in capture.inputs.hints.items()
    ):
        return capture
    inputs = replace(capture.inputs, hints=hints)
    try:
        encode_inputs(inputs, version=capture.codec_version)
    except SourceRefError as error:
        raise StateError(
            f"hints emitted by features cannot join the artifact capture: {error}",
            entity_kind=owner.resource_kind,
            entity_name=owner.resource_name,
        ) from None
    return replace(capture, inputs=inputs)
