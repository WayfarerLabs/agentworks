"""``feature/azure`` against a stand-in ``az``: what it runs, where the secret travels, and what it undoes."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event
from typing import Any

import pytest

from agentworks.capabilities.conformance import conformance_error
from agentworks.capabilities.descriptor import descriptor_for
from agentworks.capabilities.feature import FeatureEmission, FeatureFacetConfig
from agentworks.capabilities.feature.base import FEATURE_FACETS
from agentworks.capabilities.feature.setup import (
    UserFeatureInvocation,
    UserFeatureRetirement,
    VMFeatureInvocation,
    VMFeatureRetirement,
)
from agentworks.errors import AgentworksError, ConfigError, ExternalError, StateError, UserAbort
from agentworks.execution import cancellation
from agentworks.execution.access import Admin, Agent
from agentworks.execution.requests import Bytes, Command, NoInput, PythonProgram, Script
from agentworks.execution.results import Completed, Result
from agentworks.feature_setup.emission import accepted_emission
from agentworks.owner_setup.outcomes import Redactor
from agentworks.plugins.azure import PLUGIN
from agentworks.plugins.azure.feature import HINT_NAME, INSTALL_MARKER, AzureFeature, AzureUserConfig
from tests.vm_access_support import WRITTEN_IDENTITY, Call, RecordingVMAccess, check_result, is_command_check

_SECRET = "s3cret-value"
_TENANT = "00000000-0000-0000-0000-000000000000"
_CLIENT = "11111111-1111-1111-1111-111111111111"
_OTHER = "22222222-2222-2222-2222-222222222222"
_OTHER_TENANT = "33333333-3333-3333-3333-333333333333"


def _config(client: str = _CLIENT, tenant: str = _TENANT, **extra: Any) -> dict[str, Any]:
    auth = {"method": "client-secret", "tenant": tenant, "client_id": client, "client_secret": "sp-secret"}
    return {"auth": auth, **extra}


def _certificate_config(client: str = _CLIENT, **extra: Any) -> dict[str, Any]:
    auth = {"method": "client-certificate", "tenant": _TENANT, "client_id": client, "certificate": "sp-certificate"}
    return {"auth": auth, **extra}


def _option(command: list[str], name: str) -> str:
    """The value ``command`` passes as ``--name=value``, the one form that keeps a value from reading as an option."""
    (value,) = [word.removeprefix(f"--{name}=") for word in command if word.startswith(f"--{name}=")]
    return value


@dataclass
class FakeAz:
    """A guest whose ``az`` keeps signed-in service principals, each in a tenant, and one active account.

    As the real one does, it lists one account per subscription and keeps
    credentials apart from that list. With ``one_subscription`` every client
    has the same one, so a sign-in replaces the listed account, whose
    credential stays. With ``no_subscriptions`` a sign-in that does not allow
    for that stores its credential and then fails.
    """

    installed: bool = True
    accounts: list[tuple[str, str]] = field(default_factory=list)
    unlisted: list[str] = field(default_factory=list)
    one_subscription: bool = False
    no_subscriptions: bool = False
    active: tuple[str, str] | None = None
    refuse_login: bool = False
    after_login: Callable[[], None] = lambda: None
    refuse: tuple[str, ...] = ()
    set_activates: tuple[str, str] | None = None
    startup_output: bytes = b""
    startup_errors: bytes = b""
    commands: list[list[str]] = field(default_factory=list)
    scripts: list[Script] = field(default_factory=list)

    def answer(self, call: Call) -> Result | None:
        # As the real access does, refuse a request that a canceled batch did not shield.
        cancellation.checkpoint()
        request = call.request
        if is_command_check(request):
            return check_result(request, 0 if self.installed else 20)
        assert isinstance(request, Script)
        assert request.login and request.interactive, "az runs in the shell mode the presence probe looked in"
        begin, begin_errors, command, end = request.source.splitlines()
        argv = shlex.split(command)
        assert argv[0] == "az"
        self.commands.append(argv[1:])
        self.scripts.append(request)
        status, stdout, stderr = self._run(argv[1:])
        # What the shell prints around the command: its startup output, then the two marker lines.
        opened = subprocess.run(["sh", "-c", begin], capture_output=True, check=True).stdout
        closed = subprocess.run(["sh", "-c", f"(exit {status})\n{end}"], capture_output=True, check=True).stdout
        marked = subprocess.run(["sh", "-c", begin_errors], capture_output=True, check=True).stderr
        return Result(
            Completed(0), self.startup_output + opened + stdout + closed, self.startup_errors + marked + stderr
        )

    def _run(self, argv: list[str]) -> tuple[int, bytes, bytes]:
        if argv[0] in self.refuse or " ".join(argv[:2]) in self.refuse:
            return 1, b"", b"refused"
        match argv[:2]:
            case ["login", *_]:
                if self.refuse_login:
                    # A tool can echo what it was given.
                    return 1, b"", f"AADSTS7000215: invalid secret {_SECRET}".encode()
                account = (_option(argv, "username"), _option(argv, "tenant"))
                if self.no_subscriptions and "--allow-no-subscriptions" not in argv:
                    self.unlisted.append(account[0])
                    return 1, b"", b"No subscriptions found"
                if self.one_subscription:
                    self.unlisted += [client for client, _ in self.accounts if client != account[0]]
                    self.accounts = []
                self.accounts = [*(item for item in self.accounts if item != account), account]
                self.active = account
                self.after_login()
            case ["account", "set"]:
                if self.set_activates is not None:
                    self.active = self.set_activates
            case ["account", "show"]:
                client, tenant = self.active or (None, None)
                shown = {"tenantId": tenant, "user": {"name": client, "type": "servicePrincipal"}}
                return 0, json.dumps(shown, indent=2).encode(), b""
            case ["logout", *_]:
                client = _option(argv, "username")
                self.accounts = [item for item in self.accounts if item[0] != client]
                self.unlisted = [item for item in self.unlisted if item != client]
        return 0, b"", b""


@dataclass
class Guest:
    az: FakeAz
    access: RecordingVMAccess
    incomplete: list[str] = field(default_factory=list)
    secret: str = _SECRET

    def _common(self, db: Any) -> dict[str, Any]:
        return {
            "vm": db.get_vm("box"),
            "access": self.access,
            "files": self.access.files(),
            "environment": {"SCOPE": "scope-value"},
            "redactor": Redactor(),
            "report_incomplete": self.incomplete.append,
            "username": "agt-dev",
            "home": "/home/agt-dev",
        }

    def init(self, db: Any, config: dict[str, Any], *, prior: dict[str, Any] | None = None) -> FeatureEmission:
        invocation = UserFeatureInvocation(
            **self._common(db),
            secrets={"sp-secret": self.secret, "sp-certificate": _SECRET, "other-certificate": _SECRET},
            prior_config=None if prior is None else AzureUserConfig.model_validate(prior),
        )
        return AzureFeature("dev", config, facet="user", owner_kind="agent").user_init(invocation)

    def retire(self, db: Any, prior: dict[str, Any]) -> None:
        invocation = UserFeatureRetirement(**self._common(db), prior_config=AzureUserConfig.model_validate(prior))
        AzureFeature("dev", None, facet="user", owner_kind="agent").user_retire(invocation)


@pytest.fixture
def guest(db) -> Guest:
    db.insert_vm("box", site="local", hostname="box")
    az = FakeAz()
    access = RecordingVMAccess([], Agent("dev", "agt-dev"))
    access.answer = az.answer
    return Guest(az, access)


def test_the_plugin_publishes_a_conforming_feature_with_a_vm_and_a_user_facet() -> None:
    assert AzureFeature in PLUGIN.capabilities["feature"]
    assert conformance_error(descriptor_for("feature"), AzureFeature) is None
    assert [facet for facet in FEATURE_FACETS if AzureFeature.implements(facet)] == ["vm", "user"]


def test_config_names_its_secret_as_a_reference_and_requires_tenant_and_client_ids() -> None:
    feature = AzureFeature("dev", _config(), facet="user", owner_kind="agent")
    assert feature.secret_names() == ("sp-secret",)
    for field_name in ("tenant", "client_id"):
        bad = _config()
        bad["auth"][field_name] = "contoso.onmicrosoft.com"
        with pytest.raises(ConfigError):
            AzureFeature("dev", bad, facet="user", owner_kind="agent")
    with pytest.raises(ConfigError):
        AzureFeature("dev", {"subscription": "prod"}, facet="user", owner_kind="agent")


@pytest.mark.parametrize("subscription", [None, "prod"])
def test_sign_in_sends_the_secret_on_standard_input_only_and_verifies_the_identity(db, guest, subscription) -> None:
    extra = {} if subscription is None else {"subscription": subscription}
    emission = guest.init(db, _config(**extra))
    # The hint names the identity, by identifiers the config already holds, and nothing is emitted as env.
    assert emission.env == {} and set(emission.hints) == {HINT_NAME}
    hint = emission.hints[HINT_NAME]
    assert _CLIENT in hint and _TENANT in hint and _SECRET not in hint
    assert subscription is None or subscription in hint
    # Core accepts it as it is: a valid name, and text within what a hint may hold.
    assert accepted_emission(emission, (), nameable=()).hints == {HINT_NAME: hint}

    login, *rest = guest.az.commands
    assert login[:2] == ["login", "--service-principal"]
    assert _option(login, "username") == _CLIENT and _option(login, "tenant") == _TENANT
    assert "--password=@-" in login
    expected = [["account", "show"]] if subscription is None else [["account", "set"], ["account", "show"]]
    assert [command[:2] for command in rest] == expected
    if subscription is not None:
        assert _option(rest[0], "subscription") == subscription
    # No token is ever requested: its output would reach the operation log.
    assert not any("get-access-token" in command for command in guest.az.commands)

    sign_in, *others = guest.az.scripts
    assert sign_in.stdin == Bytes(_SECRET.encode()) and sign_in.log_streams is False
    assert all(script.stdin == NoInput() for script in others)
    for script in guest.az.scripts:
        assert _SECRET not in script.source and _SECRET not in script.env.values()
        assert script.env == {"SCOPE": "scope-value"}
    assert guest.az.active == (_CLIENT, _TENANT)


def test_a_principal_with_no_subscription_signs_in_unless_config_requires_one(db, guest) -> None:
    guest.az.no_subscriptions = True
    guest.init(db, _config())
    assert guest.az.active == (_CLIENT, _TENANT)

    guest.az.accounts, guest.az.active = [], None
    with pytest.raises(ExternalError):
        guest.init(db, _config(require_subscriptions=True))
    # The refused attempt leaves no credential behind.
    assert guest.az.accounts == [] and guest.az.unlisted == []


def test_requiring_a_subscription_does_not_sign_out_the_client_already_signed_in(db, guest) -> None:
    guest.az.accounts = [(_CLIENT, _TENANT)]
    guest.az.no_subscriptions = True
    with pytest.raises(ExternalError):
        guest.init(db, _config(require_subscriptions=True), prior=_config())
    assert guest.az.accounts == [(_CLIENT, _TENANT)]
    assert len(guest.incomplete) == 1


def test_a_certificate_is_kept_as_a_file_and_signs_in_by_its_path_alone(db, guest) -> None:
    feature = AzureFeature("dev", _certificate_config(), facet="user", owner_kind="agent")
    assert feature.secret_names() == ("sp-certificate",)
    ((key, entry),) = feature.scope_files().items()
    assert entry.model_dump() == {"secret": "sp-certificate", "mode": "0600"}
    path = f"/home/agt-dev/{key}"

    emission = guest.init(db, _certificate_config())

    login, show = guest.az.commands
    assert _option(login, "certificate") == path and show[:2] == ["account", "show"]
    assert _option(login, "username") == _CLIENT and _option(login, "tenant") == _TENANT
    assert not any(word.startswith("--password") for word in login)
    assert guest.az.scripts[0].log_streams is False
    assert all(script.stdin == NoInput() and _SECRET not in script.source for script in guest.az.scripts)
    assert emission.env == {
        "AZURE_TENANT_ID": _TENANT,
        "AZURE_CLIENT_ID": _CLIENT,
        "AZURE_CLIENT_CERTIFICATE_PATH": path,
    }
    assert accepted_emission(emission, (_SECRET,), nameable=()).env == emission.env


def test_the_client_secret_method_and_the_vm_facet_keep_no_file() -> None:
    assert AzureFeature("dev", _config(), facet="user", owner_kind="agent").scope_files() == {}
    assert AzureFeature("base", {}, facet="vm", owner_kind="vm").scope_files() == {}


def test_a_secret_read_from_bytes_that_are_not_utf8_is_sent_as_those_bytes(db, guest) -> None:
    data = b"key\xff\xfe"
    guest.secret = data.decode("utf-8", "surrogateescape")
    guest.init(db, _config())
    assert guest.az.scripts[0].stdin == Bytes(data)


def test_shell_startup_output_does_not_reach_what_az_printed(db, guest) -> None:
    guest.az.accounts = [(_OTHER, _TENANT)]
    guest.az.startup_output = b'Welcome back\n{"motd": true}\nunterminated'
    guest.init(db, _config(), prior=_config(client=_OTHER))
    assert guest.az.accounts == [(_CLIENT, _TENANT)]


def test_output_without_this_requests_markers_is_an_error(db, guest) -> None:
    def unmarked(call: Call) -> Result | None:
        if is_command_check(call.request):
            return check_result(call.request, 0)
        return Result(Completed(0), b'{"user": {}}')

    guest.access.answer = unmarked
    with pytest.raises(ExternalError) as failed:
        guest.init(db, _config())
    assert failed.value.hint


def test_a_missing_cli_is_a_recoverable_error_before_any_az_request(db, guest) -> None:
    guest.az.installed = False
    with pytest.raises(StateError) as refused:
        guest.init(db, _config())
    assert refused.value.hint
    assert guest.az.commands == []


def test_a_refused_sign_in_fails_without_quoting_the_secret_and_leaves_nothing_signed_in(db, guest) -> None:
    guest.az.refuse_login = True
    guest.az.startup_errors = b"shell startup complaint\n"
    with pytest.raises(ExternalError) as failed:
        guest.init(db, _config())
    assert _SECRET not in str(failed.value)
    # The upstream error code the operator needs survives redaction; the shell's own stderr does not.
    assert "AADSTS7000215" in str(failed.value)
    assert "shell startup complaint" not in str(failed.value)
    # A refused sign-in may still have stored something, so the attempt is undone like any other.
    assert [command[0] for command in guest.az.commands] == ["login", "logout"]
    assert guest.az.accounts == []


def test_a_subscription_that_activates_another_account_fails_verification_and_undoes_the_sign_in(db, guest) -> None:
    guest.az.accounts = [(_OTHER, _TENANT)]
    guest.az.set_activates = (_OTHER, _TENANT)
    with pytest.raises(StateError) as failed:
        guest.init(db, _config(subscription="shared"))
    # The account az reported is named, so the operator can see which one took over.
    assert _OTHER in str(failed.value)
    assert guest.az.accounts == [(_OTHER, _TENANT)], "the new client is signed out again; the other is untouched"


def test_an_active_account_in_another_tenant_fails_verification(db, guest) -> None:
    guest.az.set_activates = (_CLIENT, _OTHER_TENANT)
    with pytest.raises(StateError):
        guest.init(db, _config(subscription="shared"))
    assert guest.az.accounts == []


@pytest.mark.parametrize("refused", ["account set", "account show"])
def test_a_failure_after_sign_in_signs_the_new_client_out(db, guest, refused) -> None:
    guest.az.accounts = [(_OTHER, _TENANT)]
    guest.az.refuse = (refused,)
    with pytest.raises(ExternalError):
        guest.init(db, _config(subscription="prod"), prior=_config(client=_OTHER))
    assert guest.az.accounts == [(_OTHER, _TENANT)]
    # The new sign-in took the default, and perhaps the subscription, from the earlier one.
    assert len(guest.incomplete) == 1 and _OTHER in guest.incomplete[0]


def test_a_failure_after_sign_in_keeps_a_client_the_recorded_config_already_had(db, guest) -> None:
    guest.az.accounts = [(_CLIENT, _TENANT)]
    guest.az.refuse = ("account set",)
    with pytest.raises(ExternalError):
        guest.init(db, _config(subscription="prod"), prior=_config())
    assert guest.az.accounts == [(_CLIENT, _TENANT)]
    assert not any(command[0] == "logout" for command in guest.az.commands)
    # The kept hint may now describe another default subscription, which the record must say.
    assert len(guest.incomplete) == 1


def test_a_sign_out_that_fails_while_undoing_reports_incomplete_and_keeps_the_original_error(db, guest) -> None:
    guest.az.refuse = ("account set", "logout")
    with pytest.raises(ExternalError) as failed:
        guest.init(db, _config(subscription="prod"))
    assert failed.value.__context__ is None
    assert len(guest.incomplete) == 1


def test_a_prior_client_that_cannot_be_signed_out_undoes_the_new_sign_in(db, guest) -> None:
    guest.az.accounts = [(_OTHER, _TENANT)]
    guest.az.refuse = ("logout",)
    with pytest.raises(ExternalError):
        guest.init(db, _config(), prior=_config(client=_OTHER))
    # The record keeps the earlier config, so the new client must not stay behind it. Here its
    # sign-out is refused too, which is reported, never hidden.
    assert any(_CLIENT in reason for reason in guest.incomplete)


def test_a_changed_client_is_signed_out_only_after_the_new_one_verified(db, guest) -> None:
    guest.az.accounts, guest.az.active = [(_OTHER, _TENANT)], (_OTHER, _TENANT)
    guest.init(db, _config(), prior=_config(client=_OTHER))
    assert [command[:2] for command in guest.az.commands] == [
        ["login", "--service-principal"],
        ["account", "show"],
        ["logout", f"--username={_OTHER}"],
    ]
    assert guest.az.accounts == [(_CLIENT, _TENANT)]


def test_a_replaced_client_that_az_no_longer_lists_is_signed_out(db, guest) -> None:
    guest.az.one_subscription = True
    guest.init(db, _config(client=_OTHER))
    guest.init(db, _config(), prior=_config(client=_OTHER))
    assert guest.az.accounts == [(_CLIENT, _TENANT)] and guest.az.unlisted == []


@pytest.mark.parametrize("ending", [KeyboardInterrupt, UserAbort])
@pytest.mark.parametrize("prior", [None, _config(client=_OTHER)], ids=["first-setup", "client-changed"])
def test_a_sign_in_that_is_cut_off_is_undone_and_reported(db, guest, prior, ending) -> None:
    """By Ctrl-C, or by a batch's cancellation, after which a request that is not shielded is refused."""
    guest.az.accounts = [] if prior is None else [(_OTHER, _TENANT)]
    listed = list(guest.az.accounts)
    event = Event()

    def cut_off() -> None:
        if ending is KeyboardInterrupt:
            raise KeyboardInterrupt
        event.set()
        cancellation.checkpoint()

    guest.az.after_login = cut_off
    with cancellation.bind(event), pytest.raises(ending):
        guest.init(db, _config(), prior=prior)
    assert guest.az.accounts == listed
    # The record will name the earlier client, so it has to say that the new one's sign-in may yet finish.
    assert [client in reason for client, reason in zip((_OTHER, _CLIENT), guest.incomplete, strict=False)] == (
        [] if prior is None else [True, True]
    )


