"""Shared projection from typed template declarations to resolved layers."""

from __future__ import annotations

from dataclasses import MISSING, Field, fields, replace
from typing import TYPE_CHECKING, Any, Final, cast

from agentworks.declared_files.entry import FileEntry
from agentworks.env.entry import EnvEntry

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import BaseModel

    from agentworks.capabilities.descriptor import Facet
    from agentworks.resources.inheritance import LayerContribution
    from agentworks.schema import AgwRootModel

ENTRY_TABLE_FIELDS: Final[Mapping[str, type[AgwRootModel[Any]]]] = {"env": EnvEntry, "files": FileEntry}
"""The declaration fields holding a table of entries, each with its entry model.

Each merges by key with whole-entry replacement. A merge works on plain data,
so it dumps each table's entries before merging and validates them back after.
"""


def merge_resolved_template_layer[T](
    target: T,
    declaration: BaseModel,
    _source: object,
    *,
    facet: Facet,
) -> tuple[T, tuple[LayerContribution, ...]]:
    """Merge one declaration onto a dataclass-backed resolved template.

    The declaration and resolved forms intentionally need not expose identical
    fields. Framework-only declaration fields stay outside the resolved value,
    while resolved-only defaults remain on the accumulator. Shared fields are
    merged according to the declaration model, with ``None`` retaining its
    domain meaning of absence.
    """
    from agentworks.artifacts.declarations import ArtifactsConfig
    from agentworks.capabilities.activations import merge_activation_layer, setup_activation_fields
    from agentworks.instance_overlay_codec import OVERLAY_EXCLUDED_FIELDS

    declaration_fields = type(declaration).model_fields
    merge_fields = tuple(
        field
        for field in fields(cast("Any", target))
        if field.name in declaration_fields and field.name not in OVERLAY_EXCLUDED_FIELDS
    )
    merge_field_names = frozenset(field.name for field in merge_fields)
    previous = {field.name: getattr(target, field.name) for field in merge_fields}
    if "artifacts" in merge_field_names:
        previous["artifacts"] = cast("ArtifactsConfig", previous["artifacts"]).model_dump(mode="python")
    for name in ENTRY_TABLE_FIELDS.keys() & merge_field_names:
        table = cast("dict[str, BaseModel]", previous[name])
        previous[name] = {key: entry.model_dump(mode="python") for key, entry in table.items()}
    dumped = declaration.model_dump(
        mode="python",
        exclude=set(OVERLAY_EXCLUDED_FIELDS),
        exclude_unset=True,
    )
    authored = {name: value for name, value in dumped.items() if name in merge_field_names and value is not None}
    raw, operations = merge_activation_layer(
        type(declaration),
        previous,
        authored,
        facet=facet,
        fields=tuple(field for field in setup_activation_fields() if field.name in merge_field_names),
    )
    for field in merge_fields:
        if field.name not in raw:
            raw[field.name] = _field_default(field)
    if "artifacts" in raw:
        raw["artifacts"] = ArtifactsConfig.model_validate(raw["artifacts"])
    for name, entry_model in ENTRY_TABLE_FIELDS.items():
        if name in raw:
            raw[name] = {
                key: entry_model.model_validate(value) for key, value in cast("dict[str, object]", raw[name]).items()
            }
    return cast("T", replace(cast("Any", target), **raw)), operations


def _field_default(field: Field[Any]) -> object:
    """Materialize one resolved dataclass default after root replacement."""
    if field.default is not MISSING:
        return field.default
    if field.default_factory is not MISSING:
        return field.default_factory()
    raise AssertionError(f"shared resolved field {field.name!r} has no default")
