"""Workspace template resolution and processing.

Orchestrates inheritance (depth-first, left-to-right), model-directed merging,
and the built-in empty template fallback. The template models own field
policy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentworks.artifacts.declarations import ArtifactsConfig
from agentworks.errors import ConfigError, NotFoundError, unknown_template_error

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database
    from agentworks.declared_files.entry import FileEntry
    from agentworks.env.entry import EnvEntry
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig
    from agentworks.workspaces.template import WorkspaceTemplate


@dataclass
class ResolvedTemplate:
    """A fully resolved workspace template with all inheritance applied."""

    name: str
    repo: str | None = None
    git_user_name: str | None = None
    git_user_email: str | None = None
    features: dict[str, CapabilityConfig] = field(default_factory=dict)
    harness_integrations: dict[str, CapabilityConfig] = field(default_factory=dict)
    artifacts: ArtifactsConfig = field(default_factory=ArtifactsConfig)
    env: dict[str, EnvEntry] = field(default_factory=dict)
    files: dict[str, FileEntry] = field(default_factory=dict)


def resolve_from_dict(
    templates: dict[str, WorkspaceTemplate],
    template_name: str | None = None,
    *,
    overlay: WorkspaceTemplate | None = None,
    instance_name: str | None = None,
) -> ResolvedTemplate:
    """Resolve a workspace template from a templates dict.

    Selection order:
    1. Explicit template_name
    2. "default" template if it exists
    3. Built-in empty template (no repo)
    """
    return resolve_from_dict_with_provenance(
        templates,
        template_name,
        overlay=overlay,
        instance_name=instance_name,
    ).value


def resolve_from_dict_with_provenance(
    templates: dict[str, WorkspaceTemplate],
    template_name: str | None = None,
    *,
    overlay: WorkspaceTemplate | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[ResolvedTemplate]:
    if template_name is not None and template_name != "default":
        if template_name not in templates:
            raise unknown_template_error(
                kind="workspace-template",
                label="workspace template",
                name=template_name,
                available=templates,
            )
        return _resolve_with_provenance(templates, template_name, overlay=overlay, instance_name=instance_name)

    if "default" in templates:
        return _resolve_with_provenance(templates, "default", overlay=overlay, instance_name=instance_name)

    return _resolve_with_provenance({}, "default", overlay=overlay, instance_name=instance_name)


def resolve_template(
    registry: Registry,
    template_name: str | None = None,
    *,
    overlay: WorkspaceTemplate | None = None,
    instance_name: str | None = None,
) -> ResolvedTemplate:
    """Resolve a workspace template by name from the Registry."""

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
    overlay: WorkspaceTemplate | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[ResolvedTemplate]:
    from agentworks.resources.access import kind_dict

    return resolve_from_dict_with_provenance(
        kind_dict(registry, "workspace-template"),
        template_name,
        overlay=overlay,
        instance_name=instance_name,
    )


def resolve_live_template(
    db: Database,
    registry: Registry,
    instance_name: str,
    template_name: str | None,
) -> ResolvedTemplate:
    """Resolve a persisted workspace's template chain plus its stored final layer."""
    return resolve_live_template_with_provenance(db, registry, instance_name, template_name).value


def resolve_live_template_with_provenance(
    db: Database,
    registry: Registry,
    instance_name: str,
    template_name: str | None,
) -> LayeredResolution[ResolvedTemplate]:
    """Resolve a persisted workspace and retain its layer provenance."""
    from typing import cast

    from agentworks.instance_specs import get_instance_overlay

    overlay = get_instance_overlay(db, "workspace", instance_name)
    if overlay is None:
        return resolve_template_with_provenance(registry, template_name)
    declaration = cast("WorkspaceTemplate", overlay.declaration)
    try:
        return resolve_template_with_provenance(
            registry,
            template_name,
            overlay=declaration,
            instance_name=instance_name,
        )
    except NotFoundError:
        return _resolve_with_provenance(
            {},
            "default" if template_name is None else template_name,
            overlay=declaration,
            instance_name=instance_name,
        )