def test_a_client_is_one_client_however_its_identifier_is_spelled(db, guest) -> None:
    client = "abcdef00-0000-0000-0000-000000000000"
    guest.init(db, _config(client=client))
    guest.init(db, _config(client=client.upper()), prior=_config(client=client))
    assert guest.az.accounts == [(client, _TENANT)]
    guest.retire(db, _config(client=client.upper()))
    assert guest.az.accounts == []


def test_a_tenant_change_for_the_same_client_signs_nothing_out(db, guest) -> None:
    guest.az.accounts, guest.az.active = [(_CLIENT, _OTHER_TENANT)], (_CLIENT, _OTHER_TENANT)
    guest.init(db, _config(), prior=_config(tenant=_OTHER_TENANT))
    assert not any(command[0] == "logout" for command in guest.az.commands)
    # Signing the client out would take the new tenant's entry with it, so the old one stays.
    assert guest.az.accounts == [(_CLIENT, _OTHER_TENANT), (_CLIENT, _TENANT)]
    assert guest.az.active == (_CLIENT, _TENANT)


def test_a_failed_change_leaves_the_previous_identity_signed_in(db, guest) -> None:
    guest.az.accounts, guest.az.active = [(_OTHER, _TENANT)], (_OTHER, _TENANT)
    guest.az.refuse_login = True
    with pytest.raises(ExternalError):
        guest.init(db, _config(), prior=_config(client=_OTHER))
    assert guest.az.accounts == [(_OTHER, _TENANT)] and guest.incomplete == []


