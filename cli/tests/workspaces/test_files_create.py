"""A workspace's declared files in ``workspace create``.

The command runs on the real config, registry, resolver and realization
body; the workspace's directory and VS Code stub are the fakes, and the
guest's files are modeled (``_files_support``), so a test sees where the
files step runs, what native setup is handed and what the row records.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.artifacts.application import ArtifactApplication
from agentworks.capabilities.harness_integration.shell import ShellIntegration
from agentworks.db import InitStatus
from agentworks.declared_files.apply import DeclaredFileRefused
from agentworks.declared_files.record import read_files
from agentworks.errors import ConfigError, StateError
from agentworks.execution.results import Completed, Result
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.vms import manager as vm_manager
from agentworks.workspaces import manager as workspace_manager
from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity
from tests.declared_files._apply_support import ADMIN_UID, WORKSPACE_GID, ModeledGuest, split_warnings
from tests.vm_access_support import answer_destination_identity
from tests.workspaces._files_support import ADMIN, routed, workspace_guest

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from agentworks.db import Database
    from tests.conftest import CapturedOutput
    from tests.vm_access_support import AccessRecorder

REFUSE = TtyInteractionPolicy.REFUSE
ROOT = "/srv/project"
FILES = {"notes.md": {"text": "n\n"}}
SHELL = '{"harness_integrations": {"shell": {}}}'


@pytest.fixture(autouse=True)
def _box(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")
    db.update_vm_init_status("box", InitStatus.COMPLETE)


@pytest.fixture
def removed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The workspace directory, made at ``ROOT``, and each path a rollback removes."""
    paths: list[str] = []
    monkeypatch.setattr("agentworks.workspaces.backends.vm.create_vm_workspace", lambda *a, **k: ROOT)
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.generate_vscode_workspace",
        lambda vm, config, ws_name, path: Path(f"/tmp/{ws_name}.code-workspace"),
    )
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.delete_vm_workspace", lambda vm, config, path, *a, **k: paths.append(path)
    )
    return paths


@pytest.fixture
def guest(vm_access_recorder: AccessRecorder) -> tuple[ModeledGuest, list[str]]:
    """The workspace's modeled files, and every request the command sends, in order."""
    events: list[str] = []
    modeled = workspace_guest("ws-project")
    vm_access_recorder.answer = routed(modeled, answer_destination_identity, events)
    return modeled, events


@pytest.fixture
def setups(monkeypatch: pytest.MonkeyPatch, guest: tuple[ModeledGuest, list[str]]) -> list[frozenset[str]]:
    """The paths each shell workspace setup is told to leave alone; each joins the request order as ``setup``."""
    reserved: list[frozenset[str]] = []

    def setup(self: ShellIntegration, invocation: Any) -> ArtifactApplication:
        guest[1].append("setup")
        reserved.append(invocation.reserved)
        return ArtifactApplication()

    monkeypatch.setattr(ShellIntegration, "workspace_init", setup)
    return reserved


def _config(make_config: Callable[..., Config], files: dict[str, Any]) -> Config:
    return make_config(manifests=[ManifestDoc("workspace-template", "default", {"files": files})])


def _create(db: Database, config: Config, *, spec: str | None = SHELL) -> None:
    workspace_manager.create_workspace(db, config, name="project", vm_name="box", spec=spec, interaction=REFUSE)


@pytest.mark.usefixtures("removed")
def test_the_files_precede_native_setup_which_leaves_them_alone_and_the_row_records_them(
    db: Database,
    make_config: Callable[..., Config],
    guest: tuple[ModeledGuest, list[str]],
    setups: list[frozenset[str]],
) -> None:
    modeled, events = guest

    _create(db, _config(make_config, FILES))

    assert events.index("files:write_if") < events.index("setup")
    assert setups == [frozenset({f"{ROOT}/notes.md"})]
    # No row exists while the files are written, so the group is the one create gives the workspace.
    [(_, observe), (_, write)] = modeled.operations("observe", "write_if")
    assert (observe["group"], write["path"], write["group"]) == ("ws-project", f"{ROOT}/notes.md", WORKSPACE_GID)
    assert set(read_files(db, "workspace", "project")["workspace"]) == {"notes.md"}


