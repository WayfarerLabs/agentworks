"""Typed source and lookup declarations for AWS Secrets Manager."""

from __future__ import annotations

import re
from typing import Annotated, ClassVar, Literal, Self

from pydantic import AfterValidator, ConfigDict, Field, model_validator

from agentworks.capabilities.secret_backend.client import safe_identity
from agentworks.schema import AgwModel, AgwRootModel, NonBlankStr, ScalarShorthand, StructuralUnion

_NAME = re.compile(r"[a-zA-Z0-9/_+=.@-]{1,512}")
_ARN = re.compile(r"arn:[a-z0-9-]+:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[a-zA-Z0-9/_+=.@-]+-[a-zA-Z0-9]{6}")


def secret_arn(value: str) -> str:
    """Validate a complete provider ARN before reading or showing it."""
    if _ARN.fullmatch(value) is None or len(value) > 2048:
        raise ValueError("expected a complete Secrets Manager secret ARN")
    return safe_identity(value)


def _secret_address(value: str) -> str:
    """Accept operator-authored friendly names or complete secret ARNs."""
    if value.startswith("arn:"):
        return secret_arn(value)
    if _NAME.fullmatch(value) is None:
        raise ValueError("expected an AWS secret name or complete secret ARN")
    return value


def _tag_text(value: str) -> str:
    """Validate display safety without changing an exact native tag value.

    Boundary: operator-authored mapping. Empty values and spaces are native
    tag data; prefixing the text applies the shared character rule without
    incorrectly imposing the rule for a nonempty whole lookup identifier.
    """
    try:
        safe_identity("tag " + value)
    except ValueError:
        raise ValueError("tag keys and values cannot contain control or format characters") from None
    return value


SecretAddress = Annotated[str, AfterValidator(_secret_address)]
TagKey = Annotated[str, Field(min_length=1, max_length=128), AfterValidator(_tag_text)]
TagValue = Annotated[str, Field(max_length=256), AfterValidator(_tag_text)]
SecretTags = Annotated[dict[TagKey, TagValue], Field(min_length=1, max_length=50)]
VersionId = Annotated[str, Field(min_length=32, max_length=64), AfterValidator(safe_identity)]
VersionStage = Annotated[str, Field(min_length=1, max_length=256), AfterValidator(_tag_text)]


class AwsSecretsSourceConfig(AgwModel):
    """One region and optional native credential profile."""

    name: Literal["aws-secrets-manager"]
    region: Annotated[str, Field(pattern=r"^[a-z]{2,}(?:-[a-z0-9]+)+-[0-9]+$")] = Field(examples=["us-east-1"])
    """The Secrets Manager region this source reads."""
    profile: NonBlankStr | None = None
    """An optional native AWS profile, with explicit-profile credential precedence."""


class AwsSecretNameLookup(AgwModel):
    """Read one named secret at its current or explicitly selected version."""

    model_config = ConfigDict(
        title="name",
        json_schema_extra={
            "not": {
                "required": ["version_id", "version_stage"],
                "properties": {"version_id": {"type": "string"}, "version_stage": {"type": "string"}},
            }
        },
    )
    scalar_shorthand: ClassVar = ScalarShorthand(annotation=str, field="name")

    name: SecretAddress = Field(examples=["application/token"])
    """The friendly secret name or complete ARN; a bare string means this field."""
    version_id: VersionId | None = None
    """A specific version ID, exclusive with version_stage."""
    version_stage: VersionStage | None = None
    """A staging label, exclusive with version_id; omitted means AWSCURRENT."""

    @model_validator(mode="after")
    def _one_version_selector(self) -> Self:
        if self.version_id is not None and self.version_stage is not None:
            raise ValueError("version_id and version_stage cannot be used together")
        return self


class AwsSecretTagLookup(AgwModel):
    """Read the current value of the unique newest matching secret item."""

    model_config = ConfigDict(title="tags")
    tags: SecretTags = Field(examples=[{"application": "build-bot"}])
    """Exact pairs a secret must all carry. Select by item creation time from
    the complete listing; equal newest times are rejected. Listing can lag
    recent changes and needs ListSecrets permission in addition to read."""


class AwsSecretsMapping(AgwRootModel[Annotated[AwsSecretNameLookup | AwsSecretTagLookup, StructuralUnion()]]):
    """A name, a name/version table, or an exclusive tags-only selector."""

    scalar_shorthand: ClassVar = AwsSecretNameLookup.scalar_shorthand
