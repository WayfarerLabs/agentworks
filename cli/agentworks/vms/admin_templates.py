"""Admin-template selection and per-VM final-layer resolution."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from pydantic import ValidationError as PydanticValidationError

from agentworks.errors import unknown_template_error

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database
    from agentworks.instance_specs import VMInstanceOverlays
    from agentworks.resources.inheritance import LayerContribution, LayeredResolution
    from agentworks.resources.registry import Registry
    from agentworks.vms.admin import AdminConfig


def resolve_template_with_provenance(
    registry: Registry,
    template_name: str | None = None,
    *,
    overlay: AdminConfig | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[AdminConfig]:
    """Resolve an admin template while retaining reference provenance."""
    from agentworks.resources.access import kind_dict

    return resolve_from_dict_with_provenance(
        kind_dict(registry, "admin-template"),
        template_name,
        overlay=overlay,
        instance_name=instance_name,
    )


def resolve_from_dict_with_provenance(
    templates: Mapping[str, AdminConfig],
    template_name: str | None = None,
    *,
    overlay: AdminConfig | None = None,
    instance_name: str | None = None,
) -> LayeredResolution[AdminConfig]:
    """Resolve an admin template from typed rows and retain provenance."""
    from agentworks.resources.inheritance import (
        DeclarationLayer,
        LayeredResolution,
        LayerSource,
        LayerSourceKind,
        run_layer_fold,
    )
    from agentworks.resources.resolved_spec import resolved_spec_default_paths
    from agentworks.vms.admin import AdminConfig

    selected = "default" if template_name is None else template_name
    declared = templates.get(selected)
    if declared is None and selected != "default":
        raise unknown_template_error(
            kind="admin-template",
            label="admin template",
            name=selected,
            available=templates,
        ) from None
    if declared is None:
        declared = AdminConfig()

    layers = [
        DeclarationLayer(
            LayerSource(LayerSourceKind.TEMPLATE, "admin-template", selected),
            declared,
        )
    ]
    if overlay is not None:
        layers.append(
            DeclarationLayer(
                LayerSource(LayerSourceKind.INSTANCE, "vm", instance_name or overlay.name),
                overlay,
            )
        )
    layered = run_layer_fold(
        AdminConfig(name=selected),
        layers,
        _merge_template,
        default_paths=resolved_spec_default_paths(AdminConfig),
        default_resource_kind="admin-template",
        default_name=selected,
    )
    try:
        from agentworks.instance_overlay_codec import OVERLAY_EXCLUDED_FIELDS

        effective = AdminConfig.model_validate(
            {
                "name": selected,
                **layered.value.model_dump(
                    mode="python",
                    exclude=set(OVERLAY_EXCLUDED_FIELDS),
                ),
            }
        )
    except PydanticValidationError as error:
        from agentworks.instance_overlay_codec import value_safe_model_validation_error

        raise value_safe_model_validation_error(
            error,
            "invalid effective VM admin spec",
            entity_kind="vm",
            entity_name=instance_name,
            classify_unsupported=False,
            custom_error_sanitizer=_safe_mise_validation_message,
        ) from None
    return LayeredResolution(effective, layered.provenance)


def _safe_mise_validation_message(error: object) -> str | None:
    """Map stable mise categories to value-safe operator reasons."""
    from agentworks.config.validation import MiseSettingsError, MiseSettingsErrorKind

    if not isinstance(error, MiseSettingsError):
        return None
    if error.kind is MiseSettingsErrorKind.PACKAGE_SYNTAX:
        return "mise_packages entries must use non-empty name@version syntax"
    if error.kind is MiseSettingsErrorKind.MINIMUM_RELEASE_AGE:
        return "mise_minimum_release_age must be a positive duration such as '7d' or an ISO date"
    return None


def resolve_live_template(
    db: Database,
    registry: Registry,
    instance_name: str,
    template_name: str | None,
) -> AdminConfig:
    """Resolve a VM's admin template plus its stored final admin layer."""
    return resolve_live_template_with_provenance(db, registry, instance_name, template_name).value


def resolve_live_template_with_provenance(
    db: Database,
    registry: Registry,
    instance_name: str,
    template_name: str | None,
) -> LayeredResolution[AdminConfig]:
    """Resolve a VM's admin declaration and retain its layer provenance."""
    overlays = get_live_overlays(db, registry, instance_name, template_name)
    return resolve_template_with_provenance(
        registry,
        template_name,
        overlay=None if overlays is None else overlays.admin,
        instance_name=instance_name,
    )


def get_live_overlays(
    db: Database, registry: Registry, instance_name: str, template_name: str | None
) -> VMInstanceOverlays | None:
    """Decode stored components with the selected admin template's base context."""
    from agentworks.instance_specs import decode_stored_vm_overlays
    from agentworks.legacy_claude import legacy_component

    record = db.instance_state.get_desired_overlay("vm", instance_name)
    if record is None:
        return None
    base = (
        resolve_template_with_provenance(registry, template_name).value.active_harness_integrations
        if legacy_component(record) is not None
        else None
    )
    return decode_stored_vm_overlays(record, legacy_user_base=base)


def _merge_template(
    target: AdminConfig,
    layer: AdminConfig,
    _source: object,
) -> tuple[AdminConfig, tuple[LayerContribution, ...]]:
    """Merge only fields explicitly authored by this admin declaration."""
    from agentworks.artifacts.declarations import ArtifactsConfig
    from agentworks.capabilities.activations import merge_activation_layer, setup_activation_fields
    from agentworks.instance_overlay_codec import OVERLAY_EXCLUDED_FIELDS
    from agentworks.template_layers import ENTRY_TABLE_FIELDS

    previous = target.model_dump(
        mode="python",
        exclude=set(OVERLAY_EXCLUDED_FIELDS),
    )
    authored = layer.model_dump(
        mode="python",
        exclude=set(OVERLAY_EXCLUDED_FIELDS),
        exclude_unset=True,
    )
    merged, operations = merge_activation_layer(
        type(layer), previous, authored, facet="user", fields=setup_activation_fields()
    )
    raw = merged
    defaults = type(target)(name=target.name).model_dump(
        mode="python",
        exclude=set(OVERLAY_EXCLUDED_FIELDS),
    )
    raw = {**defaults, **raw}
    raw["artifacts"] = ArtifactsConfig.model_validate(raw["artifacts"])
    for name, entry_model in ENTRY_TABLE_FIELDS.items():
        raw[name] = {
            key: entry_model.model_validate(value) for key, value in cast("dict[str, object]", raw[name]).items()
        }
    return target.model_copy(update=raw), operations
