"""Strict native resume failures leave the real manager's existing runtime intact."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from agentworks.artifacts.declarations import ArtifactsConfig
from agentworks.db import Database, InitStatus, ProvisioningStatus, SessionMode, SessionStatus
from agentworks.errors import StateError
from agentworks.execution.requests import PythonProgram
from agentworks.execution.results import Completed, Result
from agentworks.plugins.antigravity.conversation_probe import conversation_probe
from agentworks.secrets.policy import TtyInteractionPolicy
from tests.conftest import (
    seed_vm_trust,
    stub_build_registry,
    stub_session_resolvers,
    stub_session_template,
    stub_vm_gates,
)
from tests.vm_access_support import check_result, is_command_check, route_vm_access_to_guest

if TYPE_CHECKING:
    from pathlib import Path

    from tests.vm_access_support import Call

_CID = "b1b0696f-e5c1-49ec-9220-e1a6f854f478"
_RUN = "e0774134-08ae-4e2e-8785-a8c8fa2c1b90"
pytestmark = pytest.mark.usefixtures("vm_access_recorder")


@pytest.mark.parametrize("probe_status", ["absent", "invalid", "unreadable"])
def test_strict_refusal_precedes_runtime_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, probe_status: str
) -> None:
    from agentworks.sessions import manager

    db = Database(tmp_path / "test.db")
    db.insert_vm("vm1", "lima", "h", admin_username="admin")
    db.update_vm_provisioning_status("vm1", ProvisioningStatus.COMPLETE)
    db.update_vm_tailscale("vm1", "100.64.0.5")
    db.update_vm_init_status("vm1", InitStatus.COMPLETE)
    seed_vm_trust("vm1")
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) "
        "VALUES ('ws1', 'vm1', '/home/me/ws1', 'ws-ws1')"
    )
    db._conn.commit()
    state = {"antigravity": {"home": "/home/admin", "recording_run_id": _RUN, "conversation_id": _CID}}
    db.insert_session("s1", "ws1", "antigravity", SessionMode.ADMIN, harness_integration_state=state)
    db.update_session_runtime(
        "s1",
        socket_path="/run/agentworks/admin-tmux-sockets/admin/s1.sock",
        pid=4242,
        boot_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        tmux_server_start_ticks=77,
    )
    session = db.get_session("s1")
    assert session is not None
    expected = conversation_probe(
        home="/home/admin", session_uuid=session.session_uuid, run_id=_RUN, conversation_id=_CID, environment={}
    )
    events: list[str] = []

    def answer(call: Call) -> Result | None:
        if is_command_check(call.request):
            return check_result(call.request, 0)
        if isinstance(call.request, PythonProgram) and call.request == expected:
            events.append("detect")
            value = {"status": probe_status, "conversation_id": _CID}
            return Result(Completed(0), b"\nAGW_ANTIGRAVITY_STATE=" + json.dumps(value).encode())
        return None

    stub_build_registry(monkeypatch)
    route_vm_access_to_guest(monkeypatch, answer)
    stub_vm_gates(monkeypatch)
    stub_session_resolvers(monkeypatch)
    resolved = SimpleNamespace(
        name="antigravity",
        harness_integration="antigravity",
        harness_integration_config={},
        features={},
        env={},
        artifacts=ArtifactsConfig(),
    )
    stub_session_template(monkeypatch, resolved)
    monkeypatch.setattr(manager, "_ensure_pid", lambda current, **kwargs: current)
    monkeypatch.setattr(manager, "check_session_status", lambda *args, **kwargs: SessionStatus.RUNNING)
    monkeypatch.setattr(
        manager,
        "observe_session_statuses",
        lambda sessions, **kwargs: {current.name: SessionStatus.RUNNING for current in sessions},
    )
    monkeypatch.setattr(manager, "_teardown_session", lambda *args, **kwargs: events.append("kill"))
    monkeypatch.setattr("agentworks.sessions.tmux.create_session", lambda *args, **kwargs: events.append("spawn"))
    monkeypatch.setattr(
        "agentworks.plugins.antigravity.harness_integration.install_recorder",
        lambda *args, **kwargs: events.append("install"),
    )

    with pytest.raises(StateError):
        manager.restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
            name="s1",
            yes=True,
            resume_only=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert events == ["detect"]
    after = db.get_session("s1")
    assert after is not None
    assert (after.pid, after.socket_path, after.tmux_server_start_ticks) == (
        session.pid,
        session.socket_path,
        session.tmux_server_start_ticks,
    )
    assert after.harness_integration_state == state
    db.close()
