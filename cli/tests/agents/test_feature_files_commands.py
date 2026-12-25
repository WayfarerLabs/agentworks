"""An agent whose ``azure`` activation keeps a client certificate, through create, use, reinit and removal.

The commands run on the real config, registry, resolver, files step and
feature engine. The guest is two doubles: ``ModeledGuest`` holds its files and
``FakeAz`` its signed-in accounts, both writing to one ordered event list.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import Mock

import pytest

from agentworks.agents import initializer as agent_initializer
from agentworks.agents import manager as agent_manager
from agentworks.declared_files.record import SecretContent, read_files
from agentworks.env.scopes import emitted_env
from agentworks.errors import StateError
from agentworks.execution.access import Admin, Agent
from agentworks.execution.requests import Script
from agentworks.feature_setup.state import read_feature_setup
from agentworks.instance_description import instance_state_data
from agentworks.plugins.azure.feature import AzureFeature
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity
from tests.declared_files._apply_support import ModeledGuest
from tests.orchestrated_fixtures import proxmox_site, write_operator_config
from tests.plugins.test_azure_feature import FakeAz
from tests.vm_access_support import install_access_recorder, is_command_check

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.declared_files.apply import AppliedComponent
    from agentworks.execution.results import Result
    from agentworks.instance_description import InstanceComparison
    from tests.conftest import CapturedOutput
    from tests.vm_access_support import Call

REFUSE = TtyInteractionPolicy.REFUSE
PEM = "-----BEGIN PRIVATE KEY-----\ncertificate-secret-value\n-----END PRIVATE KEY-----\n"
TENANT = "00000000-0000-0000-0000-000000000000"
CLIENT = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"
KEY = ".config/agentworks/azure/client.pem"
PATH = f"/home/agt-dev/{KEY}"
EMITTED = {"AZURE_TENANT_ID": TENANT, "AZURE_CLIENT_ID": CLIENT, "AZURE_CLIENT_CERTIFICATE_PATH": PATH}


def _azure(client: str = CLIENT) -> dict[str, Any]:
    auth = {"method": "client-certificate", "tenant": TENANT, "client_id": client, "certificate": "azure-agent-cert"}
    return {"azure": {"auth": auth}}


@pytest.fixture
def make_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Config]:
    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "pve-token")
    monkeypatch.setenv("AW_SECRET_AZURE_AGENT_CERT", PEM)

    def _make(features: dict[str, Any], *, plugins: str = '"proxmox", "azure"', **fields: Any) -> Config:
        template = ManifestDoc("agent-template", "default", {"features": features, **fields})
        return write_operator_config(
            tmp_path, f"\n[plugins]\nsystem = [{plugins}]\n", manifests=[proxmox_site(), template]
        )

    return _make


class Guest:
    """The VM's files and signed-in accounts, with each ``az`` command beside whether the certificate was there."""

    def __init__(self) -> None:
        self.files = ModeledGuest(
            users={"root": 0, "admin": 1000, "agt-dev": 1001}, primary_groups={"root": 0, "agt-dev": 1001}
        )
        self.az = FakeAz()
        self.az_saw: list[tuple[str, bytes | None]] = []

    @property
    def certificate(self) -> bytes | None:
        state = self.files.states.get(PATH)
        return None if state is None else state["data"]

    def answer(self, call: Call) -> Result | None:
        if is_command_check(call.request):
            return self.az.answer(call)
        if not isinstance(call.request, Script) or "\naz " not in call.request.source:
            return None
        result = self.az.answer(call)
        self.az_saw.append((self.az.commands[-1][0], self.certificate))
        return result

    def apply_files(self, *args: Any, **kwargs: Any) -> AppliedComponent:
        """``create_agent_on_vm`` reduced to its files step."""
        return agent_initializer._apply_agent_files(
            kwargs["db"],
            self.files.files(Admin()),
            self.files.files(Agent("dev", "agt-dev")),
            kwargs["agent_name"],
            "agt-dev",
            kwargs["declared_files"],
            kwargs["values"],
            kwargs["files_checkpoint"],
            dotfiles_destination=None,
        )


