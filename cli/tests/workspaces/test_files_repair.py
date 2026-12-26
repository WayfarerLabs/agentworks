"""A workspace's declared files in ``workspace repair``.

The command runs on the real config, registry, resolver and lock set; the
admin's access answers from the lifecycle ``Guest`` and the guest's files are
modeled (``_files_support``), so a test sees where the files step runs among
repair's other steps, what it changes and what the record keeps.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from agentworks.db import VersionedPayload
from agentworks.declared_files.apply import DeclaredFileRefused
from agentworks.declared_files.record import PlaintextContent, RecordedFile, read_files, write_files
from agentworks.errors import ConfigError, NotFoundError, StateConflictError, StateError
from agentworks.execution.requests import Command
from agentworks.instance_specs import parse_instance_spec
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sources import SourceRefError
from agentworks.workspaces import manager as workspace_manager
from agentworks.workspaces.guest import repair_tree_command
from tests.conftest import ManifestDoc
from tests.declared_files._apply_support import ADMIN_UID, WORKSPACE_GID, digest
from tests.vm_access_support import install_access_recorder
from tests.workspaces._files_support import ADMIN, routed, workspace_guest
from tests.workspaces._lifecycle_support import Guest, label, reachable, seed
from tests.workspaces._lifecycle_support import make_config as make_config
from tests.workspaces._lifecycle_support import stub_ssh_identity as stub_ssh_identity

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from agentworks.db import Database
    from tests.conftest import CapturedOutput
    from tests.declared_files._apply_support import ModeledGuest

ROOT = "/srv/ws1"
JOIN = f"usermod -aG ws-ws1 {ADMIN}"
CHOWN = label(repair_tree_command(ROOT, Command(("chown", "-R", "-c", f"{ADMIN}:ws-ws1", "."), elevated=True)))
MEMBERS = "getent group ws-ws1"
"""The group step's probe, and the membership step's, repair's last."""

RECORDED = {"kept.md": RecordedFile(0o660, ("workspace-template", "default"), PlaintextContent(digest(b"k\n")))}


@pytest.fixture
def repair(db: Database, monkeypatch: pytest.MonkeyPatch) -> tuple[ModeledGuest, list[str], Callable[[Config], None]]:
    """The workspace's modeled files, every request repair sends in order, and repair itself."""
    seed(db)
    reachable(monkeypatch, True)
    events: list[str] = []
    modeled = workspace_guest("ws-ws1")
    install_access_recorder(monkeypatch).answer = routed(modeled, Guest().answer, events)

    def run(config: Config) -> None:
        workspace_manager.repair_workspace(db, config, "ws1", interaction=TtyInteractionPolicy.REFUSE)

    return modeled, events, run


def _config(make_config: Callable[..., Config], files: dict[str, Any]) -> Config:
    return make_config(manifests=[ManifestDoc("workspace-template", "default", {"files": files})])


def _overlay(db: Database, spec: str) -> None:
    db.instance_state.put_desired_overlay("workspace", "ws1", parse_instance_spec("workspace", spec).payload)


def _file_requests(events: list[str]) -> list[str]:
    return [event for event in events if event.startswith("files:")]


def test_the_files_follow_the_admin_joining_the_group_and_precede_ownership(
    db: Database, make_config: Callable[..., Config], repair: tuple[ModeledGuest, list[str], Callable[[Config], None]]
) -> None:
    modeled, events, run = repair

    run(_config(make_config, {"notes.md": {"text": "n\n"}}))

    assert events.index(JOIN) < events.index("files:observe") < events.index("files:write_if") < events.index(CHOWN)
    # The row's group, which the admin now belongs to.
    [(_, observe), (_, write)] = modeled.operations("observe", "write_if")
    assert (observe["group"], write["path"], write["group"]) == ("ws-ws1", f"{ROOT}/notes.md", WORKSPACE_GID)
    assert set(read_files(db, "workspace", "ws1")["workspace"]) == {"notes.md"}


def test_a_workspace_without_files_sends_no_files_request(
    make_config: Callable[..., Config], repair: tuple[ModeledGuest, list[str], Callable[[Config], None]]
) -> None:
    _, events, run = repair

    run(make_config())

    assert _file_requests(events) == []


