"""The last straggler commands through the orchestrated model:
``describe_vm``, ``rekey_vm``, ``port_forward_vm``, and ``backup_vm``
(the seam that finished the still-open caller catalog).

Per-command shape: describe composes without gating
(``_live_vm_boundary``: one boundary burst, a status read as its op,
NEVER a gate or a start); rekey composes the vm-template node beside
the live VM (the new auth key IS its planned op) and gates AFTER the
boundary, exactly where HEAD held ``keep_active``; port-forward and
backup are gated commands (``gated_vm_boundary``) with their
validation pre-gate.

Real config, registry, resolver, and backend loop (env-var backend);
the platform's backend power ops, the reachability probe, and the
VM access and local subprocesses are the fakes.
"""

from __future__ import annotations

import os
import signal
import sys
from typing import TYPE_CHECKING

import pytest

from agentworks.capabilities.vm_platform.tailscale_join import JOIN_FRAGMENT
from agentworks.db import DesiredRuntimeState as Target
from agentworks.db import ProvisioningStatus, VMStatus
from agentworks.execution.requests import Command, Forward
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.vms import manager as vm_manager
from agentworks.vms.manager.tailscale import (
    VMNotAnswering,
    rekeyed_recorded_hint,
    rekeyed_unknown_outcome_hint,
    rekeyed_unread_address_hint,
    rekeyed_unwritten_address_hint,
)
from tests._root_channel_fakes import Answer, FakeGuest
from tests.conftest import seed_vm_trust, stub_vm_ssh_identity
from tests.secret_support import FAILURE, SECRET, resolve_secret

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.capabilities.base import OperationScope, RunContext
    from agentworks.capabilities.vm_platform import VMPlatform
    from agentworks.db import Database, VMRow
    from tests.vm_access_support import AccessRecorder


@pytest.fixture(autouse=True)
def _stub_ssh_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_vm_ssh_identity(monkeypatch)


@pytest.fixture(autouse=True)
def _on_tailscale(monkeypatch: pytest.MonkeyPatch) -> None:
    """The workstation is on Tailscale, whatever the test host is: rekey checks it first."""
    monkeypatch.setattr(vm_manager, "verify_tailscale_available", lambda: None)


def _seed_vm(db: Database, *, operator_stopped: bool = False) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    seed_vm_trust("box")
    if operator_stopped:
        db.set_vm_desired_runtime_state(
            "box", Target.STOPPED, expected_vm_uuid=next(vm.vm_uuid for vm in db.list_vms() if vm.name == "box")
        )


def _reachable(monkeypatch: pytest.MonkeyPatch, value: bool) -> None:
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: value)


def _fake_status(monkeypatch: pytest.MonkeyPatch, status: VMStatus) -> list[str]:
    """Fake the platform's backend status read (recording the op order);
    ``start`` records too, so never-gates pins can assert its absence."""
    events: list[str] = []
    monkeypatch.setattr(
        ProxmoxPlatform,
        "status",
        lambda self, row, ctx: events.append("status") or status,
    )
    monkeypatch.setattr(ProxmoxPlatform, "start", lambda self, row, ctx: events.append("start"))
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *a, **k: events.append("tailscale"))
    return events


# == describe_vm: composition without a gate ==================================


@pytest.fixture
def _quiet_backend_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub describe's non-status backend reads (the display name is a
    backend API render; the live-resource query SSHes to the VM)."""
    monkeypatch.setattr(ProxmoxPlatform, "display_backend_name", lambda self, row: "vmid 100")
    monkeypatch.setattr(vm_manager, "_query_live_resources", lambda db, vm, config: None)


def test_describe_running_vm_is_one_boundary_burst_and_reads_only(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    _quiet_backend_reads: None,
) -> None:
    """The no-gate mirror of the tracer's parity shape: exactly ONE
    boundary burst covering the union, then the status read (describe's
    op), and nothing else; the report renders the observed status."""
    config = make_config()
    _seed_vm(db)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)

    vm_manager.describe_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == [["proxmox-token"]]
    assert events == ["status"]
    assert any("Status:         running" in m for m in captured_output.info)


def test_describe_operator_stopped_vm_never_gates(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    _quiet_backend_reads: None,
) -> None:
    """The never-gates pin: on an operator-stopped VM describe behaves
    exactly as HEAD: one status read, NO start, the "(manual)" label,
    and the live SSH read skipped (the stopped-VM short-circuit)."""
    config = make_config()
    _seed_vm(db, operator_stopped=True)
    events = _fake_status(monkeypatch, VMStatus.STOPPED)

    def _no_live(db: object, vm: object, config: object) -> None:
        raise AssertionError("live SSH read must be skipped on a stopped VM")

    monkeypatch.setattr(vm_manager, "_query_live_resources", _no_live)

    vm_manager.describe_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == [["proxmox-token"]]
    assert events == ["status"]  # never "start"
    assert any("stopped (manual)" in m for m in captured_output.info)


def test_describe_scope_reaches_node_readiness(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    _quiet_backend_reads: None,
) -> None:
    from agentworks.capabilities.base import ScopeLevel

    config = make_config()
    _seed_vm(db)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    scopes: list[OperationScope | None] = []
    real = ProxmoxPlatform.preflight

    def _recording(self: ProxmoxPlatform, ctx: RunContext) -> None:
        scopes.append(ctx.operation_scope)
        real(self, ctx)

    monkeypatch.setattr(ProxmoxPlatform, "preflight", _recording)

    vm_manager.describe_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    (scope,) = scopes
    assert scope is not None
    assert scope.level is ScopeLevel.VM
    assert scope.vm == "box"


# == rekey_vm: the template node beside the live VM; gate after boundary =====


@pytest.fixture
def _ts_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AW_SECRET_TAILSCALE_AUTH_KEY", "tskey-new")


def test_rekey_graph_roots_the_template_beside_the_live_vm(
    db: Database,
    make_config,
    _ts_key: None,  # noqa: ANN001
) -> None:
    """The rekey graph: the vm-template node roots FIRST (HEAD's
    template-readiness-before-platform-preflight precedence), the live
    VM beside it, and the union is the auth key plus the site's config
    secret: the auth key IS this command's planned op, the contrast
    with reinit's deliberate template exclusion."""
    from agentworks.bootstrap import build_registry
    from agentworks.orchestration.secrets import secret_union
    from agentworks.orchestration.walk import walk
    from agentworks.vms.nodes import live_vm_node, vm_template_node
    from agentworks.vms.templates import resolve_template

    config = make_config()
    _seed_vm(db)
    vm = db.get_vm("box")
    assert vm is not None
    registry = build_registry(config)

    tmpl_node = vm_template_node(resolve_template(registry, vm.template))
    vm_node = live_vm_node(db, config, registry, vm)
    nodes = walk(tmpl_node, vm_node)

    assert [n.key for n in nodes] == [
        "vm-template/default",
        "vm-site/proxmox",
        "vm/box",
    ]
    assert secret_union(nodes) == ("tailscale-auth-key", "proxmox-token")


