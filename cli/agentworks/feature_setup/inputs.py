"""One owner component's feature activations, prepared before the command's secret boundary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentworks.capabilities.feature import feature_for
from agentworks.capabilities.feature.base import FeatureFacetConfig
from agentworks.env.render import render_plaintext
from agentworks.interpolation import runtime_values
from agentworks.owner_setup.scope_env import setup_environment, setup_environment_target

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.capabilities.feature import Feature, FeatureFacet
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.feature_setup.model import FeatureComponent
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig
    from agentworks.secrets.orchestration import SecretTarget
    from agentworks.secrets.resolver import Resolver

_FACET: dict[FeatureComponent, FeatureFacet] = {
    "vm": "vm",
    "admin": "user",
    "agent": "user",
    "workspace": "workspace",
}


@dataclass(frozen=True)
class FeatureInputs:
    """An owner component's effective feature activations, in declaration order, and its scope's env."""

    kind: InstanceKind
    name: str
    component: FeatureComponent
    activations: Mapping[str, CapabilityConfig]
    target: SecretTarget

    @property
    def facet(self) -> FeatureFacet:
        return _FACET[self.component]

    def bind(self, registry: Registry) -> dict[str, Feature]:
        """Validate every activation and bind it to its feature, mutating nothing.

        Refuses an invalid config, a feature whose plugin is disabled, and a
        facet its feature does not implement.
        """
        from agentworks.capabilities.activations import validate_activations
        from agentworks.capabilities.feature.kinds import FEATURE_ACTIVATIONS
        from agentworks.resources.access import ensure_reference_enabled

        validate_activations(
            self.activations, field=FEATURE_ACTIVATIONS, facet=self.facet, source=(self.kind, self.name), provenance={}
        )
        bound = {}
        for name, selected in self.activations.items():
            ensure_reference_enabled(registry, FEATURE_ACTIVATIONS.kind, name)
            implementation = feature_for(name)
            implementation.require_implementation(self.facet, owner_kind=self.kind, owner_name=self.name)
            bound[name] = implementation(self.name, selected.config, facet=self.facet, owner_kind=self.kind)
        return bound

    def validate_context(self, registry: Registry, values: Mapping[str, str]) -> None:
        """Check the scope's and each activation's authored plaintext env before any secret resolves."""
        setup_environment_target(self.target).validate_context(values)
        for name, feature in self.bind(registry).items():
            render_plaintext(_private_env(feature), values, field=self._private_env_field(name))

    def secret_names(self, registry: Registry) -> tuple[str, ...]:
        """The source-free footprint: the scope env's secrets, then each activation's own."""
        from agentworks.secrets.orchestration import compute_needed_secrets

        names = [decl.name for decl in compute_needed_secrets([setup_environment_target(self.target)], registry)]
        for feature in self.bind(registry).values():
            names.extend(feature.secret_names())
        return tuple(dict.fromkeys(names))

    def register(self, resolver: Resolver, registry: Registry) -> None:
        """Join the operation's eager resolution before mutation or log creation."""
        for name in self.secret_names(registry):
            resolver.register_name(name)

    def environment(self, values: Mapping[str, str], context: ResourceContext) -> dict[str, str]:
        """The scope env every facet operation of this component inherits."""
        return setup_environment(self.target, values, context)

    def private_environment(
        self, name: str, feature: Feature, values: Mapping[str, str], context: ResourceContext
    ) -> dict[str, str]:
        """Render one activation's own ``env`` block, for its invocation alone.

        ``values`` holds every secret ``feature.secret_names()`` lists.
        """
        entries = _private_env(feature)
        plaintext = render_plaintext(entries, runtime_values(context), field=self._private_env_field(name))
        return {
            key: plaintext[key] if entry.secret is None else values[entry.secret]
            for key, entry in entries.items()
            # As in a scope's env, a name in core's identity namespace has no effect.
            if not key.startswith("AGENTWORKS_")
        }

    def _private_env_field(self, name: str) -> str:
        return f"{self.kind}/{self.name}.features.{name}.env"


def _private_env(feature: Feature) -> dict[str, EnvEntry]:
    # Registration conformance guarantees every offered model extends FeatureFacetConfig.
    return feature._config_as(FeatureFacetConfig).env
