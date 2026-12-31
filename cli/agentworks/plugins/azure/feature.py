"""``feature/azure``: provides the Azure CLI on a VM and signs a user's in as a service principal.

The VM facet installs ``az`` and keeps its own install current, for every
user of the VM. The user facet signs one user in, the VM's admin and agents
alike. A client secret reaches ``az`` on one request's standard input and
is in no command line, no environment and no Agentworks record or log. A
client certificate is a file kept at the user's scope, because ``az`` stores
only its path and reads it again whenever it needs a token.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import AfterValidator, Field

from agentworks import output
from agentworks.capabilities.feature import Feature, FeatureEmission, FeatureFacetConfig
from agentworks.command_checks import check_required_commands
from agentworks.declared_files.entry import FileEntry, SecretFileEntry
from agentworks.errors import AgentworksError, ExternalError, StateError
from agentworks.execution import cancellation
from agentworks.execution.envelope import new_nonce
from agentworks.execution.files import RegularFile
from agentworks.execution.requests import Bytes, Command, NoInput, Script, Shell, shell_command_line
from agentworks.execution.ssh_process import tail_lines
from agentworks.schema import AgwModel, NonEmptyStr, SecretRef

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import BaseModel

    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.facet_invocation import FacetInvocation
    from agentworks.capabilities.feature.setup import (
        UserFeatureInvocation,
        UserFeatureRetirement,
        VMFeatureInvocation,
        VMFeatureRetirement,
    )

_DEADLINE = 120
HINT_NAME = "azure-cli"
"""The hint the user facet emits, telling the user's agent that ``az`` is signed in."""
CERTIFICATE_FILE = ".config/agentworks/azure/client.pem"
"""Where the ``client-certificate`` method keeps its PEM, relative to the user's home.

One fixed name, since a user has one Azure activation, so the emitted path
stays valid when the client changes. It is outside ``~/.azure``, which ``az``
owns and a user may clear or move.
"""
_MARKER_PREFIX = "agentworks-az:"
_Guid = Annotated[
    str, Field(pattern=r"^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"), AfterValidator(str.lower)
]
"""One spelling per identifier: ``az`` finds a stored credential by the exact text it was signed in with."""
_MISSING_HINT = (
    "Activate the 'azure' feature on the VM's template ('features: {azure: {}}') and run 'agw vm reinit'. If it is "
    "already active there, its last run failed: check that reinit's output."
)
_MINIMUM_VERSION = (2, 66, 0)
"""The oldest ``az`` every sign-in method works with: ``az login`` takes ``--certificate`` from here on."""

INSTALL_MARKER = "/var/lib/agentworks/features/azure/az-installed"
"""The empty root-owned file that says this feature installed the VM's ``az``, so it may update it.

It and its directories are readable by everyone, so looking for it needs no root.
"""
_INSTALLER = """\
exec 2>&1
set -e
export DEBIAN_FRONTEND=noninteractive
dpkg --configure -a
installer=$(curl -fsSL --proto '=https' https://aka.ms/InstallAzureCLIDeb)
if [ -z "$installer" ]; then
  echo "the Azure CLI installer's download was empty"
  exit 1
fi
bash -c "$installer"
"""
"""Microsoft's installer, which adds its apt repository and installs or updates ``azure-cli``.

``dpkg --configure -a`` finishes what an interrupted run left, which apt
otherwise refuses to work after. The installer is downloaded whole before any
of it runs: a pipe from ``curl`` would succeed when the download fails, since
an empty script exits zero. Both streams are one, because the installer
prints some of its own refusals on standard output.

The script runs as root without a checksum, because Microsoft changes it
without notice and a pinned one would break installs; ``apt`` checks the
packages against Microsoft's key. Declaring the apt source through core's own
support instead would make Agentworks choose the Debian release to use where
Microsoft publishes nothing for the VM's own, and those steps only warn when
they fail, where the feature needs an error.
"""
_INSTALLER_DEADLINE = 600
"""Seconds the installer may take: two ``apt-get update`` runs, a few prerequisites and one large package."""
_INSTALLER_QUOTED_LINES = 8
_PROXY_VARIABLES = frozenset({"http_proxy", "https_proxy", "all_proxy", "no_proxy"})


