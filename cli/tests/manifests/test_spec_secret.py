"""The secret spec model.

The kind with the one undiscriminated union in the framework's own
vocabulary, so this is where the collapsed union message and the
opt-out's own steer are pinned. It is also one of the two kinds that
check an operator-written NAME at load, and the only one whose cap is not
the freeform bound.
"""

from __future__ import annotations

import unicodedata

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from agentworks.manifests.emit import document_schema
from agentworks.naming import MAX_SECRET_NAME_LENGTH
from agentworks.secrets.base import SecretDecl
from agentworks.terminal import TERMINAL_UNSAFE_CATEGORIES

from ._specs import WHERE, decode, rejection


def test_every_field_round_trips() -> None:
    spec = {"hint": "generate at npmjs.com", "encoding": "base64", "backend_mappings": {"env-var": "NPM_TOKEN"}}

    assert decode("secret", "npm-token", dict(spec), description="npm registry token") == SecretDecl(
        name="npm-token",
        description="npm registry token",
        declared_at=WHERE,
        hint="generate at npmjs.com",
        encoding="base64",
        backend_mappings={"env-var": "NPM_TOKEN"},
    )


def test_raw_mapping_carrier_preserves_legacy_shapes_before_registry_validation() -> None:
    """Decode is lossless; source-specific registry validation rejects legacy rows."""

    row = decode(
        "secret",
        "npm-token",
        {
            "backend_mappings": {
                "env-var": "NPM_TOKEN",
                "onepassword": {"account": "a", "reference": "r"},
                "prompt": False,
            }
        },
        description="d",
    )

    assert row.backend_mappings == {
        "env-var": "NPM_TOKEN",
        "onepassword": {"account": "a", "reference": "r"},
        "prompt": False,
    }


# -- What an operator reads when it is wrong ----------------------------------


def test_a_missing_description_says_it_is_required() -> None:
    """The one kind that requires it: it is the operator-facing prompt
    text, so a secret without one cannot be entered by hand."""
    assert rejection("secret", "npm-token", {}) == "res.yaml:7: secret/npm-token.description: is required"


def test_an_empty_description_is_refused_too() -> None:
    """``secrets/prompt.py`` renders it into "Secret '<name>': <text>", so
    an empty one asks the operator for nothing in particular. The decoder
    this replaces checked presence and emptiness in one condition; the
    model says them as the two problems they are."""
    assert rejection("secret", "npm-token", {}, description="") == (
        "res.yaml:7: secret/npm-token.description: must not be empty"
    )


def test_a_numeric_mapping_value_reaches_the_raw_carrier() -> None:
    secret = decode("secret", "npm-token", {"backend_mappings": {"env-var": 3}}, description="d")
    assert secret.backend_mappings == {"env-var": 3}


def test_true_reaches_the_raw_carrier_without_becoming_false_opt_out() -> None:
    secret = decode("secret", "npm-token", {"backend_mappings": {"env-var": True}}, description="d")
    assert secret.backend_mappings == {"env-var": True}


def test_a_non_table_backend_mappings_says_table() -> None:
    assert rejection("secret", "npm-token", {"backend_mappings": "env-var"}, description="d") == (
        "res.yaml:7: secret/npm-token.backend_mappings: must be a table"
    )


# The located refusal for an unknown spec field is covered by
# ``test_loader_and_envelope.py::test_an_unknown_spec_key_is_a_located_error``,
# using a real manifest to check its document and resource location.


# -- The name cap, which applies only to what an operator wrote ---------------


def test_a_non_conforming_declared_name_is_refused() -> None:
    assert rejection("secret", "Bad_Name", {}, description="d").startswith(
        "res.yaml:7: secret/Bad_Name: invalid name 'Bad_Name'."
    )


def test_the_secret_cap_is_the_larger_one() -> None:
    """Secrets are never derived into a Linux username, so a name that
    would be over-length for a VM is fine here."""
    long_name = "a" * (MAX_SECRET_NAME_LENGTH - 1)

    assert decode("secret", long_name, {}, description="d").name == long_name
    assert rejection("secret", "a" * (MAX_SECRET_NAME_LENGTH + 1), {}, description="d").endswith(
        f"max {MAX_SECRET_NAME_LENGTH})"
    )


def test_a_synthesized_row_keeps_a_non_conforming_name() -> None:
    """The cap is applied AT DECODE, not on the field, and deliberately:
    an auto-declared secret carries whatever name the reference that
    summoned it used, and issue #279's shipped decision is that those stay
    tolerant so a non-conforming reference still resolves."""
    assert SecretDecl(name="GITHUB_TOKEN", description="d").name == "GITHUB_TOKEN"


@pytest.mark.parametrize("encoding", [None, "base64", "hex", "BASE64", True, 1, [], {}])
def test_encoding_validation_matches_emitted_schema(encoding: object) -> None:
    spec = {"encoding": encoding}
    document = {
        "apiVersion": "agentworks/v1",
        "kind": "secret",
        "metadata": {"name": "token", "description": "test token"},
        "spec": spec,
    }
    accepted = encoding is None or encoding == "base64"
    assert Draft202012Validator(document_schema("secret")).is_valid(document) is accepted
    if accepted:
        row = decode("secret", "token", spec, description="test token")
        assert row.encoding == encoding
        assert (
            decode(
                "secret",
                "token",
                row.model_dump(include={"hint", "encoding", "backend_mappings"}),
                description="test token",
            )
            == row
        )
    else:
        with pytest.raises(ValidationError):
            SecretDecl.model_validate({"name": "token", "description": "test token", **spec})


def test_encoding_is_opt_in_for_declared_and_synthesized_secrets() -> None:
    assert decode("secret", "token", {}, description="test token").encoding is None
    assert SecretDecl(name="token", description="").encoding is None


def test_a_refused_name_never_reaches_the_terminal_raw() -> None:
    message = rejection("secret", "a\n\u202eb", {}, description="d")

    assert not [c for c in message if unicodedata.category(c) in TERMINAL_UNSAFE_CATEGORIES]