def test_an_unchanged_identity_signs_nothing_out(db, guest) -> None:
    guest.init(db, _config(), prior=_config())
    assert not any(command[0] == "logout" for command in guest.az.commands)
    assert guest.az.accounts == [(_CLIENT, _TENANT)]


@pytest.mark.parametrize("config", [_config(), _certificate_config()], ids=["client-secret", "client-certificate"])
def test_retirement_signs_the_recorded_client_out(db, guest, config) -> None:
    guest.az.accounts = [(_CLIENT, _TENANT), (_OTHER, _TENANT)]
    guest.retire(db, config)
    assert guest.az.accounts == [(_OTHER, _TENANT)] and guest.incomplete == []
    assert all(script.stdin == NoInput() for script in guest.az.scripts)


def test_retirement_signs_out_a_client_that_az_no_longer_lists(db, guest) -> None:
    guest.az.accounts, guest.az.unlisted = [(_OTHER, _TENANT)], [_CLIENT]
    guest.retire(db, _config())
    assert guest.az.accounts == [(_OTHER, _TENANT)] and guest.az.unlisted == []


def test_retirement_without_the_cli_reports_incomplete_and_runs_nothing(db, guest) -> None:
    guest.az.installed = False
    guest.retire(db, _config())
    assert len(guest.incomplete) == 1 and guest.az.commands == []


