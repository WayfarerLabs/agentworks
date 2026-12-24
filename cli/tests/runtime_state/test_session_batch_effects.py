"""Known provider effects stay visible without authorizing more target work."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from agentworks.db import DesiredRuntimeState, VMStatus
from agentworks.errors import AgentworksError, StateError, UserAbort
from agentworks.output import Role
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.sessions import manager
from tests.conftest import ManifestDoc
from tests.runtime_state.runtime_support import REFUSE, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


@pytest.mark.parametrize("scenario", ["success", "workload", "tailscale", "hold", "readiness"])
def test_completed_vm_start_has_associated_notice_before_later_failure(
    db, make_config, runtime, monkeypatch, captured_output, scenario
):
    from agentworks.orchestration.batch import dispatch as original_dispatch
    from agentworks.vms.manager import activate_vm_runtime, observe_vm_runtime

    powers, _, events = runtime
    name = "effect-vm"
    seed_vm(db, name, target=DesiredRuntimeState.ON_DEMAND)
    powers[name] = VMStatus.STOPPED
    monkeypatch.delenv("AW_SECRET_EFFECT_MISSING_KEY", raising=False)
    seed_session(db, "work", name, template="needs-token" if scenario == "workload" else "default")
    config = make_config(
        manifests=[
            ManifestDoc(
                "session-template",
                "needs-token",
                {
                    "harness_integration": {"name": "shell"},
                    "env": {"TOKEN": {"secret": "effect-missing-key"}},
                },
            )
        ]
    )
    dispatched = []

    def dispatch(*args, **kwargs):
        dispatched.append(True)
        return original_dispatch(*args, **kwargs)

    monkeypatch.setattr("agentworks.runtime_state._session_batch.dispatch", dispatch)
    if scenario == "tailscale":
        monkeypatch.setattr(
            "agentworks.vms.manager._await_tailnet",
            lambda *a, **k: (_ for _ in ()).throw(StateError("readiness refused")),
        )
    elif scenario == "hold":
        original_hold = ProxmoxPlatform.vm_active
        calls = 0

        @contextmanager
        def hold(platform, row, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise StateError("hold refused")
            with original_hold(platform, row, **kwargs):
                yield

        monkeypatch.setattr(ProxmoxPlatform, "vm_active", hold)
    elif scenario == "readiness":
        activated = False

        def activate(context):
            nonlocal activated
            changed = activate_vm_runtime(context)
            activated = True
            return changed

        monkeypatch.setattr("agentworks.vms.manager.activate_vm_runtime", activate)
        monkeypatch.setattr(
            "agentworks.vms.manager.observe_vm_runtime",
            lambda context: VMStatus.UNKNOWN if activated else observe_vm_runtime(context),
        )
    if scenario == "success":
        manager.start_sessions(db, config, names=["work"], jobs=1, yes=True, interaction=REFUSE)
        assert dispatched == [True]
    else:
        with pytest.raises(AgentworksError):
            manager.start_sessions(db, config, names=["work"], jobs=1, yes=True, interaction=REFUSE)
        assert not dispatched
        assert not any(kind == "session-start" for kind, _ in events)
    notices = [message for role, _, message in captured_output.lines if role is Role.NOTICE]
    assert len(notices) == 1 and name in notices[0]
    assert events.count(("vm-start", name)) == 1
    assert db.get_vm(name).last_started_at is not None


@pytest.mark.parametrize("primary_type", [StateError, UserAbort, KeyboardInterrupt])
@pytest.mark.parametrize("notice_type", [RuntimeError, KeyboardInterrupt])
def test_failed_effect_notice_preserves_primary_error_or_control(
    db, make_config, runtime, monkeypatch, primary_type, notice_type
):
    seed_vm(db, "effect-vm", target=DesiredRuntimeState.ON_DEMAND)
    runtime[0]["effect-vm"] = VMStatus.STOPPED
    seed_session(db, "work", "effect-vm")
    primary = primary_type("primary failure after start")
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *a, **k: (_ for _ in ()).throw(primary))
    notice_attempts = []

    def notice(message):
        notice_attempts.append(message)
        raise notice_type("notice delivery failed")

    monkeypatch.setattr("agentworks.output.notice", notice)
    monkeypatch.setattr("agentworks.runtime_state._session_batch.dispatch", lambda *a, **k: pytest.fail("dispatched"))
    with pytest.raises(primary_type) as caught:
        manager.start_sessions(db, make_config(), names=["work"], jobs=1, yes=True, interaction=REFUSE)
    assert caught.value is primary
    assert len(notice_attempts) == 1 and "effect-vm" in notice_attempts[0]
    assert runtime[2].count(("vm-start", "effect-vm")) == 1
    assert not any(kind == "session-start" for kind, _ in runtime[2])


def test_interrupt_on_successful_effect_notice_aborts_common_setup(db, make_config, runtime, monkeypatch):
    seed_vm(db, "effect-vm", target=DesiredRuntimeState.ON_DEMAND)
    runtime[0]["effect-vm"] = VMStatus.STOPPED
    seed_session(db, "work", "effect-vm")
    interrupted = KeyboardInterrupt("operator interrupt at notice")
    attempted = []

    def notice(message):
        attempted.append(message)
        raise interrupted

    monkeypatch.setattr("agentworks.output.notice", notice)
    monkeypatch.setattr("agentworks.runtime_state._session_batch.dispatch", lambda *a, **k: pytest.fail("dispatched"))
    with pytest.raises(KeyboardInterrupt) as caught:
        manager.start_sessions(db, make_config(), names=["work"], jobs=1, yes=True, interaction=REFUSE)
    assert caught.value is interrupted
    assert len(attempted) == 1 and "effect-vm" in attempted[0]
    assert runtime[2].count(("vm-start", "effect-vm")) == 1
    assert not any(kind == "session-start" for kind, _ in runtime[2])
