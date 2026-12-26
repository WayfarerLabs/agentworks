"""Effective capability activation merging, validation, and dependency projection.

A template host activates capabilities of one kind through a map field keyed
by capability name. ``ActivationField`` names such a field and its kind; the
functions here serve every kind activated that way.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from agentworks.capabilities.config import capability_config_model, validate_capability_config
from agentworks.resources.reference import ResourceReference, sourced_references
from agentworks.schema import CapabilityConfig, RefOwner, filled_defaults, merge_model
from agentworks.schema.extract import extract_reference_paths
from agentworks.value_provenance import longest_prefix_value

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Protocol

    from pydantic import BaseModel

    from agentworks.capabilities.descriptor import ActivationField, Facet
    from agentworks.resources.inheritance import LayerContribution, LayerSource
    from agentworks.source_location import SourceLocation
    from agentworks.value_provenance import ProvenancePath


if TYPE_CHECKING:

    class ActivationHost(Protocol):
        """An effective setup template: a VM, admin, agent or workspace declaration."""

        @property
        def features(self) -> Mapping[str, CapabilityConfig | None]: ...

        @property
        def harness_integrations(self) -> Mapping[str, CapabilityConfig | None]: ...


def setup_activation_fields() -> tuple[ActivationField, ActivationField]:
    """The activation fields every setup template host carries, in the order core runs them."""
    from agentworks.capabilities.feature.kinds import FEATURE_ACTIVATIONS
    from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_ACTIVATIONS

    return (FEATURE_ACTIVATIONS, HARNESS_INTEGRATION_ACTIVATIONS)


def host_activations(host: ActivationHost) -> tuple[tuple[ActivationField, dict[str, CapabilityConfig]], ...]:
    """Each activation field of ``host`` with its enabled entries; a null entry disables an activation."""
    features, harness_integrations = setup_activation_fields()
    return (
        (features, {name: config for name, config in host.features.items() if config is not None}),
        (
            harness_integrations,
            {name: config for name, config in host.harness_integrations.items() if config is not None},
        ),
    )


def host_activation_references(
    host: ActivationHost,
    *,
    facet: Facet,
    source: tuple[str, str],
    provenance: Mapping[ProvenancePath, tuple[LayerSource, ...]],
) -> tuple[ResourceReference, ...]:
    """The references of every activation ``host`` carries, over all its activation fields."""
    return tuple(
        reference
        for field, activations in host_activations(host)
        for reference in activation_references(
            activations, field=field, facet=facet, source=source, provenance=provenance
        )
    )


def validate_host_activations(
    host: ActivationHost,
    *,
    facet: Facet,
    source: tuple[str, str],
    provenance: Mapping[ProvenancePath, tuple[LayerSource, ...]],
    location: SourceLocation | None = None,
) -> None:
    """Validate every activation ``host`` carries, over all its activation fields."""
    for field, activations in host_activations(host):
        validate_activations(
            activations, field=field, facet=facet, source=source, provenance=provenance, location=location
        )


def merge_activation_layer(
    model: type[BaseModel],
    previous: dict[str, object],
    authored: dict[str, object],
    *,
    facet: Facet,
    fields: Sequence[ActivationField],
) -> tuple[dict[str, object], tuple[LayerContribution, ...]]:
    """Merge a host layer and dispatch each activation to its own facet model.

    ``fields`` names every activation field of the host. They are held out of
    the host model's merge together, then each is merged against its own kind.
    """
    from agentworks.resources.inheritance import LayerContributionKind

    held_out = {field.name for field in fields}
    merged, host_operations = merge_model(
        model,
        {key: value for key, value in previous.items() if key not in held_out},
        {key: value for key, value in authored.items() if key not in held_out},
    )
    host_reset = any(op.kind is LayerContributionKind.RESET_PREFIX and not op.path for op in host_operations)
    raw = cast("dict[str, object]", merged)
    operations = list(host_operations)
    for field in fields:
        base = {} if host_reset else cast("Mapping[str, object]", previous.get(field.name, {}))
        incoming = cast("Mapping[str, object]", authored.get(field.name, {}))
        raw[field.name], changes = _merge_activation_field(field, base, incoming, facet=facet)
        operations.extend(changes)
    return raw, tuple(operations)


def _merge_activation_field(
    field: ActivationField,
    base: Mapping[str, object],
    incoming: Mapping[str, object],
    *,
    facet: Facet,
) -> tuple[dict[str, CapabilityConfig], list[LayerContribution]]:
    from agentworks.resources.inheritance import LayerContribution

    activations = {
        name: value if isinstance(value, CapabilityConfig) else CapabilityConfig.model_validate(value)
        for name, value in base.items()
    }
    operations: list[LayerContribution] = []
    for name, value in incoming.items():
        config = value.config if isinstance(value, CapabilityConfig) else value
        path = (field.name, name)
        if value is None:
            activations.pop(name, None)
            operations.append(LayerContribution.reset_prefix(*path))
            if not activations:
                operations.append(LayerContribution.replacement(field.name))
            continue
        capability_model = capability_config_model(field.kind, name, facet=facet)
        changes: tuple[LayerContribution, ...]
        if capability_model is None:
            result = config
            changes = (LayerContribution.reset_prefix(*path), LayerContribution.replacement(*path))
        else:
            if name not in activations:
                operations.append(LayerContribution.replacement(*path))
            result, changes = merge_model(
                capability_model, activations[name].config if name in activations else {}, config, path
            )
        operations.extend(changes)
        activations[name] = CapabilityConfig.model_validate(result)
    return activations, operations


def activation_references(
    activations: Mapping[str, CapabilityConfig],
    *,
    field: ActivationField,
    facet: Facet,
    source: tuple[str, str],
    provenance: Mapping[ProvenancePath, tuple[LayerSource, ...]],
) -> tuple[ResourceReference, ...]:
    """Project selected capabilities and attribute config edges to each field's declarer."""
    refs: list[ResourceReference] = []
    for name, config in activations.items():
        prefix = (field.name, name)
        refs.append(
            ResourceReference(
                kind=field.kind,
                name=name,
                usage=f"the {facet} {field.kind.replace('-', ' ')}",
                source=source,
                declared_by=_declarer(provenance, prefix),
            )
        )
        model = capability_config_model(field.kind, name, facet=facet)
        if model is None:
            continue
        blob = filled_defaults(model, config.config, RefOwner(kind=source[0], name=source[1]))
        for path, reference in extract_reference_paths(model, blob):
            refs.extend(sourced_references((reference,), source, _declarer(provenance, (*prefix, *path))))
    return tuple(refs)