def _other_certificate(client: str = _CLIENT) -> dict[str, Any]:
    config = _certificate_config(client)
    config["auth"]["certificate"] = "other-certificate"
    return config


@pytest.mark.parametrize(
    ("config", "prior", "lost"),
    [
        (_certificate_config(_OTHER), _certificate_config(), True),
        (_other_certificate(_OTHER), _certificate_config(), True),
        (_config(_OTHER), _certificate_config(), True),
        (_certificate_config(_OTHER), _config(), False),
        (_config(_OTHER), _config(), False),
    ],
    ids=[
        "client-changed",
        "client-and-certificate-changed",
        "to-client-secret",
        "from-client-secret",
        "no-certificate",
    ],
)
@pytest.mark.parametrize("failure", ["login", "missing-cli", "after-login"])
def test_a_failed_change_from_a_certificate_reports_the_earlier_sign_in_lost(
    db, guest, config, prior, lost, failure
) -> None:
    guest.az.accounts = [(_CLIENT, _TENANT)]
    guest.az.refuse_login = failure == "login"
    guest.az.installed = failure != "missing-cli"
    guest.az.refuse = ("account show",) if failure == "after-login" else ()
    with pytest.raises(AgentworksError):
        guest.init(db, config, prior=prior)
    # Without a certificate the earlier sign-in outlives any failure but one after the new sign-in.
    assert len(guest.incomplete) == (1 if lost or failure == "after-login" else 0)
    assert all(_CLIENT in reason for reason in guest.incomplete)


