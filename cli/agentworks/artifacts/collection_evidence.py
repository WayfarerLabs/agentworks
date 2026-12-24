"""Bounded metadata about collection membership captured for one wrapper bundle."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from agentworks.artifacts.capture import validate_provenance
from agentworks.artifacts.model import ArtifactProvenance
from agentworks.artifacts.names import ARTIFACT_NAME_PATTERN, MAX_ARTIFACT_NAME_LENGTH
from agentworks.artifacts.source_selector import BundleSource
from agentworks.package_sources import CaptureLimits
from agentworks.schema import AgwModel
from agentworks.sources import SourceRefError

_LIMITS = CaptureLimits()
Name = Annotated[str, Field(pattern=ARTIFACT_NAME_PATTERN, max_length=MAX_ARTIFACT_NAME_LENGTH)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class CollectionMember(AgwModel):
    type: Literal["hint", "rule", "skill", "agent", "mcp-server"]
    name: Name


class CollectionEvidence(AgwModel):
    bundle: Annotated[str, Field(min_length=1, max_length=4096)]
    selector: BundleSource
    definition: ArtifactProvenance | None = None
    collection: ArtifactProvenance | None = None
    definition_digest: Digest | None = None
    manifest_digest: Digest | None = None
    profile_version: Annotated[str, Field(max_length=128)] | None = None
    # JSON arrays are accepted as immutable tuples; element validation remains strict.
    discovered: Annotated[tuple[CollectionMember, ...], Field(max_length=_LIMITS.members, strict=False)] = ()
    imported: Annotated[tuple[CollectionMember, ...], Field(max_length=_LIMITS.members, strict=False)] = ()

    @field_validator("definition", "collection")
    @classmethod
    def _provenance(cls, value: ArtifactProvenance | None) -> ArtifactProvenance | None:
        """Persisted capture metadata cannot smuggle credentials into inspection."""
        if value is not None:
            try:
                validate_provenance(value)
            except SourceRefError as error:
                raise ValueError(str(error)) from None
        return value

    @model_validator(mode="after")
    def _complete_evidence(self) -> Self:
        """Persisted collection facts retain the association their profile requires."""
        definition = self.selector.format == "definition"
        if definition != (self.definition is not None and self.definition_digest is not None):
            raise ValueError("collection definition evidence is incomplete")
        if not definition and (self.definition is not None or self.definition_digest is not None or self.imported):
            raise ValueError("unexpected imported-definition evidence")
        if self.selector.format != "definition" and self.collection is None:
            raise ValueError("collection source evidence is incomplete")
        if (self.manifest_digest is None) != (self.profile_version is None):
            raise ValueError("plugin manifest evidence is incomplete")
        if self.selector.format == "agent-plugins" and self.manifest_digest is None:
            raise ValueError("plugin manifest evidence is missing")
        if self.profile_version is not None and self.profile_version not in {"1.0.0", "1.1.0"}:
            raise ValueError("unsupported captured plugin profile")
        if len(self.discovered) + len(self.imported) > _LIMITS.members:
            raise ValueError("collection evidence exceeds its membership limit")
        for members in (self.discovered, self.imported):
            if len({(member.type, member.name) for member in members}) != len(members):
                raise ValueError("collection evidence has duplicate membership")
        return self
