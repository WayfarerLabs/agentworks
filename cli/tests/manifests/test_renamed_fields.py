"""A field's former name still declares it, with a deprecation, wherever an operator or the state store supplies it."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from jsonschema import Draft202012Validator

from agentworks import output
from agentworks.db import DesiredOverlayRecord
from agentworks.db.instance_state import VersionedPayload
from agentworks.errors import ConfigError, ValidationError
from agentworks.instance_specs import (
    InstanceOverlay,
    VMInstanceOverlays,
    decode_stored_overlay,
    parse_admin_instance_spec,
    parse_instance_spec,
)
from agentworks.manifests import load_manifests
from agentworks.manifests.emit import document_schema

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from agentworks.db.instance_state import JsonObject
    from agentworks.manifests import ManifestSet
    from tests.conftest import CapturedOutput

FORMER, NAME = "mise_install_before", "mise_minimum_release_age"
KINDS = ["admin-template", "agent-template"]


def _document(kind: str, spec: Mapping[str, object]) -> dict[str, object]:
    return {"apiVersion": "agentworks/v1", "kind": kind, "metadata": {"name": "default"}, "spec": spec}


def _load(directory: Path, kind: str, spec: Mapping[str, object]) -> ManifestSet:
    (directory / "res.yaml").write_text(json.dumps(_document(kind, spec)))
    return load_manifests(directory)


@pytest.mark.parametrize("kind", KINDS)
def test_a_manifest_using_the_former_name_sets_the_field_and_is_deprecated(tmp_path: Path, kind: str) -> None:
    former = _load(tmp_path, kind, {FORMER: "30d"})
    (deprecation,) = former.deprecations
    (row,) = (entry.resource for entry in former.entries)
    assert FORMER in deprecation and NAME in deprecation
    assert row.RENAMED_FIELDS[FORMER].removal_release in deprecation

    current = _load(tmp_path, kind, {NAME: "30d"})
    assert not current.deprecations
    for manifests in (former, current):
        (row,) = (entry.resource for entry in manifests.entries)
        assert row.model_dump(exclude_unset=True, include={NAME, FORMER}) == {NAME: "30d"}


@pytest.mark.parametrize("kind", KINDS)
def test_the_editor_schema_accepts_the_former_name_as_deprecated(kind: str) -> None:
    validator = Draft202012Validator(document_schema(kind))
    for spec, valid in (({FORMER: "30d"}, True), ({NAME: "30d"}, True), ({FORMER: 30}, False)):
        assert validator.is_valid(_document(kind, spec)) is valid
    properties = [
        definition["properties"]
        for definition in document_schema(kind)["$defs"].values()
        if NAME in definition.get("properties", {})
    ]
    assert [(entry[FORMER].get("deprecated"), entry[NAME].get("deprecated")) for entry in properties] == [(True, None)]


@pytest.mark.parametrize("kind", KINDS)
def test_a_manifest_setting_both_names_is_refused(tmp_path: Path, kind: str) -> None:
    with pytest.raises(ConfigError) as refused:
        _load(tmp_path, kind, {FORMER: "30d", NAME: "30d"})

    assert FORMER in str(refused.value) and NAME in str(refused.value)


def _deprecations(captured: CapturedOutput) -> list[str]:
    return [line.message for line in captured.emissions if line.role is output.Role.WARNING and FORMER in line.message]


def test_an_instance_spec_using_the_former_name_is_deprecated_and_stores_the_current_one(
    captured_output: CapturedOutput,
) -> None:
    agent = parse_instance_spec("agent", json.dumps({FORMER: "30d"}))
    assert agent.payload.value == {NAME: "30d"}
    assert len(_deprecations(captured_output)) == 1

    admin = parse_admin_instance_spec(json.dumps({FORMER: "30d"}))
    assert admin is not None and admin.mise_minimum_release_age == "30d"
    assert len(_deprecations(captured_output)) == 2

    with pytest.raises(ValidationError) as refused:
        parse_instance_spec("agent", json.dumps({FORMER: "30d", NAME: "30d"}))
    assert FORMER in str(refused.value) and NAME in str(refused.value)


def test_a_stored_instance_spec_using_the_former_name_still_decodes_without_a_warning(
    captured_output: CapturedOutput,
) -> None:
    agent = decode_stored_overlay(DesiredOverlayRecord("agent", "dev", VersionedPayload(1, {FORMER: "30d"}), ""))
    assert isinstance(agent, InstanceOverlay)
    assert agent.payload.value == {NAME: "30d"}

    components: JsonObject = {"vm": {}, "admin": {FORMER: "30d"}}
    vm = decode_stored_overlay(DesiredOverlayRecord("vm", "box", VersionedPayload(2, components), ""))
    assert isinstance(vm, VMInstanceOverlays) and vm.admin is not None
    assert vm.admin.mise_minimum_release_age == "30d"

    assert not _deprecations(captured_output)