@pytest.mark.parametrize("config", [_config(), _other_certificate()], ids=["client-secret", "other-certificate"])
def test_the_same_client_reports_its_certificate_lost_only_until_a_sign_in_replaced_it(db, guest, config) -> None:
    guest.az.accounts = [(_CLIENT, _TENANT)]
    guest.az.refuse_login = True
    with pytest.raises(ExternalError):
        guest.init(db, config, prior=_certificate_config())
    assert len([reason for reason in guest.incomplete if _CLIENT in reason]) == 1

    # Signed in with the new credential, the client no longer reads the earlier file.
    guest.incomplete.clear()
    guest.az.refuse_login, guest.az.refuse = False, ("account show",)
    with pytest.raises(ExternalError):
        guest.init(db, config, prior=_certificate_config())
    assert not any(_CLIENT in reason for reason in guest.incomplete)


@dataclass
class FakeVM:
    """A VM whose system ``az`` the installer provides, with the feature's marker file."""

    access: RecordingVMAccess
    version: str | None = None
    """What the ``az`` on the system ``PATH`` reports as its version, or ``None`` when there is none."""
    version_output: bytes | None = None
    admin_has_az: bool = False
    marked: bool = False
    installer: Result = field(default_factory=lambda: Result(Completed(0)))
    installs_az: bool = True
    redactor: Redactor = field(default_factory=Redactor)
    environment: dict[str, str] = field(default_factory=dict)
    private_environment: dict[str, str] = field(default_factory=dict)
    events: list[str] = field(default_factory=list)
    installers: list[Script] = field(default_factory=list)

    def answer(self, call: Call) -> Result | None:
        request = call.request
        if isinstance(request, PythonProgram):
            operation, argument = request.args
            return self._file(operation, json.loads(argument))
        if request.elevated:
            self.events.append("install")
            self.installers.append(request)
            if self.installer.completion == Completed(0) and self.installs_az:
                self.version = "2.94.1"
            return self.installer
        if is_command_check(request):
            return check_result(request, 0 if self.admin_has_az or self.version else 20)
        # Anything else must see the VM as any user would: no startup files, no scope env.
        assert request.env == {}
        if isinstance(request, Command):
            assert request.argv == ("az", "version", "--output=json")
            reported = json.dumps({"azure-cli": self.version, "azure-cli-core": "0.0.1"}).encode()
            return Result(Completed(0), reported if self.version_output is None else self.version_output)
        assert isinstance(request, Script) and not request.login and not request.interactive
        return Result(Completed(127 if self.version is None else 0))

    def _file(self, operation: str, params: dict[str, Any]) -> Result:
        assert params["path"] == INSTALL_MARKER
        if operation == "stat":
            observed: dict[str, Any] = {"kind": "absent", "mode": None, "digest": None}
            if self.marked:
                observed = {"kind": "file", "mode": 0o644, "digest": hashlib.sha256(b"").hexdigest()}
            return Result(Completed(0), json.dumps(observed).encode())
        assert operation == "write" and (params["mode"], params["parent_mode"]) == (0o644, 0o755)
        self.events.append("mark")
        self.marked = True
        return Result(Completed(0), WRITTEN_IDENTITY)

    def _common(self, db: Any) -> dict[str, Any]:
        return {
            "vm": db.get_vm("box"),
            "access": self.access,
            "files": self.access.files(),
            "environment": self.environment,
            "redactor": self.redactor,
        }

    def init(self, db: Any) -> None:
        invocation = VMFeatureInvocation(**self._common(db), private_environment=self.private_environment)
        assert AzureFeature("base", {}, facet="vm", owner_kind="vm").vm_init(invocation) == FeatureEmission()

    def retire(self, db: Any) -> None:
        invocation = VMFeatureRetirement(**self._common(db), prior_config=FeatureFacetConfig())
        AzureFeature("base", None, facet="vm", owner_kind="vm").vm_retire(invocation)

    def elevated(self) -> list[Any]:
        return [request for request in self.access.requests() if request.elevated]


