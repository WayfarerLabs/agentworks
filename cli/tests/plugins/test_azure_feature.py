"""``feature/azure`` against a stand-in ``az``: what it runs, where the secret travels, and what it undoes."""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass, field
from typing import Any

import pytest

from agentworks.capabilities.conformance import conformance_error
from agentworks.capabilities.descriptor import descriptor_for
from agentworks.capabilities.feature import FeatureEmission
from agentworks.capabilities.feature.setup import UserFeatureInvocation, UserFeatureRetirement
from agentworks.errors import ConfigError, ExternalError, StateError
from agentworks.execution.access import Agent
from agentworks.execution.requests import Bytes, NoInput, Script
from agentworks.execution.results import Completed, Result
from agentworks.owner_setup.outcomes import Redactor
from agentworks.plugins.azure import PLUGIN
from agentworks.plugins.azure.feature import AzureFeature, AzureUserConfig
from tests.vm_access_support import Call, RecordingVMAccess, check_result, is_command_check

_SECRET = "s3cret-value"
_TENANT = "00000000-0000-0000-0000-000000000000"
_CLIENT = "11111111-1111-1111-1111-111111111111"
_OTHER = "22222222-2222-2222-2222-222222222222"


def _config(client: str = _CLIENT, **extra: Any) -> dict[str, Any]:
    auth = {"method": "service-principal", "tenant": _TENANT, "client_id": client, "client_secret": "sp-secret"}
    return {"auth": auth, **extra}


@dataclass
class FakeAz:
    """A guest whose ``az`` keeps signed-in service principals and one active account."""

    installed: bool = True
    accounts: list[str] = field(default_factory=list)
    active: str | None = None
    refuse_login: bool = False
    set_activates: str | None = None
    commands: list[list[str]] = field(default_factory=list)
    scripts: list[Script] = field(default_factory=list)

    def answer(self, call: Call) -> Result | None:
        request = call.request
        if is_command_check(request):
            return check_result(request, 0 if self.installed else 20)
        assert isinstance(request, Script) and request.login, "every az request runs in the user's login shell"
        argv = shlex.split(request.source)
        assert argv[0] == "az"
        self.commands.append(argv[1:])
        self.scripts.append(request)
        match argv[1:3]:
            case ["login", *_]:
                if self.refuse_login:
                    # A tool can echo what it was given.
                    return Result(Completed(1), stderr=f"AADSTS7000215: invalid secret {_SECRET}".encode())
                client = argv[argv.index("--username") + 1]
                self.accounts = [*(item for item in self.accounts if item != client), client]
                self.active = client
            case ["account", "set"]:
                if self.set_activates is not None:
                    self.active = self.set_activates
            case ["account", "show"]:
                return Result(Completed(0), json.dumps(self._account(self.active)).encode())
            case ["account", "list"]:
                return Result(Completed(0), json.dumps([self._account(item) for item in self.accounts]).encode())
            case ["logout", *_]:
                client = argv[argv.index("--username") + 1]
                if client not in self.accounts:
                    return Result(Completed(1), stderr=b"no such account")
                self.accounts.remove(client)
        return Result(Completed(0))

    @staticmethod
    def _account(client: str | None) -> dict[str, Any]:
        return {"tenantId": _TENANT, "user": {"name": client, "type": "servicePrincipal"}}


@dataclass
class Guest:
    az: FakeAz
    access: RecordingVMAccess
    incomplete: list[str] = field(default_factory=list)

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
            secrets={"sp-secret": _SECRET},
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


