"""``session create`` / ``session restart`` through the orchestrated
model: the parity carries the node layer could not prove on its own.

- restart's required-commands probe fires AT PREFLIGHT, before the
  kill (matching the imperative pre-kill guard), and a missing binary
  aborts with the old session still running;
- create's ephemeral agent defers the probe at preflight and probes
  right after its realization, through the real command;
- the session's partial-state teardown runs before the ephemeral
  unwind, reproducing the imperative rollback order end to end;
- the SESSION operation scope reaches the held harness integration's readiness.

Same fake surfaces as the imperative oracle tests: SimpleNamespace
config, stubbed registry/gates, recording accesses; the service-layer functions
are driven for real.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from contextlib import nullcontext
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

# Captured at import time (before any test's autouse registry stub is
# installed): the gate-parity tests below need the REAL registry and
# the REAL env-chain resolve.
from agentworks.artifacts.declarations import ArtifactsConfig
from agentworks.bootstrap import build_registry as _real_build_registry
from agentworks.bootstrap import load_request_registry as _real_load_request_registry
from agentworks.capabilities.harness_integration import HarnessLaunchIntent, HarnessStart, ShellIntegration
from agentworks.db import Database, InitStatus, ProvisioningStatus, SessionMode, SessionRuntimeSnapshot, SessionStatus
from agentworks.errors import AgentworksError, ExternalError, NotFoundError, StateError, UserAbort, ValidationError
from agentworks.execution.requests import PythonProgram
from agentworks.execution.results import Completed, Result
from agentworks.secrets.orchestration import (
    resolve_for_command as _real_resolve_for_command,
)
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions.tmux import FingerprintProbe, ProbeStatus, TmuxServerFingerprint
from agentworks.vms import manager as vm_manager
from tests.conftest import seed_vm_trust
from tests.secret_target_support import authored_target
from tests.vm_access_support import (
    WRITTEN_IDENTITY,
    AccessRecorder,
    check_result,
    command_line,
    guest_result,
    is_command_check,
    presence_check,
    route_vm_access_to_guest,
)

from ..conftest import (
    ManifestDoc,
    stub_build_registry,
    stub_session_resolvers,
    stub_vm_gates,
    stub_vm_ssh_identity,
)
from ..orchestrated_fixtures import PLUGINS_ENABLED, proxmox_site, write_operator_config

BOOT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def _acknowledged_launch(events: list[str], socket_path: str, **kwargs: Any) -> tuple[str, int]:
    kwargs["before_spawn"]()
    events.append("tmux_create")
    return socket_path, 4243


if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.capabilities.base import RunContext
    from tests.vm_access_support import Call


# Every access a command builds is the recording fake: these tests run no ssh.
pytestmark = pytest.mark.usefixtures("vm_access_recorder")


@pytest.fixture(autouse=True)
def _stub_build_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_build_registry(monkeypatch)
    stub_vm_ssh_identity(monkeypatch)


class _Target:
    """Launch guest double: records probe events into a shared log.

    :meth:`answer` answers its access's required-command checks, finding
    every command except those in ``missing``, records each file write, and
    answers the startup-protection read (off); every other request completes
    with status 0.
    """

    def __init__(self, events: list[str], *, missing: set[str] | None = None) -> None:
        self._events = events
        self._missing = missing or set()

    def answer(self, call: Call) -> Result | None:
        request = call.request
        if isinstance(request, PythonProgram) and request.args[:1] == ("write",):
            self._events.append(f"write:{json.loads(request.args[1])['path']}")
            return Result(Completed(0), WRITTEN_IDENTITY)
        if not is_command_check(request):
            line = command_line(request)
            return (
                guest_result(stdout="\nAGW_RUNTIME_STARTUP=off\n") if line and "AGW_RUNTIME_STARTUP=" in line else None
            )
        self._events.append("probe")
        return check_result(request, 20 if presence_check(request) in self._missing else 0)


def _seed_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "test.db")
    db.insert_vm("vm1", "lima", "h", admin_username="admin")
    db.update_vm_provisioning_status("vm1", ProvisioningStatus.COMPLETE)
    seed_vm_trust("vm1")
    db.update_vm_tailscale("vm1", "100.64.0.5")
    db.update_vm_init_status("vm1", InitStatus.COMPLETE)
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) "
        "VALUES ('ws1', 'vm1', '/home/me/ws1', 'ws-ws1')"
    )
    db._conn.commit()
    return db


def _requiring_template(monkeypatch: pytest.MonkeyPatch, *commands: str) -> None:
    """Override the stubbed session template with one that requires
    ``commands`` (the fork's probe needs a non-empty set to fire a real
    probe command)."""
    from agentworks.sessions import manager as session_manager

    monkeypatch.setattr(
        session_manager,
        "_resolve_template",
        lambda *a, **k: SimpleNamespace(
            name="claude",
            harness_integration="shell",
            harness_integration_config={"command": "claude", "required_commands": list(commands)},
            features={},
            env={},
            artifacts=ArtifactsConfig(),
        ),
    )


def _route_guests(monkeypatch: pytest.MonkeyPatch, admin: _Target, agent: _Target) -> AccessRecorder:
    """Route the admin's and the agent's accesses to ``admin`` and ``agent`` (``route_vm_access_to_guest``).

    Each answer is looked up per request, so a test may replace a double's ``answer`` afterwards.
    """
    return route_vm_access_to_guest(monkeypatch, lambda call: admin.answer(call), lambda call: agent.answer(call))


def test_create_flag_validation_precedes_unrelated_unsupported_live_overlay(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.db import VersionedPayload
    from agentworks.sessions.manager import create_session

    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", _real_load_request_registry)
    _seed_stopped_proxmox_vm(db)
    db.instance_state.put_desired_overlay("vm", "box", VersionedPayload(2, {"future": True}))

    with pytest.raises(ValidationError) as caught:
        create_session(
            db,
            make_config(),
            name="s1",
            workspace_spec="{}",
            admin=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert (caught.value.entity_kind, caught.value.entity_name) == ("session", "s1")


# -- restart: the pre-kill probe carry ----------------------------------------


def _restart_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    missing: set[str] | None = None,
    status: SessionStatus = SessionStatus.RUNNING,
) -> tuple[Database, list[str]]:
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions import tmux as tmux_mod

    db = _seed_db(tmp_path)
    db.insert_agent("a1", "vm1", "agt-a1")
    db.insert_session(
        "s1",
        "ws1",
        "claude",
        SessionMode.AGENT,
        agent_name="a1",
        socket_path="/run/agentworks/agent-tmux-sockets/agt-a1/s1.sock",
    )
    db.update_session_runtime(
        "s1",
        socket_path="/run/agentworks/agent-tmux-sockets/agt-a1/s1.sock",
        pid=4242,
        boot_id=BOOT_ID,
        tmux_server_start_ticks=77,
    )

    events: list[str] = []
    runtime_status = [status]
    _route_guests(monkeypatch, _Target(events), _Target(events, missing=missing))
    stub_vm_gates(monkeypatch)
    stub_session_resolvers(monkeypatch)
    _requiring_template(monkeypatch, "claude")

    monkeypatch.setattr(session_manager, "_ensure_pid", lambda session, **k: session)
    monkeypatch.setattr(session_manager, "check_session_status", lambda *a, **k: runtime_status[0])
    monkeypatch.setattr(
        session_manager,
        "observe_session_statuses",
        lambda sessions, **kwargs: {session.name: runtime_status[0] for session in sessions},
    )

    from agentworks.secrets.resolver import Resolver

    real_resolve = Resolver.resolve

    def _marking_resolve(self: Resolver) -> None:
        events.append("resolve")
        real_resolve(self)

    monkeypatch.setattr(Resolver, "resolve", _marking_resolve)

    # Instrument pass 2 (the env-chain resolve) with its own marker so
    # the refusal tests can prove BOTH secret passes stay behind the
    # gates, not just pass 1 (``Resolver.resolve``). ``restart_session``
    # imports ``resolve_for_command`` function-locally from
    # ``agentworks.secrets``, so patch it there, overriding the no-op the
    # conftest ``stub_session_resolvers`` installed.
    def _marking_resolve_env(*a: object, **k: object) -> dict[str, str]:
        events.append("resolve_env")
        return {}

    monkeypatch.setattr("agentworks.secrets.resolve_for_command", _marking_resolve_env)

    def teardown(session, *, db, **kwargs):
        events.append("kill")
        runtime_status[0] = SessionStatus.STOPPED
        db.compare_and_set_session_stopped(SessionRuntimeSnapshot.from_session(session))

    def launch(session_name, *args, **kwargs):
        socket_path = f"/run/agentworks/agent-tmux-sockets/agt-a1/{session_name}.sock"
        result = _acknowledged_launch(events, socket_path, **kwargs)
        runtime_status[0] = SessionStatus.RUNNING
        return result

    monkeypatch.setattr(session_manager, "_teardown_session", teardown)
    monkeypatch.setattr(tmux_mod, "deploy_restricted_config", lambda *a, **k: None)
    monkeypatch.setattr(tmux_mod, "finalize_session_start", lambda *a, **k: None)
    monkeypatch.setattr(tmux_mod, "create_session", launch)
    monkeypatch.setattr(
        tmux_mod,
        "capture_tmux_server_fingerprint",
        lambda **kwargs: FingerprintProbe(
            ProbeStatus.PRESENT,
            TmuxServerFingerprint(pid=4243, boot_id=BOOT_ID, start_ticks=1),
        ),
    )
    monkeypatch.setattr(session_manager, "_get_boot_id", lambda *a, **k: BOOT_ID)
    return db, events


def _record_launch_intents(monkeypatch: pytest.MonkeyPatch) -> list[HarnessLaunchIntent]:
    intents: list[HarnessLaunchIntent] = []

    def recording_start(
        self: ShellIntegration,
        ctx: RunContext,
        *,
        intent: HarnessLaunchIntent = HarnessLaunchIntent.RESUME_OR_NEW,
    ) -> HarnessStart:
        intents.append(intent)
        return HarnessStart("")

    monkeypatch.setattr(ShellIntegration, "start", recording_start)
    return intents


@pytest.mark.parametrize("force", [False, True])
def test_running_restart_requires_yes_when_interaction_is_refused_before_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    force: bool,
) -> None:
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "agentworks.bootstrap.load_request_registry",
        lambda *args, **kwargs: pytest.fail("refusal must precede registry loading"),
    )
    monkeypatch.setattr(
        "agentworks.orchestration.activation.activation_gate",
        lambda *args, **kwargs: pytest.fail("refusal must precede activation"),
    )
    monkeypatch.setattr(
        "agentworks.sessions.manager._ensure_pid",
        lambda *args, **kwargs: pytest.fail("refusal must precede PID repair"),
    )

    with pytest.raises(StateError) as caught:
        restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            force=force,
            interaction=TtyInteractionPolicy.REFUSE,
        )  # type: ignore[arg-type]

    assert caught.value.hint is not None
    assert events == []
    db.close()


def test_declined_running_restart_aborts_before_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr("agentworks.sessions.manager._lifecycle.output.confirm", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(
        "agentworks.bootstrap.load_request_registry",
        lambda *args, **kwargs: pytest.fail("decline must precede registry loading"),
    )
    monkeypatch.setattr(
        "agentworks.orchestration.activation.activation_gate",
        lambda *args, **kwargs: pytest.fail("decline must precede activation"),
    )
    monkeypatch.setattr(
        "agentworks.sessions.manager._ensure_pid",
        lambda *args, **kwargs: pytest.fail("decline must precede PID repair"),
    )

    with pytest.raises(UserAbort):
        restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            interaction=TtyInteractionPolicy.ALLOW,
        )  # type: ignore[arg-type]

    assert events == []
    db.close()


def test_yes_bypasses_running_restart_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "agentworks.sessions.manager._lifecycle.output.confirm",
        lambda *_args, **_kwargs: pytest.fail("--yes must bypass confirmation"),
    )

    restart_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),
        name="s1",
        yes=True,
        interaction=TtyInteractionPolicy.REFUSE,
    )  # type: ignore[arg-type]

    assert "kill" in events
    db.close()


def test_stopped_restart_does_not_confirm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch, status=SessionStatus.STOPPED)
    monkeypatch.setattr(
        "agentworks.sessions.manager._lifecycle.output.confirm",
        lambda *_args, **_kwargs: pytest.fail("stopped restart must not confirm"),
    )

    restart_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),
        name="s1",
        interaction=TtyInteractionPolicy.REFUSE,
    )  # type: ignore[arg-type]

    assert "tmux_create" in events
    db.close()


def test_batch_status_race_refuses_newly_running_session_before_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import validate_session_observed_policy

    db, events = _restart_fixture(tmp_path, monkeypatch)
    with pytest.raises(StateError):
        validate_session_observed_policy(
            db.get_session("s1"),
            SessionStatus.RUNNING,
            replace_running=True,
            force=False,
            intent=HarnessLaunchIntent.RESUME_OR_NEW,
            running_restart_authorized=False,
        )

    assert events == []
    db.close()


def test_restart_refuses_a_recreated_session_before_preparation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)
    selected = db.get_session("s1")
    assert selected is not None

    import agentworks.runtime_state._families as families
    from agentworks.native_locks import probe_locks as original_probe

    def _replace_at_probe(*args: object, **kwargs: object) -> None:
        original_probe(*args, **kwargs)  # type: ignore[arg-type]
        db.delete_session("s1")
        db.insert_session(
            "s1",
            "ws1",
            "claude",
            SessionMode.AGENT,
            agent_name="a1",
            socket_path="/tmp/replacement.sock",
        )

    monkeypatch.setattr(families, "probe_locks", _replace_at_probe)
    monkeypatch.setattr(
        "agentworks.sessions.manager._ensure_pid",
        lambda *args, **kwargs: pytest.fail("identity refusal must precede PID repair"),
    )

    with pytest.raises(StateError):
        restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )  # type: ignore[arg-type]

    replacement = db.get_session("s1")
    assert replacement is not None
    assert replacement.session_uuid != selected.session_uuid
    assert events == []
    db.close()


def test_batch_restart_uses_shared_prepared_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions import manager as session_manager

    db, events = _restart_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        session_manager,
        "ensure_pids_batch",
        lambda sessions, **kwargs: sessions,
    )

    session_manager.restart_all_sessions(
        db,
        SimpleNamespace(source_path=tmp_path / "config.toml", session=SimpleNamespace(history_limit=1)),
        yes=True,
        interaction=TtyInteractionPolicy.REFUSE,
    )  # type: ignore[arg-type]

    assert "kill" in events
    assert "tmux_create" in events
    db.close()


@pytest.mark.parametrize(
    ("operation_name", "status", "force_new", "resume_only", "expected_intent"),
    [
        ("start_session", SessionStatus.STOPPED, False, False, HarnessLaunchIntent.RESUME_OR_NEW),
        ("start_session", SessionStatus.STOPPED, True, False, HarnessLaunchIntent.FORCE_NEW),
        ("start_session", SessionStatus.STOPPED, False, True, HarnessLaunchIntent.RESUME_ONLY),
        ("restart_session", SessionStatus.RUNNING, False, False, HarnessLaunchIntent.RESUME_OR_NEW),
        ("restart_session", SessionStatus.RUNNING, True, False, HarnessLaunchIntent.FORCE_NEW),
        ("restart_session", SessionStatus.RUNNING, False, True, HarnessLaunchIntent.RESUME_ONLY),
    ],
)
def test_existing_session_launch_passes_operator_intent_to_the_harness_integration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation_name: str,
    status: SessionStatus,
    force_new: bool,
    resume_only: bool,
    expected_intent: HarnessLaunchIntent,
) -> None:
    from agentworks.sessions import manager as session_manager

    db, _events = _restart_fixture(tmp_path, monkeypatch, status=status)
    intents = _record_launch_intents(monkeypatch)

    operation = getattr(session_manager, operation_name)
    kwargs = {
        "name": "s1",
        "force_new": force_new,
        "resume_only": resume_only,
        "interaction": TtyInteractionPolicy.REFUSE,
    }
    if operation_name == "restart_session":
        kwargs["yes"] = True
    operation(db, SimpleNamespace(session=SimpleNamespace(history_limit=1)), **kwargs)

    assert intents == [expected_intent]
    refreshed = db.get_session("s1")
    assert refreshed is not None and refreshed.last_started_at is not None
    db.close()


def test_running_session_start_noop_preserves_last_start_time(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import start_session

    db, events = _restart_fixture(tmp_path, monkeypatch, status=SessionStatus.RUNNING)
    monkeypatch.setattr(
        "agentworks.secrets.resolve.resolve_batch", lambda *a, **k: pytest.fail("unused secret source called")
    )
    original = "2026-01-01T00:00:00Z"
    db._conn.execute("UPDATE sessions SET last_started_at = ? WHERE name = ?", (original, "s1"))
    db._conn.commit()

    start_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),
        name="s1",
        interaction=TtyInteractionPolicy.REFUSE,
    )  # type: ignore[arg-type]

    refreshed = db.get_session("s1")
    assert refreshed is not None and refreshed.last_started_at == original
    assert "kill" not in events and "tmux_create" not in events
    db.close()


def test_session_start_records_immediately_after_tmux_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions import tmux as tmux_mod

    db, _events = _restart_fixture(tmp_path, monkeypatch, status=SessionStatus.STOPPED)
    create_session = tmux_mod.create_session
    capture_fingerprint = tmux_mod.capture_tmux_server_fingerprint
    record_session_started = db.record_session_started
    order: list[str] = []

    def _create(*args: Any, **kwargs: Any) -> tuple[str, int | None]:
        result = create_session(*args, **kwargs)
        order.append("tmux-created")
        return result

    def _record(name: str) -> None:
        order.append("start-recorded")
        record_session_started(name)

    def _capture(**kwargs: Any) -> FingerprintProbe:
        order.append("fingerprint-captured")
        return capture_fingerprint(**kwargs)

    monkeypatch.setattr(tmux_mod, "create_session", _create)
    monkeypatch.setattr(db, "record_session_started", _record)
    monkeypatch.setattr(tmux_mod, "capture_tmux_server_fingerprint", _capture)

    session_manager.start_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),
        name="s1",
        interaction=TtyInteractionPolicy.REFUSE,
    )  # type: ignore[arg-type]

    assert order == ["tmux-created", "start-recorded", "fingerprint-captured"]
    db.close()


def test_session_start_retains_runtime_if_start_observation_cannot_be_recorded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions import tmux as tmux_mod

    db, _events = _restart_fixture(tmp_path, monkeypatch, status=SessionStatus.STOPPED)
    cleaned: list[str] = []

    def _interrupt_record(_name: str) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(db, "record_session_started", _interrupt_record)
    monkeypatch.setattr(
        tmux_mod,
        "kill_server",
        lambda **kwargs: cleaned.append(kwargs["socket_path"]) or True,
    )

    with pytest.raises(KeyboardInterrupt):
        session_manager.start_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            interaction=TtyInteractionPolicy.REFUSE,
        )  # type: ignore[arg-type]

    assert cleaned == []
    db.close()


def test_unsupported_resume_only_refuses_before_restart_teardown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)

    with pytest.raises(StateError) as caught:
        restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            resume_only=True,
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )  # type: ignore[arg-type]

    assert caught.value.entity_name == "s1"
    assert "kill" not in events
    assert "tmux_create" not in events
    db.close()


def test_unavailable_resume_only_refuses_before_restart_teardown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)

    def unavailable_start(
        self: ShellIntegration,
        ctx: RunContext,
        *,
        intent: HarnessLaunchIntent = HarnessLaunchIntent.RESUME_OR_NEW,
    ) -> HarnessStart:
        assert intent is HarnessLaunchIntent.RESUME_ONLY
        raise StateError("no resumable session")

    monkeypatch.setattr(ShellIntegration, "start", unavailable_start)

    with pytest.raises(StateError):
        restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            resume_only=True,
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )  # type: ignore[arg-type]

    assert "kill" not in events
    assert "tmux_create" not in events
    db.close()


@pytest.mark.parametrize("operation_name", ["start_session", "restart_session"])
def test_service_rejects_conflicting_launch_policies_before_database_access(operation_name: str) -> None:
    from agentworks.errors import ValidationError
    from agentworks.sessions import manager as session_manager

    operation = getattr(session_manager, operation_name)
    with pytest.raises(ValidationError):
        operation(
            object(),
            object(),
            name="s1",
            force_new=True,
            resume_only=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )


@pytest.mark.parametrize("operation_name", ["start_session", "restart_session"])
def test_indeterminate_runtime_refuses_before_launch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation_name: str,
) -> None:
    from agentworks.sessions import manager as session_manager

    db, events = _restart_fixture(tmp_path, monkeypatch, status=SessionStatus.UNKNOWN)
    operation = getattr(session_manager, operation_name)

    with pytest.raises(StateError):
        operation(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert events == []
    refreshed = db.get_session("s1")
    assert refreshed is not None and refreshed.pid == 4242
    db.close()


def test_indeterminate_post_launch_cleanup_retains_addressable_runtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions import tmux as tmux_mod

    db, _events = _restart_fixture(tmp_path, monkeypatch, status=SessionStatus.STOPPED)
    monkeypatch.setattr(
        tmux_mod,
        "capture_tmux_server_fingerprint",
        lambda **kwargs: FingerprintProbe(ProbeStatus.UNKNOWN),
    )

    with pytest.raises(AgentworksError):
        session_manager.start_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    refreshed = db.get_session("s1")
    assert refreshed is not None
    assert refreshed.socket_path == "/run/agentworks/agent-tmux-sockets/agt-a1/s1.sock"
    assert refreshed.pid is None and refreshed.boot_id == BOOT_ID
    assert refreshed.last_started_at is not None
    db.close()


def test_restart_probe_fires_at_preflight_before_the_kill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The pre-kill guard, orchestrated: the required-commands probe
    fires at PREFLIGHT, strictly before the kill, not merely once
    somewhere in the command."""
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)

    restart_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),
        name="s1",
        yes=True,
        interaction=TtyInteractionPolicy.REFUSE,
    )  # type: ignore[arg-type]

    assert "probe" in events and "kill" in events
    assert events.index("probe") < events.index("kill"), f"the probe must fire BEFORE the kill; got {events}"
    # Literal pin of the whole order: the probe fires at preflight,
    # BEFORE both secret passes (the graph-union boundary resolve, then
    # the env-chain resolve), which precede the kill. Pinning "resolve_env"
    # here proves the pass-2 marker fires, so its ABSENCE in the refusal
    # tests below is meaningful.
    assert events.index("probe") < events.index("resolve") < events.index("kill") < events.index("tmux_create")
    assert events.count("resolve") == 1
    db.close()