@pytest.fixture
def machine(db) -> FakeVM:
    db.insert_vm("box", site="local", hostname="box")
    result = FakeVM(RecordingVMAccess([], Admin()))
    result.access.answer = result.answer
    return result


@pytest.mark.parametrize("admin_has_az", [False, True], ids=["none", "admin-only"])
def test_a_vm_without_the_cli_gets_it_installed_as_the_features_own(db, machine, admin_has_az) -> None:
    machine.admin_has_az = admin_has_az
    machine.init(db)
    # Marked first, so an interrupted install is still known to be the feature's.
    assert machine.events == ["mark", "install"]
    assert len(machine.elevated()) == 2


def test_the_features_own_install_is_updated_whatever_its_version(db, machine) -> None:
    machine.version, machine.marked = "2.1.0", True
    machine.init(db)
    assert machine.events[-1] == "install"


@pytest.mark.parametrize("version", ["2.66.0", "2.100.1", "3.0.0"])
def test_an_install_from_elsewhere_is_only_checked(db, machine, version) -> None:
    machine.version = version
    machine.init(db)
    assert machine.elevated() == []


def test_an_older_install_from_elsewhere_is_refused_and_left_alone(db, machine) -> None:
    machine.version = "2.9.1"
    with pytest.raises(StateError) as refused:
        machine.init(db)
    assert "2.9.1" in str(refused.value) and "2.66.0" in str(refused.value) and refused.value.hint
    assert machine.elevated() == []


