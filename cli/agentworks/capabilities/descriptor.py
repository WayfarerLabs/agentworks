"""The capability-kind descriptor table: one frozen record per kind.

This table enumerates ``vm-platform``, ``harness-integration``,
``git-credential-provider``, ``secret-backend``, and ``feature`` for framework
consumers.

Two structural rules make the table safe to consume from anywhere:

- **Per-package contribution.** Each capability package builds its record
  beside its kind strategy. Nothing here knows a kind's internals.
- **Lazy collection, for cycle safety.** :func:`capability_descriptors`
  imports contributing modules inside the function. The ``registry`` field
  is callable for the same reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from functools import cache
from typing import TYPE_CHECKING, Any, Literal

from agentworks.errors import StateError

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic import BaseModel

    from agentworks.origin import Origin
    from agentworks.resources.graph import Readiness
    from agentworks.schema import ResourceRef


Facet = Literal["vm", "user", "workspace", "session"]
"""A scoped part of a capability, selected by its consuming surface.

The current vocabulary is fixed to vm, user, workspace, and session.
"""

FACETS: tuple[Facet, ...] = ("vm", "user", "workspace", "session")


class ModelInputDomain(Enum):
    """The values a declared model may accept at its raw input boundary."""

    PYTHON = "python"
    """The ordinary Pydantic input vocabulary, constrained by the model."""

    JSON_NATIVE = "json-native"
    """Only values representable by Agentworks' JSON-native manifest carrier."""


@dataclass(frozen=True)
class ConfigContract:
    """What a model offered for this capability contract must BE.

    The kind states the contract; IMPLEMENTATIONS declare the models. This
    is the thing registration conformance checks a declared model against,
    so a model that could never be reached from a manifest is refused where
    its author can see it rather than going quietly unaddressable.
    """

    base: type[BaseModel]
    """The base every offered model extends. ``AgwModel`` where the model
    is mapping-shaped, ``AgwRootModel`` where it is not: a secret backend's
    per-secret mapping may be a bare string, which no ``BaseModel`` can be."""

    discriminator: str | None
    """The field carrying the capability's own name, for a kind whose
    config is dispatched by a DISCRIMINATED UNION (``"name"``: a vm-site
    writes ``platform: {name: lima, ...}``). ``None`` for a kind dispatched
    by a MAP KEY, whose models carry no tag because the key already is one
    map key rather than a tag inside the value."""

    input_domain: ModelInputDomain = ModelInputDomain.PYTHON
    """The annotation vocabulary the model may expose at its input boundary."""

    forbidden_reference_kinds: frozenset[str] = frozenset()
    """Reference-marker kinds this model layer is not allowed to contain."""

    forbidden_fields: frozenset[str] = frozenset()
    """Top-level config keys reserved by the host contract."""

    layered_merge: bool = False
    """Whether this contract's model participates in schema-directed layers."""


@dataclass(frozen=True)
class HostSurface:
    """How a capability kind is selected inside a declarable kind's spec.

    The field selects one facet, with singular or mapping cardinality.
    """

    host_kind: str
    """The DECLARABLE kind whose spec selects this capability
    (``"vm-site"``, ``"git-credential"``, ``"session-template"``)."""

    naming_field: str
    """The spec field naming the capability (``"platform"``)."""

    facet: Facet | None = None
    """The config answer consumed here; ordinary capabilities omit it."""

    cardinality: Literal["singular", "mapping"] = "singular"
    """Whether the field holds one tagged block or a map keyed by implementation name."""


@dataclass(frozen=True)
class ActivationField:
    """A host field that maps capability names of one kind to their facet configs."""

    kind: str
    name: str


@dataclass(frozen=True)
class MappingHost:
    """Where a capability's map-key-selected model is hosted."""

    host_kind: str
    """The declarable resource kind carrying the mapping field."""

    field_name: str
    """The host row field whose keys select configured implementations."""

    key_reference: ResourceRef
    """What each authored mapping key references."""

    false_opt_out: bool
    """Whether singleton ``False`` is framework-owned opt-out vocabulary."""


