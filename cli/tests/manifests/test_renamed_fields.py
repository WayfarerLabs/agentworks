"""A field's former name still declares it, with a deprecation, wherever an operator or the state store supplies it."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from agentworks import output
from agentworks.db import DesiredOverlayRecord
from agentworks.db.instance_state import VersionedPayload
from agentworks.errors import ConfigError, ValidationError
from agentworks.instance_specs import (
    InstanceOverlay,
    decode_stored_overlay,
    parse_admin_instance_spec,
    parse_instance_spec,
)
from agentworks.manifests import load_manifests

if TYPE_CHECKING:
    from pathlib import Path

    from tests.conftest import CapturedOutput

FORMER, NAME = "mise_install_before", "mise_minimum_release_age"
KINDS = ["admin-template", "agent-template"]


def _document(directory: Path, kind: str, spec: dict[str, str]) -> Path:
    (directory / "res.yaml").write_text(
        json.dumps({"apiVersion": "agentworks/v1", "kind": kind, "metadata": {"name": "default"}, "spec": spec})
    )
    return directory


@pytest.mark.parametrize("kind", KINDS)
def test_a_manifest_using_the_former_name_sets_the_field_and_is_deprecated(tmp_path: Path, kind: str) -> None:
    former = load_manifests(_document(tmp_path, kind, {FORMER: "30d"}))
    (deprecation,) = former.deprecations
    assert FORMER in deprecation and NAME in deprecation

    current = load_manifests(_document(tmp_path, kind, {NAME: "30d"}))
    assert not current.deprecations
    for manifests in (former, current):
        (row,) = (entry.resource for entry in manifests.entries)
        assert row.model_dump(exclude_unset=True, include={NAME, FORMER}) == {NAME: "30d"}


@pytest.mark.parametrize("kind", KINDS)
def test_a_manifest_setting_both_names_is_refused(tmp_path: Path, kind: str) -> None:
    with pytest.raises(ConfigError) as refused:
        load_manifests(_document(tmp_path, kind, {FORMER: "30d", NAME: "30d"}))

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
    record = DesiredOverlayRecord("agent", "dev", VersionedPayload(1, {FORMER: "30d"}), "")

    decoded = decode_stored_overlay(record)

    assert isinstance(decoded, InstanceOverlay)
    assert decoded.payload.value == {NAME: "30d"}
    assert not _deprecations(captured_output)
