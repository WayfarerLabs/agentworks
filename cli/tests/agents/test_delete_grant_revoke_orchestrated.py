"""``agent delete`` / ``agent grant-workspaces`` /
``agent revoke-workspaces`` through the orchestrated model: the shared
derived graph (the live VM alone, no env-chain targets), the
gate-prompt parity carries (all three DO open the activation gate),
the pre-gate validation pins (refusals cost zero prompts, zero
resolves, zero gate events), delete's two paths (its own
``gated_vm_boundary`` composition when standalone; the caller's bound
platform held verbatim on the nested-teardown path), and the DB /
on-VM choreography preserved from the imperative bodies.

Real config, registry, resolver, and backend loop (env-var backend);
the platform's backend power ops, the reachability probe, and the
admin's access are the fakes.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import grants as agent_grants
from agentworks.agents import manager as agent_manager
from agentworks.capabilities.base import RunContext
from agentworks.db import SessionMode, VMStatus
from agentworks.errors import (
    NotFoundError,
    StateConflictError,
    StateError,
    UserAbort,
    ValidationError,
)
from agentworks.execution import trust
from agentworks.execution.errors import CommandFailed, TrustMissing
from agentworks.execution.requests import Command
from agentworks.execution.results import Completed, Result
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions.tmux import FingerprintProbe, ProbeStatus, TmuxServerFingerprint
from agentworks.vms import manager as vm_manager
from agentworks.vms.manager.boundary import require_vm_ssh_boundary
from tests._runtime_probes import owner_probe_line
from tests.conftest import seed_vm_trust, stub_vm_ssh_identity
from tests.vm_access_support import (
    Call,
    command_line,
    guest_result,
    install_access_recorder,
    is_command_check,
    route_vm_access_to_guest,
)

# Captured at import, before the autouse fixture stubs the SSH precondition.
_REAL_SSH_BOUNDARY = require_vm_ssh_boundary

if TYPE_CHECKING:
    from agentworks.capabilities.base import OperationScope, RunContext
    from agentworks.db import Database
    from tests.conftest import CapturedOutput


@pytest.fixture(autouse=True)
def _stub_ssh_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_vm_ssh_identity(monkeypatch)


def _seed(db: Database) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")
    db.insert_agent("a1", "box", "agt-a1", template="default")


@pytest.mark.windows
@pytest.mark.parametrize("operation", ["delete", "grant", "revoke"])
def test_prepared_agent_operation_refuses_same_name_same_account_recreation(
    db: Database,
    make_config,
    target,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    from contextlib import closing

    from agentworks.db import Database
    from agentworks.secrets.resolver import Resolver

    _seed(db)
    _seed_workspace(db, vm_name="box", name="work")
    if operation == "revoke":
        db.insert_agent_grant("a1", "work", "explicit")
    original = db.get_agent("a1")
    assert original is not None
    _reachable(monkeypatch, True)
    resolve = Resolver.resolve
    replacements = []

    def replace_after_resolution(resolver):
        resolve(resolver)
        with closing(Database(db.path)) as other:
            other.delete_agent("a1")
            current = other.insert_agent("a1", "box", "agt-a1", template="default")
            assert current.agent_uuid != original.agent_uuid
            replacements.append(current)

    monkeypatch.setattr(Resolver, "resolve", replace_after_resolution)
    with pytest.raises(StateConflictError):
        if operation == "delete":
            agent_manager.delete_agent(db, make_config(), name="a1", yes=True, interaction=TtyInteractionPolicy.REFUSE)
        elif operation == "grant":
            agent_grants.grant_workspaces(
                db,
                make_config(),
                agent_name="a1",
                workspace_names=["work"],
                interaction=TtyInteractionPolicy.REFUSE,
            )
        else:
            agent_grants.revoke_workspaces(
                db,
                make_config(),
                agent_name="a1",
                workspace_names=["work"],
                interaction=TtyInteractionPolicy.REFUSE,
            )
    assert len(replacements) == 1 and db.get_agent("a1") == replacements[0]
    assert target.commands == []


def _seed_workspace(db: Database, *, vm_name: str, name: str) -> None:
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES (?, ?, ?, ?)",
        (name, vm_name, f"/srv/{name}", f"ws-{name}"),
    )
    db._conn.commit()


def _seed_live_session(db: Database, *, name: str, ws: str, agent: str) -> None:
    """A session row that reads as alive (pid + boot_id + socket), so
    delete's status-aware kill loop probes and kills it."""
    db.insert_session(
        name,
        ws,
        "default",
        SessionMode.AGENT,
        agent_name=agent,
        socket_path=f"/run/agentworks/agent-tmux-sockets/agt-{agent}/{name}.sock",
    )
    db.update_session_runtime(
        name,
        socket_path=f"/run/agentworks/agent-tmux-sockets/agt-{agent}/{name}.sock",
        pid=4242,
        boot_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        tmux_server_start_ticks=1,
    )