def validate_activations(
    activations: Mapping[str, CapabilityConfig],
    *,
    field: ActivationField,
    facet: Facet,
    source: tuple[str, str],
    provenance: Mapping[ProvenancePath, tuple[LayerSource, ...]],
    location: SourceLocation | None = None,
) -> None:
    """Validate effective operator-authored configs with per-field declaring owners."""
    for name, config in activations.items():
        prefix = (field.name, name)
        local: dict[ProvenancePath, RefOwner] = {}
        declaring = _declarer(provenance, prefix)
        if declaring is not None:
            local[()] = _owner(declaring, field.name, name)
        for path, layers in provenance.items():
            if layers and path[: len(prefix)] == prefix:
                last = layers[-1]
                local[path[len(prefix) :]] = _owner((last.resource_kind, last.name), field.name, name)
        validate_capability_config(
            kind=field.kind,
            name=name,
            facet=facet,
            config=config.config,
            owner=_owner(source, field.name, name),
            provenance=local,
            location=location,
        )


def _declarer(
    provenance: Mapping[ProvenancePath, tuple[LayerSource, ...]],
    path: ProvenancePath,
) -> tuple[str, str] | None:
    layers = longest_prefix_value(provenance, path) or ()
    return (layers[-1].resource_kind, layers[-1].name) if layers else None


def _owner(source: tuple[str, str], field: str, name: str) -> RefOwner:
    return RefOwner(kind=source[0], name=source[1], label=f"{source[0]}/{source[1]}.{field}.{name}")