def test_a_refused_file_rolls_the_create_back_before_native_setup(
    db: Database,
    make_config: Callable[..., Config],
    guest: tuple[ModeledGuest, list[str]],
    setups: list[frozenset[str]],
    removed: list[str],
) -> None:
    modeled, _ = guest
    modeled.file(f"{ROOT}/notes.md", b"someone else's\n", mode=0o660, uid=ADMIN_UID, gid=WORKSPACE_GID)

    with pytest.raises(DeclaredFileRefused):
        _create(db, _config(make_config, FILES))

    assert setups == []
    assert removed == [ROOT]
    assert db.get_workspace("project") is None
    assert read_files(db, "workspace", "project") == {}
    assert modeled.operations("write_if") == []


@pytest.mark.usefixtures("removed")
def test_a_declared_settings_document_fails_its_integration_s_setup_on_the_first_create(
    db: Database,
    make_config: Callable[..., Config],
    guest: tuple[ModeledGuest, list[str]],
    tmp_path: Path,
) -> None:
    modeled, _ = guest
    source = tmp_path / "project-settings.json"
    source.write_text('{"project": true}\n')
    config = _config(make_config, {".claude/settings.json": {"text": "{}\n"}})
    config = replace(config, enabled_system_plugins=(*config.enabled_system_plugins, "claude"))
    spec = '{"harness_integrations": {"claude-code": {"settings": {"source": "%s", "strategy": "replace"}}}}'

    with pytest.raises(StateError) as failed:
        _create(db, config, spec=spec % source.as_posix())

    assert f"{ROOT}/.claude/settings.json" in str(failed.value)
    assert modeled.states[f"{ROOT}/.claude/settings.json"]["data"] == b"{}\n"
    assert [params["path"] for _, params in modeled.operations("write_if")] == [f"{ROOT}/.claude/settings.json"]
    # The workspace is kept, its declared file recorded, as for any setup failure.
    assert db.get_workspace("project") is not None
    assert set(read_files(db, "workspace", "project")["workspace"]) == {".claude/settings.json"}


def test_files_that_nest_refuse_before_anything_resolves_prompts_or_reaches_the_vm(
    db: Database,
    make_config: Callable[..., Config],
    vm_access_recorder: AccessRecorder,
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: pytest.fail("a prompt was shown"))

    with pytest.raises(ConfigError):
        _create(db, _config(make_config, {"tool": {"text": "t\n"}}), spec='{"files": {"tool/x": {"text": "x\\n"}}}')

    assert resolve_counter == []
    assert vm_access_recorder.operations == []
    assert db.get_workspace("project") is None
    assert db.instance_state.get_desired_overlay("workspace", "project") is None


@pytest.mark.usefixtures("removed", "guest", "setups")
def test_files_leave_the_create_s_lock_request_as_it_is(
    db: Database, make_config: Callable[..., Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.vms.nodes import LiveVMNode
    from agentworks.workspaces.locks import workspace_create_request

    config = _config(make_config, FILES)
    box = db.get_vm("box")
    assert box is not None
    requests: list[object] = []
    locked = LiveVMNode.locked

    def record(self: LiveVMNode, request: Any) -> Any:
        requests.append(request)
        return locked(self, request)

    monkeypatch.setattr(LiveVMNode, "locked", record)

    _create(db, config)

    assert workspace_create_request(config, box, "project") in requests


@pytest.mark.usefixtures("removed", "setups")
@pytest.mark.parametrize(
    ("answer", "warns"),
    [
        (Result(Completed(1)), True),
        (Result(Completed(0), b"notes.md\0"), False),
        (Result(Completed(128)), False),
    ],
    ids=["not-ignored", "ignored", "no-clone"],
)
def test_a_written_file_git_does_not_ignore_warns_and_any_other_answer_is_silent(
    db: Database,
    make_config: Callable[..., Config],
    guest: tuple[ModeledGuest, list[str]],
    captured_output: CapturedOutput,
    answer: Result,
    warns: bool,
) -> None:
    modeled, events = guest
    modeled.git = answer

    _create(db, _config(make_config, FILES))

    assert events.count("files:check-ignore") == 1
    _, unhinted = split_warnings(captured_output.warnings, "workspace", ADMIN)
    assert [f"{ROOT}/notes.md" in warning for warning in unhinted] == ([True] if warns else [])
