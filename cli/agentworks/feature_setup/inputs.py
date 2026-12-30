"""One owner component's feature activations, prepared before the command's secret boundary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from agentworks.capabilities.config import validate_own_config
from agentworks.capabilities.feature import feature_for
from agentworks.capabilities.feature.base import PRIVATE_FIELDS, FeatureFacetConfig
from agentworks.env.render import render_plaintext
from agentworks.errors import ConfigError
from agentworks.interpolation import runtime_values
from agentworks.owner_setup.scope_env import setup_environment, setup_environment_target
from agentworks.schema import RefOwner

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import BaseModel, JsonValue

    from agentworks.capabilities.feature import Feature, FeatureFacet
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.env.merge import EmittedEnv
    from agentworks.feature_setup.model import FeatureComponent, FeatureRecord
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig
    from agentworks.secrets.base import SecretDecl
    from agentworks.secrets.orchestration import SecretTarget

COMPONENT_FACET: dict[FeatureComponent, FeatureFacet] = {
    "vm": "vm",
    "admin": "user",
    "agent": "user",
    "workspace": "workspace",
}
"""The facet each owner component's features run."""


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
        return COMPONENT_FACET[self.component]

    def bind(self, registry: Registry) -> dict[str, Feature]:
        """Bind every activation to its feature (:func:`bind_activations`)."""
        return bind_activations(
            registry, self.activations, facet=self.facet, owner_kind=self.kind, owner_name=self.name
        )

    def recorded_config(self, implementation: type[Feature], record: FeatureRecord) -> BaseModel | None:
        """A record's config as the facet's model, or ``None`` when it no longer validates.

        Boundary: a config stored by an earlier run, read against the model as it is now.
        """
        try:
            return validate_own_config(
                implementation, record.config, owner=RefOwner(kind=self.kind, name=self.name), facet=self.facet
            )
        except ConfigError:
            return None

    def validate_context(self, registry: Registry, values: Mapping[str, str]) -> None:
        """Check the scope's and each activation's authored plaintext env before any secret resolves."""
        setup_environment_target(self.target).validate_context(values)
        for name, feature in self.bind(registry).items():
            render_plaintext(private_env(feature), values, field=self._private_env_field(name))

    def secret_declarations(self, registry: Registry) -> tuple[SecretDecl, ...]:
        """The source-free footprint: the scope env's secrets, then each activation's own, which may repeat one.

        As for the harness integrations (``SetupInputs.secret_declarations``),
        an ancestor's applied ``env`` may name a secret the config no longer
        declares.
        """
        from agentworks.orchestration.secrets import secret_declarations
        from agentworks.secrets.orchestration import compute_needed_secrets

        scope = compute_needed_secrets(
            [setup_environment_target(self.target)], registry, allow_transient_auto_declare=True
        )
        own = [name for feature in self.bind(registry).values() for name in feature.secret_names()]
        return (*scope, *secret_declarations(own, registry))

    def environment(self, values: Mapping[str, str], context: ResourceContext, emitted: EmittedEnv) -> dict[str, str]:
        """The scope env a facet operation of this component inherits, with what features ``emitted`` below it."""
        return setup_environment(self.target, values, context, emitted)

    def private_environment(
        self, name: str, feature: Feature, values: Mapping[str, str], context: ResourceContext
    ) -> dict[str, str]:
        """Render one activation's own ``env`` block, for its invocation alone.

        ``values`` holds every secret ``feature.secret_names()`` lists.
        """
        return render_private_environment(feature, values, context, field=self._private_env_field(name))

    def _private_env_field(self, name: str) -> str:
        return f"{self.kind}/{self.name}.features.{name}.env"


def applied_config(config: BaseModel) -> dict[str, JsonValue]:
    """The facet config as recorded: without its private env and files, whose values are never stored."""
    return cast("dict[str, JsonValue]", config.model_dump(mode="json", exclude=set(PRIVATE_FIELDS)))


def bind_activations(
    registry: Registry,
    activations: Mapping[str, CapabilityConfig],
    *,
    facet: FeatureFacet,
    owner_kind: str,
    owner_name: str,
) -> dict[str, Feature]:
    """Validate one owner's activations and bind each to its feature, in declaration order, mutating nothing.

    Refuses an invalid config, a feature whose plugin is disabled, a facet
    the feature does not implement, and scope files the owner cannot declare.
    """
    from agentworks.capabilities.activations import validate_activations
    from agentworks.capabilities.feature.kinds import FEATURE_ACTIVATIONS

    # First, so a bad field is reported under its feature's path in the owner's ``features`` map.
    validate_activations(
        activations, field=FEATURE_ACTIVATIONS, facet=facet, source=(owner_kind, owner_name), provenance={}
    )
    return {
        name: _bind_feature(registry, name, selected, facet=facet, owner_kind=owner_kind, owner_name=owner_name)
        for name, selected in activations.items()
    }


def _bind_feature(
    registry: Registry, name: str, selected: CapabilityConfig, *, facet: FeatureFacet, owner_kind: str, owner_name: str
) -> Feature:
    from agentworks.capabilities.feature.kinds import FEATURE_ACTIVATIONS
    from agentworks.feature_setup.scope_files import accepted_scope_files
    from agentworks.resources.access import ensure_reference_enabled

    ensure_reference_enabled(registry, FEATURE_ACTIVATIONS.kind, name)
    implementation = feature_for(name)
    implementation.require_implementation(facet, owner_kind=owner_kind, owner_name=owner_name)
    feature = implementation(owner_name, without_reserved_env(selected.config), facet=facet, owner_kind=owner_kind)
    accepted_scope_files(implementation, selected.config, facet=facet, owner_kind=owner_kind, owner_name=owner_name)
    return feature


def render_private_environment(
    feature: Feature, values: Mapping[str, str], context: ResourceContext, *, field: str
) -> dict[str, str]:
    """One activation's own ``env`` block as its invocation receives it; ``field`` names it in an error."""
    entries = private_env(feature)
    plaintext = render_plaintext(entries, runtime_values(context), field=field)
    return {key: plaintext[key] if entry.secret is None else values[entry.secret] for key, entry in entries.items()}


def without_reserved_env(config: Mapping[str, object]) -> Mapping[str, object]:
    """An activation's config without private env entries in core's identity namespace.

    As in a scope's env (``owner_setup.scope_env``), such an entry has no
    effect: it is dropped here, before its template is validated or its
    secret joins the operation's resolution.
    """
    env = config.get("env")
    if not isinstance(env, dict):
        return config
    return {**config, "env": {key: entry for key, entry in env.items() if not str(key).startswith("AGENTWORKS_")}}


def private_env(feature: Feature) -> dict[str, EnvEntry]:
    # Registration conformance guarantees every offered model extends FeatureFacetConfig.
    return feature._config_as(FeatureFacetConfig).env
