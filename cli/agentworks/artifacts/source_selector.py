"""Whole-value bundle collection selectors, independent of artifact type maps."""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal

from pydantic import ConfigDict, Field, field_validator

from agentworks.artifacts.model import ArtifactType
from agentworks.package_sources import validate_artifact_source
from agentworks.schema import AgwModel, MergeStrategy, NonBlankStr
from agentworks.sources import SourceRefError


class _Source(AgwModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    merge_strategy: ClassVar[MergeStrategy] = MergeStrategy.REPLACE

    location: NonBlankStr
    """Workstation or Git address, relative to its declaring document when not absolute."""

    @field_validator("location")
    @classmethod
    def _location(cls, value: str) -> str:
        if not value.isprintable():
            raise ValueError("bundle source locations cannot contain control characters")
        try:
            validate_artifact_source(value)
        except SourceRefError as error:
            raise ValueError(str(error)) from None
        return value


class DirectorySource(_Source):
    """Discover a fixed mixed layout or a single artifact type directory."""

    format: Literal["directory"]
    artifact_type: Literal["hint", "rule", "skill", "agent", "mcp-server"] | None = None

    @property
    def selected_type(self) -> ArtifactType | None:
        return ArtifactType(self.artifact_type) if self.artifact_type is not None else None


class DefinitionSource(_Source):
    """Read one ordinary artifact-bundle manifest without publishing a resource."""

    format: Literal["definition"]


class AgentPluginsSource(_Source):
    """Import the supported portable Agent Plugins directory profile."""

    format: Literal["agent-plugins"]


BundleSource = Annotated[DirectorySource | DefinitionSource | AgentPluginsSource, Field(discriminator="format")]