def test_rekey_running_check_runs_after_the_resolve_boundary(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The is-it-running check is an op (a backend status read; on
    proxmox it needs the token), so it runs PAST the preflight
    boundary: after the one resolve pass, never before. The trade (a
    stopped-VM error lands after the prompt session) was ruled
    preferable to a second prompt session, which the contract forbids.
    A not-running VM errors HERE, before any gate: rekey never
    auto-starts one."""
    from agentworks.errors import StateError
    from agentworks.secrets.resolver import Resolver

    config = make_config()
    _seed_vm(db)
    order: list[str] = []

    real_preflight = ProxmoxPlatform.preflight

    def _spying_preflight(self: ProxmoxPlatform, ctx: RunContext) -> None:
        order.append("preflight")
        real_preflight(self, ctx)

    monkeypatch.setattr(ProxmoxPlatform, "preflight", _spying_preflight)
    monkeypatch.setattr(
        ProxmoxPlatform,
        "status",
        lambda self, row, ctx: order.append("status") or VMStatus.STOPPED,
    )
    real_resolve = Resolver.resolve

    def _spying_resolve(self: Resolver) -> None:
        order.append("resolve")
        real_resolve(self)

    monkeypatch.setattr(Resolver, "resolve", _spying_resolve)

    with pytest.raises(StateError, match="is not running"):
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    # The boundary (preflight, then the one resolve pass) fully
    # precedes the status op; nothing re-resolves afterwards.
    assert order == ["preflight", "resolve", "status"]


def test_rekey_on_a_vm_whose_power_state_is_unknown_says_so_rather_than_stopped(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """A placement host that is down reports no state: "not running" sent the operator to start a running VM."""
    from agentworks.errors import StateError

    _seed_vm(db)
    _fake_status(monkeypatch, VMStatus.UNKNOWN)

    with pytest.raises(StateError) as caught:
        vm_manager.rekey_vm(db, make_config(), "box", interaction=TtyInteractionPolicy.REFUSE)

    assert caught.value.hint  # where to look, which a VM that is merely stopped does not need


def test_rekey_without_a_host_key_record_raises_before_resolving_or_touching_the_vm(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rekeying would spend the new key and record the new address before its
    reconnect check raised."""
    from agentworks.execution import trust
    from agentworks.execution.errors import TrustMissing

    config = make_config()
    _seed_vm(db)
    trust.remove("box")
    events = _fake_status(monkeypatch, VMStatus.RUNNING)

    with pytest.raises(TrustMissing):
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == []
    assert events == []
    row = db.get_vm("box")
    assert row is not None and row.tailscale_host == "100.64.0.9"


def test_a_workstation_off_tailscale_refuses_rekey_before_resolving_or_touching_the_vm(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The final wait reaches the VM over the tailnet, so the new key must not be spent first."""
    from agentworks.errors import ConnectivityError

    config = make_config()
    _seed_vm(db)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)

    def _off_tailscale() -> None:
        raise ConnectivityError("not on Tailscale")

    monkeypatch.setattr(vm_manager, "verify_tailscale_available", _off_tailscale)

    with pytest.raises(ConnectivityError, match="not on Tailscale"):
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == []
    assert events == []


def test_an_unsupported_client_refuses_rekey_before_resolving_or_touching_the_vm(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.execution.errors import ClientUnsupported

    config = make_config()
    _seed_vm(db)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)

    def _unsupported() -> object:
        raise ClientUnsupported("no supported OpenSSH client")

    monkeypatch.setattr("agentworks.execution.resolve_ssh", _unsupported)

    with pytest.raises(ClientUnsupported):
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == []
    assert events == []


def test_rekey_missing_key_fails_at_the_one_resolve_before_status(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provider-aware preflight detects absence before resolution or status."""
    from agentworks.errors import ConfigError

    config = make_config('[secret_config]\nsources = ["env-var"]\n')
    _seed_vm(db)
    monkeypatch.delenv("AW_SECRET_TAILSCALE_AUTH_KEY", raising=False)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)

    with pytest.raises(ConfigError):
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == []
    assert events == []


@pytest.mark.parametrize(
    "auth_key", ["tskey-prefix\ntskey-suffix\n", "", " \t "], ids=["multiline", "empty", "whitespace"]
)
def test_rekey_rejects_an_unusable_key_before_status_or_daemon_action(
    db: Database,
    make_config,
    monkeypatch: pytest.MonkeyPatch,
    auth_key: str,
) -> None:
    """A blank key would leave the join waiting for an interactive login after the logout."""
    from agentworks.errors import ValidationError

    config = make_config()
    monkeypatch.setenv("AW_SECRET_TAILSCALE_AUTH_KEY", auth_key)
    _seed_vm(db)
    monkeypatch.setattr(
        ProxmoxPlatform,
        "status",
        lambda *args, **kwargs: pytest.fail("status reached with an unusable rekey secret"),
    )

    with pytest.raises(ValidationError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert not auth_key.strip() or auth_key not in repr((caught.value.args, vars(caught.value)))
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


NEW_ADDRESS = "100.64.0.77"


def _proxmox() -> ProxmoxPlatform:
    """A platform like the seeded VM's, for the rekey hints that read the platform's class."""
    from tests._proxmox_fakes import PROXMOX_CONFIG

    return ProxmoxPlatform("pve-site", dict(PROXMOX_CONFIG))


def _fake_rekey_channel(
    monkeypatch: pytest.MonkeyPatch,
    *,
    rekey_status: int | None = 0,
    answers: bool = True,
    rekey: Answer | None = None,
    read: Answer | None = None,
    wait_raises: BaseException | None = None,
    route_setting_raises: BaseException | None = None,
) -> FakeGuest:
    """Answer the platform's root channel from a fake guest (the rekey script, then the address read), let the
    wait answer as ``answers`` says (or raise ``wait_raises``), and keep the SSH config untouched."""
    from agentworks.execution import reachability

    def respond(payload: str, seen: int) -> Answer:
        if JOIN_FRAGMENT in payload:
            return rekey if rekey is not None else Answer(status=rekey_status)
        if payload == "tailscale ip -4":
            return read if read is not None else Answer(stdout=f"{NEW_ADDRESS}\n".encode())
        return Answer()

    guest = FakeGuest(respond=respond)
    monkeypatch.setattr(
        ProxmoxPlatform, "run_as_root", lambda self, vm, ctx, script, deadline: guest.run_as_root(script, deadline)
    )
    from agentworks.execution.results import Completed, Result
    from tests.vm_access_support import Admin, RecordingVMAccess

    access = RecordingVMAccess([], Admin())
    access.respond(
        Command(("tailscale", "status", "--json"), deadline=60),
        Result(Completed(0), b'{"Peer": {}, "Self": {"DNSName": "box.tailnet.ts.net."}}'),
    )
    if route_setting_raises is not None:
        for flag in ("--accept-routes=true", "--accept-routes=false"):
            access.respond(Command(("tailscale", "set", flag), elevated=True, deadline=60), route_setting_raises)
    monkeypatch.setattr("agentworks.execution.vm_access", lambda *args, **kwargs: access)

    def wait(access: object, *, wording: object) -> bool:
        if wait_raises is not None:
            raise wait_raises
        return answers

    monkeypatch.setattr(reachability, "wait", wait)
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda config, db: None)
    return guest


def test_rekey_one_boundary_burst_covers_key_and_site_secret(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """End to end on a running, reachable VM: ONE boundary burst covers
    the new auth key AND the site's config secret (one prompt session),
    the gate's fast path costs nothing, one rekey script carries the new
    key, the settle reads the address after it, and the row records it."""
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    guest = _fake_rekey_channel(monkeypatch)

    vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert len(resolve_counter) == 1
    assert sorted(resolve_counter[0]) == ["proxmox-token", "tailscale-auth-key"]
    assert events == ["status"]
    assert [JOIN_FRAGMENT in payload for payload in guest.payloads] == [True, False]
    assert guest.payloads[1] == "tailscale ip -4"
    assert [b"tskey-new" in script for script in guest.scripts] == [True, False]
    row = db.get_vm("box")
    assert row is not None and row.tailscale_host == NEW_ADDRESS


@pytest.mark.parametrize("status", [1, None], ids=["failed", "unknown"])
def test_a_rekey_script_that_does_not_succeed_records_nothing_and_reads_no_address(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    status: int | None,
) -> None:
    from agentworks.errors import AgentworksError, ConnectivityError, StateError

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    guest = _fake_rekey_channel(monkeypatch, rekey_status=status)

    with pytest.raises(AgentworksError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert type(caught.value) is (StateError if status is not None else ConnectivityError)
    assert len(guest.scripts) == 1
    row = db.get_vm("box")
    assert row is not None and row.tailscale_host == "100.64.0.9"


def test_the_operation_log_holds_no_other_secret_the_rekey_resolved(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    tmp_path: Path,
) -> None:
    """Such as the site's API token, which a platform's error could quote."""
    from agentworks.execution import oplog

    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch)
    resolve_secret(monkeypatch, tmp_path / "logs")

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError(FAILURE)

    monkeypatch.setattr("agentworks.vms.recovery.rekey", fail)
    with pytest.raises(RuntimeError):
        vm_manager.rekey_vm(db, make_config(), "box", interaction=TtyInteractionPolicy.REFUSE)

    (log,) = oplog.vm_logs("box", stem="rekey")
    text = log.read_text(encoding="utf-8")
    assert "failure-sentinel" in text and SECRET not in text


def test_a_rekeyed_vm_that_does_not_answer_raises_and_keeps_the_new_address(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch, answers=False)

    with pytest.raises(VMNotAnswering) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE, accept_routes=False)

    row = db.get_vm("box")
    assert row is not None and row.tailscale_host == NEW_ADDRESS
    # The rekey's own hint: the join is done, so it finishes the work rather than repeating the rekey.
    assert caught.value.hint == rekeyed_recorded_hint("box", NEW_ADDRESS, accept_routes=False)


@pytest.mark.parametrize(
    "step", ["script-raised", "script-failed", "script-unknown", "address-read", "wait", "route-setting"]
)
def test_every_failure_once_the_rekey_script_may_have_run_is_not_safe_to_rerun(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    step: str,
) -> None:
    """The script may have spent the auth key, so the CLI suggests no rerun for it or any step after it."""
    from agentworks.errors import AgentworksError, ConnectivityError
    from agentworks.execution.errors import CommandFailed
    from agentworks.execution.results import Completed, Result

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    monkeypatch.setattr("agentworks.capabilities.vm_platform.tailscale_join.time.sleep", lambda seconds: None)
    _fake_rekey_channel(
        monkeypatch,
        rekey_status={"script-failed": 1, "script-unknown": None}.get(step, 0),
        rekey=Answer(raises=ConnectivityError("the rekey script's outcome is unknown"))
        if step == "script-raised"
        else None,
        read=Answer(status=1) if step == "address-read" else None,
        answers=step != "wait",
        route_setting_raises=(
            CommandFailed("box", 1, Result(Completed(1)), streams_logged=True) if step == "route-setting" else None
        ),
    )

    with pytest.raises(AgentworksError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert caught.value.rerun_safe is False


@pytest.mark.parametrize("step", ["script", "address-read", "wait", "route-setting"])
def test_a_request_that_did_not_start_after_the_key_was_spent_gets_the_rekeys_guidance(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    step: str,
) -> None:
    """A not-delivered request calls running it again safe; the rekey around it is not, so its guidance wins."""
    from agentworks.errors import AgentworksError
    from agentworks.execution.errors import ExecutionIncomplete
    from agentworks.execution.results import NotDelivered, NotDeliveredReason, Result

    not_started = ExecutionIncomplete("box", Result(NotDelivered(NotDeliveredReason.LAUNCHER_FAILED)))
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    monkeypatch.setattr("agentworks.capabilities.vm_platform.tailscale_join.time.sleep", lambda seconds: None)
    _fake_rekey_channel(
        monkeypatch,
        rekey=Answer(raises=not_started) if step == "script" else None,
        read=Answer(raises=not_started) if step == "address-read" else None,
        wait_raises=not_started if step == "wait" else None,
        route_setting_raises=not_started if step == "route-setting" else None,
    )

    with pytest.raises(AgentworksError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE, accept_routes=False)

    # The script call and the record replace the request's hint; the read raises with the rekey's own.
    expected = {
        "script": rekeyed_unknown_outcome_hint(_proxmox(), "box"),
        "address-read": rekeyed_unread_address_hint(
            _proxmox(), "box", accept_routes=False, key_option=None, wait_for_share=False
        ),
    }.get(step, rekeyed_recorded_hint("box", NEW_ADDRESS, accept_routes=False))
    assert caught.value.hint == expected
    assert caught.value.rerun_safe is False


@pytest.mark.parametrize("platform_name", ["wsl2", "proxmox", "aws-ec2"])
def test_an_unknown_rekey_outcome_names_the_way_in_its_platform_offers(platform_name: str) -> None:
    """The native shell where the platform has one; the platform's own way in where it has none."""
    from agentworks.capabilities.vm_platform.base import offers_native_shell
    from agentworks.capabilities.vm_platform.wsl2 import WSL2Platform
    from agentworks.plugins.aws.platform import EC2Platform

    platform: VMPlatform
    if platform_name == "wsl2":
        platform = WSL2Platform("wsl2", {})
    elif platform_name == "proxmox":
        platform = _proxmox()
    else:
        platform = EC2Platform("aws-site", {"region": "us-east-1", "auth": {"mode": "ambient"}})

    hint = rekeyed_unknown_outcome_hint(platform, "box")

    assert ("agw vm shell --platform box" in hint) is offers_native_shell(platform)
    assert platform.native_shell_unavailable_hint is None or platform.native_shell_unavailable_hint in hint


@pytest.mark.parametrize("failure", ["address-write", "address-write-shared", "event-write", "read-after-record"])
def test_a_state_database_failure_after_the_key_was_spent_raises_typed_with_the_rekeys_guidance(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    failure: str,
) -> None:
    """The node joined either way; whether its address reached the database decides the way forward."""
    import sqlite3

    from agentworks.errors import StateError

    locked = sqlite3.OperationalError("database is locked")
    update_vm_tailscale, insert_vm_event, get_vm = db.update_vm_tailscale, db.insert_vm_event, db.get_vm

    def update(name: str, address: str) -> None:
        if failure.startswith("address-write"):
            raise locked
        update_vm_tailscale(name, address)

    def insert(name: str, event: str, detail: str | None = None) -> None:
        if failure == "event-write" and event == "rekey":
            raise locked
        insert_vm_event(name, event, detail)

    def read(name: str) -> VMRow | None:
        row = get_vm(name)
        if failure == "read-after-record" and row is not None and row.tailscale_host == NEW_ADDRESS:
            raise locked
        return row

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch)
    monkeypatch.setattr(db, "update_vm_tailscale", update)
    monkeypatch.setattr(db, "insert_vm_event", insert)
    monkeypatch.setattr(db, "get_vm", read)
    monkeypatch.setattr("agentworks.output.pause", lambda message: None)

    with pytest.raises(StateError) as caught:
        vm_manager.rekey_vm(
            db,
            config,
            "box",
            interaction=TtyInteractionPolicy.REFUSE,
            accept_routes=False,
            wait_for_share=failure == "address-write-shared",
        )

    assert caught.value.__cause__ is locked
    # The driver's reason reaches the operator: a locked database and a full disk need different fixes.
    assert str(locked) in str(caught.value)
    expected = (
        rekeyed_unwritten_address_hint(
            "box", NEW_ADDRESS, accept_routes=False, wait_for_share=failure == "address-write-shared"
        )
        if failure.startswith("address-write")
        else rekeyed_recorded_hint("box", NEW_ADDRESS, accept_routes=False)
    )
    assert caught.value.hint == expected
    assert caught.value.rerun_safe is False
    row = get_vm("box")
    assert row is not None and row.tailscale_host == ("100.64.0.9" if failure.startswith("address") else NEW_ADDRESS)


def test_an_address_read_whose_logout_reached_no_outcome_says_to_wait_for_it_first(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """A logout still pending could land after a rejoin, so the way forward waits for it."""
    from agentworks.capabilities.vm_platform.tailscale_join import LOGOUT_PENDING_HINT, LOGOUT_SCRIPT
    from agentworks.errors import ConnectivityError

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    monkeypatch.setattr("agentworks.capabilities.vm_platform.tailscale_join.time.sleep", lambda seconds: None)
    guest = _fake_rekey_channel(monkeypatch, read=Answer(status=1))
    respond = guest.respond
    assert respond is not None
    guest.respond = lambda payload, seen: Answer(status=None) if payload == LOGOUT_SCRIPT else respond(payload, seen)

    with pytest.raises(ConnectivityError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    unread = rekeyed_unread_address_hint(_proxmox(), "box", accept_routes=True, key_option=None, wait_for_share=False)
    assert caught.value.hint == f"{LOGOUT_PENDING_HINT} {unread}"
    assert caught.value.rerun_safe is False


def test_an_unauditable_guest_at_the_address_read_gets_no_removal_advice_after_the_join(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The join succeeded, so deleting the guest would remove a healthy VM: only the access repair stays."""
    from agentworks.plugins.proxmox.identity import UnauditableGuest

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch, read=Answer(raises=UnauditableGuest("box", "pve", 100)))

    with pytest.raises(UnauditableGuest) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    unread = rekeyed_unread_address_hint(_proxmox(), "box", accept_routes=True, key_option=None, wait_for_share=False)
    assert caught.value.hint == f"{UnauditableGuest('box', 'pve', 100).hint} {unread}"
    assert caught.value.rerun_safe is False


def test_a_providers_own_error_at_the_address_read_keeps_its_hint_and_adds_the_unread_guidance(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """Settle passes an error other than a connectivity one through untouched, but the address was not read."""
    from agentworks.errors import ExternalError

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    refused = ExternalError("the platform API refused the request", hint="Check the API.")
    _fake_rekey_channel(monkeypatch, read=Answer(raises=refused))

    with pytest.raises(ExternalError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    unread = rekeyed_unread_address_hint(_proxmox(), "box", accept_routes=True, key_option=None, wait_for_share=False)
    assert caught.value.hint == f"Check the API. {unread}"
    assert caught.value.rerun_safe is False


def test_an_operation_log_write_that_fails_before_the_script_was_dispatched_stays_safe_to_rerun(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """Nothing is spent yet, so the failure keeps the CLI's own handling and its rerun advice."""
    from agentworks.execution.oplog import OperationLogFile

    full = OSError(28, "No space left on device")

    def failing_step(self: OperationLogFile, name: str) -> None:
        raise full

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    guest = _fake_rekey_channel(monkeypatch)
    monkeypatch.setattr(OperationLogFile, "step", failing_step)

    with pytest.raises(OSError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert caught.value is full
    assert guest.scripts == []


@pytest.mark.parametrize("failing_record", [1, 2], ids=["script-result", "address-read"])
def test_an_operation_log_write_that_fails_after_the_script_was_dispatched_raises_typed_with_the_states_guidance(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    failing_record: int,
) -> None:
    """A full disk under the log must not bring back the CLI's rerun advice once the key may be spent."""
    from agentworks.errors import StateError
    from agentworks.execution.oplog import OperationLogFile
    from agentworks.execution.requests import RunRequest
    from agentworks.execution.results import Result

    full = OSError(28, "No space left on device")
    record = OperationLogFile.record
    records: list[RunRequest] = []

    def failing(self: OperationLogFile, request: RunRequest, result: Result) -> None:
        records.append(request)
        if len(records) == failing_record:
            raise full
        record(self, request, result)

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch)
    monkeypatch.setattr(OperationLogFile, "record", failing)

    with pytest.raises(StateError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert caught.value.__cause__ is full
    assert str(full) in str(caught.value)
    expected = (
        rekeyed_unknown_outcome_hint(_proxmox(), "box")
        if failing_record == 1
        else rekeyed_unread_address_hint(_proxmox(), "box", accept_routes=True, key_option=None, wait_for_share=False)
    )
    assert caught.value.hint == expected
    assert caught.value.rerun_safe is False


@pytest.mark.parametrize("outcome", ["failed", "completed"])
def test_an_operation_log_that_cannot_be_closed_never_brings_back_rerun_advice(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    outcome: str,
) -> None:
    """A rekey's own error survives a close that fails as it unwinds; a completed one still says not to rerun."""
    from agentworks.errors import StateError
    from agentworks.execution.oplog import OperationLogFile

    full = OSError(28, "No space left on device")

    def failing_close(self: OperationLogFile) -> None:
        raise full

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch, rekey_status=1 if outcome == "failed" else 0)
    monkeypatch.setattr(OperationLogFile, "close", failing_close)

    with pytest.raises(StateError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert caught.value.rerun_safe is False
    if outcome == "failed":
        # The script's own failure, with its guidance, and the log failure noted on it.
        assert caught.value.__cause__ is None
        assert rekeyed_unknown_outcome_hint(_proxmox(), "box") in (caught.value.hint or "")
        assert any(str(full) in note for note in caught.value.__notes__)
    else:
        assert caught.value.__cause__ is full
        row = db.get_vm("box")
        assert row is not None and row.tailscale_host == NEW_ADDRESS


@pytest.mark.parametrize("outcome", ["failed", "completed"])
def test_a_lock_release_that_fails_never_brings_back_rerun_advice(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    outcome: str,
) -> None:
    """A read-only lock directory keeps a failed rekey's own error, and still says a completed one is done."""
    from agentworks.errors import StateError

    read_only = OSError(30, "Read-only file system")

    def failing_removal(path: object) -> None:
        raise read_only

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch, rekey_status=1 if outcome == "failed" else 0)
    monkeypatch.setattr("agentworks.native_locks._sets.remove_record", failing_removal)

    with pytest.raises(StateError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    if outcome == "failed":
        # The script's own failure, with its guidance, and the release failure noted on it.
        assert caught.value.__cause__ is None
        assert rekeyed_unknown_outcome_hint(_proxmox(), "box") in (caught.value.hint or "")
        assert any(str(read_only) in note for note in caught.value.__notes__)
    else:
        assert caught.value.__cause__ is read_only
        assert NEW_ADDRESS in str(caught.value)
        row = db.get_vm("box")
        assert row is not None and row.tailscale_host == NEW_ADDRESS


@pytest.mark.parametrize("step", ["wait", "route-setting"])
def test_a_refused_key_after_the_record_keeps_its_repair_and_adds_the_rekeys_guidance(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    step: str,
) -> None:
    """A refused key's hint is the key's repair, which the reinit that finishes the rekey needs too."""
    from agentworks.errors import AgentworksError
    from agentworks.execution.errors import ExecutionIncomplete
    from agentworks.execution.results import Result, Unknown, UnknownReason

    def refused() -> ExecutionIncomplete:
        return ExecutionIncomplete("box", Result(Unknown(UnknownReason.AUTH_FAILED)))

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(
        monkeypatch,
        wait_raises=refused() if step == "wait" else None,
        route_setting_raises=refused() if step == "route-setting" else None,
    )

    with pytest.raises(AgentworksError) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE, accept_routes=False)

    assert caught.value.hint == f"{refused().hint} {rekeyed_recorded_hint('box', NEW_ADDRESS, accept_routes=False)}"
    assert caught.value.rerun_safe is False


def test_any_other_error_after_the_record_keeps_its_hint_and_adds_the_rekeys_guidance(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """A VM without python3 at the wait keeps recover's repair, then the rekey's way forward."""
    from agentworks.execution.errors import VMNotReady
    from agentworks.execution.results import NotDeliveredReason

    def lacking() -> VMNotReady:
        return VMNotReady("box", NotDeliveredReason.PYTHON_MISSING)

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch, wait_raises=lacking())

    with pytest.raises(VMNotReady) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert caught.value.hint == f"{lacking().hint} {rekeyed_recorded_hint('box', NEW_ADDRESS, accept_routes=True)}"
    assert caught.value.rerun_safe is False


def test_rekey_gate_serves_the_boundary_cache(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """Boundary-then-gate (HEAD's check-then-keep_active order): on a
    running but unreachable VM the gate probes status again (as HEAD's
    ensure_active did) but resolves NOTHING new: its callback serves
    the boundary's cached values, so the whole command stays one
    backend burst."""
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, False)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch)

    vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert len(resolve_counter) == 1
    # The pre-gate running check, then the gate's own observation.
    assert events == ["status", "status"]


def test_rekey_scope_reaches_node_readiness(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    from agentworks.capabilities.base import ScopeLevel

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch)
    scopes: list[OperationScope | None] = []
    real = ProxmoxPlatform.preflight

    def _recording(self: ProxmoxPlatform, ctx: RunContext) -> None:
        scopes.append(ctx.operation_scope)
        real(self, ctx)

    monkeypatch.setattr(ProxmoxPlatform, "preflight", _recording)

    vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    (scope,) = scopes
    assert scope is not None
    assert scope.level is ScopeLevel.VM
    assert scope.vm == "box"


def test_rekey_wraps_steps_in_a_section(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The rekey renders inside a section: its progress is a primary
    (BODY) line one level deep, the read-back IP a subordinate DETAIL, and
    the terminal a column-0 RESULT."""
    from agentworks.output import Role

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(monkeypatch)

    vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert any(role is Role.HEADER and lvl == 0 for role, lvl, _msg in captured_output.lines)
    assert any(role is Role.BODY and lvl == 1 for role, lvl, _msg in captured_output.lines)
    assert any(role is Role.DETAIL and msg.startswith("Tailscale IP:") for role, lvl, msg in captured_output.lines)
    assert any(role is Role.RESULT and lvl == 0 for role, lvl, _msg in captured_output.lines)


# == port_forward_vm: a gated command =========================================


def test_port_forward_reachable_vm_is_one_boundary_burst(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """port-forward on a reachable VM: the gate's fast path costs
    nothing, the site secret rides ONE boundary burst, and the forward
    carries the port specs inside the held span."""
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)

    # The service returns the SSH exit code; the CLI layer owns the
    # translation to process exit (check 9: no sys.exit in the service).
    assert (
        vm_manager.port_forward_vm(db, config, "box", ["8080", "9000:3000"], interaction=TtyInteractionPolicy.REFUSE)
        == 0
    )

    assert resolve_counter == [["proxmox-token"]]
    (forwards,) = vm_access_recorder.requests("forward")
    assert forwards == (Forward(8080, 8080, "localhost"), Forward(9000, 3000, "localhost"))


def test_port_forward_stopped_vm_gates_then_forwards(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The gate-prompt parity mirror on a stopped VM: the gate's
    just-in-time token resolve seeds the boundary (nothing resolves
    twice), the VM starts, and the tunnel still opens."""
    config = make_config()
    _seed_vm(db)
    events: list[str] = []
    _reachable(monkeypatch, False)
    monkeypatch.setattr(
        ProxmoxPlatform,
        "status",
        lambda self, row, ctx: events.append("status") or VMStatus.STOPPED,
    )
    monkeypatch.setattr(ProxmoxPlatform, "start", lambda self, row, ctx: events.append("start"))
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *a, **k: events.append("tailscale"))

    assert vm_manager.port_forward_vm(db, config, "box", ["8080"], interaction=TtyInteractionPolicy.REFUSE) == 0

    assert events == ["status", "status", "start", "tailscale"]  # the gate ran
    assert resolve_counter == [["proxmox-token"]]
    assert len(vm_access_recorder.requests("forward")) == 1


def test_port_forward_bad_spec_fails_with_zero_resolves_and_zero_gate(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.errors import ValidationError

    config = make_config()
    _seed_vm(db)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    _reachable(monkeypatch, False)

    with pytest.raises(ValidationError, match="invalid port"):
        vm_manager.port_forward_vm(db, config, "box", ["nope"], interaction=TtyInteractionPolicy.REFUSE)
    with pytest.raises(ValidationError, match="out of range"):
        vm_manager.port_forward_vm(db, config, "box", ["70000"], interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == []
    assert events == []
    assert vm_access_recorder.requests("forward") == []


def test_port_forward_returns_zero_when_the_operator_stops_it(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    vm_access_recorder.access().forward_status = KeyboardInterrupt()

    assert vm_manager.port_forward_vm(db, config, "box", ["8080"], interaction=TtyInteractionPolicy.REFUSE) == 0


def test_port_forward_returns_the_clients_status_for_any_other_end(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    vm_access_recorder.access().forward_status = 255

    assert vm_manager.port_forward_vm(db, config, "box", ["8080"], interaction=TtyInteractionPolicy.REFUSE) == 255


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signal handlers")
def test_port_forward_turns_sigterm_into_an_operator_stop_and_restores_the_handler(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    before = signal.getsignal(signal.SIGTERM)
    access = vm_access_recorder.access()

    def terminated(forwards, *, verbose=False) -> int:  # noqa: ANN001
        os.kill(os.getpid(), signal.SIGTERM)
        raise AssertionError("SIGTERM was not delivered as an interrupt")

    access.forward = terminated  # type: ignore[method-assign]

    assert vm_manager.port_forward_vm(db, config, "box", ["8080"], interaction=TtyInteractionPolicy.REFUSE) == 0
    assert signal.getsignal(signal.SIGTERM) == before

    access.forward = lambda forwards, *, verbose=False: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="boom"):
        vm_manager.port_forward_vm(db, config, "box", ["8080"], interaction=TtyInteractionPolicy.REFUSE)
    assert signal.getsignal(signal.SIGTERM) == before


def test_port_forward_scope_reaches_node_readiness(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    from agentworks.capabilities.base import ScopeLevel

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    scopes: list[OperationScope | None] = []
    real = ProxmoxPlatform.preflight

    def _recording(self: ProxmoxPlatform, ctx: RunContext) -> None:
        scopes.append(ctx.operation_scope)
        real(self, ctx)

    monkeypatch.setattr(ProxmoxPlatform, "preflight", _recording)

    assert vm_manager.port_forward_vm(db, config, "box", ["8080"], interaction=TtyInteractionPolicy.REFUSE) == 0

    (scope,) = scopes
    assert scope is not None
    assert scope.level is ScopeLevel.VM
    assert scope.vm == "box"


# == backup_vm: a gated command ===============================================


@pytest.fixture
def backup_env(
    tmp_path,  # noqa: ANN001
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
):  # noqa: ANN201
    """A config whose backups (and so their logs) land under tmp, and the admin's access a recording fake."""
    from tests.vm_access_support import install_access_recorder

    install_access_recorder(monkeypatch)
    return make_config(f'[paths]\nbackups = "{tmp_path.as_posix()}/backups"\n')


def test_backup_reachable_vm_is_one_boundary_burst(
    db: Database,
    backup_env,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """backup on a reachable VM: the gate's fast path costs nothing,
    the site secret rides ONE boundary burst, and the metadata backup
    completes end to end (manifest written, completion event logged)."""
    import json

    from agentworks.vms import backup as vm_backup

    _seed_vm(db)
    _reachable(monkeypatch, True)

    backup_dir = vm_backup.backup_vm(db, backup_env, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == [["proxmox-token"]]
    manifest = json.loads((backup_dir / "manifest.json").read_text())
    assert manifest["vm_name"] == "box"
    events = [e.event for e in db.list_vm_events("box")]
    assert "backup_started" in events and "backup_completed" in events


def test_backup_stopped_vm_gates_then_backs_up(
    db: Database,
    backup_env,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The gate-prompt parity mirror on a stopped VM: the gate's
    just-in-time token resolve seeds the boundary (nothing resolves
    twice), the VM starts, and the backup still completes."""
    from agentworks.vms import backup as vm_backup

    _seed_vm(db)
    gate_events: list[str] = []
    _reachable(monkeypatch, False)
    monkeypatch.setattr(
        ProxmoxPlatform,
        "status",
        lambda self, row, ctx: gate_events.append("status") or VMStatus.STOPPED,
    )
    monkeypatch.setattr(ProxmoxPlatform, "start", lambda self, row, ctx: gate_events.append("start"))
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *a, **k: gate_events.append("tailscale"))

    backup_dir = vm_backup.backup_vm(db, backup_env, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert gate_events == ["status", "status", "start", "tailscale"]  # the gate ran
    assert resolve_counter == [["proxmox-token"]]
    assert (backup_dir / "manifest.json").exists()


def test_backup_scope_reaches_node_readiness(
    db: Database,
    backup_env,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    from agentworks.capabilities.base import ScopeLevel
    from agentworks.vms import backup as vm_backup

    _seed_vm(db)
    _reachable(monkeypatch, True)
    scopes: list[OperationScope | None] = []
    real = ProxmoxPlatform.preflight

    def _recording(self: ProxmoxPlatform, ctx: RunContext) -> None:
        scopes.append(ctx.operation_scope)
        real(self, ctx)

    monkeypatch.setattr(ProxmoxPlatform, "preflight", _recording)

    vm_backup.backup_vm(db, backup_env, "box", interaction=TtyInteractionPolicy.REFUSE)

    (scope,) = scopes
    assert scope is not None
    assert scope.level is ScopeLevel.VM
    assert scope.vm == "box"


def test_backup_wraps_phases_in_a_section(
    db: Database,
    backup_env,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The backup phases render inside a section: a level-0 header, the
    export phases as primary (BODY) steps one level deeper (not orphaned
    detail), and the terminal 'Backup complete' as a column-0 RESULT."""
    from agentworks.output import Role
    from agentworks.vms import backup as vm_backup

    _seed_vm(db)
    _reachable(monkeypatch, True)

    vm_backup.backup_vm(db, backup_env, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert any(
        role is Role.HEADER and lvl == 0 and msg.startswith("Backing up VM 'box'")
        for role, lvl, msg in captured_output.lines
    )
    body_l1 = [msg for role, lvl, msg in captured_output.lines if role is Role.BODY and lvl == 1]
    assert "Reading database (consistent snapshot)..." in body_l1
    assert "Exporting VM metadata..." in body_l1
    assert any(
        role is Role.RESULT and lvl == 0 and msg.startswith("Backup complete:")
        for role, lvl, msg in captured_output.lines
    )


@pytest.mark.parametrize("unreachable_at", ["rekey", "read"])
def test_a_channel_that_cannot_reach_the_vm_ends_the_rekey_at_once_naming_a_command_that_can_follow(
    db: Database,
    make_config,  # noqa: ANN001
    _ts_key: None,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
    unreachable_at: str,
) -> None:
    """A dead public sshd made each read and the logout wait two minutes, then advised removing a healthy node."""
    from agentworks.capabilities.vm_platform.tailscale_join import LOGOUT_SCRIPT
    from agentworks.execution.root_script import ChannelUnreachable

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    unreachable = Answer(raises=ChannelUnreachable("VM 'box' did not answer over SSH at its public address"))
    guest = _fake_rekey_channel(monkeypatch, **{unreachable_at: unreachable})

    with pytest.raises(ChannelUnreachable) as caught:
        vm_manager.rekey_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert len(guest.scripts) == (1 if unreachable_at == "rekey" else 2)
    assert guest.count(LOGOUT_SCRIPT) == 0
    hint = caught.value.hint or ""
    # Before the script ran the node is as it was, so the rekey is what follows; after it, the repair is.
    assert ("agw vm rekey box" if unreachable_at == "rekey" else "agw vm recover box") in hint
    assert "admin console" not in hint
    # Only a script that never ran leaves the rekey safe to run again.
    assert caught.value.rerun_safe is (unreachable_at == "rekey")
    row = db.get_vm("box")
    assert row is not None and row.tailscale_host == "100.64.0.9"
