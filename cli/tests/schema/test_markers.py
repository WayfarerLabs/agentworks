"""Tests for the reference markers and their ``x-agw-ref`` encoding.

The round-trip assertions matter more than they look: emitted JSON
Schema and the field-reference stream are SIBLING derivations from one
authored marker, and these tests are half of what keeps them from
drifting (the other half lives in ``test_fields.py``).
"""

from __future__ import annotations

from typing import Annotated, Literal

import pytest
from pydantic import AfterValidator, Discriminator, Field
from pydantic import ValidationError as PydanticValidationError

from agentworks.errors import StateError
from agentworks.schema import (
    REF_SCHEMA_KEY,
    AgwModel,
    RefOwner,
    ResourceRef,
    SecretRef,
    iter_field_docs,
)
from agentworks.schema.reference import RefRelationship
from tests._emitted_schema import ref_extension

OWNER = RefOwner(kind="git-credential", name="prod")


class Principal(AgwModel):
    """The nested block a marked field can live in."""

    secret: Annotated[str, SecretRef(usage="the client secret", default_template="azure-client-secret")]


class LimaArm(AgwModel):
    """The lima arm of the fixture union."""

    name: Literal["lima"]
    vm_host: str | None = None


class ProxmoxArm(AgwModel):
    """The proxmox arm of the fixture union."""

    name: Literal["proxmox"]
    token_secret: Annotated[str, SecretRef(usage="the Proxmox API token", default_template="proxmox-token")]


class Marked(AgwModel):
    """Every marked field shape in one model."""

    token: Annotated[str, SecretRef(usage="the auth token", default_template="git-token-{owner_name}")]
    template: Annotated[str, ResourceRef(kind="vm-template", usage="the base image")]
    inherits: list[
        Annotated[
            str,
            ResourceRef(kind="vm-template", usage="a parent template", relationship=RefRelationship.INHERITS),
        ]
    ] = Field(default_factory=list)
    principal: Principal | None = None
    platform: Annotated[LimaArm | ProxmoxArm, Discriminator("name")] | None = None
    optional_secret: Annotated[str, SecretRef(usage="an optional secret")] | None = None
    """A marked field that is natively optional and has no template: the
    shipped shape of an env entry's ``secret`` and a template's
    ``tailscale_auth_key``. Pydantic buries its marker in the string arm
    without any agentworks widening involved, so it is the second of the
    two ways a marker ends up one level down."""


def test_render_default_substitutes_the_owner() -> None:
    marker = SecretRef(usage="u", default_template="{owner_kind}-token-{owner_name}")
    assert marker.render_default(OWNER) == "git-credential-token-prod"


def test_render_default_is_none_without_a_template() -> None:
    assert SecretRef(usage="u").render_default(OWNER) is None


def test_a_constant_template_is_just_a_template_with_no_placeholder() -> None:
    assert SecretRef(usage="u", default_template="azure-client-secret").render_default(OWNER) == "azure-client-secret"


def test_owner_display_reproduces_the_shipped_owner_string() -> None:
    assert OWNER.display == "git-credential/prod"


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("git-token-{repo}", "unknown placeholder {repo}"),
        ("git-token-{owner_name:d}", "format spec 'd'"),
        ("git-token-{owner_name!r}", "conversion !r"),
        ("git-token-{}", "positional placeholder {}"),
        ("git-token-{0}", "positional placeholder {0}"),
        ("git-token-{owner_name.upper}", "unknown placeholder {owner_name.upper}"),
        ("git-token-{", "malformed reference default_template"),
    ],
)
def test_a_template_the_extractor_could_not_render_is_refused_at_construction(template: str, expected: str) -> None:
    # Loud at import of the module declaring the model, which is what
    # lets extraction promise it never raises.
    with pytest.raises(StateError) as exc:
        SecretRef(usage="u", default_template=template)
    assert expected in str(exc.value)


def test_schema_extension_carries_all_four_keys() -> None:
    # Also where the two per-marker DEFAULTS are pinned: ``SecretRef``
    # answers for the "secret" kind without being told, and every marker
    # relates by "uses" until it says otherwise.
    assert SecretRef(usage="the auth token", default_template="git-token-{owner_name}").schema_extension() == {
        "kind": "secret",
        "usage": "the auth token",
        "default_template": "git-token-{owner_name}",
        "relationship": "uses",
    }


def test_a_marker_with_no_template_still_emits_the_key() -> None:
    assert ResourceRef(kind="vm-template", usage="the base image").schema_extension() == {
        "kind": "vm-template",
        "usage": "the base image",
        "default_template": None,
        "relationship": "uses",
    }


def test_a_scalar_marker_reaches_emitted_json_schema() -> None:
    schema = Marked.model_json_schema()
    assert ref_extension(schema["properties"]["token"]) == {
        "kind": "secret",
        "usage": "the auth token",
        "default_template": "git-token-{owner_name}",
        "relationship": "uses",
    }
    template = ref_extension(schema["properties"]["template"])
    assert template is not None
    assert template["kind"] == "vm-template"


