"""Agent template resolution and processing.

Orchestrates inheritance (depth-first, left-to-right), model-directed merging,
and the built-in default template fallback. The template models own field
policy. Follows the same pattern as VM and workspace templates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentworks.artifacts.declarations import ArtifactsConfig
from agentworks.errors import unknown_template_error

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.agents.template import AgentTemplate
    from agentworks.db import Database
    from agentworks.declared_files.entry import FileEntry
    from agentworks.env.entry import EnvEntry
    from agentworks.execution.requests import AccountShell
    from agentworks.instance_specs import InstanceOverlay
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig


@dataclass
class ResolvedAgentTemplate:
    """A fully resolved agent template with all inheritance applied."""

    name: str
    shell: AccountShell = "bash"
    git_credentials: list[str] = field(default_factory=list)
    user_install_commands: list[str] = field(default_factory=list)
    dotfiles_source: str | None = None
    dotfiles_destination: str = "~/.dotfiles"
    dotfiles_install_cmd: str = "./install.sh"
    mise_activate: bool = True
    mise_packages: list[str] = field(default_factory=list)
    mise_lockfile: str | None = None
    mise_allow_unlocked: bool = False
    mise_minimum_release_age: str = "7d"
    mise_prune_on_reinit: bool = True
    npm_enabled: bool = True
    npm_packages: list[str] = field(default_factory=list)
    npm_min_release_age_days: int = 7
    features: dict[str, CapabilityConfig] = field(default_factory=dict)
    harness_integrations: dict[str, CapabilityConfig] = field(default_factory=dict)
    artifacts: ArtifactsConfig = field(default_factory=ArtifactsConfig)
    env: dict[str, EnvEntry] = field(default_factory=dict)
    files: dict[str, FileEntry] = field(default_factory=dict)


def resolve_from_dict(
    templates: dict[str, AgentTemplate],
    template_name: str | None = None,
    *,
    overlay: AgentTemplate | None = None,
    instance_name: str | None = None,
) -> ResolvedAgentTemplate:
    """Resolve an agent template from a templates dict (no Config required)."""
    return resolve_from_dict_with_provenance(
        templates,
        template_name,
        overlay=overlay,
        instance_name=instance_name,
    ).value


def resolve_from_dict_with_provenance(
    templates: dict[str, AgentTemplate],
    template_name: str | None = None,
    *,
    overlay: AgentTemplate | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[ResolvedAgentTemplate]:
    if template_name is not None and template_name != "default":
        if template_name not in templates:
            raise unknown_template_error(
                kind="agent-template",
                label="agent template",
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
    overlay: AgentTemplate | None = None,
    instance_name: str | None = None,
) -> ResolvedAgentTemplate:
    """Resolve an agent template by name, applying inheritance."""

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
    overlay: AgentTemplate | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[ResolvedAgentTemplate]:
    from agentworks.resources.access import kind_dict

    return resolve_from_dict_with_provenance(
        kind_dict(registry, "agent-template"),
        template_name,
        overlay=overlay,
        instance_name=instance_name,
    )


def resolve_live_template(
    db: Database,
    registry: Registry,
    instance_name: str,
    template_name: str | None,
) -> ResolvedAgentTemplate:
    """Resolve a persisted agent's template chain plus its stored final layer."""
    return resolve_live_template_with_provenance(db, registry, instance_name, template_name).value


def resolve_live_template_with_provenance(
    db: Database,
    registry: Registry,
    instance_name: str,
    template_name: str | None,
) -> LayeredResolution[ResolvedAgentTemplate]:
    """Resolve a persisted agent and retain its layer provenance."""
    from typing import cast

    from agentworks.instance_specs import decode_stored_overlay
    from agentworks.legacy_claude import legacy_component

    record = db.instance_state.get_desired_overlay("agent", instance_name)
    overlay = None
    if record is not None:
        base = (
            resolve_template(registry, template_name).harness_integrations
            if legacy_component(record) is not None
            else None
        )
        overlay = cast("InstanceOverlay[AgentTemplate]", decode_stored_overlay(record, legacy_user_base=base))
    return resolve_template_with_provenance(
        registry,
        template_name,
        overlay=None if overlay is None else overlay.declaration,
        instance_name=instance_name,
    )


def effective_template(templates: Mapping[str, AgentTemplate], name: str) -> ResolvedAgentTemplate:
    """The effective (merged) declaration of ``name``, for the finalize
    passes. TOTAL; see ``vms/templates.effective_template`` for why the
    degradation on a cyclic chain is never observed."""
    return effective_template_with_provenance(templates, name).value


def effective_template_with_provenance(
    templates: Mapping[str, AgentTemplate],
    name: str,
) -> LayeredResolution[ResolvedAgentTemplate]:
    """The total finalize view with the provenance of every surviving value."""
    from agentworks.errors import InheritanceCycleError
    from agentworks.resources.inheritance import LayeredResolution

    try:
        return _resolve_with_provenance(templates, name)
    except InheritanceCycleError:
        return LayeredResolution(ResolvedAgentTemplate(name=name), {})


def _resolve(
    templates: Mapping[str, AgentTemplate],
    name: str,
    *,
    overlay: AgentTemplate | None = None,
    instance_name: str | None = None,
) -> ResolvedAgentTemplate:
    """Resolve ``name``'s chain, defaults applied: one accumulator folded
    over the chain's declarations. See ``vms.templates._resolve_from_dict``
    for why the fold reads the DECLARATIONS rather than each parent's
    resolved template.
    """
    return _resolve_with_provenance(
        templates,
        name,
        overlay=overlay,
        instance_name=instance_name,
    ).value


def _resolve_with_provenance(
    templates: Mapping[str, AgentTemplate],
    name: str,
    *,
    overlay: AgentTemplate | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[ResolvedAgentTemplate]:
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
            LayerSource(LayerSourceKind.TEMPLATE, "agent-template", layer.name),
            layer,
        )
        for layer in resolution_layers(templates, name, "agent-template")
    ]
    if overlay is not None:
        layers.append(
            DeclarationLayer(
                LayerSource(LayerSourceKind.INSTANCE, "agent", instance_name or overlay.name),
                overlay,
            )
        )
    return run_layer_fold(
        ResolvedAgentTemplate(name=name),
        layers,
        partial(merge_resolved_template_layer, facet="user"),
        default_paths=resolved_spec_default_paths(ResolvedAgentTemplate),
        default_resource_kind="agent-template",
        default_name=name,
    )