def _reachable(monkeypatch: pytest.MonkeyPatch, value: bool) -> None:
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: value)


def _stop_the_vm(monkeypatch: pytest.MonkeyPatch, events: list[str]) -> None:
    _reachable(monkeypatch, False)
    monkeypatch.setattr(
        ProxmoxPlatform,
        "status",
        lambda self, row, ctx: events.append("status") or VMStatus.STOPPED,
    )
    monkeypatch.setattr(ProxmoxPlatform, "start", lambda self, row, ctx: events.append("start"))
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *a, **k: events.append("tailscale"))


def _no_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    def _status_must_not_run(self: ProxmoxPlatform, row: object) -> VMStatus:
        raise AssertionError("the gate ran for a command that must fail pre-gate")

    monkeypatch.setattr(ProxmoxPlatform, "status", _status_must_not_run)
    _reachable(monkeypatch, False)


def _node_holding(db: Database, config: object, platform: object, *, vm_name: str = "box"):  # noqa: ANN202
    """A live VM node for ``vm_name`` (default 'box') whose site holds
    the given platform: the shape a nested teardown hands
    ``delete_agent`` (it re-enters the hold through
    ``vm_node.site.platform``)."""
    from agentworks.vms.nodes import LiveVMNode, VMSiteNode

    row = db.get_vm(vm_name)
    assert row is not None
    site = VMSiteNode("proxmox", platform, (), object())  # type: ignore[arg-type]
    return LiveVMNode(db, config, object(), row, site)  # type: ignore[arg-type]


class _FakeAdminGuest:
    """The guest behind the admin's access: every command line is recorded and
    answers ok, so tmux probes / kills, group ops, and the user delete all
    proceed; a stale-socket presence test finds nothing."""

    def __init__(self) -> None:
        self.commands: list[str] = []

    def answer(self, call: Call) -> Result | None:
        cmd = command_line(call.request)
        if cmd is None or is_command_check(call.request):
            return None
        self.commands.append(cmd)
        # A stale-socket presence test finds nothing, and pgrep finds the account's processes gone.
        return guest_result(1 if owner_probe_line(cmd).startswith(("test -e ", "pgrep ")) else 0)


@pytest.fixture
def target(monkeypatch: pytest.MonkeyPatch) -> _FakeAdminGuest:
    """One recording guest behind the admin's access (its session teardown,
    grants' group ops, initializer's user delete), answering each request
    from its command line."""
    fake = _FakeAdminGuest()
    route_vm_access_to_guest(monkeypatch, fake.answer)
    return fake


