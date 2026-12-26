"""VM template resolution and processing.

Orchestrates inheritance (depth-first, left-to-right), model-directed merging,
and the built-in default template fallback. The template models own field
policy. Follows the same pattern as workspace templates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentworks.artifacts.declarations import ArtifactsConfig
from agentworks.errors import unknown_template_error

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database
    from agentworks.declared_files.entry import FileEntry
    from agentworks.env.entry import EnvEntry
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig
    from agentworks.vms.template import VMTemplate


@dataclass
class ResolvedVMTemplate:
    """A fully resolved VM template with all inheritance applied."""

    name: str
    # Provisioning. No site field: placement is host/operator-scoped
    # (--site / defaults.site / the infer-prompt model), never template
    # state.
    cpus: int = 4
    memory: int = 8
    disk: int = 50
    swap: int = 4
    # System-wide init
    mise_enabled: bool = True
    apt: list[str] = field(default_factory=list)
    apt_packages: list[str] = field(default_factory=list)
    snap: list[str] = field(default_factory=list)
    system_install_commands: list[str] = field(default_factory=list)
    # Env (declared per-template; merged child-overrides-parent)
    features: dict[str, CapabilityConfig] = field(default_factory=dict)
    harness_integrations: dict[str, CapabilityConfig] = field(default_factory=dict)
    artifacts: ArtifactsConfig = field(default_factory=ArtifactsConfig)
    env: dict[str, EnvEntry] = field(default_factory=dict)
    files: dict[str, FileEntry] = field(default_factory=dict)
    # Secret name for the Tailscale auth key (default ``"tailscale-auth-key"``).
    # Inheritance applies like other scalar fields: child overrides parent.
    tailscale_auth_key: str = "tailscale-auth-key"


def resolve_from_dict(
    templates: dict[str, VMTemplate],
    template_name: str | None = None,
    *,
    overlay: VMTemplate | None = None,
    instance_name: str | None = None,
) -> ResolvedVMTemplate:
    """Resolve a VM template from a templates dict (no Config required).

    Used during config loading to resolve the default template eagerly.
    """
    return resolve_from_dict_with_provenance(
        templates,
        template_name,
        overlay=overlay,
        instance_name=instance_name,
    ).value


def resolve_from_dict_with_provenance(
    templates: dict[str, VMTemplate],
    template_name: str | None = None,
    *,
    overlay: VMTemplate | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[ResolvedVMTemplate]:
    """Resolve VM declarations while retaining per-value layer provenance."""
    if template_name is not None and template_name != "default":
        if template_name not in templates:
            raise unknown_template_error(
                kind="vm-template",
                label="VM template",
                name=template_name,
                available=templates,
            )
        return _resolve_with_provenance(templates, template_name, overlay=overlay, instance_name=instance_name)

    if "default" in templates:
        return _resolve_with_provenance(templates, "default", overlay=overlay, instance_name=instance_name)

    return _resolve_with_provenance({}, "default", overlay=overlay, instance_name=instance_name)


def _resolve_from_dict(
    templates: Mapping[str, VMTemplate],
    name: str,
    *,
    overlay: VMTemplate | None = None,
    instance_name: str | None = None,
) -> ResolvedVMTemplate:
    """Resolve ``name``'s chain, defaults applied.

    ONE accumulator, folded over the chain's declarations. That is what
    keeps a silent parent silent: every write goes through
    :func:`~agentworks.template_layers.merge_resolved_template_layer`,
    which skips an undeclared field, so there is
    never a second defaults-applied template for a later parent to
    overwrite an earlier one's real value with. Resolving each parent to
    its own ``ResolvedVMTemplate`` first would destroy that distinction
    before the merge could read it, since a resolved template cannot say
    which of its values it was given and which it defaulted to.

    A name with no row resolves to the built-in defaults, via an empty
    chain.
    """
    return _resolve_with_provenance(
        templates,
        name,
        overlay=overlay,
        instance_name=instance_name,
    ).value


def _resolve_with_provenance(
    templates: Mapping[str, VMTemplate],
    name: str,
    *,
    overlay: VMTemplate | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[ResolvedVMTemplate]:
    # Imported here, not at module level: ``agentworks.resources``'s package
    # init loads every kind module, and every kind module reaches this one.
    from functools import partial

    from agentworks.resources.inheritance import (
        DeclarationLayer,
        LayerSource,
        LayerSourceKind,
        resolution_layers,
        run_layer_fold,
    )
    from agentworks.resources.resolved_spec import resolved_spec_default_paths
    from agentworks.template_layers import merge_resolved_template_layer

    layers = [
        DeclarationLayer(
            LayerSource(LayerSourceKind.TEMPLATE, "vm-template", layer.name),
            layer,
        )
        for layer in resolution_layers(templates, name, "vm-template")
    ]
    if overlay is not None:
        layers.append(
            DeclarationLayer(
                LayerSource(LayerSourceKind.INSTANCE, "vm", instance_name or overlay.name),
                overlay,
            )
        )
    return run_layer_fold(
        ResolvedVMTemplate(name=name),
        layers,
        partial(merge_resolved_template_layer, facet="vm"),
        default_paths=resolved_spec_default_paths(ResolvedVMTemplate),
        default_resource_kind="vm-template",
        default_name=name,
    )


def effective_template(templates: Mapping[str, VMTemplate], name: str) -> ResolvedVMTemplate:
    """The effective (merged) declaration of ``name``, for the finalize
    passes.

    Distinct from :func:`resolve_from_dict` in exactly one way, which is
    the reason it exists: it is TOTAL. ``dependencies`` must never raise
    (the graph is built before anything is validated), and the only thing
    the merge can raise on is a cyclic chain, which has no effective
    declaration to compute. Degrading to the kind's defaults is safe
    because the value is provably never observed: a degraded row implies a
    loop among present nodes, and finalize's cycle pass raises on it
    before the graph is built, let alone read.
    """
    return effective_template_with_provenance(templates, name).value


def effective_template_with_provenance(
    templates: Mapping[str, VMTemplate],
    name: str,
) -> LayeredResolution[ResolvedVMTemplate]:
    """The total finalize view with the provenance of every surviving value."""
    from agentworks.errors import InheritanceCycleError
    from agentworks.resources.inheritance import LayeredResolution

    try:
        return _resolve_with_provenance(templates, name)
    except InheritanceCycleError:
        return LayeredResolution(ResolvedVMTemplate(name=name), {})


def resolve_template(
    registry: Registry,
    template_name: str | None = None,
    *,
    overlay: VMTemplate | None = None,
    instance_name: str | None = None,
) -> ResolvedVMTemplate:
    """Resolve a VM template by name, applying inheritance.

    Selection order:
    1. Explicit template_name
    2. "default" template if it exists
    3. Built-in default template
    """

    return resolve_template_with_provenance(
        registry,
        template_name,
        overlay=overlay,
        instance_name=instance_name,
    ).value


def resolve_template_with_provenance(
    registry: Registry,
    template_name: str | None = None,
    *,
    overlay: VMTemplate | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[ResolvedVMTemplate]:
    from agentworks.resources.access import kind_dict

    return resolve_from_dict_with_provenance(
        kind_dict(registry, "vm-template"),
        template_name,
        overlay=overlay,
        instance_name=instance_name,
    )


def resolve_live_template(
    db: Database,
    registry: Registry,
    instance_name: str,
    template_name: str | None,
) -> ResolvedVMTemplate:
    """Resolve a persisted VM's template chain plus its stored final layer."""
    from agentworks.vms.admin_templates import get_live_overlays

    row = db.get_vm(instance_name)
    overlays = get_live_overlays(db, registry, instance_name, None if row is None else row.admin_template)
    overlay = None if overlays is None else overlays.vm
    if overlay is None:
        return resolve_template(registry, template_name)
    return resolve_template(
        registry,
        template_name,
        overlay=overlay.declaration,
        instance_name=instance_name,
    )


def resolve_live_template_with_provenance(
    db: Database,
    registry: Registry,
    instance_name: str,
    template_name: str | None,
) -> LayeredResolution[ResolvedVMTemplate]:
    """Resolve a persisted VM and retain its template/instance provenance."""
    from agentworks.vms.admin_templates import get_live_overlays

    row = db.get_vm(instance_name)
    overlays = get_live_overlays(db, registry, instance_name, None if row is None else row.admin_template)
    overlay = None if overlays is None else overlays.vm
    return resolve_template_with_provenance(
        registry,
        template_name,
        overlay=None if overlay is None else overlay.declaration,
        instance_name=instance_name,
    )
