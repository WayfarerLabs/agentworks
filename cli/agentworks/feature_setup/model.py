"""Applied evidence for one owner's feature setup."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue, model_validator

from agentworks.schema import AgwModel

type FeatureComponent = Literal["vm", "admin", "agent", "workspace"]

_Text = Annotated[str, Field(min_length=1)]


class FeatureRecord(AgwModel):
    """One feature activation's applied state at one owner component."""

    component: FeatureComponent
    feature: _Text
    complete: bool = False
    # The owner dropped the activation and its retire operation has not finished.
    pending_retirement: bool = False
    # Current-attempt diagnostics only, never an event history.
    incomplete_reasons: Annotated[tuple[Annotated[str, Field(pattern=r"\S")], ...], Field(strict=False)] = ()
    # The facet config last applied, without its private ``env`` block. A
    # retirement receives it; secret fields hold secret names, never values.
    config: dict[str, JsonValue]
    # What the facet handed back to its scope. Always empty in this release.
    emitted_env: dict[str, str] = Field(default_factory=dict)
    emitted_hints: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _consistent(self) -> FeatureRecord:
        """Reject contradictory persisted evidence."""
        if self.complete and self.pending_retirement:
            raise ValueError("pending retirement cannot be complete setup")
        if self.complete and self.incomplete_reasons:
            raise ValueError("incomplete reasons cannot be complete setup")
        if "env" in self.config:
            raise ValueError("applied feature config cannot hold private env")
        return self


class FeatureSetupState(AgwModel):
    """Feature evidence within one instance-state slice, each component's in declaration order."""

    records: Annotated[tuple[FeatureRecord, ...], Field(strict=False)] = ()

    @model_validator(mode="after")
    def _unique_records(self) -> FeatureSetupState:
        """Validate persisted component and feature identity uniqueness."""
        keys = [(record.component, record.feature) for record in self.records]
        if len(keys) != len(set(keys)):
            raise ValueError("feature setup contains duplicate feature records")
        return self

    def of(self, component: FeatureComponent) -> tuple[FeatureRecord, ...]:
        """This component's records, in order."""
        return tuple(record for record in self.records if record.component == component)