def test_restart_refuses_ssh_identity_before_activation_or_probe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)

    def refuse(*args: object, **kwargs: object) -> None:
        raise StateError("SSH identity drift")

    monkeypatch.setattr(vm_manager, "require_vm_ssh_boundary", refuse)
    monkeypatch.setattr(
        "agentworks.orchestration.activation.activation_gate",
        lambda *args, **kwargs: pytest.fail("activation started before SSH identity refusal"),
    )

    with pytest.raises(StateError):
        restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )  # type: ignore[arg-type]

    assert events == []
    db.close()


def test_restart_missing_binary_aborts_with_the_old_session_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing required command aborts restart at the sweep: no
    kill, no tmux create, the old session untouched."""
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch, missing={"claude"})

    with pytest.raises(StateError, match="requires 'claude'") as exc:
        restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )  # type: ignore[arg-type]

    assert "agent 'a1'" in str(exc.value)
    assert events == ["probe"]  # no resolve, no kill, no create
    refreshed = db.get_session("s1")
    assert refreshed is not None and refreshed.pid == 4242
    db.close()


# -- restart: secret passes run after refusal gates --------------------------


def test_restart_broken_without_force_refuses_before_the_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A BROKEN session without --force is refused up front. The pass-1
    graph-union resolve must NOT run first (issue #202): a refused
    broken-state recovery does not prompt. Preflight (read-only) still runs."""
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(session_manager, "check_session_status", lambda *a, **k: SessionStatus.BROKEN)

    with pytest.raises(AgentworksError):
        restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )  # type: ignore[arg-type]

    # Preflight probed, but neither secret pass ran and nothing was
    # killed: pass 1 (graph-union boundary) and pass 2 (env chain) both
    # stayed behind the refusal.
    assert "resolve" not in events
    assert "resolve_env" not in events
    assert "kill" not in events
    db.close()