@dataclass(frozen=True)
class CapabilityKindDescriptor:
    """Everything the framework needs to know about one capability kind.

    Core-owned and frozen: plugins contribute IMPLEMENTATIONS of existing
    kinds, never new kinds. Domain operations stay domain-owned: nothing
    here touches ``VMPlatform.create``, ``SecretBackend.create_client``, or
    credential fill. The descriptor wires a kind into the framework; it does
    not absorb what makes the kind itself.
    """

    kind: str
    """The capability kind identifier, matching ``KIND_REGISTRY``'s key."""

    contract_version: int
    """The implementation contract version this build accepts. Registration
    requires an exact match."""

    implementation_contract: type
    """The nominal base class an implementation must derive from."""

    registry: Callable[[], dict[str, Any]]
    """Lazy accessor for the kind's live code registry, which stores the
    implementation CLASS under each name. A callable, not the dict, so this
    module never imports the capability packages at load. The returned
    object is the LIVE registry: callers that mutate it (seating, snapshot
    restore) are mutating the real thing, by design."""

    required_operations: frozenset[str]
    """The domain operations the framework depends on being callable."""

    required_attributes: frozenset[str]
    """The kind-specific non-operation members consumers read off an impl."""

    entry_factory: Callable[[str, Any, Origin | None], Any]
    """Builds the kind's read-only resource row from ``(name, seated impl,
    origin)``. Per-kind rather than one generic row because the rows differ
    (vm-platform and secret-backend carry ``description``; harness-integration,
    git-credential-provider and feature do not); unifying them
    would change row content, which is row-semantics work, not switchboard
    work."""

    readiness: Callable[[str, Any], Readiness]
    """The capability NODE's readiness from ``(name, impl)``: a
    config-independent host-support verdict. Distinct from the
    config-dependent ``Capability.not_ready(config)`` a CONSUMING resource
    (vm-site) uses."""

    publisher_source: str
    """The ``Origin.built_in`` source label the kind's built-in rows carry."""

    manifest_sections: tuple[HostSurface, ...]
    """How the kind is selected in its host's manifest spec.

    A kind can serve several resource fields, each selecting its own facet."""

    config_schema: ConfigContract
    """What a config model offered for this kind must be.

    The framework never asks an implementation for "its schema"; it asks
    for the config it offers at a FACET (``Capability.config_for``), and
    every model that comes back has to satisfy this contract. A capability
    whose methods run at several levels with different config is then a
    per-capability declaration rather than a framework change."""

    config_facets: tuple[Facet, ...] = ()
    """Answers registration checks; empty for ordinary single-config kinds."""

    mapping_schema: ConfigContract | None = None
    """The model contract for a map-key-selected consuming surface."""

    mapping_host: MappingHost | None = None
    """The declarable map field hosting :attr:`mapping_schema`."""

    retired_members: tuple[tuple[str, str], ...] = ()
    """``(retired, replacement)`` member names of earlier contract versions.

    Registration refuses an implementation that still defines a retired
    member, naming its replacement: nothing calls the retired name, so an
    override of it would register and silently never run."""


@cache
def capability_descriptors() -> tuple[CapabilityKindDescriptor, ...]:
    """The five capability-kind records: the switchboard's single
    enumeration.

    Order is the historical registry order (vm-platform,
    harness-integration, git-credential-provider, secret-backend, feature),
    which the plugin snapshot/restore tuple preserves.

    Imports its contributors lazily (inside the function) so this module
    stays importable from the early framework modules; call it inside your
    own functions for the same reason. Cached because the records are frozen
    module-level constants, so collecting them once is enough.
    """
    from agentworks.capabilities.feature.kinds import FEATURE_DESCRIPTOR
    from agentworks.capabilities.git_credential.kinds import GIT_CREDENTIAL_PROVIDER_DESCRIPTOR
    from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_DESCRIPTOR
    from agentworks.capabilities.secret_backend.kinds import SECRET_BACKEND_DESCRIPTOR
    from agentworks.capabilities.vm_platform.kinds import VM_PLATFORM_DESCRIPTOR

    return (
        VM_PLATFORM_DESCRIPTOR,
        HARNESS_INTEGRATION_DESCRIPTOR,
        GIT_CREDENTIAL_PROVIDER_DESCRIPTOR,
        SECRET_BACKEND_DESCRIPTOR,
        FEATURE_DESCRIPTOR,
    )