class ClientSecretAuth(AgwModel):
    """Sign in as a service principal with a client secret."""

    method: Literal["client-secret"]
    """How to sign in."""

    tenant: _Guid
    """The Microsoft Entra tenant ID the service principal belongs to."""

    client_id: _Guid
    """The service principal's application (client) ID."""

    client_secret: Annotated[NonEmptyStr, SecretRef(usage="the Azure service principal's client secret")]
    """The secret holding the service principal's client secret. After sign-in the
    Azure CLI keeps that value in plaintext in the user's
    ``~/.azure/service_principal_entries.json``."""


class ClientCertificateAuth(AgwModel):
    """Sign in as a service principal with a client certificate."""

    method: Literal["client-certificate"]
    """How to sign in."""

    tenant: _Guid
    """The Microsoft Entra tenant ID the service principal belongs to."""

    client_id: _Guid
    """The service principal's application (client) ID."""

    certificate: Annotated[NonEmptyStr, SecretRef(usage="the Azure service principal's client certificate")]
    """The secret holding a PEM with the certificate and its unencrypted private
    key. It stays on the VM, in ``~/.config/agentworks/azure/client.pem``, while
    the feature is active, and the user's env points Azure SDKs at that file."""


AzureCliAuth = Annotated[ClientSecretAuth | ClientCertificateAuth, Field(discriminator="method")]


class AzureUserConfig(FeatureFacetConfig):
    """Config for the Azure feature's user facet."""

    auth: AzureCliAuth
    """The identity the user's Azure CLI is signed in as."""

    subscription: NonEmptyStr | None = None
    """The subscription ID or name to make the default. Omitted, the Azure CLI
    picks one at every sign-in."""

    require_subscriptions: bool = False
    """Whether setup fails when the service principal can see no subscription.
    Otherwise it is signed in with access to the tenant only."""