# -- create: defer-then-probe through the real command -----------------------


def _create_stubs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, events: list[str]) -> Database:
    from agentworks.agents.manager import access as agent_access
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions import tmux as tmux_mod

    db = _seed_db(tmp_path)
    _route_guests(monkeypatch, _Target(events), _Target(events))
    stub_vm_gates(monkeypatch)
    stub_session_resolvers(monkeypatch)
    _requiring_template(monkeypatch, "claude")

    monkeypatch.setattr(agent_access, "_assert_agent_access_works", lambda *a, **k: None)
    monkeypatch.setattr("agentworks.agents.grants.add_to_workspace_group", lambda *a, **k: None)
    monkeypatch.setattr(tmux_mod, "deploy_restricted_config", lambda *a, **k: None)
    monkeypatch.setattr(tmux_mod, "finalize_session_start", lambda *a, **k: None)
    monkeypatch.setattr(
        tmux_mod,
        "create_session",
        lambda *a, **k: _acknowledged_launch(events, "/run/agentworks/agent-tmux-sockets/agt-s1/s1.sock", **k),
    )
    monkeypatch.setattr(
        tmux_mod,
        "capture_tmux_server_fingerprint",
        lambda **kwargs: FingerprintProbe(
            ProbeStatus.PRESENT,
            TmuxServerFingerprint(pid=4243, boot_id=BOOT_ID, start_ticks=1),
        ),
    )
    monkeypatch.setattr(session_manager, "_get_boot_id", lambda *a, **k: BOOT_ID)
    return db


def test_create_retains_unknown_runtime_if_start_observation_write_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import create_session

    db = _create_stubs(tmp_path, monkeypatch, [])
    db.insert_agent("a1", "vm1", "agt-a1")

    def _fail_record(_name: str) -> None:
        raise StateError("session row disappeared", entity_kind="session", entity_name="s1")

    monkeypatch.setattr(db, "record_session_started", _fail_record)

    with pytest.raises(StateError):
        create_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
            name="s1",
            workspace="ws1",
            agent="a1",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    session = db.get_session("s1")
    assert session is not None
    assert session.socket_path == "/run/agentworks/agent-tmux-sockets/agt-a1/s1.sock"
    assert session.pid is None and session.boot_id == BOOT_ID
    db.close()


def test_create_ephemeral_agent_defers_probe_until_realized(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The defer-then-probe fork through the real command: a pending
    agent target defers the probe at preflight; the probe fires exactly
    once, right after the agent's realization, before any session
    mutation."""
    from agentworks.sessions.manager import create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)

    def _realize_agent(db_: Any, config: Any, registry: Any, **kwargs: Any) -> None:
        events.append("realize_agent")
        db_.insert_agent(kwargs["name"], kwargs["vm"].name, f"agt-{kwargs['name']}")

    monkeypatch.setattr("agentworks.agents.realize.realize_agent", _realize_agent)

    create_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
        name="s1",
        workspace="ws1",
        new_agent=True,
        interaction=TtyInteractionPolicy.REFUSE,
    )

    assert events == ["realize_agent", "probe", "tmux_create"], (
        f"the probe must defer past preflight and fire once, right after the agent realizes; got {events}"
    )
    assert db.get_session("s1") is not None
    db.close()


def test_create_refuses_ssh_identity_before_activation_or_mutation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)

    def refuse(*args: object, **kwargs: object) -> None:
        raise StateError("SSH identity drift")

    monkeypatch.setattr(vm_manager, "require_vm_ssh_boundary", refuse)
    monkeypatch.setattr(
        "agentworks.orchestration.activation.activation_gate",
        lambda *args, **kwargs: pytest.fail("activation started before SSH identity refusal"),
    )

    with pytest.raises(StateError):
        create_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            workspace="ws1",
            admin=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )  # type: ignore[arg-type]

    assert events == []
    assert db.get_session("s1") is None
    db.close()


def test_create_existing_agent_probes_at_preflight(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A realized (existing) agent probes at PREFLIGHT: the
    earlier-failure win, before the resolve boundary and any mutation."""
    from agentworks.secrets.resolver import Resolver
    from agentworks.sessions.manager import create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    db.insert_agent("a1", "vm1", "agt-a1")

    real_resolve = Resolver.resolve

    def _marking_resolve(self: Resolver) -> None:
        events.append("resolve")
        real_resolve(self)

    monkeypatch.setattr(Resolver, "resolve", _marking_resolve)

    create_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
        name="s1",
        workspace="ws1",
        agent="a1",
        interaction=TtyInteractionPolicy.REFUSE,
    )

    assert events == ["probe", "resolve", "tmux_create"], f"a realized target probes pre-resolve; got {events}"
    db.close()