def descriptor_for_impl(impl: type) -> CapabilityKindDescriptor | None:
    """The descriptor of the kind ``impl`` implements, or ``None`` when it
    implements none.

    Derived from the implementation contract rather than from a
    ``capability_kind`` attribute each implementation would restate: the
    descriptor already names the base an implementation must derive from,
    and registration conformance already enforces it, so asking which base
    this class satisfies is reading one fact rather than declaring a second
    one that could disagree.

    ``None`` rather than an error for a class of no kind, and that is not
    a tolerance: registration refuses any implementation that does not
    derive from its kind's contract, so the only classes reaching here
    with no kind are ones that never register (a bare ``Capability``
    subclass in a test, exercising the base's own contract). Such a class
    has no kind, so it has no kind-level config contract either, which is
    exactly what the caller needs to know.
    """
    for descriptor in capability_descriptors():
        contract = descriptor.implementation_contract
        if issubclass(impl, contract):
            return descriptor
    return None


def descriptor_for(kind: str) -> CapabilityKindDescriptor:
    """The descriptor for ``kind``.

    Raises ``StateError`` for a kind with no descriptor: the table is the
    capability-kind enumeration, so asking for a kind it does not carry is a
    framework bug (a new capability kind added without its record), never
    operator data.
    """
    for descriptor in capability_descriptors():
        if descriptor.kind == kind:
            return descriptor
    known = ", ".join(d.kind for d in capability_descriptors())
    raise StateError(f"no capability-kind descriptor for {kind!r} (known capability kinds: {known})")


def mapping_descriptors_for_host(host_kind: str) -> tuple[CapabilityKindDescriptor, ...]:
    """Descriptors whose map-key-selected config is hosted by ``host_kind``.

    Descriptor registration order is preserved. The table is checked as a
    whole before any record is returned, because duplicate host fields and a
    target kind with the wrong miss policy are framework declaration errors,
    not malformed operator data.
    """
    descriptors = capability_descriptors()
    _validate_mapping_descriptors(descriptors)
    return tuple(
        descriptor
        for descriptor in descriptors
        if descriptor.mapping_host is not None and descriptor.mapping_host.host_kind == host_kind
    )


def _validate_mapping_descriptors(descriptors: tuple[CapabilityKindDescriptor, ...]) -> None:
    """Enforce the invariants every map-host consumer relies on."""
    from agentworks.resources.kind import KIND_REGISTRY
    from agentworks.schema._shape import Collection, shape_of
    from agentworks.schema.reference import RefRelationship

    claimed: dict[tuple[str, str], str] = {}
    for descriptor in descriptors:
        schema = descriptor.mapping_schema
        host = descriptor.mapping_host
        if (schema is None) != (host is None):
            raise StateError(f"{descriptor.kind} must declare mapping_schema and mapping_host together")
        if host is None:
            continue
        strategy = KIND_REGISTRY.get(host.host_kind)
        if strategy is None or strategy.category != "declarable":
            raise StateError(
                f"{descriptor.kind} mapping host kind {host.host_kind!r} is not a declarable resource kind"
            )
        model = getattr(strategy, "model", None)
        field = getattr(model, "model_fields", {}).get(host.field_name)
        if field is None or shape_of(field).collection is not Collection.MAPPING:
            raise StateError(
                f"{descriptor.kind} mapping host field {host.host_kind}.{host.field_name} is not mapping-shaped"
            )
        key = (host.host_kind, host.field_name)
        previous = claimed.get(key)
        if previous is not None:
            raise StateError(
                f"{descriptor.kind} and {previous} both claim mapping host {host.host_kind}.{host.field_name}"
            )
        claimed[key] = descriptor.kind
        if host.key_reference.relationship is not RefRelationship.USES:
            raise StateError(f"{descriptor.kind} mapping host keys must use the USES relationship")
        target = KIND_REGISTRY.get(host.key_reference.kind)
        if target is None:
            raise StateError(
                f"{descriptor.kind} mapping host key target {host.key_reference.kind!r} is not a resource kind"
            )
        if target.miss_policy != "error":
            raise StateError(
                f"{descriptor.kind} mapping host key target {host.key_reference.kind!r} must use miss_policy='error'"
            )