def resolve_strict_template_with_provenance(
    db: Database,
    registry: Registry,
    instance_name: str,
    template_name: str | None,
) -> LayeredResolution[ResolvedTemplate]:
    """Resolve a persisted workspace's binding strictly: its selected template with its stored overlay.

    Unlike :func:`resolve_live_template_with_provenance`, a selected template
    that no longer exists is ``NotFoundError``, never the overlay alone, which
    would leave the template's declared files undeclared and so removed.
    """
    from agentworks.instance_specs import get_instance_overlay
    from agentworks.workspaces.template import WorkspaceTemplate

    overlay = get_instance_overlay(db, "workspace", instance_name)
    declaration = None if overlay is None else overlay.declaration
    if declaration is not None and not isinstance(declaration, WorkspaceTemplate):
        raise AssertionError("a workspace overlay must decode to a workspace template")
    return resolve_template_with_provenance(registry, template_name, overlay=declaration, instance_name=instance_name)


def resolve_ws_template_env_or_empty(
    registry: Registry,
    template_name: str | None,
) -> dict[str, EnvEntry]:
    """Return config-only workspace template env, or empty when unavailable.

    Copied workspaces carry a synthetic template marker, and a stored template
    can later disappear from config. Keep this compatibility helper for callers
    that have no live workspace identity with which to load a desired overlay.
    """
    try:
        return resolve_template(registry, template_name).env
    except (ValueError, ConfigError, NotFoundError):
        return {}


def effective_template(templates: Mapping[str, WorkspaceTemplate], name: str) -> ResolvedTemplate:
    """The effective (merged) declaration of ``name``, for the finalize
    passes. TOTAL; see ``vms/templates.effective_template`` for why the
    degradation on a cyclic chain is never observed."""
    return effective_template_with_provenance(templates, name).value


def effective_template_with_provenance(
    templates: Mapping[str, WorkspaceTemplate],
    name: str,
) -> LayeredResolution[ResolvedTemplate]:
    """The total finalize view with the provenance of every surviving value."""
    from agentworks.errors import InheritanceCycleError
    from agentworks.resources.inheritance import LayeredResolution

    try:
        return _resolve_with_provenance(templates, name)
    except InheritanceCycleError:
        return LayeredResolution(ResolvedTemplate(name=name), {})


def _resolve(
    templates: Mapping[str, WorkspaceTemplate],
    name: str,
    *,
    overlay: WorkspaceTemplate | None = None,
    instance_name: str | None = None,
) -> ResolvedTemplate:
    """Resolve ``name``'s chain, defaults applied: one accumulator folded
    over the chain's declarations using their model-directed policies. See
    ``vms.templates._resolve_from_dict`` for why the fold reads the
    DECLARATIONS rather than each parent's resolved template.
    """
    return _resolve_with_provenance(
        templates,
        name,
        overlay=overlay,
        instance_name=instance_name,
    ).value


def _resolve_with_provenance(
    templates: Mapping[str, WorkspaceTemplate],
    name: str,
    *,
    overlay: WorkspaceTemplate | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[ResolvedTemplate]:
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
            LayerSource(LayerSourceKind.TEMPLATE, "workspace-template", layer.name),
            layer,
        )
        for layer in resolution_layers(templates, name, "workspace-template")
    ]
    if overlay is not None:
        layers.append(
            DeclarationLayer(
                LayerSource(LayerSourceKind.INSTANCE, "workspace", instance_name or overlay.name),
                overlay,
            )
        )
    return run_layer_fold(
        ResolvedTemplate(name=name),
        layers,
        partial(merge_resolved_template_layer, facet="workspace"),
        default_paths=resolved_spec_default_paths(ResolvedTemplate),
        default_resource_kind="workspace-template",
        default_name=name,
    )