def test_a_base_template_gone_with_a_stored_overlay_keeps_every_file_and_its_record_and_warns(
    db: Database,
    make_config: Callable[..., Config],
    repair: tuple[ModeledGuest, list[str], Callable[[Config], None]],
    captured_output: CapturedOutput,
) -> None:
    modeled, events, run = repair
    db._conn.execute("UPDATE workspaces SET template = 'gone' WHERE name = 'ws1'")
    db._conn.commit()
    _overlay(db, '{"files": {"notes.md": {"text": "n\\n"}}}')
    write_files(db, "workspace", "ws1", "workspace", RECORDED, operation="workspace-create")
    modeled.file(f"{ROOT}/kept.md", b"k\n", mode=0o660, uid=ADMIN_UID, gid=WORKSPACE_GID)

    run(make_config())

    assert _file_requests(events) == []
    assert f"{ROOT}/kept.md" in modeled.states
    assert read_files(db, "workspace", "ws1") == {"workspace": RECORDED}
    assert ["gone" in warning for warning in captured_output.warnings] == [True]


def test_a_base_template_gone_with_nothing_recorded_changes_nothing_and_still_warns(
    db: Database,
    make_config: Callable[..., Config],
    repair: tuple[ModeledGuest, list[str], Callable[[Config], None]],
    captured_output: CapturedOutput,
) -> None:
    _, events, run = repair
    db._conn.execute("UPDATE workspaces SET template = 'gone' WHERE name = 'ws1'")
    db._conn.commit()
    _overlay(db, '{"files": {"notes.md": {"text": "n\\n"}}}')

    run(make_config())

    assert _file_requests(events) == []
    assert read_files(db, "workspace", "ws1") == {}
    assert ["gone" in warning for warning in captured_output.warnings] == [True]


def _held_failure_keeps_the_record_and_runs_every_access_step(
    db: Database,
    config: Config,
    repair: tuple[ModeledGuest, list[str], Callable[[Config], None]],
    expected: type[Exception],
) -> Exception:
    _, events, run = repair
    write_files(db, "workspace", "ws1", "workspace", RECORDED, operation="workspace-create")

    with pytest.raises(expected) as failed:
        run(config)

    assert _file_requests(events) == []
    assert {JOIN, CHOWN, MEMBERS} <= set(events)
    assert read_files(db, "workspace", "ws1") == {"workspace": RECORDED}
    return failed.value


def test_a_source_it_cannot_capture_fails_the_files_step_once_after_every_access_step(
    db: Database,
    make_config: Callable[..., Config],
    repair: tuple[ModeledGuest, list[str], Callable[[Config], None]],
    captured_output: CapturedOutput,
    tmp_path: Any,
) -> None:
    source = f"file::{(tmp_path / 'missing.md').as_posix()}"
    config = _config(make_config, {"notes.md": {"source": source}})

    failure = _held_failure_keeps_the_record_and_runs_every_access_step(db, config, repair, SourceRefError)

    assert "notes.md" in str(failure) and source in str(failure)
    assert not any("notes.md" in line for line in (*captured_output.warnings, *captured_output.info))


def test_keys_that_nest_across_template_and_overlay_fail_the_files_step_naming_both(
    db: Database, make_config: Callable[..., Config], repair: tuple[ModeledGuest, list[str], Callable[[Config], None]]
) -> None:
    _overlay(db, '{"files": {"tool/x": {"text": "x\\n"}}}')
    config = _config(make_config, {"tool": {"text": "t\n"}})

    failure = _held_failure_keeps_the_record_and_runs_every_access_step(db, config, repair, ConfigError)

    for named in ("'tool'", "'tool/x'", "workspace-template 'default'", "workspace 'ws1'"):
        assert named in str(failure)