@pytest.fixture
def synced(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Record (and neutralize) the operator SSH-config refresh."""
    calls: list[object] = []
    monkeypatch.setattr(
        "agentworks.ssh_config.sync_ssh_config",
        lambda *a, **k: calls.append(a),
    )
    return calls


# -- the derived graph (stated once for the trio) -----------------------------


def test_graph_is_the_live_vm_alone_for_the_trio(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    """delete / grant / revoke share one graph: the live VM from its
    row (vm-site + vm), union = the site's config secret only. No
    agent node exists (nothing agent-shaped is provisioned) and no
    env-chain target registers (none of the three composes runtime
    env), so the boundary is exactly the walk union."""
    from agentworks.bootstrap import build_registry
    from agentworks.orchestration.secrets import secret_union
    from agentworks.orchestration.walk import walk
    from agentworks.secrets.resolver import Resolver
    from agentworks.vms.nodes import live_vm_node

    config = make_config()
    _seed(db)
    vm = db.get_vm("box")
    assert vm is not None
    registry = build_registry(config)
    resolver = Resolver(config, registry, interaction=TtyInteractionPolicy.REFUSE)

    nodes = walk(live_vm_node(db, config, registry, vm))

    assert [n.key for n in nodes] == ["vm-site/proxmox", "vm/box"]
    assert secret_union(nodes) == ("proxmox-token",)

    for name in secret_union(nodes):
        resolver.register_name(name)
    resolver.resolve()
    assert set(resolver.values) == {"proxmox-token"}


# -- gate-prompt parity (the per-command carries) -----------------------------


def test_grant_reachable_vm_is_one_boundary_burst(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _reachable(monkeypatch, True)

    agent_grants.grant_workspaces(
        db, config, agent_name="a1", workspace_names=["ws1"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert resolve_counter == [["proxmox-token"]]
    assert db.has_any_grant("a1", "ws1")
    assert "Granted: ws1" in captured_output.info
    # The per-workspace lines stay info; the command's summary is a result().
    from agentworks.output import Role

    assert (Role.RESULT, 0, "Agent 'a1' granted access to 1 workspace") in (captured_output.lines)


def test_grant_stopped_vm_gate_burst_seeds_the_whole_union(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """No env targets, so the gate's just-in-time resolve covers the
    entire union: one burst, nothing twice, nothing after."""
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    events: list[str] = []
    _stop_the_vm(monkeypatch, events)

    agent_grants.grant_workspaces(
        db, config, agent_name="a1", workspace_names=["ws1"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert events == ["status", "status", "start", "tailscale"]  # the gate ran
    assert resolve_counter == [["proxmox-token"]]
    assert db.has_any_grant("a1", "ws1")


def test_revoke_reachable_vm_is_one_boundary_burst(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    db.insert_agent_grant("a1", "ws1", "explicit")
    _reachable(monkeypatch, True)

    agent_grants.revoke_workspaces(
        db, config, agent_name="a1", workspace_names=["ws1"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert resolve_counter == [["proxmox-token"]]
    assert not db.has_any_grant("a1", "ws1")
    assert "Revoked: ws1" in captured_output.info
    from agentworks.output import Role

    assert (Role.RESULT, 0, "Revoked 1 workspace grant from agent 'a1'") in (captured_output.lines)


def test_revoke_stopped_vm_gate_burst_seeds_the_whole_union(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    db.insert_agent_grant("a1", "ws1", "explicit")
    events: list[str] = []
    _stop_the_vm(monkeypatch, events)

    agent_grants.revoke_workspaces(
        db, config, agent_name="a1", workspace_names=["ws1"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert events == ["status", "status", "start", "tailscale"]
    assert resolve_counter == [["proxmox-token"]]
    assert not db.has_any_grant("a1", "ws1")


def test_delete_reachable_vm_is_one_boundary_burst(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    synced: list[object],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed(db)
    _reachable(monkeypatch, True)

    agent_manager.delete_agent(db, config, name="a1", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == [["proxmox-token"]]
    assert db.get_agent("a1") is None


def test_delete_on_a_vm_with_no_host_key_record_refuses_before_touching_the_row_or_the_vm(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    synced: list[object],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The remote cleanup is best-effort over SSH errors, so a missing record
    must refuse up front: deleting the row would orphan the VM-side user."""
    config = make_config()
    _seed(db)
    trust.remove("box")
    _reachable(monkeypatch, True)
    # The module stubs the SSH precondition; this test is about the real one.
    monkeypatch.setattr("agentworks.vms.manager.require_vm_ssh_boundary", _REAL_SSH_BOUNDARY)
    monkeypatch.setattr("agentworks.vms.manager.boundary.require_vm_ssh_boundary", _REAL_SSH_BOUNDARY)

    with pytest.raises(TrustMissing):
        agent_manager.delete_agent(db, config, name="a1", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_agent("a1") is not None
    assert target.commands == []
    assert resolve_counter == []
    assert synced == []


def test_delete_stopped_vm_gate_burst_seeds_the_whole_union(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    synced: list[object],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed(db)
    events: list[str] = []
    _stop_the_vm(monkeypatch, events)

    agent_manager.delete_agent(db, config, name="a1", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert events == ["status", "status", "start", "tailscale"]
    assert resolve_counter == [["proxmox-token"]]
    assert db.get_agent("a1") is None


# -- validation stays pre-gate ------------------------------------------------


def test_delete_sessions_lock_refuses_with_zero_resolves_and_zero_gate(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _seed_live_session(db, name="s1", ws="ws1", agent="a1")
    _no_gate(monkeypatch)

    with pytest.raises(StateError, match="has 1 session"):
        agent_manager.delete_agent(db, config, name="a1", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == []
    assert target.commands == []
    assert db.get_agent("a1") is not None


def test_delete_declined_confirm_aborts_with_zero_resolves_and_zero_gate(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed(db)
    _no_gate(monkeypatch)
    captured_output.confirm_response = False

    with pytest.raises(UserAbort, match="delete cancelled"):
        agent_manager.delete_agent(db, config, name="a1", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == []
    assert target.commands == []
    assert db.get_agent("a1") is not None


def test_grant_empty_request_fails_with_zero_resolves_and_zero_gate(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = make_config()
    _seed(db)
    _no_gate(monkeypatch)

    with pytest.raises(ValidationError, match="needs at least one workspace name"):
        agent_grants.grant_workspaces(
            db, config, agent_name="a1", workspace_names=[], interaction=TtyInteractionPolicy.REFUSE
        )

    assert resolve_counter == []
    assert target.commands == []


def test_revoke_unknown_agent_fails_with_zero_resolves_and_zero_gate(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = make_config()
    _seed(db)
    _no_gate(monkeypatch)

    with pytest.raises(NotFoundError, match="agent 'ghost' not found"):
        agent_grants.revoke_workspaces(
            db, config, agent_name="ghost", workspace_names=["ws1"], interaction=TtyInteractionPolicy.REFUSE
        )

    assert resolve_counter == []
    assert target.commands == []


# -- the operation scope reaches readiness ------------------------------------


def test_agent_scope_reaches_node_readiness(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    from agentworks.capabilities.base import ScopeLevel

    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _reachable(monkeypatch, True)
    scopes: list[OperationScope | None] = []
    real = ProxmoxPlatform.preflight

    def _recording(self: ProxmoxPlatform, ctx: RunContext) -> None:
        scopes.append(ctx.operation_scope)
        real(self, ctx)

    monkeypatch.setattr(ProxmoxPlatform, "preflight", _recording)

    agent_grants.grant_workspaces(
        db, config, agent_name="a1", workspace_names=["ws1"], interaction=TtyInteractionPolicy.REFUSE
    )

    (scope,) = scopes
    assert scope is not None
    assert scope.level is ScopeLevel.AGENT
    assert scope.vm == "box"
    assert scope.agent == "a1"
    assert scope.workspace is None and scope.session is None


# -- delete choreography (the standalone path) --------------------------------


def test_delete_choreography_end_to_end_standalone(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    synced: list[object],
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """The imperative delete shape, end to end: the live session is
    status-probed and killed, its row cascades, the group membership
    goes, the on-VM user delete runs, the agent row goes, and the
    operator SSH config refreshes; messages as at HEAD."""
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    db.insert_agent_grant("a1", "ws1", "explicit")
    _seed_live_session(db, name="s1", ws="ws1", agent="a1")
    _reachable(monkeypatch, True)
    monkeypatch.setattr(
        "agentworks.sessions.tmux.capture_tmux_server_fingerprint",
        lambda **kwargs: FingerprintProbe(
            ProbeStatus.PRESENT,
            TmuxServerFingerprint(
                pid=4242,
                boot_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                start_ticks=1,
            ),
        ),
    )
    monkeypatch.setattr(
        "agentworks.sessions.manager._teardown._prove_plan_runtime_absent",
        lambda plan: True,
    )

    agent_manager.delete_agent(db, config, name="a1", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert any("tmux -S /run/agentworks/agent-tmux-sockets/agt-a1/s1.sock kill-server" in c for c in target.commands)
    assert any("usermod -r -G ws-ws1 agt-a1" in c for c in target.commands)
    assert any("pkill -u agt-a1" in c for c in target.commands)
    assert any("userdel -r agt-a1" in c for c in target.commands)
    assert any("rm -rf -- /run/agentworks/agent-tmux-sockets/agt-a1" in c for c in target.commands)
    assert db.get_session("s1") is None
    assert db.get_agent("a1") is None
    assert len(synced) == 1
    assert "Deleting agent 'a1' on VM 'box'..." in captured_output.info
    assert "Agent 'a1' deleted" in captured_output.info
    assert "Deleted 1 session(s)" in captured_output.detail


SOCKET_DIR_REMOVAL = Command(("rm", "-rf", "--", "/run/agentworks/agent-tmux-sockets/agt-a1"), elevated=True)
PRIVATE_FILES_REMOVAL = Command(("rm", "-rf", "--", "/run/agentworks/feature-files/agt-a1"), elevated=True)
PKILL = Command(("pkill", "-u", "agt-a1"), elevated=True)
PGREP = Command(("pgrep", "-u", "agt-a1"), elevated=True)
USERDEL = Command(("userdel", "-r", "agt-a1"), elevated=True)


def _delete_on_recorder(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    failing: Command,
    outcome: Result | BaseException,
) -> list[Any]:
    from agentworks.agents import initializer as agent_initializer
    from agentworks.execution.oplog import OperationLogFile

    config = make_config()
    _seed(db)
    vm = db.get_vm("box")
    assert vm is not None
    recorder = install_access_recorder(monkeypatch)
    recorder.access().respond(failing, outcome)
    recorder.access().respond(PGREP, Result(Completed(1)))

    with contextlib.suppress(CommandFailed):
        agent_initializer.delete_agent_on_vm(
            vm, config, "agt-a1", agent_name="a1", logger=OperationLogFile("box", "test-delete-socket-dir")
        )

    requests = recorder.requests("run")
    assert all(request.elevated for request in requests)
    return requests


def test_delete_removes_the_agents_socket_dir_best_effort(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """``delete_agent_on_vm`` removes the per-agent tmux socket directory
    (the same path create derives via ``ensure_agent_socket_dir``) as root,
    best-effort (its status is not read), before the ``userdel``. Even when
    the removal fails it does not abort the delete."""
    requests = _delete_on_recorder(db, make_config, monkeypatch, SOCKET_DIR_REMOVAL, Result(Completed(1)))

    assert requests == [PKILL, SOCKET_DIR_REMOVAL, PGREP, PRIVATE_FILES_REMOVAL, USERDEL]
    assert captured_output.warnings == []


def test_delete_runtime_dirs_removal_runs_even_when_userdel_fails(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """Regression (#296): a failing ``userdel`` must not skip the
    removals. Because they run BEFORE it, the directories are already
    gone and do not re-orphan under the freed uid when ``userdel``
    fails."""
    requests = _delete_on_recorder(db, make_config, monkeypatch, USERDEL, Result(Completed(12)))

    assert requests == [PKILL, SOCKET_DIR_REMOVAL, PGREP, PRIVATE_FILES_REMOVAL, USERDEL]


def test_delete_keeps_the_account_when_its_private_files_are_not_removed(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """The directory can hold a secret an interrupted run left, which a later account given the uid could read."""
    requests = _delete_on_recorder(db, make_config, monkeypatch, PRIVATE_FILES_REMOVAL, Result(Completed(1)))

    assert requests == [PKILL, SOCKET_DIR_REMOVAL, PGREP, PRIVATE_FILES_REMOVAL]


def test_delete_nested_platform_path_reuses_the_callers_composition(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    target: _FakeAdminGuest,
    synced: list[object],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The nested-teardown seam: the caller hands its already-held VM
    NODE, whose gate has converged and holds the VM, so delete performs
    ZERO additional resolves and composes no second boundary (a status
    probe would be one); it trusts that gate and re-enters only the
    keepalive hold, reaching the platform through the node's site edge."""

    class _BoundPlatformStub:
        name = "proxmox"

        def __init__(self) -> None:
            self.holds = 0

        def vm_active(self, row: object, *, config: object | None = None) -> contextlib.AbstractContextManager[None]:
            self.holds += 1
            return contextlib.nullcontext()

        def status(self, row: object, ctx: object) -> VMStatus:
            raise AssertionError("nested delete must not probe status")

    config = make_config()
    _seed(db)
    _no_gate(monkeypatch)  # any boundary composition would probe status and fail
    _reachable(monkeypatch, True)
    bound = _BoundPlatformStub()
    vm_node = _node_holding(db, config, bound)

    agent_manager.delete_agent(
        db, config, name="a1", force=True, yes=True, vm_node=vm_node, interaction=TtyInteractionPolicy.REFUSE
    )

    assert resolve_counter == []  # nothing resolved beyond the caller's pass
    assert bound.holds == 1  # the hold was re-entered, nothing else
    assert db.get_agent("a1") is None
    assert any("userdel -r agt-a1" in c for c in target.commands)


def test_delete_nested_rejects_a_mismatched_vm_node(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    synced: list[object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enforce-invariants pin: a teardown must hand ``delete_agent`` the
    agent's OWN vm node. A node for a different VM would hold that VM
    active while the delete body issues SSH + DB work against the agent's
    real VM, a silent footgun; the lock raises a typed ``StateError``
    before the hold is ever entered."""
    config = make_config()
    _seed(db)  # a1 on 'box'
    # A live node for a DIFFERENT VM than a1's ('box').
    db.insert_vm("other", site="proxmox", hostname="other")
    db.update_vm_tailscale("other", "100.64.0.10")
    _no_gate(monkeypatch)  # nothing may probe status or hold the VM
    vm_node = _node_holding(db, config, object(), vm_name="other")

    with pytest.raises(StateError, match="teardown-wiring bug"):
        agent_manager.delete_agent(
            db, config, name="a1", force=True, yes=True, vm_node=vm_node, interaction=TtyInteractionPolicy.REFUSE
        )

    assert resolve_counter == []  # refused before any resolve
    assert db.get_agent("a1") is not None  # nothing was deleted
    assert synced == []  # the SSH-config refresh never ran


# -- grant / revoke choreography ----------------------------------------------


def test_grant_all_sets_flag_and_adds_every_vm_workspace(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _seed_workspace(db, vm_name="box", name="ws2")
    db.insert_vm("other", site="proxmox", hostname="other")
    _seed_workspace(db, vm_name="other", name="elsewhere")
    _reachable(monkeypatch, True)

    agent_grants.grant_workspaces(
        db, config, agent_name="a1", workspace_names=[], grant_all=True, interaction=TtyInteractionPolicy.REFUSE
    )

    row = db.get_agent("a1")
    assert row is not None and row.grant_all
    assert db.has_any_grant("a1", "ws1") and db.has_any_grant("a1", "ws2")
    assert not db.has_any_grant("a1", "elsewhere")  # other VM untouched
    assert any("usermod -aG ws-ws1 agt-a1" in c for c in target.commands)
    assert any("usermod -aG ws-ws2 agt-a1" in c for c in target.commands)
    assert not any("elsewhere" in c for c in target.commands)
    assert "Agent 'a1' granted access to all workspaces" in captured_output.info


def test_grant_missing_workspace_warns_and_skips(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _reachable(monkeypatch, True)

    agent_grants.grant_workspaces(
        db, config, agent_name="a1", workspace_names=["ws1", "nope"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert db.has_any_grant("a1", "ws1")
    assert not db.has_any_grant("a1", "nope")
    assert "workspace 'nope' not found, skipping" in captured_output.warnings
    assert "Granted: ws1" in captured_output.info


def test_revoke_named_workspace_with_implicit_access_keeps_membership(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """Revoking the explicit grant while a session's implicit grant
    remains keeps the group membership (it backs the remaining grant)
    and says so."""
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    db.insert_agent_grant("a1", "ws1", "explicit")
    db.insert_agent_grant("a1", "ws1", "implicit", session_name="s1")
    _reachable(monkeypatch, True)

    agent_grants.revoke_workspaces(
        db, config, agent_name="a1", workspace_names=["ws1"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert db.has_any_grant("a1", "ws1")  # the implicit grant survives
    assert not any(c.startswith("usermod -r") for c in target.commands)
    assert "Revoked: ws1 (still has implicit access via sessions)" in captured_output.info


def test_revoke_all_warns_about_remaining_implicit_access(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """revoke --all clears the flag and every explicit grant, removes the
    agent from the group of any workspace with no grant left, and warns
    about the workspaces still implicitly reachable via sessions.

    Fixed behavior (issue #189): the granted-workspaces snapshot is now
    taken BEFORE the explicit rows are deleted, so a workspace whose only
    grant was explicit stays in the snapshot and its on-VM group
    membership is removed (what the help text implies). Previously the
    snapshot ran after the delete, so such a workspace was absent from it
    and its membership survived the revoke."""
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _seed_workspace(db, vm_name="box", name="ws2")
    db.update_agent_grant_all("a1", True)
    db.insert_agent_grant("a1", "ws1", "explicit")
    db.insert_agent_grant("a1", "ws1", "implicit", session_name="s1")
    db.insert_agent_grant("a1", "ws2", "explicit")
    _reachable(monkeypatch, True)

    agent_grants.revoke_workspaces(
        db, config, agent_name="a1", workspace_names=[], revoke_all=True, interaction=TtyInteractionPolicy.REFUSE
    )

    row = db.get_agent("a1")
    assert row is not None and not row.grant_all
    assert db.has_any_grant("a1", "ws1")  # implicit survives
    assert not db.has_any_grant("a1", "ws2")
    # ws2's only grant was explicit, so with it gone the agent is removed
    # from ws2's group; ws1 still has its implicit grant, so it is not.
    assert any("usermod -r -G ws-ws2 agt-a1" in c for c in target.commands)
    assert not any("ws-ws1" in c for c in target.commands)
    assert "All explicit grants revoked for agent 'a1'" in captured_output.info
    assert "agent still has implicit access via sessions to: ws1" in captured_output.warnings


def test_revoke_all_leaves_no_grant_from_a_workspace_create_beside_it(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A workspace created while the revoke runs is granted by its own grant-all
    pass. Revoke clears the flag before it lists the agent's grants, so that
    pass either sees the flag cleared or wrote a row the list then holds; here
    it runs just after the list, and grants nothing."""
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    db.update_agent_grant_all("a1", True)
    db.insert_agent_grant("a1", "ws1", "explicit")
    _reachable(monkeypatch, True)
    listed = db.list_granted_workspaces

    def list_then_create(agent_name: str) -> list[str]:
        granted = listed(agent_name)
        _seed_workspace(db, vm_name="box", name="late")
        vm = db.get_vm("box")
        assert vm is not None
        agent_grants.materialize_grant_all_agents(db, config, vm, "late")
        return granted

    monkeypatch.setattr(db, "list_granted_workspaces", list_then_create)
    agent_grants.revoke_workspaces(
        db, config, agent_name="a1", workspace_names=[], revoke_all=True, interaction=TtyInteractionPolicy.REFUSE
    )

    assert db.list_agent_grants("a1") == []
    assert not any("usermod -aG ws-late" in c for c in target.commands)


def test_delete_asks_and_resolves_with_nothing_locked_then_refuses_a_session_added_since(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The confirmation named no sessions; one created after it is not what
    the operator confirmed, so the delete refuses before any VM work."""
    from agentworks import output as output_mod
    from agentworks.errors import StateConflictError
    from agentworks.native_locks import native_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.secrets.resolver import Resolver

    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _reachable(monkeypatch, True)
    unlocked: list[str] = []

    def confirm(message: str, default: bool = False) -> bool:
        with native_locks(db.path, vm_exclusive("box")):
            unlocked.append("confirm")
        return True

    resolve = Resolver.resolve

    def resolve_then_a_session_appears(self: Resolver) -> None:
        with native_locks(db.path, vm_exclusive("box")):
            unlocked.append("resolve")
        resolve(self)
        _seed_live_session(db, name="late", ws="ws1", agent="a1")

    monkeypatch.setattr(output_mod, "confirm", confirm)
    monkeypatch.setattr(Resolver, "resolve", resolve_then_a_session_appears)

    with pytest.raises(StateConflictError):
        agent_manager.delete_agent(db, config, name="a1", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert unlocked == ["confirm", "resolve"]
    assert target.commands == []
    assert db.get_agent("a1") is not None


# -- the lock set rebuilt under itself ------------------------------------------


def test_grant_all_refuses_a_workspace_created_between_its_probe_and_its_lock(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.errors import StateConflictError
    from tests.conftest import change_after_probe

    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _reachable(monkeypatch, True)
    ran = change_after_probe(monkeypatch, lambda: _seed_workspace(db, vm_name="box", name="late"))

    with pytest.raises(StateConflictError):
        agent_grants.grant_workspaces(
            db, config, agent_name="a1", workspace_names=[], grant_all=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert ran
    row = db.get_agent("a1")
    assert row is not None and not row.grant_all
    assert not any(c.startswith("usermod") for c in target.commands)


def test_revoke_all_refuses_a_workspace_created_between_its_probe_and_its_lock(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A named revoke locks the grants it names whatever the rows say; ``--all`` locks every workspace it reads."""
    from agentworks.errors import StateConflictError
    from tests.conftest import change_after_probe

    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    db.insert_agent_grant("a1", "ws1", "explicit")
    _reachable(monkeypatch, True)
    ran = change_after_probe(monkeypatch, lambda: _seed_workspace(db, vm_name="box", name="late"))

    with pytest.raises(StateConflictError):
        agent_grants.revoke_workspaces(
            db, config, agent_name="a1", workspace_names=[], revoke_all=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert ran
    assert db.has_any_grant("a1", "ws1")
    assert not any(c.startswith("usermod") for c in target.commands)


def test_delete_removes_a_membership_granted_between_its_probe_and_its_lock(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    synced: list[object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.conftest import change_after_probe

    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _reachable(monkeypatch, True)
    ran = change_after_probe(monkeypatch, lambda: db.insert_agent_grant("a1", "ws1", "explicit"))

    agent_manager.delete_agent(db, config, name="a1", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert ran
    assert db.get_agent("a1") is None
    assert any("usermod -r -G ws-ws1 agt-a1" in c for c in target.commands)


def test_delete_tears_down_the_session_rows_as_they_are_under_its_lock(
    db: Database,
    make_config,  # noqa: ANN001
    target: _FakeAdminGuest,
    synced: list[object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A session whose recorded runtime changed after the confirmation is torn down by its current row."""
    from agentworks.secrets.resolver import Resolver
    from agentworks.sessions import manager as sessions_manager

    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    _seed_live_session(db, name="s1", ws="ws1", agent="a1")
    _reachable(monkeypatch, True)
    resolve = Resolver.resolve

    def resolve_then_the_session_restarts(self: Resolver) -> None:
        resolve(self)
        before = db.get_session("s1")
        assert before is not None
        db.update_session_runtime(
            "s1",
            socket_path=before.socket_path,
            pid=5151,
            boot_id=before.boot_id,
            tmux_server_start_ticks=before.tmux_server_start_ticks,
        )

    monkeypatch.setattr(Resolver, "resolve", resolve_then_the_session_restarts)
    monkeypatch.setattr(sessions_manager, "ensure_pids_batch", lambda sessions, **k: sessions)
    torn_down: list[int | None] = []

    monkeypatch.setattr(
        sessions_manager, "_teardown_session", lambda session, **k: torn_down.append(getattr(session, "pid", None))
    )

    agent_manager.delete_agent(db, config, name="a1", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert torn_down == [5151]
    assert db.get_agent("a1") is None
