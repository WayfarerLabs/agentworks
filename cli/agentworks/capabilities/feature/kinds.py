"""``_FeatureKind``: the framework strategy for the ``"feature"`` kind, plus the
``FeatureEntry`` capability row and the kind's ``CapabilityKindDescriptor``.

``agentworks.resources.kinds.__init__`` imports this module so the kind
self-registers into ``KIND_REGISTRY`` at load.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from agentworks.capabilities.descriptor import (
    ActivationField,
    CapabilityKindDescriptor,
    ConfigContract,
    HostSurface,
)
from agentworks.capabilities.feature.base import FEATURE_FACETS, Feature, FeatureFacetConfig
from agentworks.resources.graph import Readiness
from agentworks.resources.kind import KIND_REGISTRY, NoUnreferencedDefaultError
from agentworks.topics import TopicProse

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentworks.origin import Origin
    from agentworks.resources.reference import ResourceReference


@dataclass(frozen=True)
class FeatureEntry:
    """A name-keyed marker for one feature capability.

    This row is what a template's ``features`` key resolves against in the
    framework; the feature class lives in the code registry.
    """

    name: str
    origin: Origin | None = None


@dataclass(frozen=True)
class _FeatureKind:
    """Implementation of ``ResourceKind`` for ``"feature"``."""

    kind: str = "feature"
    description: str = "Capability for harness-agnostic setup of a VM, user, workspace or session launch"
    prose: TopicProse = TopicProse(
        title="Features",
        overview="""
        A feature is a named unit of setup that does not depend on any harness: signing a
        command-line tool in, for example. One feature can act at several levels, called
        facets: the VM, a user (the VM's admin or an agent), a workspace and a session.

        Features are code. A vm-template, admin-template, agent-template,
        workspace-template or session-template activates one by naming it under
        `spec.features`, and the value is that facet's config. The owning operation runs
        activated features in the order they are declared, before harness integrations. A
        session's features run before each launch of the session.
        """,
    )
    miss_policy: Literal["auto-declare", "error"] = "error"
    auto_declare_names: frozenset[str] | None = None
    category: Literal["declarable", "capability"] = "capability"
    builtin_override: Literal["allow", "reserved"] = "reserved"

    def synthesize(self, references: Sequence[ResourceReference]) -> Any:
        # Unreachable under the error miss policy; raising the typed framework
        # error satisfies the protocol's empty-references contract.
        raise NoUnreferencedDefaultError("the feature kind has miss_policy='error'; synthesize should never be invoked")


KIND_REGISTRY["feature"] = _FeatureKind()


def _registry() -> dict[str, Any]:
    from agentworks.capabilities.feature import FEATURE_REGISTRY

    return FEATURE_REGISTRY


def _entry(name: str, impl: Any, origin: Origin | None) -> FeatureEntry:
    return FeatureEntry(name=name, origin=origin)


def _readiness(name: str, impl: Any) -> Readiness:
    """Always ready: a feature has no host-support concept (it runs on the VM)."""
    return Readiness.ready()


FEATURE_ACTIVATIONS = ActivationField(kind="feature", name="features")
"""The template-host field that activates features, for every facet."""


FEATURE_DESCRIPTOR = CapabilityKindDescriptor(
    kind=FEATURE_ACTIVATIONS.kind,
    contract_version=1,
    implementation_contract=Feature,
    registry=_registry,
    required_operations=frozenset(
        {"vm_init", "user_init", "workspace_init", "session_init", "vm_retire", "user_retire"}
    ),
    # Empty: Feature supplies every non-operation member a subclass needs.
    required_attributes=frozenset(),
    entry_factory=_entry,
    readiness=_readiness,
    publisher_source="agentworks.capabilities.feature",
    config_facets=FEATURE_FACETS,
    config_schema=ConfigContract(base=FeatureFacetConfig, discriminator=None, layered_merge=True),
    manifest_sections=(
        HostSurface(host_kind="vm-template", naming_field=FEATURE_ACTIVATIONS.name, facet="vm", cardinality="mapping"),
        HostSurface(
            host_kind="admin-template", naming_field=FEATURE_ACTIVATIONS.name, facet="user", cardinality="mapping"
        ),
        HostSurface(
            host_kind="agent-template", naming_field=FEATURE_ACTIVATIONS.name, facet="user", cardinality="mapping"
        ),
        HostSurface(
            host_kind="workspace-template",
            naming_field=FEATURE_ACTIVATIONS.name,
            facet="workspace",
            cardinality="mapping",
        ),
        HostSurface(
            host_kind="session-template", naming_field=FEATURE_ACTIVATIONS.name, facet="session", cardinality="mapping"
        ),
    ),
)
"""The feature record in the capability-kind descriptor table
(``agentworks.capabilities.descriptor``)."""