class AzureFeature(Feature):
    """Provides the Azure CLI on a VM, and signs it in for one user until that activation is dropped."""

    name = "azure"
    description = "Installs the Azure CLI on a VM and signs a user's in as a service principal"
    contract_version = 1

    @classmethod
    def config_for(cls, facet: Facet | None = None) -> type[BaseModel] | None:
        return AzureUserConfig if facet == "user" else FeatureFacetConfig

    def scope_files(self) -> Mapping[str, FileEntry]:
        """The user facet's client certificate, when that is the method. The VM facet keeps none."""
        config = self.config
        if not isinstance(config, AzureUserConfig) or isinstance(config.auth, ClientSecretAuth):
            return {}
        return {CERTIFICATE_FILE: FileEntry(SecretFileEntry(secret=config.auth.certificate, mode="0600"))}

    def vm_init(self, invocation: VMFeatureInvocation) -> FeatureEmission:
        """Install ``az`` or update this feature's own install; only check the version of any other."""
        ours = isinstance(invocation.files.stat(INSTALL_MARKER), RegularFile)
        if ours or not _on_system_path(invocation):
            _install(invocation)
        else:
            _require_minimum_version(invocation)
        return FeatureEmission()

    def vm_retire(self, invocation: VMFeatureRetirement) -> None:
        """Do nothing: the CLI, its apt source and the marker stay.

        Other users of the VM may rely on the CLI. The marker is still true,
        so activating the feature again resumes the updates.
        """

    def user_init(self, invocation: UserFeatureInvocation) -> FeatureEmission:
        """Sign in, select the subscription, verify the identity, sign a replaced client out, then emit.

        A failure or an interruption from the sign-in on signs the new client
        out again, unless the recorded config already had that client signed in.
        """
        config = self._config_as(AzureUserConfig)
        auth = config.auth
        prior = invocation.prior_config.auth if isinstance(invocation.prior_config, AzureUserConfig) else None
        attempted = signed_in = False
        try:
            if check_required_commands(("az",), invocation.access, deadline=_DEADLINE):
                raise StateError(
                    f"the Azure CLI ('az') is not installed or not on PATH for user '{invocation.username}'",
                    hint=_MISSING_HINT,
                )
            attempted = True
            _sign_in(invocation, config)
            signed_in = True
            if config.subscription is not None:
                _az(invocation, ("account", "set", f"--subscription={config.subscription}"))
            # After ``account set``, which can activate another signed-in account that holds the subscription.
            _verify(invocation, auth)
            # Only now, so a sign-in that is refused leaves the earlier one working. ``az logout``
            # is keyed by client, so a tenant change for the same client has nothing separate to sign out.
            if prior is not None and prior.client_id != auth.client_id:
                _sign_out(invocation, prior.client_id)
        except (AgentworksError, KeyboardInterrupt) as error:
            if not attempted:
                _report_lost_certificate(invocation, prior, auth)
            elif prior is not None and prior.client_id == auth.client_id:
                # The same client stays signed in, perhaps with another default subscription
                # than its config names, or than a hint the record keeps describes.
                invocation.report_incomplete(
                    f"Until setup succeeds, the Azure CLI's sign-in for user '{invocation.username}' may differ "
                    f"from its configuration and from any '{HINT_NAME}' hint its sessions still receive"
                )
                if not (signed_in and prior.tenant == auth.tenant):
                    _report_lost_certificate(invocation, prior, auth)
            else:
                if not signed_in and isinstance(error, _AzRefused):
                    _report_lost_certificate(invocation, prior, auth)
                elif prior is not None:
                    _report_displaced_sign_in(invocation, prior, auth, cut_off=not signed_in)
                # The record keeps the earlier config, so whatever this attempt signed in must not
                # outlive it, a sign-in whose outcome is unknown included.
                _undo_sign_in(invocation, auth.client_id)
            raise
        return FeatureEmission(env=_emitted_env(invocation, auth), hints={HINT_NAME: _hint(config)})

    def user_retire(self, invocation: UserFeatureRetirement) -> None:
        """Sign the recorded service principal out, which removes any credential the Azure CLI still holds for it."""
        prior = invocation.prior_config
        if not isinstance(prior, AzureUserConfig):
            raise StateError("the Azure feature's recorded config is not its own")
        if check_required_commands(("az",), invocation.access, deadline=_DEADLINE):
            stored = "client secret" if isinstance(prior.auth, ClientSecretAuth) else "sign-in"
            invocation.report_incomplete(
                f"The Azure CLI is missing, so user '{invocation.username}' cannot be signed out. The {stored} "
                "it stored stays in the user's ~/.azure directory until the CLI is back or the user is deleted"
            )
            return
        _sign_out(invocation, prior.auth.client_id)


def _on_system_path(invocation: VMFeatureInvocation) -> bool:
    """Whether ``az`` is on the standard system ``PATH``, which a request with no env and no login shell has.

    The admin's own shell would also find an ``az`` in the admin's home,
    which no agent can use.
    """
    result = invocation.access.run(Script("command -v az >/dev/null", Shell.SH, deadline=_DEADLINE))
    return result.require_completed(invocation.access.vm_name) == 0