def test_a_stored_overlay_that_no_longer_validates_refuses_the_repair_before_it_reaches_the_vm(
    db: Database, make_config: Callable[..., Config], repair: tuple[ModeledGuest, list[str], Callable[[Config], None]]
) -> None:
    """The request registry decodes every stored overlay as it loads, so this refuses before the files are prepared."""
    _, events, run = repair
    invalid = {"files": {"notes.md": {"text": "n\n", "source": "file::/srv/notes.md"}}}
    db.instance_state.put_desired_overlay("workspace", "ws1", VersionedPayload(1, invalid))
    write_files(db, "workspace", "ws1", "workspace", RECORDED, operation="workspace-create")

    with pytest.raises(StateError):
        run(make_config())

    assert events == []
    assert read_files(db, "workspace", "ws1") == {"workspace": RECORDED}


def test_a_refused_file_still_runs_the_later_steps_and_fails_the_repair(
    db: Database, make_config: Callable[..., Config], repair: tuple[ModeledGuest, list[str], Callable[[Config], None]]
) -> None:
    modeled, events, run = repair
    modeled.file(f"{ROOT}/notes.md", b"someone else's\n", mode=0o660, uid=ADMIN_UID, gid=WORKSPACE_GID)

    with pytest.raises(DeclaredFileRefused):
        run(_config(make_config, {"notes.md": {"text": "n\n"}}))

    assert events.index("files:observe") < events.index(CHOWN) < len(events) - 1 - events[::-1].index(MEMBERS)
    assert modeled.operations("write_if") == []
    assert modeled.states[f"{ROOT}/notes.md"]["data"] == b"someone else's\n"


def test_repair_re_checks_its_stored_layers_under_its_lock(
    db: Database,
    make_config: Callable[..., Config],
    repair: tuple[ModeledGuest, list[str], Callable[[Config], None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.workspaces import files_step

    _, events, run = repair
    prepare = files_step.prepare_repair_files

    def prepare_then_edit(*args: Any) -> files_step.RepairFiles:
        prepared = prepare(*args)
        _overlay(db, '{"files": {"other.md": {"text": "o\\n"}}}')
        return prepared

    monkeypatch.setattr(files_step, "prepare_repair_files", prepare_then_edit)

    with pytest.raises(StateConflictError):
        run(_config(make_config, {"notes.md": {"text": "n\n"}}))

    assert CHOWN not in events
    assert _file_requests(events) == []


def test_files_leave_the_repair_s_lock_request_as_it_is(
    db: Database,
    make_config: Callable[..., Config],
    repair: tuple[ModeledGuest, list[str], Callable[[Config], None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.vms.nodes import LiveVMNode
    from agentworks.workspaces.locks import workspace_repair_request

    _, _, run = repair
    workspace = db.get_workspace("ws1")
    assert workspace is not None
    requests: list[object] = []
    locked = LiveVMNode.locked

    def record(self: LiveVMNode, request: Any) -> Any:
        requests.append(request)
        return locked(self, request)

    monkeypatch.setattr(LiveVMNode, "locked", record)

    run(_config(make_config, {"notes.md": {"text": "n\n"}}))

    assert workspace_repair_request(workspace) in requests


@pytest.mark.parametrize("missing", ["workspace", "vm"])
def test_a_refusal_before_the_gate_resolves_prompts_and_captures_nothing(
    db: Database,
    make_config: Callable[..., Config],
    repair: tuple[ModeledGuest, list[str], Callable[[Config], None]],
    monkeypatch: pytest.MonkeyPatch,
    resolve_counter: list[list[str]],
    tmp_path: Any,
    missing: str,
) -> None:
    _, events, run = repair
    source = tmp_path / "notes.md"
    source.write_text("n\n")
    config = _config(make_config, {"notes.md": {"source": f"file::{source.as_posix()}"}})
    monkeypatch.setattr("agentworks.output.confirm", lambda *a, **k: pytest.fail("a prompt was shown"))
    monkeypatch.setattr(
        "agentworks.declared_files.prepare.capture_files", lambda plan: pytest.fail("a source was captured")
    )
    if missing == "workspace":
        db.delete_workspace("ws1")
    else:
        monkeypatch.setattr(db, "get_vm", lambda name: None)

    with pytest.raises(NotFoundError):
        run(config)

    assert resolve_counter == []
    assert events == []