def test_a_list_marker_reaches_the_item_schema() -> None:
    items = Marked.model_json_schema()["properties"]["inherits"]["items"]
    assert items[REF_SCHEMA_KEY]["relationship"] == "inherits"


def test_a_nested_model_carries_its_marker_in_defs() -> None:
    defs = Marked.model_json_schema()["$defs"]
    secret = ref_extension(defs["Principal"]["properties"]["secret"])
    assert secret is not None
    assert secret["default_template"] == "azure-client-secret"


def test_each_union_arm_carries_its_own_markers() -> None:
    defs = Marked.model_json_schema()["$defs"]
    assert ref_extension(defs["LimaArm"]["properties"]["vm_host"]) is None
    token_secret = ref_extension(defs["ProxmoxArm"]["properties"]["token_secret"])
    assert token_secret is not None
    assert token_secret["default_template"] == "proxmox-token"


def test_a_marked_property_carries_its_marker_at_the_top_level() -> None:
    """A marker says what THE FIELD means, so the property is where it
    rides, in every shape the field can take.

    Pydantic puts it wherever the ``Annotated`` sat, which for a union
    (``Annotated[str, SecretRef(...)] | None``) is inside one branch, and
    ``AgwModel``'s widening of a required templated field produces that
    same branch shape. Left there, the promise the model base makes (a
    hover shows what the field names) is false in emitted schema for every
    optional marked field and for every shipped templated secret, which is
    all of them.

    Both burial shapes are checked, and the branch is checked CLEAN, so a
    consumer never has to decide which of two copies is authoritative.
    """
    properties = Marked.model_json_schema()["properties"]
    for name in ("token", "optional_secret"):
        prop = properties[name]
        assert "anyOf" in prop, f"{name} is optional, so pydantic emits its branches"
        assert prop[REF_SCHEMA_KEY]["kind"] == "secret", f"{name} states its reference on the property"
        assert all(REF_SCHEMA_KEY not in branch for branch in prop["anyOf"]), (
            f"{name} keeps ONE copy of its marker, not one per branch"
        )

    # A field with nothing optional about it needs no lifting: pydantic
    # already emits the marker on the property.
    assert "anyOf" not in properties["template"]
    assert properties["template"][REF_SCHEMA_KEY]["kind"] == "vm-template"


def test_the_extension_key_is_ignored_by_conforming_validators() -> None:
    # Not a behavior test so much as a statement of the contract: the
    # key is under the reserved ``x-`` prefix, so schema-aware editor
    # tooling shows it without validating against it.
    assert REF_SCHEMA_KEY.startswith("x-")


# --- the empty-name floor ---------------------------------------------


def _unchanged(value: str) -> str:
    return value


class SecretShapes(AgwModel):
    """Every position a secret name can take, each spelled with plain ``str``."""

    required: Annotated[str, SecretRef(usage="a required secret")]
    optional: Annotated[str, SecretRef(usage="an optional secret")] | None = None
    lifted: Annotated[str | None, SecretRef(usage="a secret pydantic lifts onto the field")] = None
    validated: Annotated[
        Annotated[str, AfterValidator(_unchanged)] | None, SecretRef(usage="a secret under its own validator")
    ] = None
    """The floor has to reach the string under a wrapper that sits inside
    the optional, not just one ``| None`` deep."""
    authored: Annotated[str, Field(min_length=5), SecretRef(usage="a secret with a longer floor")] = "abcde"


_NAMED = {"required": "a-secret"}


@pytest.mark.parametrize(
    ("blob", "loc"),
    [
        pytest.param({"required": ""}, ("required",), id="required"),
        pytest.param({**_NAMED, "optional": ""}, ("optional",), id="optional"),
        pytest.param({**_NAMED, "lifted": ""}, ("lifted",), id="lifted"),
        pytest.param({**_NAMED, "validated": ""}, ("validated",), id="validated"),
    ],
)
def test_a_secret_name_is_never_empty(blob: dict[str, object], loc: tuple[str, ...]) -> None:
    with pytest.raises(PydanticValidationError) as caught:
        SecretShapes.model_validate(blob)
    assert [(error["type"], error["loc"]) for error in caught.value.errors()] == [("string_too_short", loc)]


def test_the_floor_leaves_every_other_value_alone() -> None:
    accepted = SecretShapes.model_validate({**_NAMED, "optional": None, "lifted": None, "validated": "s"})
    assert accepted.required == "a-secret"


def test_the_floor_reaches_emitted_schema_and_field_docs() -> None:
    """Both derivations state the floor the validator enforces, so an editor
    and ``agw resource explain`` refuse and document exactly what load does.
    An authored floor above the marker's is the one documented."""
    (string,) = (
        branch
        for branch in SecretShapes.model_json_schema()["properties"]["lifted"]["anyOf"]
        if branch.get("type") == "string"
    )
    assert string["minLength"] == 1

    constraints = {doc.path: dict(doc.constraints) for doc in iter_field_docs(SecretShapes)}
    assert constraints == {
        ("required",): {"min_length": 1},
        ("optional",): {"min_length": 1},
        ("lifted",): {"min_length": 1},
        ("validated",): {"min_length": 1},
        ("authored",): {"min_length": 5},
    }