# -- create: the session teardown's place in the unwind ----------------------


def test_create_failure_cleans_session_slice_then_unwinds_ephemerals(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The full rollback order end to end, reproducing the imperative
    shape: the session's partial-state cleanup (row delete, grant
    revoke, group removal) runs FIRST, then the realized ephemerals
    unwind in reverse realization order (agent before workspace)."""
    from agentworks.sessions import tmux as tmux_mod
    from agentworks.sessions.manager import create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    outcomes: list[object] = []
    monkeypatch.setattr("agentworks.instance_specs.render_overlay_outcome", outcomes.append)

    def _realize_workspace(db_: Any, config: Any, registry: Any, **kwargs: Any) -> None:
        assert kwargs["defer_overlay_report"] is True
        db_._conn.execute(
            "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES (?, ?, '/tmp/ws', ?)",
            (kwargs["name"], kwargs["vm"].name, f"ws-{kwargs['name']}"),
        )
        db_._conn.commit()
        from agentworks.instance_specs import persist_creation_overlay

        persist_creation_overlay(db_, "workspace", kwargs["name"], kwargs["overlay"])

    def _realize_agent(db_: Any, config: Any, registry: Any, **kwargs: Any) -> None:
        assert kwargs["defer_overlay_report"] is True
        db_.insert_agent(kwargs["name"], kwargs["vm"].name, f"agt-{kwargs['name']}")
        from agentworks.instance_specs import persist_creation_overlay

        persist_creation_overlay(db_, "agent", kwargs["name"], kwargs["overlay"])

    monkeypatch.setattr("agentworks.workspaces.realize.realize_workspace", _realize_workspace)
    monkeypatch.setattr("agentworks.agents.realize.realize_agent", _realize_agent)

    real_delete_session = Database.delete_session

    def _marking_delete_session(self: Database, name: str) -> None:
        events.append("delete_session_row")
        real_delete_session(self, name)

    monkeypatch.setattr(Database, "delete_session", _marking_delete_session)
    monkeypatch.setattr(
        "agentworks.agents.grants.remove_from_workspace_group",
        lambda *a, **k: events.append("remove_group"),
    )

    def _delete_agent(db_: Database, config: object, *, name: str, **kwargs: object) -> None:
        events.append("delete_agent")
        db_.delete_agent(name)

    def _delete_workspace(db_: Database, config: object, *, name: str, **kwargs: object) -> None:
        events.append("delete_workspace")
        db_.delete_workspace(name)

    monkeypatch.setattr("agentworks.agents.manager.delete_agent", _delete_agent)
    monkeypatch.setattr("agentworks.workspaces.manager.delete_workspace", _delete_workspace)

    def _explode(*a: object, **k: object) -> None:
        raise RuntimeError("tmux exploded")

    monkeypatch.setattr(tmux_mod, "deploy_restricted_config", _explode)

    with pytest.raises(ExternalError, match="tmux exploded"):
        create_session(
            db,
            SimpleNamespace(  # type: ignore[arg-type]
                session=SimpleNamespace(history_limit=1),
                paths=SimpleNamespace(vm_workspaces="/srv"),
            ),
            name="s1",
            spec='{"env":{"SESSION_SPEC":"set"}}',
            new_workspace=True,
            workspace_spec='{"git_user_name":"Ada"}',
            new_agent=True,
            agent_spec='{"shell":"zsh"}',
            vm_name="vm1",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    cleanup = [e for e in events if e not in ("probe", "realize_agent")]
    assert cleanup == [
        "remove_group",
        "delete_session_row",
        "delete_agent",
        "delete_workspace",
    ], f"session slice cleans first (membership before rows), then agent, then workspace; got {events}"
    assert db.get_session("s1") is None
    assert db.instance_state.get_desired_overlay("session", "s1") is None
    assert not db.has_any_grant("s1", "s1")
    assert outcomes == []
    db.close()


def test_compound_create_reports_each_retained_overlay_once_after_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.db.instance_state import VersionedPayload
    from agentworks.instance_specs import OverlayDisposition, OverlayOutcome, persist_creation_overlay
    from agentworks.sessions.manager import create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    outcomes: list[OverlayOutcome] = []
    monkeypatch.setattr("agentworks.instance_specs.render_overlay_outcome", outcomes.append)
    monkeypatch.setattr(
        "agentworks.workspaces.manager.delete_workspace",
        lambda db_, config, *, name, **kwargs: db_.delete_workspace(name),
    )
    monkeypatch.setattr(
        "agentworks.agents.manager.delete_agent",
        lambda db_, config, *, name, **kwargs: db_.delete_agent(name),
    )

    def _realize_workspace(db_: Any, config: Any, registry: Any, **kwargs: Any) -> None:
        assert kwargs["defer_overlay_report"] is True
        db_._conn.execute(
            "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES (?, ?, '/tmp/ws', ?)",
            (kwargs["name"], kwargs["vm"].name, f"ws-{kwargs['name']}"),
        )
        db_._conn.commit()
        persist_creation_overlay(db_, "workspace", kwargs["name"], kwargs["overlay"])

    def _realize_agent(db_: Any, config: Any, registry: Any, **kwargs: Any) -> None:
        assert kwargs["defer_overlay_report"] is True
        db_.insert_agent(kwargs["name"], kwargs["vm"].name, f"agt-{kwargs['name']}")
        persist_creation_overlay(db_, "agent", kwargs["name"], kwargs["overlay"])

    monkeypatch.setattr("agentworks.workspaces.realize.realize_workspace", _realize_workspace)
    monkeypatch.setattr("agentworks.agents.realize.realize_agent", _realize_agent)

    create_session(
        db,
        SimpleNamespace(
            session=SimpleNamespace(history_limit=1),
            paths=SimpleNamespace(vm_workspaces="/srv"),
        ),  # type: ignore[arg-type]
        name="s1",
        spec='{"env":{"SESSION_SPEC":"set"}}',
        new_workspace=True,
        workspace_spec='{"git_user_name":"Ada"}',
        new_agent=True,
        agent_spec='{"shell":"zsh"}',
        vm_name="vm1",
        interaction=TtyInteractionPolicy.REFUSE,
    )

    assert [(outcome.disposition, outcome.fields) for outcome in outcomes] == [
        (OverlayDisposition.SET, ("git_user_name",)),
        (OverlayDisposition.SET, ("shell",)),
        (OverlayDisposition.SET, ("env",)),
    ]
    stored = db.instance_state.get_desired_overlay("session", "s1")
    assert stored is not None
    assert stored.payload == VersionedPayload(1, {"env": {"SESSION_SPEC": {"value": "set"}}})
    assert not any(event.startswith("write:") for event in events)
    db.close()


@pytest.mark.parametrize("owner_kind", ["workspace", "agent"])
def test_compound_child_post_commit_failure_unwinds_owner_and_overlay_without_outcome(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    owner_kind: str,
) -> None:
    from agentworks.instance_specs import OverlayOutcome, persist_creation_overlay
    from agentworks.sessions.manager import create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    outcomes: list[OverlayOutcome] = []
    monkeypatch.setattr("agentworks.instance_specs.render_overlay_outcome", outcomes.append)
    monkeypatch.setattr(
        "agentworks.workspaces.manager.delete_workspace",
        lambda db_, config, *, name, **kwargs: db_.delete_workspace(name),
    )
    monkeypatch.setattr(
        "agentworks.agents.manager.delete_agent",
        lambda db_, config, *, name, **kwargs: db_.delete_agent(name),
    )

    if owner_kind == "workspace":

        def _fail_workspace(db_: Any, config: Any, registry: Any, **kwargs: Any) -> None:
            db_._conn.execute(
                "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES (?, ?, '/tmp/ws', ?)",
                (kwargs["name"], kwargs["vm"].name, f"ws-{kwargs['name']}"),
            )
            db_._conn.commit()
            persist_creation_overlay(db_, "workspace", kwargs["name"], kwargs["overlay"])
            raise RuntimeError("post-commit failure")

        monkeypatch.setattr("agentworks.workspaces.realize.realize_workspace", _fail_workspace)
        create_kwargs = {
            "new_workspace": True,
            "workspace_spec": '{"git_user_name":"Ada"}',
            "admin": True,
        }
    else:

        def _fail_agent(db_: Any, config: Any, registry: Any, **kwargs: Any) -> None:
            db_.insert_agent(kwargs["name"], kwargs["vm"].name, f"agt-{kwargs['name']}")
            persist_creation_overlay(db_, "agent", kwargs["name"], kwargs["overlay"])
            raise RuntimeError("post-commit failure")

        monkeypatch.setattr("agentworks.agents.realize.realize_agent", _fail_agent)
        create_kwargs = {
            "workspace": "ws1",
            "new_agent": True,
            "agent_spec": '{"shell":"zsh"}',
        }

    with pytest.raises(ExternalError, match="post-commit failure"):
        create_session(
            db,
            SimpleNamespace(
                session=SimpleNamespace(history_limit=1),
                paths=SimpleNamespace(vm_workspaces="/srv"),
            ),  # type: ignore[arg-type]
            name="s1",
            vm_name="vm1",
            interaction=TtyInteractionPolicy.REFUSE,
            **create_kwargs,  # type: ignore[arg-type]
        )

    assert {"workspace": db.get_workspace, "agent": db.get_agent}[owner_kind]("s1") is None
    assert db.instance_state.get_desired_overlay(owner_kind, "s1") is None  # type: ignore[arg-type]
    assert outcomes == []
    db.close()


# -- the operation scope reaches the harness integration ---------------------


@pytest.mark.parametrize("name", ["", '""'])
def test_service_create_rejects_empty_session_identity_as_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    from agentworks.sessions.manager import create_session

    db = _create_stubs(tmp_path, monkeypatch, [])

    with pytest.raises(ValidationError):
        create_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
            name=name,
            workspace="ws1",
            admin=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert db.list_sessions() == []
    db.close()


def test_service_create_rejects_orphan_session_state_before_prompts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.db import VersionedPayload
    from agentworks.sessions.manager import create_session

    db = _create_stubs(tmp_path, monkeypatch, [])
    db.instance_state.put_desired_overlay("session", "orphan", VersionedPayload(1, {"env": {}}))
    monkeypatch.setattr(
        "agentworks.sessions.manager._prompt_workspace_choice",
        lambda *args, **kwargs: pytest.fail("workspace prompt ran before orphan-state refusal"),
    )
    monkeypatch.setattr(
        "agentworks.sessions.manager._prompt_mode_choice",
        lambda *args, **kwargs: pytest.fail("mode prompt ran before orphan-state refusal"),
    )

    with pytest.raises(StateError):
        create_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
            name="orphan",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert db.list_sessions() == []
    db.close()


def test_service_create_rejects_known_orphan_workspace_before_mode_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.db import VersionedPayload
    from agentworks.sessions.manager import create_session

    db = _create_stubs(tmp_path, monkeypatch, [])
    db.instance_state.put_desired_overlay("workspace", "orphan-ws", VersionedPayload(1, {}))
    monkeypatch.setattr(
        "agentworks.sessions.manager._prompt_mode_choice",
        lambda *args, **kwargs: pytest.fail("mode prompt ran before workspace orphan-state refusal"),
    )

    with pytest.raises(StateError):
        create_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
            name="s1",
            new_workspace=True,
            workspace_name="orphan-ws",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert db.list_sessions() == []
    db.close()


def test_service_create_rejects_flag_new_orphan_agent_before_workspace_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.db import VersionedPayload
    from agentworks.sessions.manager import create_session

    db = _create_stubs(tmp_path, monkeypatch, [])
    db.instance_state.put_desired_overlay("agent", "orphan-agent", VersionedPayload(1, {}))
    monkeypatch.setattr(
        "agentworks.sessions.manager._prompt_workspace_choice",
        lambda *args, **kwargs: pytest.fail("workspace prompt ran before agent orphan-state refusal"),
    )

    with pytest.raises(StateError):
        create_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
            name="s1",
            new_agent=True,
            agent_name="orphan-agent",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert db.list_sessions() == []
    db.close()


def test_service_create_rejects_prompt_created_orphan_agent_before_vm_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.db import VersionedPayload
    from agentworks.sessions.manager import create_session

    db = _create_stubs(tmp_path, monkeypatch, [])
    db.instance_state.put_desired_overlay("agent", "s1", VersionedPayload(1, {}))
    monkeypatch.setattr(
        "agentworks.sessions.manager._prompt_mode_choice",
        lambda *args, **kwargs: (None, True, False),
    )
    monkeypatch.setattr(
        "agentworks.sessions.manager._prompt_vm",
        lambda *args, **kwargs: pytest.fail("VM prompt ran before agent orphan-state refusal"),
    )

    with pytest.raises(StateError):
        create_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
            name="s1",
            new_workspace=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert db.list_sessions() == []
    db.close()


def test_session_scope_reaches_the_harness_integration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agentworks.capabilities.base import ScopeLevel
    from agentworks.capabilities.harness_integration.base import HarnessIntegration
    from agentworks.sessions.manager import create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    db.insert_agent("a1", "vm1", "agt-a1")

    scopes: list[object] = []
    real_preflight = HarnessIntegration.preflight

    def _recording(self: HarnessIntegration, ctx: RunContext) -> None:
        scopes.append(ctx.operation_scope)
        real_preflight(self, ctx)

    monkeypatch.setattr(HarnessIntegration, "preflight", _recording)

    create_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
        name="s1",
        workspace="ws1",
        agent="a1",
        interaction=TtyInteractionPolicy.REFUSE,
    )

    (scope,) = scopes
    assert scope is not None
    assert scope.level is ScopeLevel.SESSION  # type: ignore[attr-defined]
    assert scope.session == "s1"  # type: ignore[attr-defined]
    assert scope.agent == "a1" and scope.admin is False  # type: ignore[attr-defined]
    assert scope.vm == "vm1" and scope.workspace == "ws1"  # type: ignore[attr-defined]
    db.close()


def test_create_passes_new_session_intent_to_the_harness_integration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    db.insert_agent("a1", "vm1", "agt-a1")
    intents = _record_launch_intents(monkeypatch)

    create_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
        name="s1",
        workspace="ws1",
        agent="a1",
        interaction=TtyInteractionPolicy.REFUSE,
    )

    assert intents == [HarnessLaunchIntent.CREATE]
    db.close()


# -- pane-command parity: selected fields render inside their integration -----
#
# The command reaching tmux is the integration's completed start output.
# Shell renders its selected command, and structured native extra arguments
# render before quoting. Other integration fields remain literal data.


def _template(
    monkeypatch: pytest.MonkeyPatch,
    *,
    command: str = "",
    resume_command: str | None = None,
    required_commands: list[str] | None = None,
) -> None:
    """Stub ``_resolve_template`` with a ``shell``-integration resolved
    template built from the friendly flat kwargs (the integration now owns
    the command strings; the pane command is its start output)."""
    from agentworks.sessions import manager as session_manager

    config: dict[str, object] = {"command": command}
    if resume_command is not None:
        config["resume_command"] = resume_command
    if required_commands is not None:
        config["required_commands"] = required_commands
    resolved = SimpleNamespace(
        name="claude",
        harness_integration="shell",
        harness_integration_config=config,
        features={},
        env={},
        artifacts=ArtifactsConfig(),
    )
    monkeypatch.setattr(session_manager, "_resolve_template", lambda *a, **k: resolved)


def _capture_pane_command(monkeypatch: pytest.MonkeyPatch, captured: dict[str, str]) -> None:
    from agentworks.sessions import tmux as tmux_mod

    def _capture(name: str, ws_path: str, command: str, linux_user: str, **kwargs: object) -> tuple[str, int]:
        captured["command"] = command
        before_spawn = kwargs["before_spawn"]
        assert callable(before_spawn)
        before_spawn()
        monkeypatch.setattr("agentworks.sessions.manager.check_session_status", lambda *a, **k: SessionStatus.RUNNING)
        if kwargs["is_admin"]:
            return (tmux_mod.admin_socket_path(str(kwargs["admin_username"]), name), 4243)
        return (tmux_mod.agent_socket_path(linux_user, name), 4243)

    monkeypatch.setattr(tmux_mod, "create_session", _capture)


def test_create_pane_command_is_the_harness_integration_output_substituted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Create consumes the shell integration's rendered command directly."""
    from agentworks.sessions.manager import create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    db.insert_agent("a1", "vm1", "agt-a1")
    _template(monkeypatch, command="claude ${agw:session_name} in ${agw:workspace_name}")
    captured: dict[str, str] = {}
    _capture_pane_command(monkeypatch, captured)

    create_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
        name="s1",
        workspace="ws1",
        agent="a1",
        interaction=TtyInteractionPolicy.REFUSE,
    )

    assert captured["command"] == "claude s1 in ws1"
    session = db.get_session("s1")
    assert session is not None and session.last_started_at is not None
    db.close()


