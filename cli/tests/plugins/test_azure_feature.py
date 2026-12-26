"""``feature/azure`` against a stand-in ``az``: what it runs, where the secret travels, and what it undoes."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import Mock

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
from agentworks.capabilities.harness_integration.kinds import HarnessIntegrationEntry
from agentworks.errors import AgentworksError, ConfigError, ExternalError, StateError
from agentworks.execution.access import Admin, Agent
from agentworks.execution.requests import Bytes, NoInput, PythonProgram, Script
from agentworks.execution.results import Completed, Result
from agentworks.feature_setup.emission import accepted_emission
from agentworks.feature_setup.state import read_feature_setup
from agentworks.origin import Origin
from agentworks.owner_setup.lifecycle import apply_vm_setup, prepare_vm_setup
from agentworks.owner_setup.outcomes import Redactor, SetupFailure
from agentworks.plugins import seated_plugin
from agentworks.plugins.azure import PLUGIN
from agentworks.plugins.azure.feature import HINT_NAME, INSTALL_MARKER, AzureFeature, AzureUserConfig
from agentworks.resources.registry import Registry
from agentworks.schema import CapabilityConfig
from agentworks.vms.admin import AdminConfig
from agentworks.vms.templates import resolve_from_dict
from tests.nested_locks_support import holding_vm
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
    """A guest whose ``az`` keeps signed-in service principals, each in a tenant, and one active account."""

    installed: bool = True
    version: str | None = "2.66.0"
    accounts: list[tuple[str, str]] = field(default_factory=list)
    active: tuple[str, str] | None = None
    refuse_login: bool = False
    refuse: tuple[str, ...] = ()
    set_activates: tuple[str, str] | None = None
    startup_output: bytes = b""
    startup_errors: bytes = b""
    commands: list[list[str]] = field(default_factory=list)
    scripts: list[Script] = field(default_factory=list)

    def answer(self, call: Call) -> Result | None:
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
            case ["version", *_]:
                return 0, json.dumps({"azure-cli": self.version, "azure-cli-core": "0.0.1"}).encode(), b""
            case ["login", *_]:
                if self.refuse_login:
                    # A tool can echo what it was given.
                    return 1, b"", f"AADSTS7000215: invalid secret {_SECRET}".encode()
                account = (_option(argv, "username"), _option(argv, "tenant"))
                self.accounts = [*(item for item in self.accounts if item != account), account]
                self.active = account
            case ["account", "set"]:
                if self.set_activates is not None:
                    self.active = self.set_activates
            case ["account", "show"]:
                client, tenant = self.active or (None, None)
                shown = {"tenantId": tenant, "user": {"name": client, "type": "servicePrincipal"}}
                return 0, json.dumps(shown, indent=2).encode(), b""
            case ["account", "list"]:
                # The one projection the feature asks for; anything else would print whole accounts.
                assert _option(argv, "query") == "[].user.name"
                return 0, json.dumps([client for client, _ in self.accounts]).encode(), b""
            case ["logout", *_]:
                client = _option(argv, "username")
                if not any(item[0] == client for item in self.accounts):
                    return 1, b"", b"no such account"
                self.accounts = [item for item in self.accounts if item[0] != client]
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
    assert accepted_emission(emission, Redactor(), nameable=()).hints == {HINT_NAME: hint}

    login, *rest = guest.az.commands
    assert login[:2] == ["login", "--service-principal"]
    assert _option(login, "username") == _CLIENT and _option(login, "tenant") == _TENANT
    assert "--password=@-" in login
    # A principal with no subscription can still sign in.
    assert "--allow-no-subscriptions" in login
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


def test_a_certificate_is_kept_as_a_file_and_signs_in_by_its_path_alone(db, guest) -> None:
    feature = AzureFeature("dev", _certificate_config(), facet="user", owner_kind="agent")
    assert feature.secret_names() == ("sp-certificate",)
    ((key, entry),) = feature.scope_files().items()
    assert entry.model_dump() == {"secret": "sp-certificate", "mode": "0600"}
    path = f"/home/agt-dev/{key}"

    emission = guest.init(db, _certificate_config())

    version, login, show = guest.az.commands
    assert version[0] == "version"
    assert _option(login, "certificate") == path and show[:2] == ["account", "show"]
    assert _option(login, "username") == _CLIENT and _option(login, "tenant") == _TENANT
    assert not any(word.startswith("--password") for word in login)
    assert guest.az.scripts[1].log_streams is False
    assert all(script.stdin == NoInput() and _SECRET not in script.source for script in guest.az.scripts)
    assert emission.env == {
        "AZURE_TENANT_ID": _TENANT,
        "AZURE_CLIENT_ID": _CLIENT,
        "AZURE_CLIENT_CERTIFICATE_PATH": path,
    }
    assert accepted_emission(emission, Redactor((_SECRET,)), nameable=()).env == emission.env


def test_the_client_secret_method_keeps_no_file() -> None:
    assert AzureFeature("dev", _config(), facet="user", owner_kind="agent").scope_files() == {}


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


def test_the_certificate_method_refuses_an_old_cli_before_signing_in(db, guest) -> None:
    guest.az.version = "2.9.1"
    with pytest.raises(StateError) as refused:
        guest.init(db, _certificate_config())
    assert "2.9.1" in str(refused.value) and "2.66.0" in str(refused.value) and refused.value.hint
    assert [command[0] for command in guest.az.commands] == ["version"]
    # The change replaced the earlier sign-in's certificate file, as it does when the CLI is missing.
    with pytest.raises(StateError):
        guest.init(db, _certificate_config(_OTHER), prior=_certificate_config())
    assert len(guest.incomplete) == 1 and _CLIENT in guest.incomplete[0]
    # A client secret works with any version, so that method does not ask.
    guest.az.commands.clear()
    guest.init(db, _config())
    assert guest.az.commands[0][0] == "login"


def test_a_refused_sign_in_fails_without_quoting_the_secret_and_leaves_nothing_signed_in(db, guest) -> None:
    guest.az.refuse_login = True
    guest.az.startup_errors = b"shell startup complaint\n"
    with pytest.raises(ExternalError) as failed:
        guest.init(db, _config())
    assert _SECRET not in str(failed.value)
    # The upstream error code the operator needs survives redaction; the shell's own stderr does not.
    assert "AADSTS7000215" in str(failed.value)
    assert "shell startup complaint" not in str(failed.value)
    # A refused sign-in may still have stored something, so the attempt is probed like any other.
    assert [command[:2] for command in guest.az.commands] == [["login", "--service-principal"], ["account", "list"]]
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
    assert guest.az.accounts == [(_OTHER, _TENANT)] and guest.incomplete == []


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
    assert len(guest.incomplete) == 1


def test_a_changed_client_is_signed_out_only_after_the_new_one_verified(db, guest) -> None:
    guest.az.accounts, guest.az.active = [(_OTHER, _TENANT)], (_OTHER, _TENANT)
    guest.init(db, _config(), prior=_config(client=_OTHER))
    assert [command[:2] for command in guest.az.commands] == [
        ["login", "--service-principal"],
        ["account", "show"],
        ["account", "list"],
        ["logout", f"--username={_OTHER}"],
    ]
    assert guest.az.accounts == [(_CLIENT, _TENANT)]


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
    assert guest.az.accounts == [(_OTHER, _TENANT)]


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


def test_retirement_does_nothing_when_the_client_is_already_signed_out(db, guest) -> None:
    guest.az.accounts = [(_OTHER, _TENANT)]
    guest.retire(db, _config())
    assert [command[:2] for command in guest.az.commands] == [["account", "list"]]
    assert guest.incomplete == []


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
    assert len(guest.incomplete) == (1 if lost else 0)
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
    """A VM whose ``az`` the installer provides, with the feature's marker file, as the admin's access sees it."""

    az: FakeAz
    access: RecordingVMAccess
    marked: bool = False
    installer_status: int = 0
    installs_az: bool = True
    events: list[str] = field(default_factory=list)
    installers: list[Script] = field(default_factory=list)

    def answer(self, call: Call) -> Result | None:
        request = call.request
        if isinstance(request, PythonProgram):
            operation, argument = request.args
            # Digests and sizes travel on the first line of standard input, the rest in the argument.
            sealed = request.stdin.data.splitlines()[0] if isinstance(request.stdin, Bytes) else b"{}"
            params = {**json.loads(argument), **json.loads(sealed)}
            assert params["path"] == INSTALL_MARKER
            return self._file(operation, params)
        if isinstance(request, Script) and request.elevated:
            self.events.append("install")
            self.installers.append(request)
            if self.installer_status:
                return Result(Completed(self.installer_status), b"", b"E: Could not get lock /var/lib/apt/lists/lock\n")
            self.az.installed = self.installs_az
            return Result(Completed(0))
        return self.az.answer(call)

    def _file(self, operation: str, params: dict[str, Any]) -> Result:
        digest = hashlib.sha256(b"").hexdigest()
        if operation == "stat":
            kind = {"kind": "file", "mode": 0o644, "digest": digest} if self.marked else {"kind": "absent"}
            return Result(Completed(0), json.dumps({"mode": None, "digest": None, **kind}).encode())
        self.events.append(operation)
        if operation == "write":
            assert params["size"] == 0 and (params["mode"], params["parent_mode"]) == (0o644, 0o755)
            self.marked = True
            return Result(Completed(0), WRITTEN_IDENTITY)
        assert operation == "remove_if" and params["expected"] == digest
        self.marked = False
        return Result(Completed(0))

    def _common(self, db: Any) -> dict[str, Any]:
        return {
            "vm": db.get_vm("box"),
            "access": self.access,
            "files": self.access.files(),
            "environment": {"SCOPE": "scope-value"},
        }

    def init(self, db: Any) -> None:
        feature = AzureFeature("base", {}, facet="vm", owner_kind="vm")
        assert feature.vm_init(VMFeatureInvocation(**self._common(db))) == FeatureEmission()

    def retire(self, db: Any) -> None:
        invocation = VMFeatureRetirement(**self._common(db), prior_config=FeatureFacetConfig())
        AzureFeature("base", None, facet="vm", owner_kind="vm").vm_retire(invocation)

    def elevated(self) -> list[Any]:
        return [request for request in self.access.requests() if request.elevated]


@pytest.fixture
def machine(db) -> FakeVM:
    db.insert_vm("box", site="local", hostname="box")
    access = RecordingVMAccess([], Admin())
    result = FakeVM(FakeAz(installed=False), access)
    access.answer = result.answer
    return result


def test_a_vm_without_the_cli_gets_it_installed_as_the_features_own(db, machine) -> None:
    machine.init(db)
    # Marked first, so an interrupted install is still known to be the feature's.
    assert machine.events == ["write", "install"]
    assert machine.marked and machine.az.installed
    assert len(machine.elevated()) == 2
    (installer,) = machine.installers
    assert installer.env == {"SCOPE": "scope-value"} and installer.stdin == NoInput()


def test_the_features_own_install_is_updated_whatever_its_version(db, machine) -> None:
    machine.az.installed = machine.marked = True
    machine.az.version = "2.1.0"
    machine.init(db)
    assert machine.events[-1] == "install" and machine.marked


@pytest.mark.parametrize("version", ["2.66.0", "2.100.1", "3.0.0"])
def test_an_install_from_elsewhere_is_only_checked(db, machine, version) -> None:
    machine.az.installed, machine.az.version = True, version
    machine.init(db)
    assert machine.elevated() == [] and not machine.marked


def test_an_older_install_from_elsewhere_is_refused_and_left_alone(db, machine) -> None:
    machine.az.installed, machine.az.version = True, "2.65.0"
    with pytest.raises(StateError) as refused:
        machine.init(db)
    assert "2.65.0" in str(refused.value) and "2.66.0" in str(refused.value) and refused.value.hint
    assert machine.elevated() == [] and not machine.marked


@pytest.mark.parametrize("version", ["", "unknown", None])
def test_a_version_that_cannot_be_read_is_an_error(db, machine, version) -> None:
    machine.az.installed, machine.az.version = True, version
    with pytest.raises(ExternalError):
        machine.init(db)
    assert machine.elevated() == []


@pytest.mark.parametrize("present", [False, True], ids=["install", "update"])
def test_a_failed_installer_reports_what_it_said_and_the_next_run_finishes_it(db, machine, present) -> None:
    machine.az.installed = machine.marked = present
    machine.installer_status = 100
    with pytest.raises(ExternalError) as failed:
        machine.init(db)
    assert "100" in str(failed.value) and "/var/lib/apt/lists/lock" in str(failed.value)
    assert machine.marked and machine.az.installed is present
    machine.installer_status = 0
    machine.init(db)
    assert machine.az.installed and len(machine.installers) == 2


def test_an_installer_that_succeeds_without_providing_the_cli_is_an_error(db, machine) -> None:
    machine.installs_az = False
    with pytest.raises(StateError) as failed:
        machine.init(db)
    assert failed.value.hint


@pytest.mark.parametrize("downloaded", [True, False])
def test_the_installer_runs_only_once_its_download_completed(db, machine, tmp_path, downloaded) -> None:
    machine.init(db)
    ran = tmp_path / "ran"
    curl = tmp_path / "bin" / "curl"
    curl.parent.mkdir()
    # Like the real one, it can print part of the script before it fails.
    curl.write_text(f"#!/bin/sh\necho 'touch {ran}'\nexit {0 if downloaded else 22}\n")
    curl.chmod(0o755)
    environment = {**os.environ, "PATH": f"{curl.parent}:{os.environ['PATH']}"}
    completed = subprocess.run(["sh"], input=machine.installers[0].source.encode(), env=environment, check=False)
    assert completed.returncode == (0 if downloaded else 22) and ran.exists() is downloaded


def test_retiring_the_vm_facet_forgets_the_install_and_leaves_it(db, machine) -> None:
    machine.init(db)
    machine.events.clear()
    machine.retire(db)
    assert machine.events == ["remove_if"] and not machine.marked and machine.az.installed
    # From then on the install counts as one that is not the feature's.
    machine.init(db)
    assert machine.events == ["remove_if"]


def test_retiring_the_vm_facet_changes_nothing_when_the_install_was_not_its_own(db, machine) -> None:
    machine.az.installed = True
    machine.retire(db)
    assert machine.elevated() == []


def test_a_vm_template_that_activates_the_feature_installs_the_cli_and_dropping_it_retires(
    db, machine, monkeypatch
) -> None:
    monkeypatch.setattr("agentworks.owner_setup.lifecycle.site_platform_name", lambda *a: "fixture")
    registry = Registry.empty()
    origin = Origin.built_in(source="fixture")
    # Every registry has the default session template, which names the shell integration.
    registry.add("harness-integration", "shell", HarnessIntegrationEntry("shell", origin), origin)
    registry.finalize()
    vm = db.get_vm("box")

    def set_up(features: dict[str, CapabilityConfig]) -> list[SetupFailure]:
        template = resolve_from_dict({})
        template.features = features
        plans = prepare_vm_setup(db, registry, name=vm.name, template=template, admin=AdminConfig())
        failures: list[SetupFailure] = []
        with holding_vm(db, vm.name) as held:
            apply_vm_setup(
                db,
                machine.access.files(),
                registry,
                plans=plans,
                vm=vm,
                values={},
                logger=Mock(redactions=()),
                held=held,
                operation="vm-reinit",
                failures=failures,
            )
        return failures

    with seated_plugin(PLUGIN):
        assert set_up({"azure": CapabilityConfig.model_validate({})}) == []
        (record,) = read_feature_setup(db, "vm", vm.name).records
        assert (record.component, record.feature, record.complete) == ("vm", "azure", True)
        assert machine.marked and machine.az.installed
        assert set_up({}) == []
    assert read_feature_setup(db, "vm", vm.name).records == ()
    assert not machine.marked and machine.az.installed