@pytest.mark.parametrize("reported", [b"", b"[]", b'{"azure-cli": 2}', b'{"azure-cli": "' + b"9" * 5000 + b'.0.0"}'])
def test_a_version_that_cannot_be_read_is_a_recoverable_error(db, machine, reported) -> None:
    machine.version, machine.version_output = "2.66.0", reported
    with pytest.raises(ExternalError):
        machine.init(db)
    assert machine.elevated() == []


def test_only_proxy_settings_reach_the_installer_and_private_ones_win(db, machine) -> None:
    machine.environment = {
        "TOKEN": "scope-secret",
        "PATH": "/home/admin/bin",
        "HTTPS_PROXY": "http://scope:1",
        "no_proxy": "internal",
    }
    machine.private_environment = {"https_proxy": "http://private:1", "OTHER": "private-secret"}
    machine.init(db)
    (installer,) = machine.installers
    assert installer.env == {"https_proxy": "http://private:1", "no_proxy": "internal"}
    assert installer.stdin == NoInput() and not installer.login


def test_a_failed_installer_is_quoted_redacted_and_the_next_run_finishes_it(db, machine) -> None:
    # The installer prints its own refusals on standard output.
    machine.installer = Result(Completed(100), b"no package for this system, via http://user:pr0xy-pass@proxy\n")
    machine.redactor = Redactor(("pr0xy-pass",))
    with pytest.raises(ExternalError) as failed:
        machine.init(db)
    assert "no package for this system" in str(failed.value) and "pr0xy-pass" not in str(failed.value)
    assert machine.marked
    machine.installer = Result(Completed(0))
    machine.init(db)
    assert machine.version is not None and len(machine.installers) == 2