@pytest.fixture
def guest(db: Database, monkeypatch: pytest.MonkeyPatch) -> Guest:
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setattr(agent_initializer, "create_new_agent_user", lambda *args, **kwargs: None)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: None)
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")
    result = Guest()
    install_access_recorder(monkeypatch).answer = result.answer
    monkeypatch.setattr(agent_initializer, "create_agent_on_vm", result.apply_files)
    return result


def _files_comparison(db: Database, config: Config) -> InstanceComparison:
    state = agent_manager.agent_description(db, config, name="dev").instance_state
    return next(item for item in state.comparisons if item.key == "files")


def _composing_warnings(db: Database, config: Config, captured_output: CapturedOutput) -> list[str]:
    """What composing the agent's scopes warns of, as ``agent shell`` and ``agent exec`` do."""
    from agentworks.bootstrap import build_registry

    vm, agent = db.get_vm("box"), db.get_agent("dev")
    assert vm is not None and agent is not None
    before = len(captured_output.warnings)
    agent_manager._resolve_agent_direct_env_scopes(db, build_registry(config), vm, agent)
    return captured_output.warnings[before:]


def _own_env(db: Database) -> dict[str, str]:
    return dict(emitted_env(db, vm="box", agent="dev").user)


def test_the_certificate_is_in_place_before_sign_in_and_gone_before_the_sign_out_that_removal_runs(
    db: Database,
    make_config: Callable[..., Config],
    guest: Guest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    config = make_config(_azure())
    agent_manager.create_agent(db, config, name="dev", vm_name="box", interaction=REFUSE)

    assert guest.az_saw[0] == ("login", PEM.encode())
    assert guest.files.states[PATH]["mode"] == 0o600
    (login, *_) = guest.az.commands
    assert f"--certificate={PATH}" in login
    entry = read_files(db, "agent", "dev")["agent"][KEY]
    assert entry.declared_by == ("feature", "azure")
    assert isinstance(entry.content, SecretContent) and entry.content.name == "azure-agent-cert"
    assert _own_env(db) == EMITTED
    stored = "".join(str(item.payload.value) for item in db.instance_state.get_applied_slices("agent", "dev"))
    assert "certificate-secret-value" not in stored

    # Nothing is pending, and describe names the feature as the file's declarer.
    assert _files_comparison(db, config).state == "match"
    assert _composing_warnings(db, config, captured_output) == []
    state = agent_manager.agent_description(db, config, name="dev").instance_state
    evidence = next(fact for fact in state.lifecycle_evidence if fact.key == "files")
    assert evidence.value == {
        "agent": [{"path": KEY, "kind": "secret", "mode": "0600", "declared_by": {"kind": "feature", "name": "azure"}}]
    }

    # A rotated value is rewritten, then signed in with.
    monkeypatch.setenv("AW_SECRET_AZURE_AGENT_CERT", "rotated")
    guest.az_saw.clear()
    agent_manager.reinit_agent(db, config, name="dev", interaction=REFUSE)
    assert guest.az_saw[0] == ("login", b"rotated")

    # Dropping the activation is a pending removal until a reinit, which removes the file and signs the client out.
    config = make_config({})
    assert len(_composing_warnings(db, config, captured_output)) == 1
    assert [(item.field, item.current) for item in _files_comparison(db, config).differences] == [(KEY, None)]
    guest.az_saw.clear()
    agent_manager.reinit_agent(db, config, name="dev", interaction=REFUSE)
    assert guest.certificate is None and guest.az.accounts == []
    assert [seen for _, seen in guest.az_saw] == [None, None]
    assert read_files(db, "agent", "dev") == {} and read_feature_setup(db, "agent", "dev").records == ()
    assert _own_env(db) == {}


def test_a_feature_whose_plugin_is_off_leaves_its_files_unverifiable_and_never_removed(
    db: Database,
    make_config: Callable[..., Config],
    guest: Guest,
    captured_output: CapturedOutput,
) -> None:
    agent_manager.create_agent(db, make_config(_azure()), name="dev", vm_name="box", interaction=REFUSE)
    config = make_config(_azure(), plugins='"proxmox"')

    assert _files_comparison(db, config).state == "unverifiable"
    state = agent_manager.agent_description(db, config, name="dev").instance_state
    issue = {"code": "feature-unavailable", "slot": "agent", "feature": "azure"}
    assert instance_state_data(state)["issues"] == [issue]
    assert _composing_warnings(db, config, captured_output) == []
    with pytest.raises(StateError):
        agent_manager.reinit_agent(db, config, name="dev", interaction=REFUSE)
    assert guest.certificate == PEM.encode()


def test_a_failed_change_of_client_withholds_the_emission_until_a_reinit_succeeds(
    db: Database, make_config: Callable[..., Config], guest: Guest
) -> None:
    agent_manager.create_agent(db, make_config(_azure()), name="dev", vm_name="box", interaction=REFUSE)
    guest.az.refuse_login = True

    # The same config, as after a rotation Entra does not know yet, keeps what it emitted.
    with pytest.raises(StateError):
        agent_manager.reinit_agent(db, make_config(_azure()), name="dev", interaction=REFUSE)
    assert _own_env(db) == EMITTED

    changed = make_config(_azure(OTHER))
    with pytest.raises(StateError):
        agent_manager.reinit_agent(db, changed, name="dev", interaction=REFUSE)
    assert _own_env(db) == {}
    assert not read_feature_setup(db, "agent", "dev").records[0].emitted_hints
    # The file is declared whatever the sign-in did, so nothing about it is pending.
    assert _files_comparison(db, changed).state == "match"

    guest.az.refuse_login = False
    agent_manager.reinit_agent(db, changed, name="dev", interaction=REFUSE)
    assert _own_env(db) == {**EMITTED, "AZURE_CLIENT_ID": OTHER}
    assert guest.az.accounts == [(OTHER, TENANT)]


@pytest.mark.parametrize("features", [{}, _azure(OTHER)], ids=["dropped", "client-changed"])
def test_a_reinit_that_stops_after_its_files_step_leaves_no_earlier_emission(
    db: Database,
    make_config: Callable[..., Config],
    guest: Guest,
    monkeypatch: pytest.MonkeyPatch,
    features: dict[str, Any],
) -> None:
    agent_manager.create_agent(db, make_config(_azure()), name="dev", vm_name="box", interaction=REFUSE)

    def stop_after_files(*args: Any, **kwargs: Any) -> AppliedComponent:
        guest.apply_files(*args, **kwargs)
        raise StateError("a later step of the agent's setup failed")

    monkeypatch.setattr(agent_initializer, "create_agent_on_vm", stop_after_files)
    with pytest.raises(StateError):
        agent_manager.reinit_agent(db, make_config(features), name="dev", interaction=REFUSE)

    assert _own_env(db) == {}
    (record,) = read_feature_setup(db, "agent", "dev").records
    assert not record.complete and record.emitted_hints == {}


def test_a_refused_certificate_file_names_the_feature_and_what_the_operator_can_do(
    db: Database, make_config: Callable[..., Config], guest: Guest
) -> None:
    guest.files.file(PATH, b"mine\n", mode=0o600, uid=1001, gid=1001)
    with pytest.raises(StateError) as refused:
        agent_manager.create_agent(db, make_config(_azure()), name="dev", vm_name="box", interaction=REFUSE)
    assert "azure" in str(refused.value) and "azure" in (refused.value.hint or "")
    assert guest.az_saw == []


def test_a_feature_that_cannot_say_what_it_keeps_stops_no_command_that_only_reads(
    db: Database,
    make_config: Callable[..., Config],
    guest: Guest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    config = make_config(_azure())
    agent_manager.create_agent(db, config, name="dev", vm_name="box", interaction=REFUSE)
    monkeypatch.setattr(AzureFeature, "scope_files", Mock(side_effect=KeyError(CLIENT)))

    assert _files_comparison(db, config).state == "unverifiable"
    assert _composing_warnings(db, config, captured_output) == []
    with pytest.raises(StateError) as refused:
        agent_manager.reinit_agent(db, config, name="dev", interaction=REFUSE)
    assert "azure" in str(refused.value) and CLIENT not in str(refused.value)
    assert _own_env(db) == EMITTED and guest.certificate == PEM.encode()
