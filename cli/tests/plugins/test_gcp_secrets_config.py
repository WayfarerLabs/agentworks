"""Closed GCP source/mapping declarations and offline plugin composition."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from agentworks.bootstrap import build_registry
from agentworks.plugins.gcp.secrets import GcpSecretManagerBackend
from agentworks.plugins.gcp.secrets_config import GcpSecretMapping, GcpSecretSourceConfig
from agentworks.resources.graph import Enablement


@pytest.mark.parametrize(
    "mapping",
    [
        "token",
        {"name": "token"},
        {"name": "token", "version": "123"},
        {"name": "token", "version": "release"},
        {"labels": {"application": "bot", "empty": "", "équipe": "東京"}},
    ],
)
def test_mapping_accepts_native_direct_and_label_forms(mapping: object) -> None:
    value = GcpSecretMapping.model_validate(mapping)
    assert GcpSecretManagerBackend.describe_lookup("logical", value).identifier


@pytest.mark.parametrize(
    "mapping",
    [
        {},
        {"name": "token", "labels": {"app": "bot"}},
        {"labels": {"app": "bot"}, "version": "latest"},
        {"labels": {}},
        {"tags": ["app"]},
        {"labels": {"Upper": "bad"}},
        {"labels": {"app": "UPPER"}},
        {"labels": {"app": "bad\nvalue"}},
        {"labels": {"9app": "bot"}},
        {"labels": {"app": "x" * 64}},
        {"labels": {f"key{i}": "" for i in range(65)}},
        {"labels": {"界" * 43: ""}},
        "projects/project/secrets/token",
        {"name": "token", "version": "0"},
        {"name": "token", "version": "9alias"},
        {"name": "token", "extra": "bad"},
    ],
)
def test_invalid_or_mixed_mappings_fail_at_declaration_boundary(mapping: object) -> None:
    with pytest.raises(ValidationError):
        GcpSecretMapping.model_validate(mapping)


@pytest.mark.parametrize(
    "changes",
    [
        {"project": "bad/project"},
        {"project": "abc"},
        {"location": "global"},
        {"location": "../region"},
        {"endpoint": "https://attacker.invalid"},
        {"credentials": "inline"},
    ],
)
def test_source_address_is_explicit_and_closed(changes: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        GcpSecretSourceConfig.model_validate({"name": "gcp-secret-manager", "project": "test-project", **changes})


def test_regional_and_global_resources_and_canonical_numeric_project() -> None:
    global_source = GcpSecretSourceConfig(name="gcp-secret-manager", project="test-project")
    regional = GcpSecretSourceConfig(name="gcp-secret-manager", project="12345", location="europe-west1")
    assert global_source.parent == "projects/test-project"
    assert global_source.endpoint == "secretmanager.googleapis.com"
    assert global_source.accepts_resource("projects/12345/secrets/token")
    assert not global_source.accepts_resource("projects/foreign-project/secrets/token")
    assert not global_source.accepts_resource("projects/test-project/locations/us-east1/secrets/token")
    assert regional.accepts_resource("projects/12345/locations/europe-west1/secrets/token")
    assert not regional.accepts_resource("projects/67890/locations/europe-west1/secrets/token")


def test_default_registry_knows_backend_but_requires_gcp_opt_in(tmp_path) -> None:
    from tests.plugins.test_gcp import _config

    disabled = build_registry(_config(tmp_path))
    enabled = build_registry(_config(tmp_path, enabled=True))
    assert disabled.graph.enablement_of("secret-backend", "gcp-secret-manager") is Enablement.disabled
    assert enabled.graph.enablement_of("secret-backend", "gcp-secret-manager") is Enablement.enabled


def test_emitted_schema_has_exclusive_closed_arms_and_label_bounds() -> None:
    schema = GcpSecretMapping.model_json_schema()
    assert len(schema["oneOf"]) == 2
    definitions = schema["$defs"]
    label_arm = definitions["GcpSecretLabelLookup"]
    assert label_arm["additionalProperties"] is False
    assert label_arm["required"] == ["labels"]
    labels = label_arm["properties"]["labels"]
    assert labels["minProperties"] == 1 and labels["maxProperties"] == 64
    assert labels["additionalProperties"]["maxLength"] == 63
    name_arm = definitions["GcpSecretNameLookup"]["anyOf"]
    assert name_arm[0]["type"] == "string"
    assert name_arm[1]["additionalProperties"] is False
    assert set(name_arm[1]["properties"]) == {"name", "version"}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("a²", "²"),
        ("界Ⅷ", "Ⅷ"),
        ("é١", "١"),
        ("界", ""),
        ("a" * 63, "x" * 63),
        ("界" * 42 + "a", "界" * 42 + "aa"),
    ],
)
def test_native_unicode_label_categories_and_length_boundaries(key: str, value: str) -> None:
    mapping = GcpSecretMapping.model_validate({"labels": {key: value}})
    assert mapping.model_dump() == {"labels": {key: value}}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("ʰapp", ""),
        ("aʰ", ""),
        ("app", "ʰ"),
        ("²app", ""),
        ("Ⅷapp", ""),
        ("App", ""),
        ("á", ""),
        ("a" * 64, ""),
        ("a", "x" * 64),
        ("a", "界" * 43),
    ],
)
def test_non_native_unicode_labels_and_excess_lengths_are_rejected(key: str, value: str) -> None:
    with pytest.raises(ValidationError):
        GcpSecretMapping.model_validate({"labels": {key: value}})
