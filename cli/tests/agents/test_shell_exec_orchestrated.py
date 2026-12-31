"""``agent shell`` / ``agent exec`` through the orchestrated model:
the derived graph with the env-target seam (agent env secrets join the
boundary via target registration, never the walk union), the
gate-prompt parity carries (these commands DO open the activation
gate), the pre-gate authz validation pins, and the VM scope reaching
node readiness.

Real config, registry, resolver, and backend loop (env-var backend);
the platform's backend power ops, the reachability probe, and the
recording ``VMAccess`` (``vm_access_recorder``) are the fakes.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from agentworks.agents import manager as agent_manager
from agentworks.db import Database, DesiredRuntimeState, VMStatus
from agentworks.errors import AuthorizationError, StateConflictError, ValidationError
from agentworks.execution.access import Agent
from agentworks.execution.requests import Script, Shell
from agentworks.instance_specs import parse_instance_spec
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity

if TYPE_CHECKING:
    from agentworks.capabilities.base import OperationScope, RunContext
    from agentworks.execution.requests import TerminalRequest
    from tests.vm_access_support import AccessRecorder

AGENT = Agent("a1", "agt-a1")


@pytest.mark.windows
@pytest.mark.parametrize("operation", ["shell", "exec"])
@pytest.mark.parametrize(
    "change", ["agent", "vm-identity", "vm-intent", "vm-template", "vm-admin-template", "late-vm-address", "unchanged"]
)
def test_direct_access_checks_original_incarnation_after_secret_preparation(
    db: Database,
    make_config,
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    change: str,
) -> None:
    from agentworks.agents.manager import access as access_module
    from agentworks.secrets.resolver import Resolver

    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    _reachable(monkeypatch, True)
    prepared = db.get_agent("a1")
    assert prepared is not None
    resolve = Resolver.resolve
    observed = []

    def resolve_then_replace(resolver: Resolver) -> None:
        resolve(resolver)
        assert vm_access_recorder.calls == []
        with closing(Database(db.path)) as other:
            if change == "agent":
                other.delete_agent("a1")
                replacement = other.insert_agent("a1", "box", "agt-a1", template="default")
                assert replacement.agent_uuid != prepared.agent_uuid
                assert (replacement.vm_name, replacement.linux_user, replacement.template, replacement.grant_all) == (
                    prepared.vm_name,
                    prepared.linux_user,
                    prepared.template,
                    prepared.grant_all,
                )
            elif change == "vm-identity":
                other._conn.execute("UPDATE vms SET vm_uuid = ? WHERE name = 'box'", (str(uuid4()),))
                other._conn.commit()
            elif change == "vm-intent":
                vm = other.get_vm("box")
                assert vm is not None
                other.set_vm_desired_runtime_state("box", DesiredRuntimeState.ON_DEMAND, expected_vm_uuid=vm.vm_uuid)
            elif change == "vm-template":
                other._conn.execute("UPDATE vms SET template = 'changed' WHERE name = 'box'")
                other._conn.commit()
            elif change == "vm-admin-template":
                other.update_vm_admin_template("box", "changed")
            elif change == "late-vm-address":
                other.update_vm_tailscale("box", "100.64.0.10")
        observed.append(change)

    monkeypatch.setattr(Resolver, "resolve", resolve_then_replace)
    boundary = vm_manager.gated_vm_boundary

    @contextmanager
    def refreshed_boundary(*args, **kwargs):
        with boundary(*args, **kwargs) as (node, resolver, context):
            # A refreshed row cannot authorize a different incarnation or
            # declaration. A post-admission address change must also refuse.
            admitted = node.row if change == "late-vm-address" else db.get_vm("box")
            yield SimpleNamespace(row=admitted), resolver, context

    monkeypatch.setattr(access_module, "gated_vm_boundary", refreshed_boundary)

    def access() -> int:
        if operation == "shell":
            return agent_manager.shell_agent(db, config, name="a1", interaction=TtyInteractionPolicy.REFUSE)
        return agent_manager.exec_agent(
            db, config, name="a1", command=["true"], interaction=TtyInteractionPolicy.REFUSE
        )

    if change == "unchanged":
        assert access() == 0
        assert vm_access_recorder.requests("attach" if operation == "shell" else "stream")
    else:
        with pytest.raises(StateConflictError) as refused:
            access()
        assert refused.value.entity_kind == ("agent" if change == "agent" else "vm")
        assert vm_access_recorder.calls == []
    assert observed == [change]


# An agent template with an env-block secret reference: a RUNTIME
# input for these commands, joining the boundary through the
# env-target registration (one prompt session with the site secret),
# never through the walk union.
AGENT_ENV_TEMPLATE = ManifestDoc(
    "agent-template",
    "default",
    {"env": {"AGENT_TOKEN": {"secret": "agent-env-secret"}}},
)


@pytest.fixture(autouse=True)
def _env_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AW_SECRET_AGENT_ENV_SECRET", "agent-env-val")
    stub_vm_ssh_identity(monkeypatch)


def _seed(db: Database) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")
    db.insert_agent("a1", "box", "agt-a1", template="default")


def _seed_workspace(db: Database, *, vm_name: str, name: str) -> None:
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES (?, ?, ?, ?)",
        (name, vm_name, f"/srv/{name}", f"ws-{name}"),
    )
    db._conn.commit()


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


# -- the derived graph and the env-target seam --------------------------------


def test_graph_derives_from_row_and_env_joins_via_targets(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    """The agent shell / exec graph is the live VM alone (vm-site +
    vm): no agent node exists (nothing about the agent is provisioned
    here), so the walk union is the site's config secret ONLY. The
    agent template's env secret enters the boundary through the target
    registration seam, NOT the union."""
    from agentworks.bootstrap import build_registry
    from agentworks.orchestration.secrets import secret_union
    from agentworks.orchestration.walk import walk
    from agentworks.secrets.resolver import Resolver
    from agentworks.vms.nodes import live_vm_node

    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    vm = db.get_vm("box")
    agent = db.get_agent("a1")
    assert vm is not None and agent is not None
    registry = build_registry(config)
    resolver = Resolver(config, registry, interaction=TtyInteractionPolicy.REFUSE)

    nodes = walk(live_vm_node(db, config, registry, vm))

    assert [n.key for n in nodes] == ["vm-site/proxmox", "vm/box"]
    assert secret_union(nodes) == ("proxmox-token",)

    for name in secret_union(nodes):
        resolver.register_name(name)
    scopes = agent_manager._resolve_agent_direct_env_scopes(db, registry, vm, agent)
    resolver.register_targets([scopes.target(label="agent-shell=a1")])
    resolver.resolve()
    assert set(resolver.values) == {"proxmox-token", "agent-env-secret"}


def test_direct_agent_scopes_compose_stored_vm_workspace_and_agent_overlays(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    from agentworks.bootstrap import build_registry

    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    for kind, name, key in (
        ("vm", "box", "VM_SPEC"),
        ("workspace", "ws1", "WORKSPACE_SPEC"),
        ("agent", "a1", "AGENT_SPEC"),
    ):
        if kind == "vm":
            from agentworks.instance_specs import parse_vm_instance_specs

            vm_overlays = parse_vm_instance_specs(f'{{"env":{{"{key}":"set"}}}}', None)
            assert vm_overlays is not None
            payload = vm_overlays.payload
        else:
            payload = parse_instance_spec(kind, f'{{"env":{{"{key}":"set"}}}}').payload  # type: ignore[arg-type]
        db.instance_state.put_desired_overlay(kind, name, payload)  # type: ignore[arg-type]

    vm = db.get_vm("box")
    agent = db.get_agent("a1")
    workspace = db.get_workspace("ws1")
    assert vm is not None and agent is not None and workspace is not None

    scopes = agent_manager._resolve_agent_direct_env_scopes(
        db,
        build_registry(config),
        vm,
        agent,
        ws=workspace,
    )

    assert scopes.vm.env()["VM_SPEC"].value == "set"
    assert scopes.workspace is not None
    assert scopes.workspace.env()["WORKSPACE_SPEC"].value == "set"
    assert scopes.agent is not None
    assert scopes.agent.env()["AGENT_SPEC"].value == "set"


def test_console_sidecar_env_composes_stored_live_overlays(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    from agentworks.bootstrap import build_registry
    from agentworks.db import SessionMode
    from agentworks.sessions import multi_console

    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")
    db.insert_session("s1", "ws1", "default", SessionMode.AGENT, "a1", socket_path="/tmp/s1.sock")
    for kind, name, key in (
        ("vm", "box", "VM_SPEC"),
        ("workspace", "ws1", "WORKSPACE_SPEC"),
        ("agent", "a1", "AGENT_SPEC"),
    ):
        if kind == "vm":
            from agentworks.instance_specs import parse_vm_instance_specs

            vm_overlays = parse_vm_instance_specs(f'{{"env":{{"{key}":"set"}}}}', None)
            assert vm_overlays is not None
            payload = vm_overlays.payload
        else:
            payload = parse_instance_spec(kind, f'{{"env":{{"{key}":"set"}}}}').payload  # type: ignore[arg-type]
        db.instance_state.put_desired_overlay(kind, name, payload)  # type: ignore[arg-type]

    vm = db.get_vm("box")
    session = db.get_session("s1")
    assert vm is not None and session is not None

    env = multi_console._resolve_pane_env(
        db,
        build_registry(config),
        values={"agent-env-secret": "agent-env-val"},
        vm=vm,
        session=session,
        pane_user="agt-a1",
        is_admin_pane=False,
    )

    assert env["VM_SPEC"] == "set"
    assert env["WORKSPACE_SPEC"] == "set"
    assert env["AGENT_SPEC"] == "set"


# -- gate-prompt parity (the per-command carries) -----------------------------


def test_shell_reachable_vm_is_one_boundary_burst(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    _reachable(monkeypatch, True)

    # shell_agent returns the interactive exit code; the CLI owns process exit.
    assert agent_manager.shell_agent(db, config, name="a1", interaction=TtyInteractionPolicy.REFUSE) == 0

    assert len(resolve_counter) == 1
    assert sorted(resolve_counter[0]) == ["agent-env-secret", "proxmox-token"]
    (request,) = vm_access_recorder.requests("attach")
    assert request.cwd is None  # the agent's home: an interactive login shell, no command
    assert request.env.get("AGENT_TOKEN") == "agent-env-val"


def test_shell_stopped_vm_gate_burst_then_boundary_burst(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    events: list[str] = []
    _stop_the_vm(monkeypatch, events)

    assert agent_manager.shell_agent(db, config, name="a1", interaction=TtyInteractionPolicy.REFUSE) == 0

    assert events == ["status", "status", "start", "tailscale"]  # the gate ran
    assert resolve_counter == [["proxmox-token"], ["agent-env-secret"]]
    assert len(vm_access_recorder.requests("attach")) == 1


def test_exec_stopped_vm_gate_burst_then_boundary_burst(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    events: list[str] = []
    _stop_the_vm(monkeypatch, events)

    rc = agent_manager.exec_agent(
        db, config, name="a1", command=["echo", "hi"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert rc == 0
    assert events == ["status", "status", "start", "tailscale"]
    assert resolve_counter == [["proxmox-token"], ["agent-env-secret"]]
    (request,) = vm_access_recorder.requests("stream")
    assert isinstance(request, Script)
    assert (request.shell, request.login) == (Shell.USER_DEFAULT, True)  # a login shell, so the agent's PATH is set up
    assert request.env.get("AGENT_TOKEN") == "agent-env-val"


def test_exec_composes_the_agents_emitted_env_and_never_the_admins(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    from agentworks.feature_setup.model import FeatureRecord, FeatureSetupState
    from agentworks.feature_setup.state import write_feature_setup

    def record(component: str, **env: str) -> FeatureRecord:
        return FeatureRecord(component=component, feature="double", config={}, complete=True, emitted_env=env)  # type: ignore[arg-type]

    config = make_config()
    _seed(db)
    _reachable(monkeypatch, True)
    on_vm = FeatureSetupState(records=(record("vm", FROM_VM="vm"), record("admin", WHO="admin", ADMIN_ONLY="x")))
    write_feature_setup(db, "vm", "box", on_vm, operation="fixture")
    write_feature_setup(
        db, "agent", "a1", FeatureSetupState(records=(record("agent", WHO="agent"),)), operation="fixture"
    )

    rc = agent_manager.exec_agent(db, config, name="a1", command=["true"], interaction=TtyInteractionPolicy.REFUSE)

    assert rc == 0
    (request,) = vm_access_recorder.requests("stream")
    assert (request.env["FROM_VM"], request.env["WHO"]) == ("vm", "agent")
    assert "ADMIN_ONLY" not in request.env


# -- identity: the agent's own account, not the admin's ------------------------


def test_agent_exec_probes_and_runs_as_the_agent(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed(db)
    _reachable(monkeypatch, True)

    rc = agent_manager.exec_agent(
        db, config, name="a1", command=["echo", "hi"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert rc == 0
    assert vm_access_recorder.operations == [
        ("a1", "run"),
        ("a1", "stream"),
    ]  # the admin was never asked to do anything
    assert ("box", AGENT) in vm_access_recorder.built


def test_agent_shell_probes_and_attaches_as_the_agent(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    config = make_config()
    _seed(db)
    _reachable(monkeypatch, True)

    assert agent_manager.shell_agent(db, config, name="a1", interaction=TtyInteractionPolicy.REFUSE) == 0

    assert vm_access_recorder.operations == [("a1", "run"), ("a1", "attach")]
    assert ("box", AGENT) in vm_access_recorder.built


# -- validation stays pre-gate ------------------------------------------------


def _no_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    def _status_must_not_run(self: ProxmoxPlatform, row: object) -> VMStatus:
        raise AssertionError("the gate ran for a command that must fail pre-gate")

    monkeypatch.setattr(ProxmoxPlatform, "status", _status_must_not_run)
    _reachable(monkeypatch, False)


def test_exec_dash_prefixed_command_fails_with_zero_resolves_and_zero_gate(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = make_config()
    _seed(db)
    _no_gate(monkeypatch)

    with pytest.raises(ValidationError, match="cannot start with '-'") as exc_info:
        agent_manager.exec_agent(
            db, config, name="a1", command=["--workspace", "ws1", "pwd"], interaction=TtyInteractionPolicy.REFUSE
        )

    # The hint names the real workaround: the `--` separator (and the
    # `sh -c` fallback), not the misleading "put agentworks args first".
    hint = exc_info.value.hint or ""
    assert "put '--' before" in hint
    assert "sh -c" in hint
    assert resolve_counter == []
    assert vm_access_recorder.requests("stream") == []


def test_exec_double_dash_separator_runs_dash_led_command(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """`agent exec a1 -- --version` consumes the leading `--` separator
    and runs the dash-led remote command verbatim inside the login
    shell; the leading-dash guard steps aside."""
    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    _reachable(monkeypatch, True)

    rc = agent_manager.exec_agent(
        db, config, name="a1", command=["--", "--version"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert rc == 0
    (request,) = vm_access_recorder.requests("stream")
    assert request.source == "--version"


def test_exec_double_dash_separator_strips_only_the_first(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """Only ONE leading `--` is consumed; a later `--` is part of the
    remote command and is preserved verbatim inside the login shell."""
    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    _reachable(monkeypatch, True)

    rc = agent_manager.exec_agent(
        db, config, name="a1", command=["--", "git", "log", "--", "path"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert rc == 0
    (request,) = vm_access_recorder.requests("stream")
    assert request.source == "git log -- path"


def test_exec_double_dash_separator_preserves_an_adjacent_second(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """Back-to-back separators: only the FIRST `--` is consumed, so an
    immediately-adjacent second `--` survives as the remote command's
    own first token (mirror of the vm exec sibling case)."""
    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    _reachable(monkeypatch, True)

    rc = agent_manager.exec_agent(
        db, config, name="a1", command=["--", "--", "x"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert rc == 0
    (request,) = vm_access_recorder.requests("stream")
    assert request.source == "-- x"


def test_exec_bare_flag_after_command_word_still_works(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """A flag that follows a command word (no separator needed) runs as
    before: `agent exec a1 free -m` is unaffected by the `--` handling."""
    config = make_config(manifests=[AGENT_ENV_TEMPLATE])
    _seed(db)
    _reachable(monkeypatch, True)

    rc = agent_manager.exec_agent(
        db, config, name="a1", command=["free", "-m"], interaction=TtyInteractionPolicy.REFUSE
    )

    assert rc == 0
    (request,) = vm_access_recorder.requests("stream")
    assert request.source == "free -m"


def test_exec_missing_command_after_double_dash_fails_pre_gate(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bare `--` with nothing after it is a missing command, rejected
    before any resolve or gate."""
    config = make_config()
    _seed(db)
    _no_gate(monkeypatch)

    with pytest.raises(ValidationError, match="missing command after '--'"):
        agent_manager.exec_agent(db, config, name="a1", command=["--"], interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == []
    assert vm_access_recorder.requests("stream") == []


def test_missing_grant_fails_with_zero_resolves_and_zero_gate(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The authz-bearing workspace resolution stays pre-gate: an
    ungranted workspace refuses before any prompt or VM start."""
    config = make_config()
    _seed(db)
    _seed_workspace(db, vm_name="box", name="ws1")  # no grant for a1
    _no_gate(monkeypatch)

    with pytest.raises(AuthorizationError, match="does not have access"):
        agent_manager.exec_agent(
            db, config, name="a1", command=["echo", "hi"], workspace_name="ws1", interaction=TtyInteractionPolicy.REFUSE
        )

    assert resolve_counter == []
    assert vm_access_recorder.requests("stream") == []


# -- the held-active span -----------------------------------------------------


def test_shell_interactive_runs_inside_the_held_active_span(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """keep_active parity: the interactive session runs INSIDE the
    gate's held-active span (the WSL2 keepalive anchor), which closes
    after it. The mirror of the vm-domain pin in
    tests/vms/test_shell_exec_orchestrated.py."""
    import contextlib as _contextlib

    config = make_config()
    _seed(db)
    _reachable(monkeypatch, True)
    events: list[str] = []

    @_contextlib.contextmanager
    def _recording_hold(self: ProxmoxPlatform, row: object, *, config: object = None):  # noqa: ANN202
        events.append("hold-open")
        try:
            yield
        finally:
            events.append("hold-close")

    monkeypatch.setattr(ProxmoxPlatform, "vm_active", _recording_hold)
    agent_access = vm_access_recorder.access(AGENT)
    attach = agent_access.attach

    def _tracking(request: TerminalRequest, *, clear_screen_on_exit: bool = False) -> int:
        events.append("interactive")
        return attach(request, clear_screen_on_exit=clear_screen_on_exit)

    agent_access.attach = _tracking  # type: ignore[method-assign]

    assert agent_manager.shell_agent(db, config, name="a1", interaction=TtyInteractionPolicy.REFUSE) == 0

    assert events == ["hold-open", "interactive", "hold-close"]


# -- the operation scope reaches readiness ------------------------------------


def test_agent_scope_reaches_node_readiness(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    from agentworks.capabilities.base import ScopeLevel

    config = make_config()
    _seed(db)
    _reachable(monkeypatch, True)
    scopes: list[OperationScope | None] = []
    real = ProxmoxPlatform.preflight

    def _recording(self: ProxmoxPlatform, ctx: RunContext) -> None:
        scopes.append(ctx.operation_scope)
        real(self, ctx)

    monkeypatch.setattr(ProxmoxPlatform, "preflight", _recording)

    agent_manager.exec_agent(db, config, name="a1", command=["echo", "hi"], interaction=TtyInteractionPolicy.REFUSE)

    (scope,) = scopes
    assert scope is not None
    assert scope.level is ScopeLevel.AGENT
    assert scope.vm == "box"
    assert scope.agent == "a1"
    assert scope.workspace is None and scope.session is None
