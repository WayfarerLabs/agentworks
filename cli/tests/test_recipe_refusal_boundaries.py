"""Actual disabled declarations refuse before provisioning, setup or session dispatch."""

from __future__ import annotations

import pytest

from agentworks.agents import manager as agents
from agentworks.db import ProvisioningStatus, SessionMode
from agentworks.errors import StateError
from agentworks.plugins import Plugin
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions import manager as sessions
from agentworks.vms import manager as vms
from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity
from tests.orchestrated_fixtures import PLUGINS_ENABLED, proxmox_site, write_operator_config


@pytest.fixture
def config(tmp_path, monkeypatch):
    from agentworks.plugins import SYSTEM_PLUGINS

    plugin = Plugin(
        name="decl-plugin",
        description="disabled recipe fixture",
        manifests="tests.plugins._manifest_declarable_fixture",
    )
    monkeypatch.setattr("agentworks.plugins.SYSTEM_PLUGINS", {**SYSTEM_PLUGINS, plugin.name: plugin})
    stub_vm_ssh_identity(monkeypatch)
    return write_operator_config(
        tmp_path,
        PLUGINS_ENABLED,
        manifests=[
            proxmox_site(),
            ManifestDoc("vm-template", "blocked-vm", {"system_install_commands": ["fixture-sys-cmd"]}),
            ManifestDoc(
                "session-template",
                "blocked-session",
                {"harness_integration": {"name": "shell"}, "inherits": ["example-codex-strict"]},
            ),
        ],
    )


@pytest.mark.parametrize("operation", ["create", "reinit"])
def test_disabled_vm_recipe_refuses_before_any_backend_or_row_effect(db, config, monkeypatch, operation):
    monkeypatch.setattr(
        "agentworks.secrets.resolver.Resolver.resolve", lambda *a: pytest.fail("disabled recipe resolved")
    )
    monkeypatch.setattr(
        "agentworks.orchestration.activation.activation_gate", lambda *a, **k: pytest.fail("disabled recipe activated")
    )
    if operation == "reinit":
        db.insert_vm("box", site="proxmox", hostname="box", template="blocked-vm")
        db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
        db.update_vm_tailscale("box", "100.64.0.9")
        seed_vm_trust("box")
    changes = db._conn.total_changes
    with pytest.raises(StateError) as caught:
        if operation == "create":
            vms.create_vm(
                db, config, name="box", template="blocked-vm", site="proxmox", interaction=TtyInteractionPolicy.REFUSE
            )
        else:
            vms.reinit_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)
    assert caught.value.entity_kind in {"vm-template", "system-install-command"}
    assert db._conn.total_changes == changes


def test_disabled_agent_batch_recipe_refuses_before_confirmation_or_acceptance(db, config, monkeypatch):
    db.insert_vm("box", site="proxmox", hostname="box")
    for name in ("first", "second"):
        db.insert_agent(name, "box", f"agt-{name}", template="fixture-agent-tmpl")
    changes = db._conn.total_changes
    monkeypatch.setattr("agentworks.output.confirm", lambda *a: pytest.fail("disabled recipe prompted"))
    with pytest.raises(StateError) as caught:
        agents.reinit_agents(db, config, names=["first", "second"], interaction=TtyInteractionPolicy.ALLOW)
    assert caught.value.entity_kind == "agent-template"
    assert db._conn.total_changes == changes


def test_disabled_session_recipe_refuses_before_launch_or_intent_change(db, config, monkeypatch):
    db.insert_vm("box", site="proxmox", hostname="box")
    db.insert_workspace("work", "/work", "box", "work")
    db.insert_session("one", "work", "blocked-session", SessionMode.ADMIN)
    before = db.get_session("one")
    changes = db._conn.total_changes
    refusals = []
    original = sessions.prepare_session_definition

    def prepare(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except StateError as error:
            refusals.append((error.entity_kind, error.entity_name))
            raise

    monkeypatch.setattr(sessions, "prepare_session_definition", prepare)
    monkeypatch.setattr(
        "agentworks.secrets.resolver.Resolver.resolve", lambda *a: pytest.fail("disabled recipe resolved")
    )
    monkeypatch.setattr(
        "agentworks.vms.manager.prepare_vm_runtime", lambda *a, **k: pytest.fail("disabled recipe prepared VM")
    )
    with pytest.raises(StateError) as caught:
        sessions.start_session(db, config, name="one", interaction=TtyInteractionPolicy.REFUSE)
    assert (caught.value.entity_kind, caught.value.entity_name) == ("session", "one")
    assert refusals == [("session-template", "example-codex-strict")]
    assert db.get_session("one") == before
    assert db._conn.total_changes == changes
