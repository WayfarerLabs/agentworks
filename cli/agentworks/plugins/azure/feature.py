"""``feature/azure``: signs a user's Azure CLI in as a service principal.

Implements the user facet only, so it serves the VM's admin and agents
alike. The client secret reaches ``az`` on one request's standard input and
is in no command line, no environment and no Agentworks record or log.
"""

from __future__ import annotations

import json
import shlex
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field

from agentworks.capabilities.feature import Feature, FeatureEmission, FeatureFacetConfig
from agentworks.command_checks import check_required_commands
from agentworks.errors import ExternalError, StateError
from agentworks.execution.requests import Bytes, NoInput, Script, Shell
from agentworks.schema import AgwModel, NonEmptyStr, SecretRef

if TYPE_CHECKING:
    from pydantic import BaseModel

    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.facet_invocation import FacetInvocation
    from agentworks.capabilities.feature.setup import UserFeatureInvocation, UserFeatureRetirement

_DEADLINE = 120
_Guid = Annotated[str, Field(pattern=r"^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")]
_INSTALL_HINT = (
    "Add the azure plugin's 'az-cli' system install command to the VM's template and run 'agw vm reinit'. "
    "If it is already selected, its last run failed: check that reinit's output."
)


class ServicePrincipalAuth(AgwModel):
    """Sign in as a service principal with its client secret."""

    method: Literal["service-principal"]
    """How to sign in. ``service-principal`` is the one method."""

    tenant: _Guid
    """The Microsoft Entra tenant ID the service principal belongs to."""

    client_id: _Guid
    """The service principal's application (client) ID."""

    client_secret: Annotated[NonEmptyStr, SecretRef(usage="the Azure service principal's client secret")]
    """The secret holding the service principal's client secret. After sign-in the
    Azure CLI keeps that value in plaintext in the user's
    ``~/.azure/service_principal_entries.json``."""


class AzureUserConfig(FeatureFacetConfig):
    """Config for the Azure feature's user facet."""

    auth: ServicePrincipalAuth
    """The identity the user's Azure CLI is signed in as."""

    subscription: NonEmptyStr | None = None
    """The subscription ID or name to make the default. Omitted, the Azure CLI
    picks one at every sign-in."""


class AzureFeature(Feature):
    """Signs the Azure CLI in for one user and signs it out when the activation is dropped."""

    name = "azure"
    description = "Signs a user's Azure CLI in as a service principal"
    contract_version = 1

    @classmethod
    def config_for(cls, facet: Facet | None = None) -> type[BaseModel] | None:
        return AzureUserConfig if facet == "user" else FeatureFacetConfig

    def user_init(self, invocation: UserFeatureInvocation) -> FeatureEmission:
        """Sign in, select the subscription, verify the identity, then sign a replaced identity out."""
        config = self._config_as(AzureUserConfig)
        auth = config.auth
        if check_required_commands(("az",), invocation.access, deadline=_DEADLINE):
            raise StateError(
                f"the Azure CLI ('az') is not installed or not on PATH for user '{invocation.username}'",
                hint=_INSTALL_HINT,
            )
        # ``--password=@-`` reads the secret from standard input, so it is in no argument.
        sign_in = ("login", "--service-principal", "--username", auth.client_id, "--tenant", auth.tenant)
        _az(invocation, (*sign_in, "--password=@-", "--output", "none"), secret=invocation.secrets[auth.client_secret])
        if config.subscription is not None:
            _az(invocation, ("account", "set", "--subscription", config.subscription))
        # After ``account set``, which can activate another signed-in account that holds the subscription.
        active = _az_json(invocation, ("account", "show", "--output", "json"))
        user = active.get("user") if isinstance(active, dict) else None
        signed_in = (
            isinstance(active, dict)
            and isinstance(user, dict)
            and _same(user.get("name"), auth.client_id)
            and user.get("type") == "servicePrincipal"
            and _same(active.get("tenantId"), auth.tenant)
        )
        if not signed_in:
            raise StateError(
                f"the Azure CLI's active account for user '{invocation.username}' is not service principal "
                f"'{auth.client_id}' in tenant '{auth.tenant}' after sign-in",
                hint="Check the 'subscription' setting: selecting it can activate a different signed-in account.",
            )
        # Only now, so a failed change never leaves the user with neither identity.
        prior = invocation.prior_config
        if isinstance(prior, AzureUserConfig) and (prior.auth.client_id, prior.auth.tenant) != (
            auth.client_id,
            auth.tenant,
        ):
            _sign_out(invocation, prior.auth.client_id)
        return FeatureEmission()

    def user_retire(self, invocation: UserFeatureRetirement) -> None:
        """Sign the recorded service principal out, when the Azure CLI still holds it."""
        prior = invocation.prior_config
        if not isinstance(prior, AzureUserConfig):
            raise StateError("the Azure feature's recorded config is not its own")
        if check_required_commands(("az",), invocation.access, deadline=_DEADLINE):
            invocation.report_incomplete(
                f"The Azure CLI is missing, so user '{invocation.username}' cannot be signed out. The client "
                "secret it stored stays in the user's ~/.azure directory until the CLI is back or the user is deleted"
            )
            return
        _sign_out(invocation, prior.auth.client_id)


def _same(value: object, expected: str) -> bool:
    return isinstance(value, str) and value.lower() == expected.lower()


def _sign_out(invocation: FacetInvocation, client_id: str) -> None:
    """Sign ``client_id`` out if it is signed in; ``az logout`` fails when it is not."""
    accounts = _az_json(invocation, ("account", "list", "--all", "--output", "json"))
    held = isinstance(accounts, list) and any(
        isinstance(account, dict)
        and isinstance(account.get("user"), dict)
        and _same(account["user"].get("name"), client_id)
        for account in accounts
    )
    if held:
        _az(invocation, ("logout", "--username", client_id))


def _az(invocation: FacetInvocation, arguments: tuple[str, ...], *, secret: str | None = None) -> bytes:
    """Run ``az`` in the user's login shell, where their sessions find it, and return its output.

    ``secret`` is the request's standard input, and such a request keeps both
    of its streams out of the operation log.
    """
    result = invocation.access.run(
        Script(
            shlex.join(("az", *arguments)),
            Shell.USER_DEFAULT,
            login=True,
            env=invocation.request_environment(),
            deadline=_DEADLINE,
            stdin=NoInput() if secret is None else Bytes(secret.encode()),
            log_streams=secret is None,
        )
    )
    status = result.require_completed(invocation.access.vm_name)
    if status != 0:
        detail = invocation.redactor.sanitize(result.stderr.decode("utf-8", "replace"))
        raise ExternalError(f"'az {arguments[0]}' failed with status {status}: {detail}".rstrip(": "))
    return result.stdout


def _az_json(invocation: FacetInvocation, arguments: tuple[str, ...]) -> object:
    output = _az(invocation, arguments)
    try:
        return json.loads(output)
    except ValueError:
        raise ExternalError(f"'az {' '.join(arguments[:2])}' did not print JSON") from None
