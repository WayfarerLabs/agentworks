"""The feature kind's contract: registration conformance, activation maps, and the private env slot."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from pydantic import BaseModel

from agentworks.agents.template import AgentTemplate
from agentworks.agents.templates import resolve_from_dict_with_provenance as resolve_agent
from agentworks.capabilities.activations import merge_activation_layer, validate_activations
from agentworks.capabilities.conformance import conformance_error
from agentworks.capabilities.descriptor import descriptor_for
from agentworks.capabilities.feature import Feature, FeatureEmission
from agentworks.capabilities.feature.kinds import FEATURE_ACTIVATIONS
from agentworks.errors import ConfigError, StateError
from agentworks.instance_specs import (
    get_instance_overlay,
    get_vm_instance_overlays,
    parse_instance_spec,
    parse_vm_instance_specs,
    persist_creation_overlay,
    persist_vm_creation_overlays,
)
from agentworks.manifests.reference import implementation_reference, kind_reference
from agentworks.manifests.spec_model import spec_model
from agentworks.plugins import Plugin, PluginError, register_plugin
from agentworks.resources.graph import FinalizeContext
from agentworks.resources.live_publish import project_agent_live_resource
from agentworks.schema import AgwModel, CapabilityBlock, CapabilityConfig
from agentworks.sessions.template import SessionTemplate
from agentworks.sessions.templates import resolve_from_dict_with_provenance as resolve_session
from agentworks.vms.admin import AdminConfig
from agentworks.vms.admin_templates import resolve_from_dict_with_provenance as resolve_admin
from agentworks.vms.template import VMTemplate
from agentworks.vms.templates import resolve_from_dict_with_provenance as resolve_vm
from agentworks.workspaces.template import WorkspaceTemplate
from agentworks.workspaces.templates import resolve_from_dict_with_provenance as resolve_workspace
from tests.feature_fixtures import DoubleConfig, DoubleFeature, doubles
from tests.plugins._fixtures import ConformingFeature

if TYPE_CHECKING:
    from agentworks.db import Database

__all__ = ["doubles"]

_HOSTS = [
    (VMTemplate, resolve_vm, "vm-template", "vm"),
    (AgentTemplate, resolve_agent, "agent-template", "user"),
    (WorkspaceTemplate, resolve_workspace, "workspace-template", "workspace"),
]


def _feature(name: str, **members: object) -> type[Feature]:
    return type(name, (ConformingFeature,), {"name": name, "description": "A fixture feature", **members})


def _init(self: Feature, invocation: object) -> FeatureEmission:
    return FeatureEmission()


def _retire(self: Feature, invocation: object) -> None:
    return None


def _resolve(schema: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    """Follow a schema node through its nullable arm and reference to the object it describes."""
    arms = node.get("anyOf")
    if isinstance(arms, list):
        node = next(arm for arm in arms if arm.get("type") != "null")
    reference = node.get("$ref")
    if isinstance(reference, str):
        node = schema["$defs"][reference.rsplit("/", 1)[-1]]
    return node


# -- Registration conformance -------------------------------------------------


@pytest.mark.parametrize("facet", ["vm", "user"])
def test_an_init_without_its_retire_is_refused_at_registration(facet: str) -> None:
    descriptor = descriptor_for("feature")
    assert conformance_error(descriptor, _feature("half", **{f"{facet}_init": _init})) is not None
    whole = _feature("whole", **{f"{facet}_init": _init, f"{facet}_retire": _retire})
    assert conformance_error(descriptor, whole) is None
    with pytest.raises(PluginError):
        register_plugin(Plugin(name="half", capabilities={"feature": (_feature("half", **{f"{facet}_init": _init}),)}))


def test_a_workspace_init_needs_no_retire_and_no_facet_is_required() -> None:
    descriptor = descriptor_for("feature")
    assert conformance_error(descriptor, _feature("workspace-only", workspace_init=_init)) is None
    assert conformance_error(descriptor, _feature("nothing")) is None


@pytest.mark.parametrize("offered", [AgwModel, None])
def test_every_offered_model_carries_the_private_env_slot(offered: type[BaseModel] | None) -> None:
    feature = _feature("no-env", config_for=classmethod(lambda cls, facet=None: offered))
    assert conformance_error(descriptor_for("feature"), feature) is not None


def test_overriding_init_is_what_implements_a_facet() -> None:
    feature = _feature("user-only", user_init=_init, user_retire=_retire)
    assert [facet for facet in ("vm", "user", "workspace") if feature.implements(facet)] == ["user"]  # type: ignore[arg-type]
    with pytest.raises(StateError) as refused:
        feature.require_implementation("vm", owner_kind="vm", owner_name="dev")
    assert (refused.value.entity_kind, refused.value.entity_name) == ("vm", "dev")


# -- Activation maps on the template hosts ------------------------------------


@pytest.mark.parametrize(("model", "resolve", "kind", "facet"), _HOSTS)
def test_feature_maps_inherit_merge_and_project(doubles, model, resolve, kind, facet) -> None:
    parent = model(
        name="base",
        features={
            "double": CapabilityConfig.model_validate({"label": "base", "env": {"A": "1", "B": {"secret": "b"}}}),
            "second": CapabilityConfig(),
        },
        harness_integrations={"shell": CapabilityConfig()},
    )
    child = model(
        name="child",
        inherits=["base"],
        features={"double": CapabilityConfig.model_validate({"env": {"B": "plain"}}), "second": None},
    )
    layered = resolve({"base": parent, "child": child}, "child")

    # Config merges by field; the env table merges by key, replacing a whole entry.
    assert list(layered.value.features) == ["double"]
    merged = DoubleConfig.model_validate(layered.value.features["double"].config)
    assert merged.label == "base"
    assert {key: (entry.value, entry.secret) for key, entry in merged.env.items()} == {
        "A": ("1", None),
        "B": ("plain", None),
    }
    # The two activation fields of one host merge independently.
    assert list(layered.value.harness_integrations) == ["shell"]

    ctx = FinalizeContext(rows={kind: {"base": parent, "child": child}})
    assert [ref.name for ref in child.dependencies(ctx) if ref.kind == "feature"] == ["double"]
    assert not [ref for ref in child.dependencies(ctx) if ref.kind == "secret" and ref.name == "b"]
    # The parent still names its env secret, as an ordinary config reference.
    assert "b" in [ref.name for ref in parent.dependencies(ctx) if ref.kind == "secret"]
    child.validate_config(ctx)


@pytest.mark.parametrize(("model", "resolve", "kind", "facet"), _HOSTS)
def test_host_validation_covers_feature_config(doubles, model, resolve, kind, facet) -> None:
    template = model(name="bad", features={"double": CapabilityConfig.model_validate({"unknown": 1})})
    with pytest.raises(ConfigError):
        template.validate_config(FinalizeContext(rows={kind: {"bad": template}}))


def test_a_session_templates_feature_map_inherits_merges_projects_and_validates(doubles) -> None:
    shell = CapabilityBlock.of("shell")
    parent = SessionTemplate(
        name="base",
        harness_integration=shell,
        features={
            "double": CapabilityConfig.model_validate({"label": "base", "env": {"A": "1", "B": {"secret": "b"}}}),
            "second": CapabilityConfig(),
        },
    )
    child = SessionTemplate(
        name="child",
        inherits=["base"],
        features={"double": CapabilityConfig.model_validate({"token": "t", "env": {"B": "plain"}}), "second": None},
    )
    rows = {"base": parent, "child": child}
    resolved = resolve_session(rows, "child").value

    assert list(resolved.features) == ["double"] and resolved.harness_integration == "shell"
    merged = DoubleConfig.model_validate(resolved.features["double"].config)
    assert (merged.label, merged.token) == ("base", "t")
    assert {key: (entry.value, entry.secret) for key, entry in merged.env.items()} == {
        "A": ("1", None),
        "B": ("plain", None),
    }
    ctx = FinalizeContext(rows={"session-template": rows})
    edges = [(ref.kind, ref.name) for ref in child.dependencies(ctx)]
    assert ("feature", "double") in edges and ("secret", "t") in edges
    assert ("feature", "second") not in edges and ("secret", "b") not in edges
    child.validate_config(ctx)

    bad = SessionTemplate(
        name="bad", harness_integration=shell, features={"double": CapabilityConfig.model_validate({"unknown": 1})}
    )
    with pytest.raises(ConfigError):
        bad.validate_config(FinalizeContext(rows={"session-template": {"bad": bad}}))


def test_admin_template_carries_both_maps(doubles) -> None:
    template = AdminConfig(
        name="admin",
        features={"double": CapabilityConfig.model_validate({"token": "t"}), "second": CapabilityConfig()},
    )
    ctx = FinalizeContext(rows={"admin-template": {"admin": template}})
    assert [ref.name for ref in template.dependencies(ctx) if ref.kind == "feature"] == ["double", "second"]
    assert [ref.name for ref in template.dependencies(ctx) if ref.kind == "secret"] == ["t"]
    parsed = parse_vm_instance_specs(None, '{"features": {"second": null}}')
    assert parsed is not None and parsed.admin is not None
    layered = resolve_admin({"admin": template}, "admin", overlay=parsed.admin, instance_name="vm")
    assert list(layered.value.active_features) == ["double"]
    with pytest.raises(ConfigError):
        AdminConfig(name="bad", features={"double": CapabilityConfig.model_validate({"unknown": 1})}).validate_config(
            ctx
        )


@pytest.mark.parametrize("kind", ["vm", "agent", "workspace"])
def test_instance_overlay_accepts_feature_activations_and_null_opt_out(kind: str) -> None:
    parsed = parse_instance_spec(kind, '{"features": {"double": {"label": "x"}, "second": null}}')  # type: ignore[arg-type]
    assert parsed.payload.value == {"features": {"double": {"label": "x"}, "second": None}}


@pytest.mark.parametrize("kind", ["vm", "agent", "workspace"])
def test_a_saved_spec_keeps_its_features_in_declaration_order(kind: str, db: Database) -> None:
    spec = '{"features": {"second": {}, "double": {}}}'
    if kind == "vm":
        vm_overlays = parse_vm_instance_specs(spec, spec)
        assert vm_overlays is not None
        persist_vm_creation_overlays(db, "owner", vm_overlays)
        saved = get_vm_instance_overlays(db, "owner")
        assert saved is not None and saved.vm is not None and saved.admin is not None
        declarations: list[Any] = [saved.vm.declaration, saved.admin]
    else:
        persist_creation_overlay(db, kind, "owner", parse_instance_spec(kind, spec))  # type: ignore[arg-type]
        overlay = get_instance_overlay(db, kind, "owner")  # type: ignore[arg-type]
        assert overlay is not None
        declarations = [overlay.declaration]
    assert [list(declaration.features) for declaration in declarations] == [["second", "double"]] * len(declarations)


def test_live_publish_validates_feature_activations(doubles) -> None:
    template = AgentTemplate(name="t", features={"double": CapabilityConfig.model_validate({"unknown": 1})})
    layered = resolve_agent({"t": template}, "t")
    with pytest.raises(ConfigError):
        project_agent_live_resource(name="a", vm_name="vm", template_name="t", layered=layered)


def test_the_field_reference_documents_each_facet_and_its_host_field(doubles) -> None:
    facets = {entry.name: entry for entry in implementation_reference("feature", "double").spec}
    assert set(facets) == {"vm", "user", "workspace", "session"}
    assert all({"env", "token"} <= {child.name for child in entry.children} for entry in facets.values())
    for host in ("vm-template", "admin-template", "agent-template", "workspace-template", "session-template"):
        field = next(entry for entry in kind_reference(host).spec if entry.name == "features")
        assert [arm.target for arm in field.alternatives if arm.name == "double"] == ["feature/double"]


# -- The private env slot on a config model -----------------------------------


def test_an_env_table_on_a_config_model_merges_extracts_references_and_emits_schema(doubles) -> None:
    merged, _ = merge_activation_layer(
        AgentTemplate,
        {"features": {"double": {"env": {"KEEP": "a", "SWAP": {"secret": "old"}}}}},
        {"features": {"double": {"env": {"SWAP": {"secret": "new"}, "ADD": "b"}}}},
        facet="user",
        fields=(FEATURE_ACTIVATIONS,),
    )
    activations = merged["features"]
    assert isinstance(activations, dict)
    env = DoubleConfig.model_validate(activations["double"].config).env
    assert {key: (entry.value, entry.secret) for key, entry in env.items()} == {
        "KEEP": ("a", None),
        "SWAP": (None, "new"),
        "ADD": ("b", None),
    }

    feature = DoubleFeature("agent", activations["double"].config, facet="user", owner_kind="agent")
    assert [ref.name for ref in feature._secret_refs] == ["new"]

    validate_activations(
        activations, field=FEATURE_ACTIVATIONS, facet="user", source=("agent-template", "t"), provenance={}
    )
    with pytest.raises(ConfigError):
        validate_activations(
            {"double": CapabilityConfig.model_validate({"env": {"not a name": "x"}})},
            field=FEATURE_ACTIVATIONS,
            facet="user",
            source=("agent-template", "t"),
            provenance={},
        )

    schema = spec_model("agent-template").model_json_schema()
    offered = _resolve(schema, _resolve(schema, schema["properties"]["features"])["properties"]["double"])
    assert "env" in offered["properties"]