def _install(invocation: VMFeatureInvocation) -> None:
    """Run Microsoft's installer as root, marked as this feature's first, and require the ``az`` it provides.

    The marker comes first so that an interrupted install is still known to
    be the feature's, and the next run finishes it.
    """
    output.info("Installing or updating the Azure CLI...")
    invocation.files.write(INSTALL_MARKER, b"", mode=0o644, parent_mode=0o755, elevated=True)
    result = invocation.access.run(
        Script(_INSTALLER, Shell.SH, env=_proxy_environment(invocation), elevated=True, deadline=_INSTALLER_DEADLINE)
    )
    status = result.require_completed(invocation.access.vm_name)
    if status != 0:
        said = tail_lines(result.stdout.decode("utf-8", "replace"), _INSTALLER_QUOTED_LINES)
        raise ExternalError(
            f"the Azure CLI installer failed with status {status}, after printing: "
            f"{invocation.redactor.sanitize(said) or '(nothing)'}"
        )
    if not _on_system_path(invocation):
        raise StateError(
            "the Azure CLI installer succeeded, but 'az' is not on the VM's system PATH",
            hint="The operation log has the installer's output.",
        )


def _proxy_environment(invocation: VMFeatureInvocation) -> dict[str, str]:
    """The proxy settings of the VM's env, with the activation's private env over it, and nothing else of either.

    The installer is other people's code run as root: it has no use for the
    scope's secrets, and the scope's ``PATH`` or ``HOME`` must not decide what
    root runs. Names are lowercased, which every tool the installer runs
    reads, so a private value wins however the VM's env spells the name.
    """
    return {
        name.lower(): value
        for environment in (invocation.environment, invocation.private_environment)
        for name, value in environment.items()
        if name.lower() in _PROXY_VARIABLES
    }


def _require_minimum_version(invocation: VMFeatureInvocation) -> None:
    """Require the VM's ``az``, which this feature did not install, to be one every sign-in method works with."""
    result = invocation.access.run(Command(("az", "version", "--output=json"), deadline=_DEADLINE))
    status = result.require_completed(invocation.access.vm_name)
    try:
        versions = json.loads(result.stdout)
    except ValueError:
        versions = None
    found = versions.get("azure-cli") if isinstance(versions, dict) else None
    numbers = re.match(r"(\d{1,6})\.(\d{1,6})\.(\d{1,6})", found) if isinstance(found, str) else None
    if status != 0 or numbers is None:
        raise ExternalError(f"'az version' did not report the Azure CLI's version (status {status})")
    if tuple(int(number) for number in numbers.groups()) < _MINIMUM_VERSION:
        minimum = ".".join(str(number) for number in _MINIMUM_VERSION)
        raise StateError(
            f"the VM's Azure CLI is version {numbers[0]}, and the 'azure' feature needs {minimum} or later",
            hint="The 'azure' feature did not install this 'az', so it does not change it. Update it the way it "
            "was installed, or remove it so that the feature installs its own.",
        )


def _certificate_path(invocation: UserFeatureInvocation) -> str:
    return f"{invocation.home.rstrip('/')}/{CERTIFICATE_FILE}"


def _report_displaced_sign_in(
    invocation: UserFeatureInvocation, prior: AzureCliAuth, auth: AzureCliAuth, *, cut_off: bool
) -> None:
    """Say what a failed change to another client leaves uncertain, once ``az`` may have signed that client in.

    ``az`` lists one account per subscription and has one default. The new
    sign-in can have taken either from the ``prior`` one, and signing it out
    again gives neither back. With ``cut_off`` this side stopped waiting for
    the sign-in, which can still finish on the VM after it is signed out.
    """
    invocation.report_incomplete(
        f"Until setup succeeds, the earlier Azure CLI sign-in of user '{invocation.username}' as "
        f"'{prior.client_id}' may no longer work, whatever a '{HINT_NAME}' hint its sessions still receive says"
    )
    if cut_off:
        invocation.report_incomplete(
            f"The Azure CLI sign-in of user '{invocation.username}' as '{auth.client_id}' was cut off and may still "
            "finish on the VM, leaving its credential there. Complete a reinit with this configuration before "
            "changing or removing it"
        )


