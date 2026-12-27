"""An agent's declared files in ``agent create``, ``agent reinit`` and ``session create --new-agent``.

The commands run on the real config, registry and resolver; the on-VM
mutation (``create_agent_on_vm``) is the fake, as in
``test_create_reinit_orchestrated.py``, so a test sees what each command hands
the agent's setup and what it records. The setup's own files step is covered
in ``test_agent_home_permissions.py``; batch reinit in ``test_files_batch.py``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import initializer as agent_initializer
from agentworks.agents import manager as agent_manager
from agentworks.declared_files.apply import AppliedComponent, buffered_checkpoint
from agentworks.declared_files.record import PlaintextContent, RecordedFile, read_files
from agentworks.errors import ConfigError
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity
from tests.declared_files._apply_support import name_selected_identifiers
from tests.orchestrated_fixtures import PLUGINS_ENABLED, proxmox_site, write_operator_config
from tests.vm_access_support import answer_destination_identity, install_access_recorder

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.declared_files.prepare import PreparedFiles
    from tests.vm_access_support import AccessRecorder

SECRET = "tool-secret-value"
REFUSE = TtyInteractionPolicy.REFUSE
FILES = {".config/tool/token": {"secret": "tool-token"}, ".config/tool/config": {"text": "on\n"}}
RECORDED = {".config/tool/config": RecordedFile(0o600, ("agent-template", "default"), PlaintextContent("a" * 64))}


@pytest.fixture(autouse=True)
def _stub_account(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setattr(agent_initializer, "create_new_agent_user", lambda *args, **kwargs: None)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: None)


@pytest.fixture
def make_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Config]:
    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "pve-token")
    monkeypatch.setenv("AW_SECRET_TOOL_TOKEN", SECRET)

    def _make(files: dict[str, Any] | None = None, **fields: Any) -> Config:
        template = ManifestDoc("agent-template", "default", fields if files is None else {**fields, "files": files})
        return write_operator_config(tmp_path, PLUGINS_ENABLED, manifests=[proxmox_site(), template])

    return _make


@pytest.fixture
def box(db: Database) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")


@pytest.fixture
def mutations(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The keyword arguments of each on-VM mutation with its files' ``contents``; each reports ``RECORDED`` as
    what the files step left."""
    calls: list[dict[str, Any]] = []

    def mutate(*args: Any, **kwargs: Any) -> AppliedComponent:
        # The command clears its values once it settles, so the bytes are read while it runs.
        declared: PreparedFiles = kwargs["declared_files"]
        calls.append({**kwargs, "contents": declared.contents(kwargs["values"])})
        return AppliedComponent(RECORDED, (), (), (), (), frozenset({"/home/agt-dev/.config/tool/config"}))

    monkeypatch.setattr(agent_initializer, "create_agent_on_vm", mutate)
    return calls