def test_restart_pane_command_uses_resume_command_and_session_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """restart: the pane command is the integration's start() output (the
    template's ``resume_command``, preferred over ``command``) with
    ``workspace_name`` sourced from the SESSION ROW, matching the interim
    path's resume-command substitution."""
    from agentworks.sessions.manager import restart_session

    db, _events = _restart_fixture(tmp_path, monkeypatch)
    _template(
        monkeypatch,
        command="claude",
        resume_command="resume ${agw:session_name} ${agw:workspace_name}",
    )
    captured: dict[str, str] = {}
    _capture_pane_command(monkeypatch, captured)

    restart_session(
        db,
        SimpleNamespace(session=SimpleNamespace(history_limit=1)),
        name="s1",
        yes=True,
        interaction=TtyInteractionPolicy.REFUSE,
    )  # type: ignore[arg-type]

    assert captured["command"] == "resume s1 ws1"
    db.close()


# -- gate-prompt parity: the walk-away invariant, per command ----------------
#
# Mirrors the VM activation-gate parity proof for the session
# commands: on a STOPPED proxmox VM the gate resolves its API token
# just-in-time (first backend pass), SEEDS the boundary resolver so
# the token never resolves or prompts again, and every remaining
# resolution happens in the command's own recorded passes, all before
# the walk-away point; nothing resolves after them. Real config,
# registry, resolver, and backend loop (env-var backend); the platform
# backend ops, the reachability probe, and the accesses are the
# fakes.

SESSION_ENV_MANIFESTS = [
    ManifestDoc(
        "session-template",
        "default",
        {"harness_integration": {"name": "shell"}, "env": {"API_KEY": {"secret": "api-key"}}},
    ),
    ManifestDoc("secret", "api-key", description="session runtime input"),
]


