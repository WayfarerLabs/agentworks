"""Strict instance-overlay input, typed codecs, and value-safe disposition output."""

from __future__ import annotations

import json
import math
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING, cast

from agentworks.db.instance_state import InstanceKind, JsonObject, VersionedPayload
from agentworks.errors import StateError, ValidationError
from agentworks.instance_overlay_codec import (
    OVERLAY_EXCLUDED_FIELDS,
    RefusedSourceFieldsError,
    UnsupportedOverlayFieldsError,
    refused_source_fields,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from pydantic import BaseModel

    from agentworks.agents.template import AgentTemplate
    from agentworks.capabilities.descriptor import Facet
    from agentworks.db import Database, DesiredOverlayRecord
    from agentworks.declared_resource import DeclaredResource
    from agentworks.resources.reference import ResourceReference
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig
    from agentworks.sessions.template import SessionTemplate
    from agentworks.vms.admin import AdminConfig
    from agentworks.vms.template import VMTemplate
    from agentworks.workspaces.template import WorkspaceTemplate

_NON_VM_RECORD_PAYLOAD_VERSION = 1
_LEGACY_VM_RECORD_PAYLOAD_VERSION = 1
_VM_RECORD_PAYLOAD_VERSION = 2
_VM_COMPONENT_PAYLOAD_VERSION = 1
_STORED_LAYER_FACETS: dict[str, Facet] = {"agent": "user", "workspace": "workspace"}
"""The facet each non-VM stored layer's activations validate at (a VM's admin layer is ``user``).

A session's stored layer is not here: its feature activations are bound, and so validated,
when the spec is accepted and again at every launch (``sessions.manager._spec``, ``_runtime``)."""


@dataclass(frozen=True)
class InstanceOverlay[T: BaseModel]:
    """One domain-validated partial declaration and its canonical payload."""

    instance_kind: InstanceKind
    declaration: T
    payload: VersionedPayload

    @property
    def fields(self) -> tuple[str, ...]:
        return tuple(sorted(self.payload.value))


@dataclass(frozen=True)
class VMInstanceOverlays:
    """The independently typed VM and admin layers stored as one decision."""

    vm: InstanceOverlay[VMTemplate] | None
    admin: AdminConfig | None
    payload: VersionedPayload

    @property
    def fields(self) -> tuple[str, ...]:
        vm_fields = () if self.vm is None else tuple(f"vm.{field}" for field in self.vm.fields)
        admin_fields = (
            () if self.admin is None else tuple(f"admin.{field}" for field in _admin_overlay_fields(self.admin))
        )
        return tuple(sorted((*vm_fields, *admin_fields)))


class OverlayDisposition(StrEnum):
    SET = "set"
    RETAINED = "retained"
    REPLACED = "replaced"
    CLEARED = "cleared"
    EXPLICITLY_ABSENT = "explicitly absent"


@dataclass(frozen=True)
class OverlayOutcome:
    """The final retained declaration state to report after lifecycle handling."""

    disposition: OverlayDisposition
    fields: tuple[str, ...] = ()


class UnsupportedStoredOverlayError(StateError):
    """Stored desired state was written for a declaration schema this release cannot read."""


class ExplicitReplacementRequired(UnsupportedStoredOverlayError):
    """Stored desired state holds a value this release retired; an explicit replacement or clear supersedes it."""


class ActivationMapMigrationRequired(ExplicitReplacementRequired):
    """A saved activation list needs an explicit replacement with map semantics."""


class StoredSourceReferenceRefused(ExplicitReplacementRequired):
    """A stored overlay holds source references this release refuses; ``fields`` names them, never a value."""

    def __init__(self, message: str, *, fields: tuple[str, ...], entity_kind: str, entity_name: str, hint: str) -> None:
        super().__init__(message, entity_kind=entity_kind, entity_name=entity_name, hint=hint)
        self.fields = fields


VM_ADMIN_REPLACEMENT_REMEDY = (
    "Use 'agw vm reinit' with --admin-spec containing the complete replacement admin spec, "
    "or --admin-spec '{}' to clear it."
)
"""How an operator supersedes a VM's stored admin layer that needs an explicit replacement."""

_ACTIVATION_MIGRATION_REMEDY = (
    "Back up the state database and explicitly migrate the saved instance spec to activation maps "
    "before using this resource, or recreate the resource with the new config."
)
"""How an operator supersedes a saved activation list in a layer no command replaces."""


def _replacement_remedy(instance_kind: str) -> str:
    """How an operator supersedes a stored overlay of ``instance_kind`` that needs an explicit replacement.

    A VM's admin layer has its own remedy (``VM_ADMIN_REPLACEMENT_REMEDY``).
    """
    if instance_kind == "agent":
        return (
            "Use 'agw agent reinit' with --spec containing the complete replacement instance spec, "
            "or --spec '{}' to clear it."
        )
    return (
        "Back up the state database and explicitly migrate the saved instance spec "
        "before using this resource, or recreate the resource with the new config."
    )


def _refused_sources(record: DesiredOverlayRecord, fields: tuple[str, ...], hint: str) -> StoredSourceReferenceRefused:
    return StoredSourceReferenceRefused(
        f"stored {record.instance_kind} {record.instance_name!r} instance spec holds a source reference this "
        f"release refuses ({', '.join(fields)})",
        fields=fields,
        entity_kind=record.instance_kind,
        entity_name=record.instance_name,
        hint=hint,
    )


def _refused_activation_sources(declaration: BaseModel, *, facet: Facet, owner: tuple[str, str]) -> list[str]:
    """The activation source fields of a stored layer that this release refuses, over every activation field.

    The layer codec keeps each activation's config opaque; the registry
    validates it against its capability when it publishes the owner. A
    source the release now refuses, such as a harness settings ``source``,
    would surface there as a config error with no repair, so the decode
    classifies it first. A stored layer may omit what its template
    supplies, so a missing field does not count against it. Any other
    config failure is left to that validation, as before. Only seated
    capabilities are checked; every command seats them when it loads its
    registry, before any decode.
    """
    from pydantic import ValidationError as PydanticValidationError

    from agentworks.capabilities.activations import setup_activation_fields
    from agentworks.capabilities.config import validate_capability_config
    from agentworks.errors import ConfigError
    from agentworks.schema import RefOwner

    fields: list[str] = []
    for activation_field in setup_activation_fields():
        activations: Mapping[str, CapabilityConfig | None] = getattr(declaration, activation_field.name, None) or {}
        for name, config in activations.items():
            if config is None:
                continue
            try:
                validate_capability_config(
                    kind=activation_field.kind, name=name, facet=facet, config=config.config, owner=RefOwner(*owner)
                )
            except ConfigError as error:
                cause = error.__cause__
                if not isinstance(cause, PydanticValidationError):
                    continue
                fields.extend(
                    f"{activation_field.name}.{name}.{field}" for field in refused_source_fields(cause, layer=True)
                )
    return fields


def parse_instance_spec(instance_kind: InstanceKind, value: str) -> InstanceOverlay[BaseModel]:
    """Parse an operator's strict inline JSON spec, reporting its deprecated settings."""
    from agentworks.declared_resource import DeclaredResource

    overlay = _decode_instance_spec(instance_kind, value)
    if isinstance(overlay.declaration, DeclaredResource):
        _report_deprecated_fields(instance_kind, overlay.declaration)
    return overlay


def _report_deprecated_fields(label: str, declaration: DeclaredResource) -> None:
    from agentworks import output

    for field, guidance in declaration.deprecated_fields().items():
        output.deprecation(
            f"{label} instance spec field {field} is deprecated: {guidance}",
            key=f"instance-spec:{label}:{field}",
        )


def _decode_instance_spec(instance_kind: InstanceKind, value: str) -> InstanceOverlay[BaseModel]:
    """Parse strict inline JSON and validate it through the kind's spec model."""
    raw = _parse_json_object(value)
    forbidden = sorted(OVERLAY_EXCLUDED_FIELDS.intersection(raw))
    if forbidden:
        names = ", ".join(forbidden)
        raise ValidationError(
            f"{instance_kind} instance spec cannot declare framework fields: {names}",
            entity_kind=instance_kind,
        )
    codec = _codec(instance_kind)
    declaration = codec.decode(raw)
    canonical = codec.encode(declaration)
    payload_version = _VM_COMPONENT_PAYLOAD_VERSION if instance_kind == "vm" else _NON_VM_RECORD_PAYLOAD_VERSION
    return InstanceOverlay(instance_kind, declaration, VersionedPayload(payload_version, canonical))


def parse_vm_instance_specs(
    spec: str | None,
    admin_spec: str | None,
) -> VMInstanceOverlays | None:
    """Parse the two independently typed final layers of a VM declaration."""
    if spec is None and admin_spec is None:
        return None

    vm_overlay = None
    if spec is not None:
        parsed_vm = parse_instance_spec("vm", spec)
        if parsed_vm.payload.value:
            vm_overlay = cast("InstanceOverlay[VMTemplate]", parsed_vm)

    admin = None if admin_spec is None else parse_admin_instance_spec(admin_spec)

    if vm_overlay is None and admin is None:
        return None
    return _vm_instance_overlays(vm_overlay, admin)


def parse_admin_instance_spec(value: str) -> AdminConfig | None:
    """Parse a VM admin layer from strict inline JSON, reporting its deprecated settings.

    ``None`` when it declares no field.
    """
    raw_admin = _parse_json_object(value)
    _refuse_framework_fields("VM admin", raw_admin)
    from agentworks.vms import instance_overlay as vm_codec

    parsed_admin = vm_codec.decode_admin_overlay(raw_admin)
    _report_deprecated_fields("VM admin", parsed_admin)
    return parsed_admin if vm_codec.encode_admin_overlay(parsed_admin) else None


def decode_stored_overlay(
    record: DesiredOverlayRecord, *, legacy_user_base: dict[str, CapabilityConfig] | None = None
) -> InstanceOverlay[BaseModel] | VMInstanceOverlays:
    """Decode a persisted overlay at the state-database trust boundary."""
    from agentworks.legacy_claude import LegacyClaudeContextRequired, legacy_component, translated_record

    if legacy_component(record) is not None:
        decoded = decode_stored_overlay(translated_record(record, legacy_user_base))
        if legacy_user_base is None:
            raise LegacyClaudeContextRequired("stored Claude setup needs its selected template before conversion")
        return decoded
    if record.instance_kind == "vm":
        return decode_stored_vm_overlays(record)
    if record.payload.payload_version != _NON_VM_RECORD_PAYLOAD_VERSION:
        raise UnsupportedStoredOverlayError(
            f"stored {record.instance_kind} {record.instance_name!r} instance spec uses "
            f"unsupported payload version {record.payload.payload_version}",
            entity_kind=record.instance_kind,
            entity_name=record.instance_name,
            hint="Upgrade Agentworks to a compatible or newer release before applying this instance spec.",
        )
    raw = record.payload.value
    # A retired list permits explicit replacement only if the rest is readable.
    readable = (
        {key: value for key, value in raw.items() if key != "harness_integrations"}
        if isinstance(raw.get("harness_integrations"), list)
        else raw
    )
    try:
        encoded = json.dumps(
            readable,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        parsed = _decode_instance_spec(record.instance_kind, encoded)
    except RefusedSourceFieldsError as error:
        raise _refused_sources(record, error.fields, _replacement_remedy(record.instance_kind)) from None
    except UnsupportedOverlayFieldsError as error:
        raise UnsupportedStoredOverlayError(
            f"stored {record.instance_kind} {record.instance_name!r} instance spec uses unsupported fields: {error}",
            entity_kind=record.instance_kind,
            entity_name=record.instance_name,
            hint="Upgrade Agentworks to a compatible or newer release before applying this instance spec.",
        ) from error
    except ValidationError as error:
        raise StateError(
            f"stored {record.instance_kind} {record.instance_name!r} instance spec is invalid: {error}",
            entity_kind=record.instance_kind,
            entity_name=record.instance_name,
            hint="Back up the state database before repairing it, or restore a known-good backup.",
        ) from error
    _refuse_stored_activation_list(
        record,
        raw,
        remedy=_replacement_remedy("agent") if record.instance_kind == "agent" else _ACTIVATION_MIGRATION_REMEDY,
    )
    facet = _STORED_LAYER_FACETS.get(record.instance_kind)
    if facet is not None:
        owner = (record.instance_kind, record.instance_name)
        refused = _refused_activation_sources(parsed.declaration, facet=facet, owner=owner)
        if refused:
            raise _refused_sources(record, tuple(refused), _replacement_remedy(record.instance_kind))
    return parsed


def decode_stored_vm_overlays(
    record: DesiredOverlayRecord, *, legacy_user_base: dict[str, CapabilityConfig] | None = None
) -> VMInstanceOverlays:
    """Decode one persisted composite VM declaration at its trust boundary."""
    if record.instance_kind != "vm":
        raise TypeError("a VM desired declaration requires a VM record")
    from agentworks.legacy_claude import LegacyClaudeContextRequired, legacy_component, translated_record

    if legacy_component(record) is not None:
        decoded = decode_stored_vm_overlays(translated_record(record, legacy_user_base))
        if legacy_user_base is None:
            raise LegacyClaudeContextRequired("stored Claude setup needs its selected admin template before conversion")
        return decoded
    if record.payload.payload_version == _LEGACY_VM_RECORD_PAYLOAD_VERSION:
        return _decode_legacy_stored_vm_overlay(record)
    if record.payload.payload_version != _VM_RECORD_PAYLOAD_VERSION:
        raise _unsupported_stored_overlay(record, f"unsupported payload version {record.payload.payload_version}")

    raw = record.payload.value
    supported = {"vm", "admin"}
    unknown = sorted(set(raw) - supported)
    if unknown:
        raise _unsupported_stored_overlay(record, f"unsupported fields: {', '.join(unknown)}")
    raw_vm = raw.get("vm")
    raw_admin = raw.get("admin")
    if isinstance(raw_vm, dict):
        _refuse_stored_activation_list(record, raw_vm, remedy=_ACTIVATION_MIGRATION_REMEDY)
    if isinstance(raw_admin, dict):
        _refuse_stored_activation_list(record, raw_admin, remedy=VM_ADMIN_REPLACEMENT_REMEDY)
    component_unknown: list[str] = []
    if isinstance(raw_vm, dict):
        component_unknown.extend(f"vm.{field}" for field in _unknown_vm_component_fields(raw_vm))
    if isinstance(raw_admin, dict):
        component_unknown.extend(f"admin.{field}" for field in _unknown_admin_component_fields(raw_admin))
    if component_unknown:
        raise _unsupported_stored_overlay(record, f"unsupported fields: {', '.join(component_unknown)}")
    if set(raw) != supported:
        raise _malformed_stored_overlay(record, "payload must contain both vm and admin components")
    vm_overlay: InstanceOverlay[VMTemplate] | None = None
    admin: AdminConfig | None = None
    unsupported: list[ValidationError] = []
    refused: list[str] = []
    malformed: list[ValidationError] = []

    if not isinstance(raw_vm, dict):
        malformed.append(ValidationError("vm component must be a JSON object", entity_kind="vm"))
    else:
        try:
            vm_overlay = _decode_stored_vm_component(raw_vm)
        except UnsupportedOverlayFieldsError as error:
            unsupported.append(error)
        except ValidationError as error:
            malformed.append(error)

    if not isinstance(raw_admin, dict):
        malformed.append(ValidationError("admin component must be a JSON object", entity_kind="vm"))
    else:
        from agentworks.vms import instance_overlay as vm_codec

        try:
            _validate_json_tree(raw_admin)
            _refuse_framework_fields("VM admin", raw_admin)
            parsed_admin = vm_codec.decode_admin_overlay(raw_admin)
            if vm_codec.encode_admin_overlay(parsed_admin):
                admin = parsed_admin
                refused.extend(
                    f"admin.{field}"
                    for field in _refused_activation_sources(
                        parsed_admin, facet="user", owner=("vm", record.instance_name)
                    )
                )
        except RefusedSourceFieldsError as error:
            refused.extend(f"admin.{field}" for field in error.fields)
        except UnsupportedOverlayFieldsError as error:
            unsupported.append(error)
        except ValidationError as error:
            malformed.append(error)

    # Schema evolution wins over apparent corruption: an unknown component
    # schema may make a sibling shape valid, so this release cannot repair it.
    if unsupported:
        raise _unsupported_stored_overlay(record, f"unsupported fields: {unsupported[0]}") from unsupported[0]
    if refused and not malformed:
        # Only the admin layer holds source references, so its remedy is the repair.
        raise _refused_sources(record, tuple(refused), VM_ADMIN_REPLACEMENT_REMEDY)
    if malformed:
        raise _malformed_stored_overlay(record, str(malformed[0])) from malformed[0]
    return _vm_instance_overlays(vm_overlay, admin)


def _refuse_stored_activation_list(record: DesiredOverlayRecord, raw: JsonObject, *, remedy: str) -> None:
    """Refuse a saved list whose replacement semantics cannot be preserved by map conversion; ``remedy`` repairs it."""
    if not isinstance(raw.get("harness_integrations"), list):
        return
    raise ActivationMapMigrationRequired(
        f"stored {record.instance_kind} {record.instance_name!r} uses the retired harness activation list format",
        entity_kind=record.instance_kind,
        entity_name=record.instance_name,
        hint=f"{remedy} Maps merge inherited activations; old lists replaced them as a whole.",
    )


def get_instance_overlay(
    db: Database,
    instance_kind: InstanceKind,
    instance_name: str,
    *,
    legacy_user_base: dict[str, CapabilityConfig] | None = None,
) -> InstanceOverlay[BaseModel] | None:
    record = db.instance_state.get_desired_overlay(instance_kind, instance_name)
    if record is None:
        return None
    if instance_kind == "vm":
        return cast(
            "InstanceOverlay[BaseModel] | None", decode_stored_vm_overlays(record, legacy_user_base=legacy_user_base).vm
        )
    return cast("InstanceOverlay[BaseModel]", decode_stored_overlay(record, legacy_user_base=legacy_user_base))


def get_vm_instance_overlays(
    db: Database, instance_name: str, *, legacy_user_base: dict[str, CapabilityConfig] | None = None
) -> VMInstanceOverlays | None:
    """Load both final VM declaration components from their one desired row."""
    record = db.instance_state.get_desired_overlay("vm", instance_name)
    return None if record is None else decode_stored_vm_overlays(record, legacy_user_base=legacy_user_base)


def persist_creation_overlay(
    db: Database,
    instance_kind: InstanceKind,
    instance_name: str,
    overlay: InstanceOverlay[BaseModel] | None,
) -> OverlayOutcome | None:
    """Persist a nonempty non-VM layer inside the caller's owner transaction."""
    if instance_kind == "vm":
        # A VM component payload is not a complete VM record payload.
        raise TypeError("VM creation overlays require persist_vm_creation_overlays")
    if overlay is None or not overlay.payload.value:
        return None
    db.instance_state.put_desired_overlay(instance_kind, instance_name, overlay.payload)
    return OverlayOutcome(OverlayDisposition.SET, overlay.fields)


def persist_vm_creation_overlays(
    db: Database,
    instance_name: str,
    overlays: VMInstanceOverlays | None,
) -> OverlayOutcome | None:
    """Persist both nonempty VM layers inside the owner's transaction."""
    if overlays is None:
        return None
    db.instance_state.put_desired_overlay("vm", instance_name, overlays.payload)
    return OverlayOutcome(OverlayDisposition.SET, overlays.fields)


def replace_vm_admin_overlay(db: Database, instance_name: str, admin: AdminConfig | None) -> OverlayOutcome:
    """Replace a VM's stored admin layer with ``admin``, or clear it when ``None``, keeping its VM layer.

    This is ``vm reinit --admin-spec``; the caller's outer transaction holds
    it with any admin-template re-point. What the stored layers may hold is
    :func:`vm_layer_kept_by_admin_spec`'s rule. A clear leaves a payload-v2
    record in its cleared form, so it also repairs one missing its admin
    component. The outcome names admin fields only.
    """
    prior = db.instance_state.get_desired_overlay("vm", instance_name)
    vm_overlay = None if prior is None else vm_layer_kept_by_admin_spec(prior, clearing=admin is None)
    prior_admin_fields = () if prior is None else _stored_admin_field_names(prior)
    if admin is None:
        # A payload-v2 record is rewritten whenever it is not already its cleared form, which also
        # repairs one missing its admin component; payload v1 has no admin layer to clear.
        if prior is not None and prior.payload.payload_version == _VM_RECORD_PAYLOAD_VERSION:
            cleared = None if vm_overlay is None else _vm_instance_overlays(vm_overlay, None).payload
            if cleared is None:
                db.instance_state.clear_desired_overlay("vm", instance_name)
            elif cleared != prior.payload:
                db.instance_state.put_desired_overlay("vm", instance_name, cleared)
        if not prior_admin_fields:
            return OverlayOutcome(OverlayDisposition.EXPLICITLY_ABSENT)
        return OverlayOutcome(OverlayDisposition.CLEARED, prior_admin_fields)
    overlays = _vm_instance_overlays(vm_overlay, admin)
    db.instance_state.put_desired_overlay("vm", instance_name, overlays.payload)
    disposition = OverlayDisposition.REPLACED if prior_admin_fields else OverlayDisposition.SET
    return OverlayOutcome(disposition, admin_overlay_field_names(admin))


def admin_overlay_field_names(admin: AdminConfig) -> tuple[str, ...]:
    """Name an admin layer's fields as a VM record's outcome reports them."""
    return tuple(f"admin.{field}" for field in _admin_overlay_fields(admin))


def vm_layer_kept_by_admin_spec(record: DesiredOverlayRecord, *, clearing: bool) -> InstanceOverlay[VMTemplate] | None:
    """The VM layer ``vm reinit --admin-spec`` keeps, once the stored admin layer it supersedes is allowed to go.

    The admin layer gets the tolerance ``agent reinit --spec`` gives its
    layer (``replace_agent_overlay``): a replacement supersedes one that
    raises ``ExplicitReplacementRequired``, and a clear (``clearing``) any
    ``UnsupportedStoredOverlayError``; a malformed admin layer, and on a
    replacement one written by a newer release, refuse with their own hint.
    A legacy Claude admin layer is superseded without its conversion. The
    VM layer is decoded with every check the whole record gets and refuses
    whatever it cannot read, since keeping it is part of the decision.
    """
    from agentworks.legacy_claude import LegacyClaudeContextRequired

    tolerated = UnsupportedStoredOverlayError if clearing else ExplicitReplacementRequired
    if record.payload.payload_version == _VM_RECORD_PAYLOAD_VERSION:
        admin_only = {"vm": {}, "admin": record.payload.value.get("admin", {})}
        try:
            with suppress(LegacyClaudeContextRequired):
                decode_stored_vm_overlays(
                    replace(record, payload=VersionedPayload(_VM_RECORD_PAYLOAD_VERSION, admin_only))
                )
        except tolerated:
            pass
    return _stored_vm_layer(record)


def _stored_vm_layer(record: DesiredOverlayRecord) -> InstanceOverlay[VMTemplate] | None:
    """The VM layer of a stored VM record, decoded with every check the whole record gets, its admin layer unread."""
    value = record.payload.value
    if record.payload.payload_version == _VM_RECORD_PAYLOAD_VERSION:
        value = {**value, "admin": {}}
    vm_only = replace(record, payload=VersionedPayload(record.payload.payload_version, value))
    return decode_stored_vm_overlays(vm_only).vm


def _stored_admin_field_names(record: DesiredOverlayRecord) -> tuple[str, ...]:
    """Name a stored admin layer's top-level fields without decoding it (payload v1 has no admin layer)."""
    if record.payload.payload_version != _VM_RECORD_PAYLOAD_VERSION:
        return ()
    component = record.payload.value.get("admin")
    if not isinstance(component, dict):
        return ()
    return tuple(sorted(f"admin.{field}" for field in component))


def refuse_orphan_creation_state(
    db: Database,
    instance_kind: InstanceKind,
    instance_name: str,
) -> None:
    """Refuse silently adopting desired state whose owner no longer exists."""
    if _instance_owner(db, instance_kind, instance_name) is not None:
        return
    if db.instance_state.has_instance_records(instance_kind, instance_name):
        raise StateError(
            f"cannot create {instance_kind} {instance_name!r}: orphan instance-state records already exist",
            entity_kind=instance_kind,
            entity_name=instance_name,
            hint="Back up the state database before repairing or removing the orphan record.",
        )


def replace_agent_overlay(
    db: Database,
    instance_name: str,
    overlay: InstanceOverlay[BaseModel] | None,
    *,
    supplied: bool,
) -> OverlayOutcome | None:
    """Apply agent-reinit retain, replace, and clear semantics in an outer transaction."""
    from agentworks.legacy_claude import LegacyClaudeContextRequired

    if supplied and overlay is not None and not overlay.payload.value:
        prior_record = db.instance_state.get_desired_overlay("agent", instance_name)
        if prior_record is None:
            return OverlayOutcome(OverlayDisposition.EXPLICITLY_ABSENT)
        try:
            prior_fields = decode_stored_overlay(prior_record).fields
        except UnsupportedStoredOverlayError:
            prior_fields = ()
        except LegacyClaudeContextRequired:
            prior_fields = tuple(sorted(prior_record.payload.value))
        db.instance_state.clear_desired_overlay("agent", instance_name)
        return OverlayOutcome(OverlayDisposition.CLEARED, prior_fields)

    prior = db.instance_state.get_desired_overlay("agent", instance_name)
    if prior is not None:
        try:
            with suppress(LegacyClaudeContextRequired):
                decode_stored_overlay(prior)
        except ExplicitReplacementRequired:
            if not supplied:
                raise
    if not supplied:
        if prior is None:
            return None
        return OverlayOutcome(OverlayDisposition.RETAINED, tuple(sorted(prior.payload.value)))
    if overlay is None:
        raise TypeError("a supplied instance spec must be parsed")
    db.instance_state.put_desired_overlay("agent", instance_name, overlay.payload)
    disposition = OverlayDisposition.SET if prior is None else OverlayDisposition.REPLACED
    return OverlayOutcome(disposition, overlay.fields)


def render_overlay_outcome(outcome: OverlayOutcome | None) -> None:
    """Render field names only, never values that may contain plaintext environment data."""
    if outcome is None:
        return
    from agentworks import output

    fields = f" (fields: {', '.join(outcome.fields)})" if outcome.fields else ""
    output.info(f"Instance spec: {outcome.disposition.value}{fields}")


def render_retained_creation_overlay(
    db: Database,
    instance_kind: InstanceKind,
    instance_name: str,
) -> None:
    """Report a created layer only when its owner and desired row remain."""
    if _instance_owner(db, instance_kind, instance_name) is None:
        return
    if instance_kind == "vm":
        overlays = get_vm_instance_overlays(db, instance_name)
        if overlays is not None:
            render_overlay_outcome(OverlayOutcome(OverlayDisposition.SET, overlays.fields))
        return
    overlay = get_instance_overlay(db, instance_kind, instance_name)
    if overlay is not None:
        render_overlay_outcome(OverlayOutcome(OverlayDisposition.SET, overlay.fields))


def _instance_owner(db: Database, instance_kind: InstanceKind, instance_name: str) -> object | None:
    return {
        "vm": db.get_vm,
        "workspace": db.get_workspace,
        "agent": db.get_agent,
        "session": db.get_session,
    }[instance_kind](instance_name)


@contextmanager
def report_overlay_outcome(outcome: OverlayOutcome | None) -> Iterator[None]:
    """Render retained desired state after the guarded lifecycle settles."""
    try:
        yield
    finally:
        render_overlay_outcome(outcome)


def ensure_effective_references_enabled(
    registry: Registry,
    references: tuple[ResourceReference, ...],
) -> None:
    """Use-gate declarable references in an effective instance layer."""
    from agentworks.resources.access import ensure_recipe_enabled
    from agentworks.resources.kind import KIND_REGISTRY

    for reference in references:
        handler = KIND_REGISTRY.get(reference.kind)
        if handler is not None and handler.category == "declarable":
            ensure_recipe_enabled(registry, reference.kind, reference.name)
        if reference.declared_by is not None:
            declared_kind, declared_name = reference.declared_by
            declared_handler = KIND_REGISTRY.get(declared_kind)
            if declared_handler is not None and declared_handler.category == "declarable":
                ensure_recipe_enabled(registry, declared_kind, declared_name)


def _parse_json_object(value: str) -> JsonObject:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("instance spec must be a nonempty inline JSON object")

    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, item in pairs:
            if key in result:
                raise ValidationError(f"instance spec contains duplicate object member {key!r}")
            result[key] = item
        return result

    def reject_constant(constant: str) -> None:
        raise ValidationError(f"instance spec contains non-finite number {constant}")

    decoder = json.JSONDecoder(object_pairs_hook=unique_object, parse_constant=reject_constant)
    buffer = value.strip()
    try:
        decoded, end = decoder.raw_decode(buffer)
    except ValidationError:
        raise
    except (json.JSONDecodeError, RecursionError, UnicodeDecodeError) as error:
        raise ValidationError(f"instance spec is not valid JSON: {error}") from None
    except ValueError:
        raise ValidationError("instance spec contains an unsupported JSON number") from None
    if buffer[end:].strip():
        raise ValidationError("instance spec contains trailing data")
    if not isinstance(decoded, dict):
        raise ValidationError("instance spec must be a JSON object")
    _validate_json_tree(decoded)
    return cast("JsonObject", decoded)


def _refuse_framework_fields(label: str, raw: JsonObject) -> None:
    forbidden = sorted(OVERLAY_EXCLUDED_FIELDS.intersection(raw))
    if forbidden:
        raise ValidationError(
            f"{label} instance spec cannot declare framework fields: {', '.join(forbidden)}",
            entity_kind="vm",
        )


def _admin_overlay_fields(admin: AdminConfig) -> tuple[str, ...]:
    from agentworks.vms import instance_overlay as vm_codec

    return tuple(sorted(vm_codec.encode_admin_overlay(admin)))


def _vm_instance_overlays(
    vm: InstanceOverlay[VMTemplate] | None,
    admin: AdminConfig | None,
) -> VMInstanceOverlays:
    from agentworks.vms import instance_overlay as vm_codec

    value: JsonObject = {
        "vm": {} if vm is None else vm.payload.value,
        "admin": {} if admin is None else vm_codec.encode_admin_overlay(admin),
    }
    return VMInstanceOverlays(vm, admin, VersionedPayload(_VM_RECORD_PAYLOAD_VERSION, value))


def _decode_legacy_stored_vm_overlay(record: DesiredOverlayRecord) -> VMInstanceOverlays:
    """Read the payload-v1 flat VM layer written before paired admin layers."""
    _refuse_stored_activation_list(record, record.payload.value, remedy=_ACTIVATION_MIGRATION_REMEDY)
    try:
        unknown = _unknown_vm_component_fields(record.payload.value)
        if unknown:
            raise UnsupportedOverlayFieldsError(
                f"VM instance spec has unsupported fields: {', '.join(unknown)}",
                entity_kind="vm",
            )
        vm = _decode_stored_vm_component(record.payload.value)
    except UnsupportedOverlayFieldsError as error:
        raise _unsupported_stored_overlay(record, f"unsupported fields: {error}") from error
    except ValidationError as error:
        raise _malformed_stored_overlay(record, str(error)) from error
    return _vm_instance_overlays(vm, None)


def _decode_stored_vm_component(raw: JsonObject) -> InstanceOverlay[VMTemplate] | None:
    """Strictly decode one stored VM component without text round-tripping."""
    _validate_json_tree(raw)
    _refuse_framework_fields("VM", raw)
    from agentworks.vms import instance_overlay as vm_codec

    declaration = vm_codec.decode_overlay(raw)
    canonical = vm_codec.encode_overlay(declaration)
    if not canonical:
        return None
    return InstanceOverlay("vm", declaration, VersionedPayload(_VM_COMPONENT_PAYLOAD_VERSION, canonical))


def _unknown_vm_component_fields(raw: JsonObject) -> tuple[str, ...]:
    from agentworks.vms.template import VMTemplate

    return tuple(sorted(set(raw) - VMTemplate.accepted_names() - OVERLAY_EXCLUDED_FIELDS))


def _unknown_admin_component_fields(raw: JsonObject) -> tuple[str, ...]:
    from agentworks.vms.admin import AdminConfig

    return tuple(sorted(set(raw) - AdminConfig.accepted_names() - OVERLAY_EXCLUDED_FIELDS))


def _unsupported_stored_overlay(record: DesiredOverlayRecord, detail: str) -> UnsupportedStoredOverlayError:
    return UnsupportedStoredOverlayError(
        f"stored VM {record.instance_name!r} instance spec uses {detail}",
        entity_kind="vm",
        entity_name=record.instance_name,
        hint="Upgrade Agentworks to a compatible or newer release before applying this instance spec.",
    )


def _malformed_stored_overlay(record: DesiredOverlayRecord, detail: str) -> StateError:
    return StateError(
        f"stored VM {record.instance_name!r} instance spec is invalid: {detail}",
        entity_kind="vm",
        entity_name=record.instance_name,
        hint="Back up the state database before repairing it, or restore a known-good backup.",
    )


def _validate_json_tree(value: object) -> None:
    from agentworks.capabilities.activations import setup_activation_fields

    activation_fields = {field.name for field in setup_activation_fields()}
    pending: list[tuple[object, tuple[str, ...]]] = [(value, ())]
    while pending:
        item, path = pending.pop()
        if item is None:
            # Each call validates one owning component. Null opts out of an
            # activation or clears that component's inherited artifact selections.
            if (
                (len(path) == 2 and path[0] in activation_fields)
                or path in (("artifacts", "declare"), ("artifacts", "bundles"))
                or path == ("harness_integration", "enabled_workarounds")
                or (len(path) == 3 and path[0] == "harness_integrations" and path[2] in ("marketplaces", "plugins"))
            ):
                continue
            location = ".".join(path) or "<root>"
            raise ValidationError(f"instance spec cannot contain null at {location}")
        if isinstance(item, float) and not math.isfinite(item):
            location = ".".join(path) or "<root>"
            raise ValidationError(f"instance spec contains a non-finite number at {location}")
        if isinstance(item, list):
            pending.extend((child, (*path, str(index))) for index, child in reversed(list(enumerate(item))))
        elif isinstance(item, dict):
            pending.extend((child, (*path, key)) for key, child in reversed(list(item.items())))


@dataclass(frozen=True)
class _OverlayCodec:
    decode: Callable[[JsonObject], BaseModel]
    encode: Callable[[BaseModel], JsonObject]


def _codec(instance_kind: InstanceKind) -> _OverlayCodec:
    if instance_kind == "vm":
        from agentworks.vms import instance_overlay as vm_codec

        return _OverlayCodec(
            vm_codec.decode_overlay,
            lambda model: vm_codec.encode_overlay(cast("VMTemplate", model)),
        )
    if instance_kind == "workspace":
        from agentworks.workspaces import instance_overlay as workspace_codec

        return _OverlayCodec(
            workspace_codec.decode_overlay,
            lambda model: workspace_codec.encode_overlay(cast("WorkspaceTemplate", model)),
        )
    if instance_kind == "agent":
        from agentworks.agents import instance_overlay as agent_codec

        return _OverlayCodec(
            agent_codec.decode_overlay,
            lambda model: agent_codec.encode_overlay(cast("AgentTemplate", model)),
        )
    from agentworks.sessions import instance_overlay as session_codec

    return _OverlayCodec(
        session_codec.decode_overlay,
        lambda model: session_codec.encode_overlay(cast("SessionTemplate", model)),
    )
