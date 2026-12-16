"""VM-wide mise selection gates package and per-user setup."""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from agentworks.execution.requests import Command
from agentworks.vms.initializer.packages import _install_system_packages
from agentworks.vms.system_layout import MISE_SOURCE_FILE
from agentworks.vms.template import VMTemplate
from agentworks.vms.templates import resolve_from_dict
from tests.agents.test_agent_home_permissions import _profile_writes, _run_create_on_vm
from tests.declared_files._apply_support import applying_no_files
from tests.orchestrated_fixtures import PLUGINS_ENABLED, proxmox_site, write_operator_config
from tests.phase_b_support import StepGuest


def test_mise_selection_inherits_and_instance_overlay_wins() -> None:
    templates = {
        "base": VMTemplate(name="base", mise_enabled=False),
        "child": VMTemplate(name="child", inherits=["base"]),
    }
    assert VMTemplate(name="unset").mise_enabled is None
    assert resolve_from_dict({}).mise_enabled is True
    assert resolve_from_dict(templates, "child").mise_enabled is False
    assert (
        resolve_from_dict(templates, "child", overlay=VMTemplate(name="instance", mise_enabled=True)).mise_enabled
        is True
    )
    with pytest.raises(ValidationError):
        VMTemplate.model_validate({"name": "bad", "mise_enabled": "false"})


@pytest.mark.parametrize("enabled", [False, True])
def test_system_packages_only_install_mise_when_enabled(enabled: bool) -> None:
    guest = StepGuest(local_files=False)
    _install_system_packages(guest.files, guest.log, mise_enabled=enabled)

    commands = [r for r in guest.commands() if isinstance(r, Command)]
    package_install = next(r for r in commands if r.argv[:2] == ("apt-get", "install"))
    assert ("mise" in package_install.argv) is enabled
    assert any(r.argv[0] == "curl" for r in commands) is enabled
    assert (MISE_SOURCE_FILE in guest.writes()) is enabled
    assert "python3" in package_install.argv
    assert all(r.elevated for r in commands)


def test_disabled_vm_does_not_run_agent_mise_setup(db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = write_operator_config(tmp_path, manifests=[proxmox_site()])
    mise_setup = MagicMock()
    monkeypatch.setattr("agentworks.agents.initializer.install_mise", mise_setup)
    recorder = _run_create_on_vm(
        db, config, monkeypatch, user_exists=True, mise_packages=["python@3.14"], mise_enabled=False
    )

    mise_setup.assert_not_called()
    assert all("/mise/shims" not in profile for profile in _profile_writes(recorder))
    assert not any("/.config/mise/" in str(request) for request in recorder.requests("run"))


@pytest.mark.parametrize("operation", ["create", "reinit", "batch-reinit"])
@pytest.mark.parametrize("enabled", [False, True])
def test_agent_callers_use_the_stored_vm_mise_overlay(
    db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str, enabled: bool
) -> None:
    from agentworks.agents import initializer, manager
    from agentworks.db import ProvisioningStatus, VMStatus
    from agentworks.instance_specs import parse_vm_instance_specs, persist_vm_creation_overlays
    from agentworks.plugins.proxmox.platform import ProxmoxPlatform
    from agentworks.secrets.policy import TtyInteractionPolicy
    from tests.agents.test_create_reinit_orchestrated import _reachable
    from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity

    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "pve-token")
    config = write_operator_config(
        tmp_path,
        PLUGINS_ENABLED,
        manifests=[proxmox_site(), ManifestDoc("vm-template", "default", {"mise_enabled": not enabled})],
    )
    db.insert_vm("box", site="proxmox", hostname="box", template="default")
    db.update_vm_tailscale("box", "100.64.0.9")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    seed_vm_trust("box")
    # The stored overlay must win over both defaults and the selected template.
    overlays = parse_vm_instance_specs('{"mise_enabled":' + str(enabled).lower() + "}", None)
    persist_vm_creation_overlays(db, "box", overlays)
    stub_vm_ssh_identity(monkeypatch)
    _reachable(monkeypatch, True)
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *args: VMStatus.RUNNING)
    monkeypatch.setattr(ProxmoxPlatform, "vm_active", lambda *args, **kwargs: nullcontext())
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *args, **kwargs: None)
    monkeypatch.setattr(initializer, "create_new_agent_user", lambda *args, **kwargs: None)
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *args, **kwargs: None)
    mutation = MagicMock()
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(mutation))

    if operation == "create":
        manager.create_agent(db, config, name="dev", vm_name="box", interaction=TtyInteractionPolicy.REFUSE)
    else:
        db.insert_agent("dev", "box", "agt-dev")
        if operation == "batch-reinit":
            manager.reinit_agents(db, config, names=["dev"], jobs=1, yes=True, interaction=TtyInteractionPolicy.REFUSE)
        else:
            manager.reinit_agent(db, config, name="dev", interaction=TtyInteractionPolicy.REFUSE)

    assert mutation.call_count == 1
    assert mutation.call_args.kwargs["mise_enabled"] is enabled
