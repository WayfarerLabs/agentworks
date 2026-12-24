"""R7 and R8 at the composition roots: a command that composes a scope warns of its pending files and applies nothing.

A scope warns once per request however often the command composes it, and a
batch warns from its coordinator alone, its workers staying silent.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

import pytest

from agentworks.agents import manager as agent_manager
from agentworks.declared_files.record import PlaintextContent, RecordedFile, write_files
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions import manager as session_manager
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity
from tests.runtime_state.runtime_support import REFUSE, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime

if TYPE_CHECKING:
    from agentworks.db import Database
    from tests.conftest import CapturedOutput
    from tests.vm_access_support import AccessRecorder

AGENT_TEMPLATE = ManifestDoc("agent-template", "default", {"files": {".config/tool": {"text": "edited\n"}}})
VM_TEMPLATE = ManifestDoc("vm-template", "default", {"files": {"/etc/team.conf": {"text": "edited\n"}}})
WORKSPACE_TEMPLATE = ManifestDoc("workspace-template", "default", {"files": {"notes.md": {"text": "edited\n"}}})


def _recorded(text: str, mode: int = 0o600) -> RecordedFile:
    return RecordedFile(
        mode, ("agent-template", "default"), PlaintextContent(hashlib.sha256(text.encode()).hexdigest())
    )


def _seed_agent(db: Database) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")
    db.insert_agent("a1", "box", "agt-a1", template="default")
    write_files(db, "agent", "a1", "agent", {".config/tool": _recorded("before\n")}, operation="agent-create")


def test_agent_shell_after_a_template_edit_issues_no_file_request_and_leaves_the_record(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    config = make_config(manifests=[AGENT_TEMPLATE])
    _seed_agent(db)
    recorded = db.instance_state.get_applied_slices("agent", "a1")

    assert agent_manager.shell_agent(db, config, name="a1", interaction=TtyInteractionPolicy.REFUSE) == 0

    assert vm_access_recorder.operations == [("a1", "run"), ("a1", "attach")]
    assert db.instance_state.get_applied_slices("agent", "a1") == recorded
    assert len(captured_output.warnings) == 1


def test_two_compositions_of_a_scope_warn_once_for_each_pending_scope(
    db: Database,
    make_config,  # noqa: ANN001
    captured_output: CapturedOutput,
) -> None:
    from agentworks.bootstrap import build_registry

    config = make_config(manifests=[AGENT_TEMPLATE, VM_TEMPLATE, WORKSPACE_TEMPLATE])
    _seed_agent(db)
    workspace = db.insert_workspace("work", "/srv/work", "box", "ws-work")
    vm, agent = db.get_vm("box"), db.get_agent("a1")
    assert vm is not None and agent is not None
    registry = build_registry(config)

    for _ in range(2):
        agent_manager._resolve_agent_direct_env_scopes(db, registry, vm, agent, ws=workspace)

    assert len(captured_output.warnings) == 3


def test_a_current_scope_composes_without_warning(
    db: Database,
    make_config,  # noqa: ANN001
    captured_output: CapturedOutput,
) -> None:
    from agentworks.bootstrap import build_registry

    config = make_config(manifests=[AGENT_TEMPLATE])
    _seed_agent(db)
    write_files(db, "agent", "a1", "agent", {".config/tool": _recorded("edited\n")}, operation="agent-reinit")
    vm, agent = db.get_vm("box"), db.get_agent("a1")
    assert vm is not None and agent is not None

    agent_manager._resolve_agent_direct_env_scopes(db, build_registry(config), vm, agent)

    assert captured_output.warnings == []


def test_a_workspace_whose_base_template_is_gone_does_not_warn_its_files_away(
    db: Database,
    make_config,  # noqa: ANN001
    captured_output: CapturedOutput,
) -> None:
    from agentworks.bootstrap import build_registry
    from agentworks.instance_specs import parse_instance_spec

    config = make_config()
    _seed_agent(db)
    write_files(db, "agent", "a1", "agent", {}, operation="agent-reinit")
    workspace = db.insert_workspace("work", "/srv/work", "box", "ws-work", template="gone")
    db.instance_state.put_desired_overlay(
        "workspace", "work", parse_instance_spec("workspace", '{"git_user_name":"Ada"}').payload
    )
    write_files(
        db, "workspace", "work", "workspace", {"base.md": _recorded("b\n", 0o660)}, operation="workspace-create"
    )
    vm, agent = db.get_vm("box"), db.get_agent("a1")
    assert vm is not None and agent is not None

    agent_manager._resolve_agent_direct_env_scopes(db, build_registry(config), vm, agent, ws=workspace)

    assert captured_output.warnings == []


def test_a_batch_start_warns_once_for_a_shared_scope_and_its_workers_stay_silent(
    db: Database,
    make_config,  # noqa: ANN001
    runtime,  # noqa: ANN001
    captured_output: CapturedOutput,
) -> None:
    seed_vm(db, "box")
    for name in ("one", "two"):
        seed_session(db, name, "box")

    session_manager.start_sessions(
        db, make_config(manifests=[VM_TEMPLATE]), names=["one", "two"], yes=True, jobs=2, interaction=REFUSE
    )

    assert len(captured_output.warnings) == 1