def _report_lost_certificate(invocation: UserFeatureInvocation, prior: AzureCliAuth | None, auth: AzureCliAuth) -> None:
    """Say that the ``prior`` sign-in may get no new token when the certificate file it reads was replaced or removed.

    The files step ran before this init. Under another secret, or without the
    method, the file has certainly changed. Under the same secret only its
    value can have, which this feature cannot see. The sign-in may still work
    even so: ``az`` can store the new credential of the same client and then
    refuse the sign-in, for a client that can see no subscription.
    """
    if not isinstance(prior, ClientCertificateAuth):
        return
    unless = ""
    if isinstance(auth, ClientCertificateAuth) and auth.certificate == prior.certificate:
        unless = ", unless the certificate is still the one it used"
    invocation.report_incomplete(
        f"Until setup succeeds, any earlier Azure CLI sign-in of user '{invocation.username}' as "
        f"'{prior.client_id}' may get no new tokens, because its certificate file was replaced or removed{unless}"
    )


def _sign_in(invocation: UserFeatureInvocation, config: AzureUserConfig) -> None:
    """Sign the service principal in; one with no subscription signs in at tenant level, unless config requires one."""
    auth = config.auth
    if isinstance(auth, ClientSecretAuth):
        # ``@-`` reads the secret from standard input, so it is in no argument.
        credential, stdin = "--password=@-", invocation.secrets[auth.client_secret]
    else:
        credential, stdin = f"--certificate={_certificate_path(invocation)}", None
    _az(
        invocation,
        ("login", "--service-principal", f"--username={auth.client_id}", f"--tenant={auth.tenant}")
        + (credential, "--output=none")
        + (() if config.require_subscriptions else ("--allow-no-subscriptions",)),
        stdin=stdin,
        log_streams=False,
    )


def _emitted_env(invocation: UserFeatureInvocation, auth: AzureCliAuth) -> dict[str, str]:
    """The names the Azure SDKs' environment credential reads, for the certificate method only.

    A client secret is not handed on: a partial set selects nothing, and the
    full one would put the secret in every session's environment.
    """
    if isinstance(auth, ClientSecretAuth):
        return {}
    return {
        "AZURE_TENANT_ID": auth.tenant,
        "AZURE_CLIENT_ID": auth.client_id,
        "AZURE_CLIENT_CERTIFICATE_PATH": _certificate_path(invocation),
    }


def _hint(config: AzureUserConfig) -> str:
    """What an agent running as this user should know about the sign-in. Identifiers only, never the secret."""
    auth = config.auth
    subscription = "" if config.subscription is None else f", with default subscription {config.subscription}"
    sdks = (
        "Azure SDKs find the same identity through the AZURE_TENANT_ID, AZURE_CLIENT_ID and "
        "AZURE_CLIENT_CERTIFICATE_PATH variables. "
        if isinstance(auth, ClientCertificateAuth)
        else ""
    )
    return (
        f"The Azure CLI (`az`) is already signed in for this user as service principal {auth.client_id} "
        f"in tenant {auth.tenant}{subscription}. {sdks}Run `az` commands directly. Do not run `az login` or sign "
        "in yourself. The operator's reinit of this user repeats the sign-in. If `az` reports that the "
        "sign-in is missing or expired, tell the operator instead of signing in.\n"
    )


def _same(value: object, expected: str) -> bool:
    return isinstance(value, str) and value.lower() == expected.lower()


def _verify(invocation: UserFeatureInvocation, auth: AzureCliAuth) -> None:
    """Require the active account to be ``auth``'s service principal in its tenant."""
    active = _az_json(invocation, ("account", "show", "--output=json"))
    account = active if isinstance(active, dict) else {}
    user = account.get("user")
    user = user if isinstance(user, dict) else {}
    name, kind, tenant = user.get("name"), user.get("type"), account.get("tenantId")
    if _same(name, auth.client_id) and kind == "servicePrincipal" and _same(tenant, auth.tenant):
        return
    # Identifiers, not credentials; still guest output, so sanitized.
    observed = invocation.redactor.sanitize(f"'{name}' (type '{kind}') in tenant '{tenant}'")
    raise StateError(
        f"after sign-in the Azure CLI's active account for user '{invocation.username}' is {observed}, not "
        f"service principal '{auth.client_id}' in tenant '{auth.tenant}'",
        hint="Check the 'subscription' setting: selecting it can activate a different signed-in account.",
    )