def test_an_installer_that_succeeds_without_providing_the_cli_is_an_error(db, machine) -> None:
    machine.installs_az = False
    with pytest.raises(StateError) as failed:
        machine.init(db)
    assert failed.value.hint


_FAKE_CURL = """\
#!/bin/sh
fail=
for word in "$@"; do
  case "$word" in --*) ;; -*f*) fail=1 ;; esac
done
if [ "$ANSWER" = error-page ] && [ -n "$fail" ]; then
  echo "curl: (22) error" >&2
  exit 22
fi
[ "$ANSWER" = empty ] || echo 'echo ran; echo ran-stderr >&2; exit 7'
[ "$ANSWER" != truncated ] || exit 18
"""
"""``curl`` answering with a script that says it ran. As the real one does, it prints an HTTP error's page unless given
``-f``, and what arrived before a connection broke."""


@pytest.mark.parametrize(
    ("answer", "status"), [("script", 7), ("error-page", 22), ("truncated", 18), ("empty", 1), ("broken-dpkg", 2)]
)
def test_the_installer_runs_only_once_its_whole_script_arrived(db, machine, tmp_path, answer, status) -> None:
    machine.init(db)
    dpkg = '#!/bin/sh\n[ "$ANSWER" != broken-dpkg ] || exit 2\necho configured\n'
    for name, source in (("curl", _FAKE_CURL), ("dpkg", dpkg)):
        (tmp_path / name).write_text(source)
        (tmp_path / name).chmod(0o755)
    environment = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "ANSWER": answer}
    completed = subprocess.run(
        ["sh"], input=machine.installers[0].source.encode(), env=environment, capture_output=True, check=False
    )
    assert completed.returncode == status
    # Everything said, on either stream, is in the one a failure quotes from.
    assert completed.stderr == b""
    lines = completed.stdout.decode().splitlines()
    if answer == "script":
        assert lines == ["configured", "ran", "ran-stderr"]
    else:
        assert "ran" not in lines


def test_dropping_the_vm_activation_changes_nothing_and_restoring_it_resumes_updates(db, machine) -> None:
    machine.init(db)
    machine.events.clear()
    machine.retire(db)
    assert machine.events == [] and machine.marked
    machine.init(db)
    assert machine.events[-1] == "install"
