"""A test double feature: every facet implemented, each call recorded, behavior chosen by config."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, ClassVar

import pytest
from pydantic import BaseModel, Field

from agentworks.capabilities.feature import Feature, FeatureEmission, FeatureFacetConfig
from agentworks.declared_files.entry import FileEntry
from agentworks.env.entry import SecretEnvEntry
from agentworks.errors import ExternalError
from agentworks.plugins import Plugin, seated_plugin
from agentworks.schema import NonEmptyStr, SecretRef

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.facet_invocation import FacetInvocation
    from agentworks.capabilities.feature.setup import (
        FeatureInvocation,
        FeatureRetirement,
        SessionFeatureInvocation,
        UserFeatureInvocation,
        UserFeatureRetirement,
        VMFeatureInvocation,
        VMFeatureRetirement,
        WorkspaceFeatureInvocation,
    )


class DoubleConfig(FeatureFacetConfig):
    """Config for every facet of the double; each field selects one behavior."""

    token: Annotated[NonEmptyStr, SecretRef(usage="the double's token")] | None = None
    label: str = ""
    fail: str | None = None
    """Raise an external error with this message: from init, quoting the private env and secrets the
    invocation holds, or from retire when it is the prior config."""
    incomplete: str | None = None
    emit_env: dict[str, str] = Field(default_factory=dict)
    emit_secrets: dict[str, str] = Field(default_factory=dict)
    """Env to emit by secret name, whatever secret each names."""
    emit_hints: dict[str, str] = Field(default_factory=dict)
    keep: dict[str, dict[str, Any]] = Field(default_factory=dict)
    """Files to keep at the owner's scope, as raw ``files`` entries, whatever secret they name."""


@dataclass(frozen=True)
class Observed:
    """One facet operation core called on a double."""

    feature: str
    operation: str
    owner: tuple[str, str]
    invocation: FacetInvocation


class DoubleFeature(Feature):
    """Implements every facet and records what core hands each operation."""

    name = "double"
    description = "A test double feature"
    contract_version = 1
    observed: ClassVar[list[Observed]] = []

    @classmethod
    def config_for(cls, facet: Facet | None = None) -> type[BaseModel] | None:
        return DoubleConfig

    def scope_files(self) -> Mapping[str, FileEntry]:
        return {key: FileEntry.model_validate(entry) for key, entry in self._config_as(DoubleConfig).keep.items()}

    def _record(self, operation: str, invocation: FacetInvocation) -> None:
        DoubleFeature.observed.append(Observed(self.name, operation, (self.owner_kind, self.owner_name), invocation))

    def _init(self, operation: str, invocation: FeatureInvocation) -> FeatureEmission:
        self._record(operation, invocation)
        config = self._config_as(DoubleConfig)
        if config.incomplete is not None:
            invocation.report_incomplete(config.incomplete)
        if config.fail is not None:
            # Quote what the facet was given, as a tool echoing its input would.
            quoted = " ".join((*invocation.private_environment.values(), *invocation.secrets.values()))
            raise ExternalError(f"{config.fail}: {quoted}")
        by_name = {name: SecretEnvEntry(secret=secret) for name, secret in config.emit_secrets.items()}
        return FeatureEmission(env={**config.emit_env, **by_name}, hints=config.emit_hints)

    def _retire(self, operation: str, invocation: FeatureRetirement) -> None:
        self._record(operation, invocation)
        prior = invocation.prior_config
        assert isinstance(prior, DoubleConfig)
        if prior.incomplete is not None:
            invocation.report_incomplete(prior.incomplete)
        if prior.fail is not None:
            raise ExternalError(prior.fail)

    def vm_init(self, invocation: VMFeatureInvocation) -> FeatureEmission:
        return self._init("vm_init", invocation)

    def user_init(self, invocation: UserFeatureInvocation) -> FeatureEmission:
        return self._init("user_init", invocation)

    def workspace_init(self, invocation: WorkspaceFeatureInvocation) -> FeatureEmission:
        return self._init("workspace_init", invocation)

    def session_init(self, invocation: SessionFeatureInvocation) -> FeatureEmission:
        return self._init("session_init", invocation)

    def vm_retire(self, invocation: VMFeatureRetirement) -> None:
        self._retire("vm_retire", invocation)

    def user_retire(self, invocation: UserFeatureRetirement) -> None:
        self._retire("user_retire", invocation)


class SecondDoubleFeature(DoubleFeature):
    """A second double, for order and isolation between two features of one owner."""

    name = "second"
    description = "A second test double feature"


def operations() -> list[tuple[str, str]]:
    """The ``(feature, operation)`` of each call observed so far, in order."""
    return [(item.feature, item.operation) for item in DoubleFeature.observed]


@pytest.fixture
def doubles() -> Iterator[type[DoubleFeature]]:
    """Seat both doubles for one test and forget what earlier tests observed."""
    DoubleFeature.observed.clear()
    with seated_plugin(Plugin(name="doubles", capabilities={"feature": (DoubleFeature, SecondDoubleFeature)})):
        yield DoubleFeature
    DoubleFeature.observed.clear()