def _undo_sign_in(invocation: UserFeatureInvocation, client_id: str) -> None:
    """Sign out the client a failed init may have signed in, so the failure leaves nothing it added."""
    try:
        with cancellation.shield():
            _sign_out(invocation, client_id)
    except BaseException as error:
        detail = invocation.redactor.sanitize(str(error)) or type(error).__name__
        invocation.report_incomplete(f"Could not sign '{client_id}' out after its setup failed: {detail}")
        if not isinstance(error, Exception):
            # The operator interrupted the sign-out itself.
            raise


def _sign_out(invocation: FacetInvocation, client_id: str) -> None:
    """Remove every credential ``az`` holds for ``client_id``; it is no error when there is none.

    Not only when ``az account list`` names the client. That list has one
    entry per subscription, so another identity's sign-in can replace the
    client's entry while its secret stays in ``az``'s separate credential file.
    """
    _az(invocation, ("logout", f"--username={client_id}"))


class _AzRefused(ExternalError):
    """``az`` ran and exited non-zero."""


def _az(
    invocation: FacetInvocation, arguments: tuple[str, ...], *, stdin: str | None = None, log_streams: bool = True
) -> bytes:
    """Run ``az`` in the user's login and interactive shell, where the presence probe looks, and return its output.

    The command's output is what the shell prints between two marker lines
    that carry a nonce fresh for this request, so output from the shell's
    startup cannot pass for it; the second marker carries the command's
    status. Its error stream is marked the same way, and a failure quotes
    only what follows that marker. A request that handles a credential turns
    ``log_streams`` off, which keeps both of its streams out of the operation log.
    """
    marker = f"{_MARKER_PREFIX}{new_nonce()}:"
    command = shell_command_line(("az", *arguments))
    begin_line = f"printf '\\n{marker}begin\\n'"
    source = f"{begin_line}\n{begin_line} >&2\n{command}\nprintf '\\n{marker}%s\\n' \"$?\"\n"
    result = invocation.access.run(
        Script(
            source,
            Shell.USER_DEFAULT,
            login=True,
            interactive=True,
            env=invocation.request_environment(),
            deadline=_DEADLINE,
            stdin=NoInput() if stdin is None else Bytes(stdin.encode("utf-8", "surrogateescape")),
            log_streams=log_streams,
        )
    )
    result.require_completed(invocation.access.vm_name)
    begin = (marker + "begin").encode()
    status_line = re.compile(re.escape(marker.encode()) + rb"(\d{1,3})")
    lines = result.stdout.splitlines()
    starts = [index for index, line in enumerate(lines) if line == begin]
    ends = [(index, match) for index, line in enumerate(lines) if (match := status_line.fullmatch(line))]
    if len(starts) != 1 or len(ends) != 1 or ends[0][0] < starts[0]:
        raise ExternalError(
            f"could not read the result of 'az {arguments[0]}' in the user's shell",
            hint="Check the user's login and interactive shell startup, then retry the operation.",
        )
    status = int(ends[0][1][1])
    if status != 0:
        # Only what follows the marker is the command's; the shell's startup writes before it.
        _, found, said = result.stderr.rpartition(begin + b"\n")
        detail = invocation.redactor.sanitize(said.decode("utf-8", "replace")) if found else ""
        raise _AzRefused(f"'az {arguments[0]}' failed with status {status}: {detail}".rstrip(": "))
    return b"\n".join(lines[starts[0] + 1 : ends[0][0]])


def _az_json(invocation: FacetInvocation, arguments: tuple[str, ...]) -> object:
    output = _az(invocation, arguments)
    try:
        return json.loads(output)
    except ValueError:
        raise ExternalError(f"'az {' '.join(arguments[:2])}' did not print JSON") from None