@pytest.fixture
def logged_redactions(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """The redactions of each operation log a command opens."""
    logged: list[tuple[str, ...]] = []

    class _Log:
        path = "/dev/null"
        display_path = "agent.log"

        def __init__(self, vm_name: str, stem: str, *, redactions: tuple[str, ...] = (), path: None = None) -> None:
            logged.append(redactions)

        def close(self) -> None:
            pass

    monkeypatch.setattr("agentworks.execution.oplog.OperationLogFile", _Log)
    return logged


@pytest.mark.usefixtures("box")
def test_create_and_reinit_hand_setup_the_agent_s_files_and_redact_their_secrets(
    db: Database,
    make_config: Callable[..., Config],
    mutations: list[dict[str, Any]],
    logged_redactions: list[tuple[str, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = make_config(FILES)
    name_selected_identifiers(monkeypatch, {"tool-token": "tool--20261211"})

    agent_manager.create_agent(db, config, name="dev", vm_name="box", interaction=REFUSE)
    # Create records what the files step left in the transaction that inserts the row.
    assert read_files(db, "agent", "dev") == {"agent": RECORDED}
    agent_manager.reinit_agent(db, config, name="dev", interaction=REFUSE)

    create, reinit = mutations
    for call in (create, reinit):
        assert call["contents"] == {".config/tool/token": SECRET.encode(), ".config/tool/config": b"on\n"}
        assert call["declared_files"].selected_identifiers == {"tool-token": "tool--20261211"}
    # A fresh agent has no row to checkpoint against; reinit records each change as it is made.
    assert create["files_checkpoint"] is buffered_checkpoint
    assert reinit["files_checkpoint"] is not buffered_checkpoint
    assert all(SECRET in redactions for redactions in logged_redactions)
    assert len(logged_redactions) == 2


@pytest.mark.usefixtures("box")
def test_create_with_no_files_records_none(
    db: Database, make_config: Callable[..., Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_initializer, "create_agent_on_vm", lambda *args, **kwargs: AppliedComponent.nothing())

    agent_manager.create_agent(db, make_config(), name="dev", vm_name="box", interaction=REFUSE)

    assert read_files(db, "agent", "dev") == {}


NESTING_SPEC = '{"files": {".config/tool/config/extra": {"text": "y\\n"}}}'


@pytest.mark.usefixtures("box")
@pytest.mark.parametrize("command", ["create", "reinit"])
def test_nesting_files_refuse_before_anything_resolves_prompts_persists_or_reaches_the_vm(
    db: Database,
    make_config: Callable[..., Config],
    mutations: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    resolve_counter: list[list[str]],
    command: str,
) -> None:
    config = make_config(FILES)
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: pytest.fail("a prompt was shown"))
    if command == "reinit":
        db.insert_agent("dev", "box", "agt-dev", template="default")
    recorder = install_access_recorder(monkeypatch)

    with pytest.raises(ConfigError):
        if command == "create":
            agent_manager.create_agent(db, config, name="dev", vm_name="box", spec=NESTING_SPEC, interaction=REFUSE)
        else:
            agent_manager.reinit_agent(db, config, name="dev", spec=NESTING_SPEC, interaction=REFUSE)

    assert resolve_counter == []
    assert recorder.operations == []
    assert mutations == []
    assert db.instance_state.get_desired_overlay("agent", "dev") is None
    assert (db.get_agent("dev") is None) is (command == "create")


@pytest.mark.usefixtures("box")
@pytest.mark.parametrize("command", ["create", "reinit"])
def test_files_leave_the_command_s_lock_request_as_it_is(
    db: Database,
    make_config: Callable[..., Config],
    mutations: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    from agentworks.agents.locks import agent_create_request, agent_reinit_request
    from agentworks.vms.nodes import LiveVMNode

    if command == "reinit":
        db.insert_agent("dev", "box", "agt-dev", template="default")
    box = db.get_vm("box")
    agent = db.get_agent("dev")
    assert box is not None
    expected = (
        agent_create_request(db, box, "dev", grant_all=False) if agent is None else agent_reinit_request(db, agent)
    )
    requests: list[object] = []
    locked = LiveVMNode.locked

    def record(self: LiveVMNode, request: Any) -> Any:
        requests.append(request)
        return locked(self, request)

    monkeypatch.setattr(LiveVMNode, "locked", record)
    config = make_config(FILES)

    if command == "create":
        agent_manager.create_agent(db, config, name="dev", vm_name="box", interaction=REFUSE)
    else:
        agent_manager.reinit_agent(db, config, name="dev", interaction=REFUSE)

    assert expected in requests


@pytest.mark.usefixtures("box", "mutations")
def test_create_and_reinit_reserve_the_agent_s_files_from_its_native_setup(
    db: Database,
    make_config: Callable[..., Config],
    monkeypatch: pytest.MonkeyPatch,
    vm_access_recorder: AccessRecorder,
) -> None:
    from agentworks.artifacts.application import ArtifactApplication
    from agentworks.capabilities.harness_integration.shell import ShellIntegration

    vm_access_recorder.answer = answer_destination_identity
    reserved: list[frozenset[str]] = []

    def setup(self: ShellIntegration, invocation: Any) -> ArtifactApplication:
        reserved.append(invocation.reserved)
        return ArtifactApplication()

    monkeypatch.setattr(ShellIntegration, "user_init", setup)
    config = make_config(FILES, harness_integrations={"shell": {}})

    agent_manager.create_agent(db, config, name="dev", vm_name="box", interaction=REFUSE)
    agent_manager.reinit_agent(db, config, name="dev", interaction=REFUSE)

    # What the files step left, as the mutation reports it.
    assert reserved == [frozenset({"/home/agt-dev/.config/tool/config"})] * 2