@pytest.fixture
def make_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """This suite's ``make_config`` delta from the shared fixture: the
    session env secret in the operator env, the session-template
    section baked in, and the module-wide autouse stubs un-stubbed."""
    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "pve-token")
    monkeypatch.setenv("AW_SECRET_API_KEY", "shhh")
    from agentworks.db import VMStatus
    from agentworks.plugins.proxmox.platform import ProxmoxPlatform

    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *a: VMStatus.RUNNING)
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *a, **k: None)

    # The module-wide autouse fixture stubs build_registry and
    # resolve_for_command for the SimpleNamespace-config tests; these
    # tests run the real ones.
    monkeypatch.setattr("agentworks.bootstrap.build_registry", _real_build_registry)
    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", _real_load_request_registry)
    monkeypatch.setattr(
        "agentworks.secrets.orchestration.resolve_for_command",
        _real_resolve_for_command,
    )
    monkeypatch.setattr("agentworks.secrets.resolve_for_command", _real_resolve_for_command)

    def _make():  # noqa: ANN202
        return write_operator_config(tmp_path, PLUGINS_ENABLED, manifests=[proxmox_site(), *SESSION_ENV_MANIFESTS])

    return _make


def _seed_stopped_proxmox_vm(db: Database) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) "
        "VALUES ('ws1', 'box', '/home/me/ws1', 'ws-ws1')"
    )
    db._conn.commit()


def _stop_the_vm(monkeypatch: pytest.MonkeyPatch, events: list[str]) -> None:
    """The VM observes as stopped: the fast path fails, the gate's
    status/start ops run (needing the API token pre-boundary), and the
    wait for SSH is a recorded no-op."""
    from agentworks.db import VMStatus
    from agentworks.plugins.proxmox.platform import ProxmoxPlatform
    from agentworks.vms import manager as vm_manager

    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: False)
    state = [VMStatus.STOPPED]
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda self, row, ctx: events.append("status") or state[0])

    def start(self, row, ctx):
        events.append("start")
        state[0] = VMStatus.RUNNING

    monkeypatch.setattr(ProxmoxPlatform, "start", start)
    monkeypatch.setattr(vm_manager, "_await_tailnet", lambda *a, **k: events.append("tailscale"))


def _patch_session_ops(monkeypatch: pytest.MonkeyPatch, events: list[str], captured_env: dict[str, str]) -> None:
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions import tmux as tmux_mod

    _route_guests(monkeypatch, _Target(events), _Target(events))
    monkeypatch.setattr(tmux_mod, "deploy_restricted_config", lambda *a, **k: None)
    monkeypatch.setattr(tmux_mod, "finalize_session_start", lambda *a, **k: None)

    def _capture_create(*a: object, env: dict[str, str] | None = None, **k: object):  # noqa: ANN202
        before_spawn = k["before_spawn"]
        assert callable(before_spawn)
        before_spawn()
        events.append("tmux_create")
        monkeypatch.setattr(session_manager, "check_session_status", lambda *a, **k: SessionStatus.RUNNING)
        captured_env.update(env or {})
        return (tmux_mod.admin_socket_path(str(k["admin_username"]), str(a[0])), 4243)

    monkeypatch.setattr(tmux_mod, "create_session", _capture_create)
    monkeypatch.setattr(
        tmux_mod,
        "capture_tmux_server_fingerprint",
        lambda **kwargs: FingerprintProbe(
            ProbeStatus.PRESENT,
            TmuxServerFingerprint(pid=4243, boot_id=BOOT_ID, start_ticks=1),
        ),
    )
    monkeypatch.setattr(session_manager, "_get_boot_id", lambda *a, **k: BOOT_ID)


