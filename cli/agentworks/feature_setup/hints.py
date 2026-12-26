"""Emitted hints as artifact inputs of the owner whose features emitted them."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks import output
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
    from collections.abc import Iterable, Mapping, Sequence

    from agentworks.artifacts.model import ArtifactOwner
    from agentworks.artifacts.state import CapturedArtifacts
    from agentworks.feature_setup.model import FeatureRecord


def capture_with_emitted_hints(
    capture: CapturedArtifacts, emitted_by: Sequence[tuple[str, Mapping[str, str]]]
) -> CapturedArtifacts:
    """``capture`` plus the hints features emitted, each with its feature as producer.

    ``emitted_by`` pairs each feature of one owner component, in
    declaration order, with the hints it emitted (as an owner's records
    hold them, or as a session's features returned them for one launch),
    and ``capture`` is that component's declared capture. A declared hint of
    the same name wins, silently: that is the operator overriding the
    feature. Between two features the later one wins, with a warning when
    their texts differ, since one feature's hint is then lost. Either
    winner keeps a replacement record of what it replaced, as a declared
    replacement does. The capture's declaration fingerprint is unchanged:
    it describes what the operator declared. The result is the capture to
    persist and route from, so recorded inputs name nothing it lacks. One
    the capture codec refuses raises a ``StateError`` naming the owner.
    """
    if not any(hints for _, hints in emitted_by):
        return capture
    owner = capture.inputs.owner
    hints = dict(capture.inputs.hints)
    declared = frozenset(hints)
    for feature, emitted_hints in emitted_by:
        for name, text in emitted_hints.items():
            origin = ArtifactOrigin(
                owner.component,
                owner.resource_kind,
                owner.resource_name,
                producer=f"feature/{feature}",
                entry=name,
            )
            try:
                content = text_content(ArtifactType.HINT, name, text)
            except SourceRefError as error:
                raise _cannot_join(owner, error) from None
            emitted = ArtifactInput(content, ArtifactProvenance(), origin)
            current = hints.get(name)
            if current is None:
                hints[name] = emitted
                continue
            winner, loser = (current, emitted) if name in declared else (emitted, current)
            if winner is emitted and loser.content.digest != winner.content.digest:
                output.warn(
                    f"Hint {name} for {owner.component}/{owner.resource_name} is emitted by {loser.origin.producer} "
                    f"and by {winner.origin.producer} with different text. {winner.origin.producer} is declared "
                    "later, so its hint is used and the other is dropped"
                )
            replaced = ArtifactReplacement(loser.origin, loser.provenance, loser.content.digest)
            hints[name] = replace(winner, replacements=(*current.replacements, replaced))
    inputs = replace(capture.inputs, hints=hints)
    try:
        encode_inputs(inputs, version=capture.codec_version)
    except SourceRefError as error:
        raise _cannot_join(owner, error) from None
    return replace(capture, inputs=inputs)


def without_withdrawn_hints(capture: CapturedArtifacts, records: Iterable[FeatureRecord]) -> CapturedArtifacts:
    """``capture`` less each emitted hint that its feature's record no longer emits.

    ``records`` are those of the component ``capture`` belongs to. An
    operation that stops partway can leave a stored capture holding a hint
    that a record has since withdrawn or replaced. The record decides what
    is still emitted. The stored capture keeps the hint until the next
    setup replaces it, because setup also learns from it which placed files
    are the owner's own.
    """
    emitted = {
        (f"feature/{record.feature}", name, text) for record in records for name, text in record.emitted_hints.items()
    }
    hints = {
        name: item
        for name, item in capture.inputs.hints.items()
        if not item.origin.producer.startswith("feature/") or (item.origin.producer, name, item.content.text) in emitted
    }
    return replace(capture, inputs=replace(capture.inputs, hints=hints))


def _cannot_join(owner: ArtifactOwner, error: SourceRefError) -> StateError:
    return StateError(
        f"hints emitted by features of {owner.resource_kind} '{owner.resource_name}' cannot join its artifact "
        f"capture: {error}",
        entity_kind=owner.resource_kind,
        entity_name=owner.resource_name,
        hint="Run 'agw doctor' to inspect the owner's feature setup record.",
    )
