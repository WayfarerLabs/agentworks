"""Source and lookup declarations for Google Secret Manager."""

from __future__ import annotations

import re
import unicodedata
from typing import Annotated, ClassVar, Literal

from pydantic import AfterValidator, ConfigDict, Field

from agentworks.capabilities.secret_backend.client import safe_identity
from agentworks.schema import AgwModel, AgwRootModel, ScalarShorthand, StructuralUnion

PROJECT_PATTERN = r"(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{1,20})"
LOCATION_PATTERN = r"[a-z][a-z0-9]*(?:-[a-z0-9]+)+"
SECRET_PATTERN = r"[a-zA-Z0-9_-]{1,255}"
Project = Annotated[str, Field(pattern=rf"^{PROJECT_PATTERN}$")]
Location = Annotated[str, Field(pattern=rf"^{LOCATION_PATTERN}$")]
SecretName = Annotated[str, Field(pattern=rf"^{SECRET_PATTERN}$")]
Version = Annotated[str, Field(pattern=r"^(?:[1-9][0-9]*|[a-zA-Z][a-zA-Z0-9_-]{0,62})$")]


def _label(value: str, *, key: bool) -> str:
    """Check operator-authored label text against the native/display boundary."""
    if not (1 if key else 0) <= len(value) <= 63 or len(value.encode("utf-8")) > 128:
        raise ValueError("label text exceeds native length limits")
    if key and not value[0].isalpha():
        raise ValueError("label keys must start with a letter")
    if any(not (unicodedata.category(char) in {"Ll", "Lo", "Lm", "Nd"} or char in "_-") for char in value):
        raise ValueError("label text must contain lowercase letters, digits, underscores or hyphens")
    if value:
        safe_identity(value)
    return value


def _label_key(value: str) -> str:
    return _label(value, key=True)


def _label_value(value: str) -> str:
    return _label(value, key=False)


LabelKey = Annotated[str, Field(min_length=1, max_length=63), AfterValidator(_label_key)]
LabelValue = Annotated[str, Field(max_length=63), AfterValidator(_label_value)]
Labels = Annotated[dict[LabelKey, LabelValue], Field(min_length=1, max_length=64)]


class GcpSecretSourceConfig(AgwModel):
    """One project and optional regional Secret Manager endpoint."""

    name: Literal["gcp-secret-manager"]
    project: Project = Field(examples=["example-project"])
    """The Google project ID or project number."""
    location: Location | None = None
    """A regional location; omitted uses global Secret Manager."""

    @property
    def parent(self) -> str:
        parent = f"projects/{self.project}"
        return parent if self.location is None else f"{parent}/locations/{self.location}"

    @property
    def endpoint(self) -> str:
        return (
            "secretmanager.googleapis.com"
            if self.location is None
            else f"secretmanager.{self.location}.rep.googleapis.com"
        )

    def accepts_resource(self, resource: str) -> bool:
        """Validate service-returned item identity within this source's address."""
        # Responses can canonicalize a project ID to its numeric project number.
        project = re.escape(self.project) if self.project.isdigit() else rf"(?:{re.escape(self.project)}|[0-9]{{1,20}})"
        parent = rf"projects/{project}"
        if self.location is not None:
            parent += rf"/locations/{re.escape(self.location)}"
        return re.fullmatch(rf"{parent}/secrets/{SECRET_PATTERN}", resource) is not None


class GcpSecretNameLookup(AgwModel):
    """Read an explicitly addressed secret at a version or alias."""

    model_config = ConfigDict(title="name")
    scalar_shorthand: ClassVar = ScalarShorthand(annotation=str, field="name")
    name: SecretName = Field(examples=["database-password"])
    """The secret name; a bare string means this field."""
    version: Version = "latest"
    """A native numeric version or alias, including latest."""


class GcpSecretLabelLookup(AgwModel):
    """Read the latest version of the newest item matching every label pair."""

    model_config = ConfigDict(title="labels")
    labels: Labels = Field(examples=[{"application": "build-bot"}])
    """Exact Secret Manager labels; listing needs secrets.list permission."""


class GcpSecretMapping(AgwRootModel[Annotated[GcpSecretNameLookup | GcpSecretLabelLookup, StructuralUnion()]]):
    """An explicit secret/version or a labels-only selector."""

    scalar_shorthand: ClassVar = GcpSecretNameLookup.scalar_shorthand