def test_create_stopped_vm_gate_resolves_once_and_seeds_the_boundary(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """session create on a stopped VM: the gate's just-in-time token
    resolve is the first backend pass, the boundary pass covers only
    the remainder (the seeded token is excluded), no name resolves
    twice, and nothing resolves after the boundary (a post-boundary
    read would be a third pass). The resolved env value reaches the
    session's composed env, proving the one boundary fed the ops."""
    from agentworks.sessions.manager import create_session

    config = make_config()
    _seed_stopped_proxmox_vm(db)
    events: list[str] = []
    captured_env: dict[str, str] = {}
    _stop_the_vm(monkeypatch, events)
    _patch_session_ops(monkeypatch, events, captured_env)

    create_session(db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE)

    # Exactly two backend passes: the gate's (API token, pre-boundary),
    # then the boundary's (the env-chain remainder). Nothing twice,
    # nothing after.
    assert resolve_counter == [["proxmox-token"], ["api-key"]]
    assert events.index("status") < events.index("start") < events.index("tailscale") < events.index("tmux_create")
    assert captured_env["API_KEY"] == "shhh"  # boundary values reached compose
    assert db.get_session("s1") is not None


def test_create_hands_a_multiline_environment_secret_to_the_session_intact(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import create_session
    from agentworks.vms import manager as vm_manager

    config = make_config()
    environment_value = "session-create-value\r\nsecond 100%\r\n"
    monkeypatch.setenv("AW_SECRET_API_KEY", environment_value)
    _seed_stopped_proxmox_vm(db)
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    events: list[str] = []
    captured_env: dict[str, str] = {}
    _patch_session_ops(monkeypatch, events, captured_env)

    create_session(db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE)

    assert "tmux_create" in events
    assert captured_env["API_KEY"] == environment_value
    assert db.get_session("s1") is not None


def test_create_refuses_a_nul_plaintext_before_resolving_writing_or_sending_anything(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No exec'd environment can hold a NUL, so the value is refused while the command validates."""
    from agentworks.sessions.manager import create_session
    from agentworks.vms import manager as vm_manager

    make_config()
    template = ManifestDoc(
        "session-template",
        "default",
        {
            "harness_integration": {"name": "shell"},
            "env": {"API_KEY": {"secret": "api-key"}, "NOTE": "before\0after"},
        },
    )
    config = write_operator_config(
        tmp_path, PLUGINS_ENABLED, manifests=[proxmox_site(), template, SESSION_ENV_MANIFESTS[1]]
    )
    _seed_stopped_proxmox_vm(db)
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    events: list[str] = []
    captured_env: dict[str, str] = {}
    _patch_session_ops(monkeypatch, events, captured_env)
    guests = _route_guests(monkeypatch, _Target(events), _Target(events))
    monkeypatch.setattr(
        "agentworks.secrets.resolve.resolve_batch", lambda *a, **k: pytest.fail("a refused value reached resolution")
    )

    with pytest.raises(ValidationError):
        create_session(db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE)

    assert guests.calls == []
    assert events == []
    assert captured_env == {}
    assert db.get_session("s1") is None


def test_create_new_agent_on_disabled_plugin_recipe_refuses_before_any_work(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Phase 7 BLOCKING 2, end-to-end on a live registry: ``session create
    --new-agent`` with an ephemeral agent-template whose recipe is a disabled
    plugin's is refused at the build phase (the gate added beside the harness integration
    gate in ``_build_session_graph``), before any transport or session-row
    write. Proves the newly-added ``--new-agent`` gate fires live, not just that
    the call site references it textually (the drift guard's job)."""
    from agentworks.plugins import Plugin
    from agentworks.sessions.manager import create_session

    config = make_config()
    _seed_stopped_proxmox_vm(db)
    from agentworks.plugins import SYSTEM_PLUGINS

    plugin = Plugin(
        name="decl-plugin",
        description="a manifest-parity fixture",
        manifests="tests.plugins._manifest_declarable_fixture",
    )
    # Merge alongside the real shipped plugins (proxmox, which the shared config
    # enables and this suite's VM runs on) rather than replacing them: replacing
    # would drop proxmox's row and fail the enabled-name check. decl-plugin ships
    # present-but-disabled, so its bundled recipe refuses with the enable hint.
    monkeypatch.setattr("agentworks.plugins.SYSTEM_PLUGINS", {**SYSTEM_PLUGINS, plugin.name: plugin})
    events: list[str] = []
    captured_env: dict[str, str] = {}
    _patch_session_ops(monkeypatch, events, captured_env)  # the accesses must never be reached

    with pytest.raises(StateError) as caught:
        create_session(
            db,
            config,
            name="s1",
            workspace="ws1",
            new_agent=True,
            agent_template="fixture-agent-tmpl",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert (caught.value.entity_kind, caught.value.entity_name) == ("agent-template", "fixture-agent-tmpl")
    assert db.get_session("s1") is None  # refused before any session-row write
    assert "tmux_create" not in events  # refused before any transport work


@pytest.mark.parametrize(
    ("overlay_args", "expected_identity"),
    [
        (
            {"workspace": "ws1", "admin": True, "spec": '{"harness_integration": {"name": "codex"}}'},
            ("harness-integration", "codex"),
        ),
        (
            {
                "workspace": "ws1",
                "new_agent": True,
                "agent_name": "fresh-agent",
                "agent_spec": '{"user_install_commands":["fixture-user-cmd"]}',
            },
            ("user-install-command", "fixture-user-cmd"),
        ),
    ],
    ids=("session", "compound-agent"),
)
def test_create_overlay_only_disabled_reference_refuses_all_pending_paths(
    db: Database,
    make_config,
    monkeypatch: pytest.MonkeyPatch,
    overlay_args: dict[str, object],
    expected_identity: tuple[str, str],
) -> None:
    from agentworks.plugins import SYSTEM_PLUGINS, Plugin
    from agentworks.sessions.manager import create_session

    config = make_config()
    _seed_stopped_proxmox_vm(db)
    plugin = Plugin(
        name="decl-plugin",
        description="a manifest-parity fixture",
        manifests="tests.plugins._manifest_declarable_fixture",
    )
    monkeypatch.setattr("agentworks.plugins.SYSTEM_PLUGINS", {**SYSTEM_PLUGINS, plugin.name: plugin})

    with pytest.raises(StateError) as caught:
        create_session(
            db,
            config,
            name="s1",
            interaction=TtyInteractionPolicy.REFUSE,
            **overlay_args,
        )

    assert (caught.value.entity_kind, caught.value.entity_name) == expected_identity
    assert db.get_session("s1") is None
    assert db.get_agent("fresh-agent") is None


@pytest.mark.parametrize(
    ("create_args", "expected_kind"),
    [
        ({"workspace": "ws1", "admin": True, "template_name": ""}, "session-template"),
        (
            {
                "new_workspace": True,
                "workspace_name": "fresh-work",
                "workspace_template": "",
                "admin": True,
                "vm_name": "box",
            },
            "workspace-template",
        ),
        (
            {
                "workspace": "ws1",
                "new_agent": True,
                "agent_name": "fresh-agent",
                "agent_template": "",
            },
            "agent-template",
        ),
    ],
    ids=("session", "workspace", "agent"),
)
def test_create_rejects_empty_pending_template_selectors(
    db: Database,
    make_config,
    create_args: dict[str, object],
    expected_kind: str,
) -> None:
    from agentworks.sessions.manager import create_session

    config = make_config()
    _seed_stopped_proxmox_vm(db)

    with pytest.raises(NotFoundError) as caught:
        create_session(
            db,
            config,
            name="s1",
            interaction=TtyInteractionPolicy.REFUSE,
            **create_args,
        )

    assert (caught.value.entity_kind, caught.value.entity_name) == (expected_kind, "")
    assert db.get_session("s1") is None
    assert db.get_workspace("fresh-work") is None
    assert db.get_agent("fresh-agent") is None


def test_restart_stopped_vm_gate_seeds_and_env_pass_is_the_only_other(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """session restart on a stopped VM: the gate's just-in-time token
    resolve seeds the boundary, whose own pass then covers NOTHING (the
    graph union is exactly the seeded site secret, so no second backend
    pass runs at the boundary); the recorded post-confirm env-chain
    resolve is the only other pass, and nothing resolves after it."""
    from agentworks.db import SessionStatus
    from agentworks.instance_specs import parse_instance_spec
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions.manager import restart_session

    config = make_config()
    _seed_stopped_proxmox_vm(db)
    db.insert_session("s1", "ws1", "default", SessionMode.ADMIN)
    overlay = parse_instance_spec("session", '{"env":{"RESUME_SPEC":"set"}}')
    db.instance_state.put_desired_overlay("session", "s1", overlay.payload)
    db.update_session_runtime(
        "s1",
        socket_path="/run/agentworks/admin-tmux-sockets/agentworks/s1.sock",
        pid=4242,
        boot_id=BOOT_ID,
        tmux_server_start_ticks=77,
    )
    events: list[str] = []
    captured_env: dict[str, str] = {}
    _stop_the_vm(monkeypatch, events)
    _patch_session_ops(monkeypatch, events, captured_env)
    monkeypatch.setattr(session_manager, "_ensure_pid", lambda session, **k: session)
    monkeypatch.setattr(session_manager, "check_session_status", lambda *a, **k: SessionStatus.STOPPED)

    restart_session(db, config, name="s1", interaction=TtyInteractionPolicy.REFUSE)

    # Two backend passes total: the gate's token resolve, then the
    # env chain's post-confirm pass. The boundary itself contributed no
    # pass (its union was fully seeded), no name resolves twice, and
    # nothing resolves after the env pass.
    assert resolve_counter == [["proxmox-token"], ["api-key"]]
    assert events.index("status") < events.index("start") < events.index("tailscale") < events.index("tmux_create")
    assert captured_env["API_KEY"] == "shhh"
    assert captured_env["RESUME_SPEC"] == "set"
    assert "tmux_create" in events  # the command completed


def test_restart_validates_stored_overlay_references_before_lifecycle_work(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.errors import ConfigError
    from agentworks.instance_specs import parse_instance_spec
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions.manager import restart_session

    config = make_config()
    _seed_stopped_proxmox_vm(db)
    db.insert_session("s1", "ws1", "default", SessionMode.ADMIN)
    overlay = parse_instance_spec("session", '{"harness_integration": {"name": "missing"}}')
    db.instance_state.put_desired_overlay("session", "s1", overlay.payload)
    db.update_session_runtime(
        "s1",
        socket_path="/run/agentworks/admin-tmux-sockets/agentworks/s1.sock",
        pid=4242,
        boot_id=BOOT_ID,
        tmux_server_start_ticks=77,
    )
    events: list[str] = []
    captured_env: dict[str, str] = {}
    _stop_the_vm(monkeypatch, events)
    _patch_session_ops(monkeypatch, events, captured_env)
    monkeypatch.setattr(session_manager, "_ensure_pid", lambda session, **k: session)
    monkeypatch.setattr(session_manager, "check_session_status", lambda *a, **k: SessionStatus.STOPPED)

    with pytest.raises(ConfigError):
        restart_session(db, config, name="s1", interaction=TtyInteractionPolicy.REFUSE)

    assert events == []
    assert captured_env == {}


def test_restart_hands_a_multiline_environment_secret_to_the_new_runtime_intact(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions.manager import restart_session
    from agentworks.vms import manager as vm_manager

    config = make_config()
    environment_value = "session-restart-value\nsecond\n"
    monkeypatch.setenv("AW_SECRET_API_KEY", environment_value)
    _seed_stopped_proxmox_vm(db)
    db.insert_session(
        "s1", "ws1", "default", SessionMode.ADMIN, socket_path="/run/agentworks/admin-tmux-sockets/agentworks/s1.sock"
    )
    db.update_session_runtime(
        "s1",
        socket_path="/run/agentworks/admin-tmux-sockets/agentworks/s1.sock",
        pid=4242,
        boot_id=BOOT_ID,
        tmux_server_start_ticks=77,
    )
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    events: list[str] = []
    captured_env: dict[str, str] = {}
    _patch_session_ops(monkeypatch, events, captured_env)
    monkeypatch.setattr(session_manager, "_ensure_pid", lambda session, **kwargs: session)
    monkeypatch.setattr(session_manager, "check_session_status", lambda *args, **kwargs: SessionStatus.RUNNING)
    monkeypatch.setattr(
        session_manager,
        "observe_session_statuses",
        lambda sessions, **kwargs: {session.name: SessionStatus.RUNNING for session in sessions},
    )
    monkeypatch.setattr(
        "agentworks.sessions.manager._teardown_session",
        lambda *args, **kwargs: events.append("kill"),
    )

    restart_session(
        db,
        config,
        name="s1",
        yes=True,
        interaction=TtyInteractionPolicy.REFUSE,
    )

    assert events.index("kill") < events.index("tmux_create")
    assert captured_env["API_KEY"] == environment_value


def test_invalid_selected_shell_command_preserves_running_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.sessions.manager import restart_session

    db, events = _restart_fixture(tmp_path, monkeypatch)
    _template(monkeypatch, resume_command="tool ${agw:unknown}")
    before = db.get_session("s1")
    with pytest.raises(AgentworksError):
        restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )
    assert db.get_session("s1") == before
    assert "resolve" not in events
    assert "resolve_env" not in events
    assert "kill" not in events
    assert "tmux_create" not in events
    db.close()


def test_invalid_env_reference_refuses_before_secret_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.env import EnvEntry
    from agentworks.sessions import manager

    db, events = _restart_fixture(tmp_path, monkeypatch)
    _template(monkeypatch, command="tool")
    template = manager._resolve_template(None, None)
    template.env = {"CONFIG": EnvEntry("${agw:unknown}")}
    from agentworks.sessions.manager._env import _session_secret_target

    monkeypatch.setattr(manager, "_session_secret_target", _session_secret_target)
    before = db.get_session("s1")
    with pytest.raises(AgentworksError):
        manager.restart_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),
            name="s1",
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )
    assert db.get_session("s1") == before
    assert "resolve" not in events
    assert "resolve_env" not in events
    assert "kill" not in events
    assert "tmux_create" not in events
    db.close()


@pytest.mark.parametrize("entry", ["${agw:agent_name}", {"secret": "ignored-collision"}])
def test_admin_session_create_discards_managed_identity_before_preparation(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    entry: str | dict[str, str],
) -> None:
    import json

    from agentworks.instance_specs import parse_instance_spec
    from agentworks.sessions.manager import create_session

    config = make_config()
    _seed_stopped_proxmox_vm(db)
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    overlay = parse_instance_spec("vm", json.dumps({"env": {"AGENTWORKS_SESSION_KIND": entry}}))
    db.instance_state.put_desired_overlay("vm", "box", overlay.payload)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    events: list[str] = []
    captured_env: dict[str, str] = {}
    _patch_session_ops(monkeypatch, events, captured_env)

    create_session(db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_session("s1") is not None
    assert captured_env["AGENTWORKS_SESSION_KIND"] == "admin"
    assert all("ignored-collision" not in batch for batch in resolve_counter)
    assert "tmux_create" in events


def test_bad_selected_create_command_refuses_before_resolve_or_ephemeral_creation(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.sessions.manager import create_session

    config = make_config()
    _seed_stopped_proxmox_vm(db)
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    events: list[str] = []
    captured_env: dict[str, str] = {}
    _patch_session_ops(monkeypatch, events, captured_env)
    with pytest.raises(ValidationError):
        create_session(
            db,
            config,
            name="s1",
            spec='{"harness_integration": {"name": "shell", "command": "tool ${agw:unknown}"}}',
            new_workspace=True,
            workspace_name="fresh-ws",
            new_agent=True,
            agent_name="fresh-agent",
            vm_name="box",
            interaction=TtyInteractionPolicy.REFUSE,
        )
    assert resolve_counter == []
    assert db.get_session("s1") is None
    assert db.get_agent("fresh-agent") is None
    assert db.get_workspace("fresh-ws") is None
    assert events == []
    assert captured_env == {}


def test_create_command_preflight_uses_planned_identity_and_workspace_before_rows_exist(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks import interpolation_fields
    from agentworks.interpolation import render_template
    from agentworks.secrets.resolver import Resolver
    from agentworks.sessions.manager import create_session
    from agentworks.workspaces.backends.vm import default_workspace_path

    class BeforeMutation(Exception):
        pass

    config = make_config()
    _seed_stopped_proxmox_vm(db)
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    events: list[str] = []
    _patch_session_ops(monkeypatch, events, {})
    rendered: list[str] = []
    original_render = render_template

    def record_render(
        text: str,
        values: dict[str, str],
        *,
        field: str,
        legacy_placeholders: Mapping[str, str] | None = None,
    ) -> str:
        result = original_render(text, values, field=field, legacy_placeholders=legacy_placeholders)
        rendered.append(result)
        return result

    def stop_before_mutation(self: Resolver) -> None:
        raise BeforeMutation

    monkeypatch.setattr(interpolation_fields, "render_template", record_render)
    monkeypatch.setattr(Resolver, "resolve", stop_before_mutation)
    with pytest.raises(BeforeMutation):
        create_session(
            db,
            config,
            name="s1",
            spec=(
                '{"harness_integration": {"name": "shell", "command": '
                '"${agw:user_name}|${agw:user_home_dir}|${agw:agent_name}|'
                '${agw:workspace_name}|${agw:workspace_dir}|${agw:session_name}"}}'
            ),
            new_workspace=True,
            workspace_name="fresh-ws",
            new_agent=True,
            agent_name="fresh-agent",
            vm_name="box",
            interaction=TtyInteractionPolicy.REFUSE,
        )
    assert rendered == [
        f"agt-fresh-agent|/home/agt-fresh-agent|fresh-agent|fresh-ws|{default_workspace_path(config, 'fresh-ws')}|s1"
    ]
    assert db.get_session("s1") is None
    assert db.get_agent("fresh-agent") is None
    assert db.get_workspace("fresh-ws") is None
    assert events == []


def test_create_resolves_unlocked_then_refuses_an_agent_changed_before_the_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The gate and the boundary resolve run with nothing locked; an agent
    replaced in between is not the one the plan read, so nothing is created."""
    from agentworks.errors import StateConflictError
    from agentworks.native_locks import native_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.sessions.manager import _create, create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    db.insert_agent("a1", "vm1", "agt-a1")
    resolve = _create._preflight_and_resolve
    unlocked: list[bool] = []

    def resolve_then_replace_the_agent(*args: Any, **kwargs: Any) -> dict[str, str]:
        with native_locks(db.path, vm_exclusive("vm1")):
            unlocked.append(True)
        values = resolve(*args, **kwargs)
        db.delete_agent("a1")
        db.insert_agent("a1", "vm1", "agt-a1-other")
        return values

    monkeypatch.setattr(_create, "_preflight_and_resolve", resolve_then_replace_the_agent)

    with pytest.raises(StateConflictError):
        create_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
            name="s1",
            workspace="ws1",
            agent="a1",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert unlocked == [True]
    assert db.get_session("s1") is None
    assert not any("new-session" in event for event in events)
    db.close()


@pytest.mark.parametrize("new_workspace", [True, False])
def test_create_checks_vm_usability_after_preflight_when_creating_a_workspace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    new_workspace: bool,
) -> None:
    from agentworks.native_locks import native_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.sessions.manager import _create, create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    db.insert_agent("a1", "vm1", "agt-a1")
    resolve = _create._preflight_and_resolve

    def resolve_then_change_status(*args: Any, **kwargs: Any) -> dict[str, str]:
        values = resolve(*args, **kwargs)
        with native_locks(db.path, vm_exclusive("vm1")):
            db.update_vm_init_status("vm1", InitStatus.IN_PROGRESS)
        return values

    monkeypatch.setattr(_create, "_preflight_and_resolve", resolve_then_change_status)
    monkeypatch.setattr(
        "agentworks.workspaces.realize.realize_workspace",
        lambda *args, **kwargs: pytest.fail("realized a workspace on an unusable VM"),
    )
    config = SimpleNamespace(
        session=SimpleNamespace(history_limit=1),
        paths=SimpleNamespace(vm_workspaces="/srv", vscode_workspaces=tmp_path / "vscode"),
    )

    outcome = pytest.raises(StateError) if new_workspace else nullcontext()
    with outcome as refusal:
        create_session(
            db,
            config,  # type: ignore[arg-type]
            name="s1",
            workspace=None if new_workspace else "ws1",
            new_workspace=new_workspace,
            workspace_name="fresh-ws" if new_workspace else None,
            agent="a1",
            vm_name="vm1" if new_workspace else None,
            interaction=TtyInteractionPolicy.REFUSE,
        )

    if refusal is not None:
        assert refusal.type is StateError
        assert (refusal.value.entity_kind, refusal.value.entity_name) == ("vm", "vm1")
    assert ("tmux_create" in events) is not new_workspace
    assert (db.get_session("s1") is None) is new_workspace
    assert db.get_workspace("fresh-ws") is None
    db.close()


def test_a_failed_compound_create_unwinds_through_the_real_deletes_beside_unrelated_holders(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The unwind's nested workspace and agent deletes reuse the create's set: unrelated holders on the VM
    (another workspace, its session and another agent) refuse none of them."""
    from agentworks.native_locks import LockRequest, account_entity, native_locks, session_entity, workspace_entity
    from agentworks.sessions import tmux as tmux_mod
    from agentworks.sessions.manager import create_session
    from tests.vm_access_support import account_processes_stopped

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    guest = _Target(events)
    _route_guests(
        monkeypatch,
        _Target(events),
        guest,
    ).answer = lambda call: account_processes_stopped(call) or guest.answer(call)

    def _realize_workspace(db_: Any, config: Any, registry: Any, **kwargs: Any) -> None:
        # At the path the create planned and locked.
        db_._conn.execute(
            "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES (?, ?, ?, ?)",
            (kwargs["name"], kwargs["vm"].name, f"/srv/{kwargs['name']}", f"ws-{kwargs['name']}"),
        )
        db_._conn.commit()

    def _realize_agent(db_: Any, config: Any, registry: Any, **kwargs: Any) -> None:
        db_.insert_agent(kwargs["name"], kwargs["vm"].name, f"agt-{kwargs['name']}")

    monkeypatch.setattr("agentworks.workspaces.realize.realize_workspace", _realize_workspace)
    monkeypatch.setattr("agentworks.agents.realize.realize_agent", _realize_agent)
    monkeypatch.setattr("agentworks.agents.grants.remove_from_workspace_group", lambda *a, **k: None)

    def _explode(*a: object, **k: object) -> None:
        raise RuntimeError("tmux exploded")

    monkeypatch.setattr(tmux_mod, "deploy_restricted_config", _explode)
    elsewhere = workspace_entity("vm1", "ws1")
    bystander = account_entity("vm1", "agt-bystander")
    unrelated = LockRequest(
        exclusive=(elsewhere, bystander, session_entity("busy", workspace=elsewhere, account=bystander))
    )

    with native_locks(db.path, unrelated), pytest.raises(ExternalError, match="tmux exploded"):
        create_session(
            db,
            SimpleNamespace(  # type: ignore[arg-type]
                session=SimpleNamespace(history_limit=1),
                paths=SimpleNamespace(vm_workspaces="/srv", vscode_workspaces=tmp_path / "vscode"),
            ),
            name="s1",
            new_workspace=True,
            new_agent=True,
            vm_name="vm1",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert db.get_session("s1") is None
    assert db.get_agent("s1") is None
    assert db.get_workspace("s1") is None
    db.close()


def test_create_refuses_a_rebinding_that_needs_a_secret_its_resolve_never_asked_for(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An ``agent reinit --update-template`` committed after the resolve binds an env
    that references a new secret; the create refuses before it touches the guest."""
    from agentworks.env.entry import EnvEntry
    from agentworks.errors import StateConflictError
    from agentworks.secrets import SecretTarget
    from agentworks.sessions import manager as session_manager
    from agentworks.sessions.manager import _create, create_session

    events: list[str] = []
    db = _create_stubs(tmp_path, monkeypatch, events)
    db.insert_agent("a1", "vm1", "agt-a1")

    def target(*args: Any, existing_agent: Any = None, **kwargs: Any) -> SecretTarget:
        """The agent's env chain: the rebound template references a secret."""
        rebound = existing_agent is not None and existing_agent.template == "secretive"
        env = {"TOKEN": EnvEntry.model_validate({"secret": "new-token"})} if rebound else {}
        return authored_target(vm={}, agent=env)

    monkeypatch.setattr(session_manager, "_session_secret_target_pre_create", target)
    resolve = _create._preflight_and_resolve

    def resolve_then_rebind(*args: Any, **kwargs: Any) -> dict[str, str]:
        values = resolve(*args, **kwargs)
        db.update_agent_template("a1", "secretive")
        return values

    monkeypatch.setattr(_create, "_preflight_and_resolve", resolve_then_rebind)

    with pytest.raises(StateConflictError):
        create_session(
            db,
            SimpleNamespace(session=SimpleNamespace(history_limit=1)),  # type: ignore[arg-type]
            name="s1",
            workspace="ws1",
            agent="a1",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert db.get_session("s1") is None
    # Only the read-only probes before the lock reached the guest.
    assert set(events) <= {"probe"}
    db.close()
