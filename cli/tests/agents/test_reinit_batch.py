"""Real coordinator/worker ownership with local SQLite and native lock sets."""

from __future__ import annotations

from contextlib import nullcontext
from threading import Barrier, get_ident

import pytest

from agentworks.agents import initializer, manager
from agentworks.agents.manager import _batch
from agentworks.db import ProvisioningStatus, VMStatus
from agentworks.errors import NotFoundError, StateError, ValidationError
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.secrets.policy import TtyInteractionPolicy
from tests.conftest import ManifestDoc, isolate_home, seed_vm_trust, stub_vm_ssh_identity
from tests.orchestrated_fixtures import PLUGINS_ENABLED, proxmox_site, write_operator_config

REFUSE = TtyInteractionPolicy.REFUSE


@pytest.fixture
def config(tmp_path, monkeypatch):
    isolate_home(monkeypatch, tmp_path / "home")
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "provider-canary")
    monkeypatch.setenv("AW_SECRET_GIT_TOKEN_GH", "git-canary")
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda *a: True)
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *a, **kw: None)
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a: None)
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *a: VMStatus.RUNNING)
    monkeypatch.setattr(ProxmoxPlatform, "vm_active", lambda *a, **kw: nullcontext())
    return write_operator_config(
        tmp_path,
        PLUGINS_ENABLED,
        manifests=[
            proxmox_site(),
            ManifestDoc("git-credential", "gh", {"provider": {"name": "github", "source": {"mode": "secret"}}}),
            ManifestDoc("agent-template", "default", {"git_credentials": ["gh"]}),
            ManifestDoc("agent-template", "mixin", {}),
            ManifestDoc("agent-template", "child", {"inherits": ["mixin"]}),
        ],
    )


@pytest.fixture
def fleet(db):
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    db.update_vm_platform_metadata("box", {"vmid": "101"})
    seed_vm_trust("box")
    for name in ("first", "second"):
        db.insert_agent(name, "box", f"agt-{name}", template="default")


def test_ordinary_name_and_yes_alone_preserve_the_single_service(db, config, fleet, monkeypatch):
    calls = []
    monkeypatch.setattr(manager, "reinit_agent", lambda *a, **kw: calls.append(kw))
    manager.reinit_agents(db, config, names=["first"], yes=True, interaction=REFUSE)
    assert len(calls) == 1 and calls[0]["name"] == "first"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"names": ["first", "first"]},
        {"names": ["first", "missing"]},
        {"names": ["first"], "all_agents": True},
        {"names": ["first"], "jobs": 0},
        {"names": ["first"], "jobs": True},
        {"names": ["first"], "vm_name": "box"},
        {"names": ["first", "second"], "spec": "{}"},
        {"all_agents": True, "update_template": "child"},
        {"all_agents": True, "vm_name": ["box", "missing"]},
        {"all_agents": True, "template_name": ["default", "missing"]},
    ],
)
def test_invalid_selection_refuses_before_confirmation_or_mutation(db, config, fleet, monkeypatch, kwargs):
    changes = db._conn.total_changes
    monkeypatch.setattr("agentworks.output.confirm", lambda *a: pytest.fail("invalid request prompted"))
    monkeypatch.setattr(initializer, "create_agent_on_vm", lambda *a, **k: pytest.fail("invalid request mutated"))
    with pytest.raises((ValidationError, NotFoundError)):
        manager.reinit_agents(db, config, interaction=REFUSE, **kwargs)
    assert db._conn.total_changes == changes


def test_filters_keep_stored_binding_distinct_from_inheritance(db, config, fleet):
    db.update_agent_template("second", "child")
    defaults = dict(names=None, all_agents=True, jobs=None, update_template=None, spec=None, vm_name=None)
    exact = _batch._select(db, config, **defaults, template_name="mixin", inherits_from_template=None)
    inherited = _batch._select(db, config, **defaults, template_name=None, inherits_from_template="mixin")
    assert exact == ()
    assert [row.name for row in inherited] == ["second"]


def test_noninteractive_batch_without_yes_never_mutates_or_resolves(db, config, fleet, monkeypatch):
    from agentworks.secrets.resolver import Resolver

    monkeypatch.setattr(Resolver, "resolve_gate", lambda *a: pytest.fail("unapproved batch resolved gate"))
    monkeypatch.setattr(Resolver, "resolve", lambda *a: pytest.fail("unapproved batch resolved values"))
    monkeypatch.setattr(initializer, "create_agent_on_vm", lambda *a, **k: pytest.fail("unapproved batch mutated"))
    before = db._conn.total_changes
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first", "second"], interaction=REFUSE)
    assert db._conn.total_changes == before


def test_independent_targets_overlap_and_use_owned_worker_threads(db, config, fleet, monkeypatch):
    arrived = Barrier(2)
    caller = get_ident()
    calls = []

    def apply(*args, **kwargs):
        arrived.wait(timeout=5)
        credentials = kwargs["credential_requests"]
        calls.append((kwargs["agent_name"], get_ident(), credentials[0].context().secret("git-token-gh")))

    monkeypatch.setattr(initializer, "create_agent_on_vm", apply)
    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert sorted(name for name, _, _ in calls) == ["first", "second"]
    assert len({thread for _, thread, _ in calls}) == 2
    assert all(thread != caller and token == "git-canary" for _, thread, token in calls)


def test_serial_batch_attempts_later_targets_after_a_failure(db, config, fleet, monkeypatch):
    calls = []

    def apply(*args, **kwargs):
        name = kwargs["agent_name"]
        calls.append(name)
        if name == "first":
            raise StateError("target failed")

    monkeypatch.setattr(initializer, "create_agent_on_vm", apply)
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first", "second"], jobs=1, yes=True, interaction=REFUSE)
    assert calls == ["first", "second"]
