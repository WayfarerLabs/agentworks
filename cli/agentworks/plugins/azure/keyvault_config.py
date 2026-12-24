"""Source and lookup declarations for Azure Key Vault secrets."""

from __future__ import annotations

import re
from typing import Annotated, ClassVar, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, ConfigDict, Field

from agentworks.capabilities.secret_backend.client import safe_identity
from agentworks.schema import AgwModel, AgwRootModel, NonBlankStr, ScalarShorthand, StructuralUnion

_VAULT_AUTHORITIES = {
    "vault.azure.net": "login.microsoftonline.com",
    "vault.usgovcloudapi.net": "login.microsoftonline.us",
    "vault.azure.cn": "login.chinacloudapi.cn",
}
_VAULT_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9-]{1,22}[a-zA-Z0-9]")


def _validate_vault_url(value: str) -> str:
    """Validate an operator-authored vault endpoint before credentials can reach it."""
    parts = urlsplit(value)
    hostname = parts.hostname or ""
    vault_name, _, suffix = hostname.partition(".")
    if (
        parts.scheme != "https"
        or parts.netloc != hostname
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
        or suffix not in _VAULT_AUTHORITIES
        or _VAULT_NAME.fullmatch(vault_name) is None
        or "--" in vault_name
    ):
        raise ValueError("expected an HTTPS Azure Key Vault vault endpoint")
    return value.rstrip("/")


VaultUrl = Annotated[str, AfterValidator(_validate_vault_url)]
SECRET_NAME_PATTERN = r"^[a-zA-Z0-9-]{1,127}$"
SecretName = Annotated[str, Field(pattern=SECRET_NAME_PATTERN)]
SecretVersion = Annotated[str, Field(pattern=r"^[a-fA-F0-9]{32}$")]


def _validate_bootstrap_variable(value: str) -> str:
    """Reject bootstrap names whose carriers CLI startup reserves for env-var."""
    if value.upper().startswith("AW_SECRET_"):
        raise ValueError("AW_SECRET_ variables are reserved for the env-var source; use a dedicated bootstrap variable")
    return value


BootstrapVariable = Annotated[
    str,
    Field(pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$"),
    AfterValidator(_validate_bootstrap_variable),
]


class AzureKeyVaultAmbientAuth(AgwModel):
    """Use Azure's default credential chain."""

    mode: Literal["ambient"]


class AzureKeyVaultServicePrincipalAuth(AgwModel):
    """Use exactly one environment-backed service principal."""

    mode: Literal["service-principal"]
    tenant_id: NonBlankStr
    """The principal's Entra ID tenant identifier."""
    client_id: NonBlankStr
    """The principal's application (client) identifier."""
    client_secret_env: BootstrapVariable = "AZURE_CLIENT_SECRET"
    """The environment variable containing the client secret; AW_SECRET_ is reserved."""


AzureKeyVaultAuth = Annotated[
    AzureKeyVaultAmbientAuth | AzureKeyVaultServicePrincipalAuth,
    Field(discriminator="mode"),
]


class AzureKeyVaultSourceConfig(AgwModel):
    """One vault and the identity used to read it."""

    name: Literal["azure-keyvault"]
    vault_url: VaultUrl = Field(examples=["https://example-vault.vault.azure.net"])
    """The vault's HTTPS DNS endpoint."""
    auth: AzureKeyVaultAuth = AzureKeyVaultAmbientAuth(mode="ambient")
    """Authentication for this source; defaults to the ambient credential chain."""


def _validate_tag_text(value: str) -> str:
    """Refuse tag text that cannot be shown as part of a lookup identifier.

    Boundary: operator-authored mapping input. A tag selector is the
    lookup's displayed identifier, which the secret-backend contract
    accepts only as terminal-safe text, so it is checked here against that
    same contract rather than failing later at description time.
    """
    try:
        safe_identity(value)
    except ValueError:
        raise ValueError("tag keys and values must not contain control or format characters") from None
    return value


# Key Vault's documented limits: at most 15 tags per secret, each with a name
# and a value of at most 512 characters. A selector outside them could never
# match a secret, so it is refused as configuration.
TagText = Annotated[NonBlankStr, Field(max_length=512), AfterValidator(_validate_tag_text)]
SecretTags = Annotated[dict[TagText, TagText], Field(min_length=1, max_length=15)]


class AzureKeyVaultNameLookup(AgwModel):
    """The Azure secret to read by name, optionally pinned to one version."""

    model_config = ConfigDict(title="name")

    scalar_shorthand: ClassVar = ScalarShorthand(annotation=str, field="name")

    name: SecretName = Field(examples=["npm-token"])
    """The Azure secret name; a bare string means this field."""
    version: SecretVersion | None = None
    """The Azure version identifier; omitted means the latest version."""


class AzureKeyVaultTagLookup(AgwModel):
    """The Azure secret to read by its tags, at its latest version."""

    model_config = ConfigDict(title="tags")

    tags: SecretTags = Field(examples=[{"agent": "build-bot"}])
    """Tags a secret must all carry, with these exact values. The newest
    enabled, currently valid secret that matches is read, where newest is the
    one whose latest version was created most recently; certificate-backed
    secrets are included. Listing needs vault metadata permission, which the
    Key Vault Secrets User role includes."""


class AzureKeyVaultMapping(
    AgwRootModel[
        Annotated[
            AzureKeyVaultNameLookup | AzureKeyVaultTagLookup,
            StructuralUnion(),
        ]
    ]
):
    """A secret name, a table with name and optional version, or a table of tags.

    ``tags`` is exclusive with ``name`` and ``version``: each arm is a
    closed table, so a mapping mixing them matches neither.
    """

    scalar_shorthand: ClassVar = AzureKeyVaultNameLookup.scalar_shorthand
    """Treat a bare string as the secret name."""


def vault_authority(vault_url: str) -> str:
    """Select the identity authority for an already validated vault endpoint."""
    suffix = (urlsplit(vault_url).hostname or "").partition(".")[2]
    return _VAULT_AUTHORITIES[suffix]
