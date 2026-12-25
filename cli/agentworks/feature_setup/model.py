"""Applied evidence for one owner's feature setup."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field, JsonValue, field_validator, model_validator

from agentworks.artifacts.declarations import ArtifactName
from agentworks.capabilities.feature.base import PRIVATE_FIELDS
from agentworks.env.entry import EnvVarName, SecretEnvEntry
from agentworks.schema import AgwModel

if TYPE_CHECKING:
    from agentworks.env.merge import EmittedScope, EmittedValue

type FeatureComponent = Literal["vm", "admin", "agent", "workspace"]

EMITTED_SCOPE: dict[FeatureComponent, EmittedScope] = {
    "vm": "vm",
    "admin": "user",
    "agent": "user",
    "workspace": "workspace",
}
"""The env layer each component's features emit into."""

_Text = Annotated[str, Field(min_length=1)]

MAX_HINT_BYTES = 16 * 1024
"""The most text one emitted hint may hold, encoded as UTF-8."""
MAX_EMITTED_HINTS = 64
"""The most hints one facet may emit, far below what an owner's artifact capture can hold."""


class FeatureRecord(AgwModel):
    """One feature activation's applied state at one owner component."""

    component: FeatureComponent
    feature: _Text
    complete: bool = False
    # The owner dropped the activation and its retire operation has not finished.
    pending_retirement: bool = False
    # Current-attempt diagnostics only, never an event history.
    incomplete_reasons: Annotated[tuple[Annotated[str, Field(pattern=r"\S")], ...], Field(strict=False)] = ()
    # The facet config of the attempt that last completed, without its private
    # ``env`` and ``files`` blocks; a record that has not completed yet holds
    # its first attempt's. The next init and a retirement receive it. Secret
    # fields hold secret names, never values.
    config: dict[str, JsonValue]
    # The env the facet returned when it last succeeded, which its scope composes below
    # authored env. An entry is a literal or the name of a secret, never a secret's value.
    # A failed attempt keeps what its activation still accounts for; retirement clears it.
    emitted_env: dict[EnvVarName, str | SecretEnvEntry] = Field(default_factory=dict)
    # The hints the facet returned when it last succeeded, by artifact name, which join the
    # owner's captured artifact inputs. They have the emitted env's lifetime.
    emitted_hints: dict[ArtifactName, str] = Field(default_factory=dict)

    @field_validator("emitted_hints")
    @classmethod
    def _deliverable_hints(cls, hints: dict[str, str]) -> dict[str, str]:
        """Hold a stored hint to what its capture requires.

        Boundary: a record an earlier run wrote. Checked here so that a bad
        one reads as malformed evidence, not as a failure while it joins
        the owner's capture.
        """
        if len(hints) > MAX_EMITTED_HINTS:
            raise ValueError("too many emitted hints")
        for text in hints.values():
            if not text.strip() or len(text.encode("utf-8", "replace")) > MAX_HINT_BYTES:
                raise ValueError("an emitted hint is blank or too long")
        return hints

    @model_validator(mode="after")
    def _consistent(self) -> FeatureRecord:
        """Reject contradictory persisted evidence."""
        if self.complete and self.pending_retirement:
            raise ValueError("pending retirement cannot be complete setup")
        if self.complete and self.incomplete_reasons:
            raise ValueError("incomplete reasons cannot be complete setup")
        if not PRIVATE_FIELDS.isdisjoint(self.config):
            raise ValueError("applied feature config cannot hold private env or files")
        if self.pending_retirement and (self.emitted_env or self.emitted_hints):
            raise ValueError("pending retirement cannot keep emitting")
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

    def emitters(self, component: FeatureComponent) -> dict[str, FeatureRecord]:
        """For each env name this component's features emitted, the record whose value wins.

        Records are in declaration order and a later one wins.
        """
        return {name: record for record in self.of(component) for name in record.emitted_env}

    def emitted_hints(self, component: FeatureComponent) -> tuple[tuple[str, dict[str, str]], ...]:
        """Each of this component's features with the hints it emitted, in declaration order."""
        return tuple((record.feature, record.emitted_hints) for record in self.of(component))

    def emitted_env(self, component: FeatureComponent) -> dict[str, EmittedValue]:
        """The env this component's features emitted, as its scope composes it."""
        return {name: record.emitted_env[name] for name, record in self.emitters(component).items()}
