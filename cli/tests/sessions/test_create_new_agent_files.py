"""``session create --new-agent``: the new agent's declared files are prepared before the lock and handed to its
realization, and files that nest refuse before anything resolves or reaches the VM.

The command runs on the real config, registry and resolver; the agent's
realization is the fake, and the test stops the command there.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from agentworks.db import InitStatus, ProvisioningStatus
from agentworks.errors import ConfigError, ExternalError
from agentworks.execution import oplog
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions.manager import create_session
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity
from tests.declared_files._apply_support import name_selected_identifiers
from tests.orchestrated_fixtures import PLUGINS_ENABLED, proxmox_site, write_operator_config
from tests.vm_access_support import install_access_recorder

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.declared_files.prepare import PreparedFiles

SECRET = "tool-secret-value"
FILES = {".config/tool/token": {"secret": "tool-token"}, ".config/tool/config": {"text": "on\n"}}


class _Realized(Exception):
    """Stops the command once the agent's realization is reached."""


@pytest.fixture
def make_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], Config]:
    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "pve-token")
    monkeypatch.setenv("AW_SECRET_TOOL_TOKEN", SECRET)
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)

    def _make() -> Config:
        return write_operator_config(
            tmp_path,
            PLUGINS_ENABLED,
            manifests=[
                proxmox_site(),
                ManifestDoc("session-template", "default", {"harness_integration": {"name": "shell"}}),
                ManifestDoc("agent-template", "default", {"files": FILES}),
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
    db.insert_workspace("ws1", "/srv/ws1", "box", "ws-ws1")


def _create(db: Database, config: Config, **options: Any) -> None:
    create_session(
        db,
        config,
        name="s1",
        workspace="ws1",
        new_agent=True,
        agent_name="dev",
        interaction=TtyInteractionPolicy.REFUSE,
        **options,
    )


@pytest.mark.usefixtures("box")
def test_the_new_agent_s_files_reach_its_realization_with_their_secrets(
    db: Database, make_config: Callable[[], Config], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_dir = tmp_path / "logs"
    monkeypatch.setattr(oplog, "LOG_DIR", log_dir)
    realized: list[dict[str, bytes]] = []
    selected: list[object] = []
    name_selected_identifiers(monkeypatch, {"tool-token": "tool--20261211"})

    def realize(*args: Any, **kwargs: Any) -> None:
        declared: PreparedFiles = kwargs["declared_files"]
        realized.append(declared.contents(kwargs["setup_values"]))
        selected.append(declared.selected_identifiers)
        raise _Realized(f"realizing with {SECRET}")

    monkeypatch.setattr("agentworks.agents.realize.realize_agent", realize)

    with pytest.raises(ExternalError, match="_Realized") as caught:
        _create(db, make_config())

    assert SECRET not in str(caught.value)
    # The error leads to the log that holds its traceback, which is redacted too.
    (log,) = log_dir.glob("*session-create*")
    assert log.name in (caught.value.hint or "")
    text = log.read_text(encoding="utf-8")
    assert "_Realized" in text and SECRET not in text
    assert realized == [{".config/tool/token": SECRET.encode(), ".config/tool/config": b"on\n"}]
    assert selected == [{"tool-token": "tool--20261211"}]


@pytest.mark.usefixtures("box")
def test_nesting_agent_files_refuse_before_anything_resolves_or_reaches_the_vm(
    db: Database,
    make_config: Callable[[], Config],
    monkeypatch: pytest.MonkeyPatch,
    resolve_counter: list[list[str]],
) -> None:
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: pytest.fail("a prompt was shown"))
    monkeypatch.setattr(
        "agentworks.agents.realize.realize_agent", lambda *a, **k: pytest.fail("the agent was realized")
    )
    recorder = install_access_recorder(monkeypatch)

    with pytest.raises(ConfigError):
        _create(db, make_config(), agent_spec='{"files": {".config/tool/config/extra": {"text": "y\\n"}}}')

    assert resolve_counter == []
    assert recorder.operations == []
    assert (db.get_agent("dev"), db.get_session("s1")) == (None, None)