def test_the_plugin_publishes_a_conforming_feature_that_implements_the_user_facet_only() -> None:
    assert AzureFeature in PLUGIN.capabilities["feature"]
    assert conformance_error(descriptor_for("feature"), AzureFeature) is None
    assert [facet for facet in ("vm", "user", "workspace") if AzureFeature.implements(facet)] == ["user"]  # type: ignore[arg-type]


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
    assert emission.empty

    login, *rest = guest.az.commands
    assert login[:2] == ["login", "--service-principal"]
    assert login[login.index("--username") + 1] == _CLIENT and login[login.index("--tenant") + 1] == _TENANT
    assert "--password=@-" in login
    expected = [["account", "show"]] if subscription is None else [["account", "set"], ["account", "show"]]
    assert [command[:2] for command in rest] == expected
    if subscription is not None:
        assert rest[0][rest[0].index("--subscription") + 1] == subscription
    # No token is ever requested: its output would reach the operation log.
    assert not any("get-access-token" in command for command in guest.az.commands)

    sign_in, *others = guest.az.scripts
    assert sign_in.stdin == Bytes(_SECRET.encode()) and sign_in.log_streams is False
    assert all(script.stdin == NoInput() for script in others)
    for script in guest.az.scripts:
        assert _SECRET not in script.source and _SECRET not in script.env.values()
        assert script.env == {"SCOPE": "scope-value"}
    assert guest.az.active == _CLIENT


def test_a_missing_cli_is_a_recoverable_error_before_any_az_request(db, guest) -> None:
    guest.az.installed = False
    with pytest.raises(StateError) as refused:
        guest.init(db, _config())
    assert refused.value.hint
    assert guest.az.commands == []


def test_a_refused_sign_in_fails_without_quoting_the_secret_and_runs_nothing_more(db, guest) -> None:
    guest.az.refuse_login = True
    with pytest.raises(ExternalError) as failed:
        guest.init(db, _config())
    assert _SECRET not in str(failed.value)
    # The upstream error code the operator needs survives redaction.
    assert "AADSTS7000215" in str(failed.value)
    assert [command[0] for command in guest.az.commands] == ["login"]


def test_a_subscription_that_activates_another_account_fails_verification(db, guest) -> None:
    guest.az.accounts = [_OTHER]
    guest.az.set_activates = _OTHER
    with pytest.raises(StateError):
        guest.init(db, _config(subscription="shared"))
    assert _OTHER in guest.az.accounts, "a failed verification signs nothing out"


def test_a_changed_identity_is_signed_out_only_after_the_new_one_verified(db, guest) -> None:
    guest.az.accounts, guest.az.active = [_OTHER], _OTHER
    guest.init(db, _config(), prior=_config(client=_OTHER))
    assert [command[:2] for command in guest.az.commands] == [
        ["login", "--service-principal"],
        ["account", "show"],
        ["account", "list"],
        ["logout", "--username"],
    ]
    assert guest.az.accounts == [_CLIENT]


def test_a_failed_change_leaves_the_previous_identity_signed_in(db, guest) -> None:
    guest.az.accounts, guest.az.active = [_OTHER], _OTHER
    guest.az.refuse_login = True
    with pytest.raises(ExternalError):
        guest.init(db, _config(), prior=_config(client=_OTHER))
    assert guest.az.accounts == [_OTHER]


def test_an_unchanged_identity_signs_nothing_out(db, guest) -> None:
    guest.init(db, _config(), prior=_config())
    assert not any(command[0] == "logout" for command in guest.az.commands)
    assert guest.az.accounts == [_CLIENT]


def test_retirement_signs_the_recorded_client_out(db, guest) -> None:
    guest.az.accounts = [_CLIENT, _OTHER]
    guest.retire(db, _config())
    assert guest.az.accounts == [_OTHER] and guest.incomplete == []
    assert all(script.stdin == NoInput() for script in guest.az.scripts)


def test_retirement_does_nothing_when_the_client_is_already_signed_out(db, guest) -> None:
    guest.az.accounts = [_OTHER]
    guest.retire(db, _config())
    assert [command[:2] for command in guest.az.commands] == [["account", "list"]]
    assert guest.incomplete == []


def test_retirement_without_the_cli_reports_incomplete_and_runs_nothing(db, guest) -> None:
    guest.az.installed = False
    guest.retire(db, _config())
    assert len(guest.incomplete) == 1 and guest.az.commands == []
