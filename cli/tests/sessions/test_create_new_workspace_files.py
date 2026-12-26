"""``session create --new-workspace``: the new workspace's declared files are prepared before the lock and handed
to its realization, and files that nest refuse before anything resolves or reaches the VM.

The command runs on the real config, registry and resolver; the workspace's
realization is the fake, and the test stops the command there. The
realization's files step is covered in ``tests/workspaces/test_files_create.py``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from agentworks.db import InitStatus, ProvisioningStatus
from agentworks.errors import ConfigError, ExternalError
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions.manager import create_session
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity
from tests.orchestrated_fixtures import PLUGINS_ENABLED, proxmox_site, write_operator_config
from tests.vm_access_support import install_access_recorder

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.declared_files.prepare import PreparedFiles

FILES = {"notes.md": {"text": "n\n"}, "tool/config": {"text": "on\n"}}


class _Realized(Exception):
    """Stops the command once the workspace's realization is reached."""


@pytest.fixture
def make_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], Config]:
    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "pve-token")
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)

    def _make() -> Config:
        return write_operator_config(
            tmp_path,
            PLUGINS_ENABLED,
            manifests=[
                proxmox_site(),
                ManifestDoc("session-template", "default", {"harness_integration": {"name": "shell"}}),
                ManifestDoc("workspace-template", "default", {"files": FILES}),
            ],
        )

    return _make


@pytest.fixture
def box(db: Database) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")


def _create(db: Database, config: Config, **options: Any) -> None:
    create_session(
        db,
        config,
        name="s1",
        new_workspace=True,
        workspace_name="ws1",
        vm_name="box",
        admin=True,
        interaction=TtyInteractionPolicy.REFUSE,
        **options,
    )


@pytest.mark.usefixtures("box")
def test_the_new_workspace_s_files_reach_its_realization(
    db: Database, make_config: Callable[[], Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    realized: list[dict[str, bytes]] = []

    def realize(*args: Any, **kwargs: Any) -> None:
        declared: PreparedFiles = kwargs["declared_files"]
        realized.append(declared.contents({}))
        raise _Realized

    monkeypatch.setattr("agentworks.workspaces.realize.realize_workspace", realize)

    with pytest.raises(ExternalError, match="_Realized"):
        _create(db, make_config())

    assert realized == [{"notes.md": b"n\n", "tool/config": b"on\n"}]


@pytest.mark.usefixtures("box")
def test_nesting_workspace_files_refuse_before_anything_resolves_or_reaches_the_vm(
    db: Database,
    make_config: Callable[[], Config],
    monkeypatch: pytest.MonkeyPatch,
    resolve_counter: list[list[str]],
) -> None:
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: pytest.fail("a prompt was shown"))
    monkeypatch.setattr(
        "agentworks.workspaces.realize.realize_workspace", lambda *a, **k: pytest.fail("the workspace was realized")
    )
    recorder = install_access_recorder(monkeypatch)

    with pytest.raises(ConfigError):
        _create(db, make_config(), workspace_spec='{"files": {"tool/config/extra": {"text": "y\\n"}}}')

    assert resolve_counter == []
    assert recorder.operations == []
    assert (db.get_workspace("ws1"), db.get_session("s1")) == (None, None)
