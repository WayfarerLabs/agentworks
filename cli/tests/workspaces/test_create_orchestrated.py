"""``workspace create`` through the orchestrated model: the derived
graph, the gate-prompt parity carry (the tracer's mirror shape), the
failure parity with the imperative command, and the WORKSPACE scope
reaching node readiness.

Real config, registry, resolver, and backend loop (env-var backend);
the platform's backend ops, the reachability probe, and the on-VM
mutation (the workspace VM backend) are the fakes.
"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.artifacts.application import ArtifactApplication
from agentworks.capabilities.base import RunContext
from agentworks.db import InitStatus
from agentworks.errors import ExternalError, StateError
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.vms import manager as vm_manager
from agentworks.workspaces import manager as workspace_manager
from tests.conftest import ManifestDoc, seed_vm_trust, stub_vm_ssh_identity
from tests.vm_access_support import answer_destination_identity

if TYPE_CHECKING:
    from agentworks.capabilities.base import OperationScope, RunContext
    from agentworks.db import Database

# A workspace template with an env-block secret reference: a RUNTIME
# input (delivered where sessions run), which must never join the
# provisioning union (the hermeticity pin).
WORKSPACE_ENV_TEMPLATE = ManifestDoc(
    "workspace-template",
    "default",
    {"env": {"WS_TOKEN": {"secret": "ws-env-secret"}}},
)


@pytest.fixture(autouse=True)
def _stub_ssh_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_vm_ssh_identity(monkeypatch)


@pytest.fixture
def mutation(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Fake the on-VM mutation (the workspace VM backend); capture what
    the realize body hands it."""
    captured: dict[str, Any] = {}

    def _fake_create(vm: Any, config: Any, ws_name: str, template: Any, *, logger: Any = None) -> str:
        captured["ws_name"] = ws_name
        captured["template"] = template.name
        return f"/srv/{ws_name}"

    monkeypatch.setattr("agentworks.workspaces.backends.vm.create_vm_workspace", _fake_create)
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.generate_vscode_workspace",
        lambda vm, config, ws_name, path: Path(f"/tmp/{ws_name}.code-workspace"),
    )
    return captured


def _seed_vm(db: Database) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")
    # The orchestrator's pre-gate _guard_vm_status refuses VMs that
    # never finished initializing, so the seeded row must be COMPLETE.
    db.update_vm_init_status("box", InitStatus.COMPLETE)


def _reachable(monkeypatch: pytest.MonkeyPatch, value: bool) -> None:
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: value)


def _stop_the_vm(monkeypatch: pytest.MonkeyPatch, events: list[str]) -> None:
    from agentworks.db import VMStatus as _VMStatus

    _reachable(monkeypatch, False)
    monkeypatch.setattr(
        ProxmoxPlatform,
        "status",
        lambda self, row, ctx: events.append("status") or _VMStatus.STOPPED,
    )
    monkeypatch.setattr(ProxmoxPlatform, "start", lambda self, row, ctx: events.append("start"))
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *a, **k: events.append("tailscale"))


def test_create_refuses_ssh_identity_before_activation_or_mutation(
    db: Database,
    make_config,  # noqa: ANN001
    mutation: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = make_config()
    _seed_vm(db)

    def refuse(*args: object, **kwargs: object) -> None:
        raise StateError("SSH identity refusal")

    monkeypatch.setattr(vm_manager, "require_vm_ssh_boundary", refuse)
    monkeypatch.setattr(
        "agentworks.orchestration.activation.activation_gate",
        lambda *args, **kwargs: pytest.fail("activation started before SSH identity refusal"),
    )

    with pytest.raises(StateError):
        workspace_manager.create_workspace(
            db,
            config,
            name="ws1",
            vm_name="box",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert mutation == {}
    assert db.get_workspace("ws1") is None


# -- the derived graph --------------------------------------------------------


def test_create_graph_derives_from_row_and_pending_name(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    """The pending workspace's graph: its only edge is the VM (whose
    row's site field is the vm-site edge), so the union is the site's
    config secret alone. The workspace template's env-block secret
    reference is a runtime input and stays OUT of the union (hermetic
    provisioning)."""
    from agentworks.bootstrap import build_registry
    from agentworks.orchestration.secrets import secret_union
    from agentworks.orchestration.walk import walk
    from agentworks.vms.nodes import live_vm_node
    from agentworks.workspaces.nodes import pending_workspace_node

    config = make_config(manifests=[WORKSPACE_ENV_TEMPLATE])
    _seed_vm(db)
    vm = db.get_vm("box")
    assert vm is not None
    registry = build_registry(config)

    vm_node = live_vm_node(db, config, registry, vm)
    pending = pending_workspace_node(db, config, "ws1", vm_node, None, interaction=TtyInteractionPolicy.REFUSE)
    nodes = walk(pending)

    assert [n.key for n in nodes] == ["vm-site/proxmox", "vm/box", "workspace/ws1"]
    assert secret_union(nodes) == ("proxmox-token",)


# -- gate-prompt parity (the per-command carry) -------------------------------


def test_create_stopped_vm_gate_resolves_once_and_seeds_the_boundary(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    mutation: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """workspace create on a stopped VM: the gate's just-in-time token
    resolve is the ONLY backend pass (the union is fully seeded by it,
    so the boundary contributes no pass of its own), nothing resolves
    twice or after, and the command completes. No phase banners: the
    imperative command never framed, and the realize body never
    frames."""
    config = make_config()
    _seed_vm(db)
    events: list[str] = []
    _stop_the_vm(monkeypatch, events)

    workspace_manager.create_workspace(db, config, name="ws1", vm_name="box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == [["proxmox-token"]]
    assert events == ["status", "status", "start", "tailscale"]  # the gate ran
    assert mutation["ws_name"] == "ws1"
    row = db.get_workspace("ws1")
    assert row is not None and row.workspace_path == "/srv/ws1"
    # The final info prints exactly once, from the realize body.
    assert sum("Workspace 'ws1' created" in m for m in captured_output.info) == 1
    assert not any(m.startswith("=== ") for m in captured_output.info)


def test_create_reachable_vm_fast_path_costs_no_gate_resolve(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    mutation: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The gate's fast path on a reachable VM: no just-in-time resolve
    at all, so the command's whole union rides ONE boundary burst."""
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)

    workspace_manager.create_workspace(db, config, name="ws1", vm_name="box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == [["proxmox-token"]]
    assert db.get_workspace("ws1") is not None


def test_create_with_spec_persists_owner_and_overlay_and_reports_set(
    db: Database,
    make_config,  # noqa: ANN001
    mutation: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.db.instance_state import VersionedPayload
    from agentworks.instance_specs import OverlayDisposition, OverlayOutcome

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    outcomes: list[OverlayOutcome] = []
    monkeypatch.setattr("agentworks.instance_specs.render_overlay_outcome", outcomes.append)

    workspace_manager.create_workspace(
        db,
        config,
        name="ws1",
        vm_name="box",
        spec='{"git_user_name":"Ada"}',
        interaction=TtyInteractionPolicy.REFUSE,
    )

    assert mutation["ws_name"] == "ws1"
    assert db.get_workspace("ws1") is not None
    stored = db.instance_state.get_desired_overlay("workspace", "ws1")
    assert stored is not None
    assert stored.payload == VersionedPayload(1, {"git_user_name": "Ada"})
    assert [(outcome.disposition, outcome.fields) for outcome in outcomes] == [
        (OverlayDisposition.SET, ("git_user_name",))
    ]


def test_create_bad_template_bails_before_any_prompt_or_start(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The bail-early precedence, pinned: cheap validation (an unknown
    template) fails BEFORE the gate and before any secret is touched,
    with zero resolve calls and zero gate events, even on a stopped
    VM. Validation relocated behind the gate would trip this."""
    config = make_config()
    _seed_vm(db)
    from agentworks.db import VersionedPayload

    db.instance_state.put_desired_overlay("vm", "box", VersionedPayload(2, {"future": True}))
    events: list[str] = []
    _stop_the_vm(monkeypatch, events)

    # An unknown template now raises the typed NotFoundError (rendered
    # cleanly by the CLI, not a traceback). This test pins the ORDER, not
    # the shape, so any AgentworksError naming the bad template satisfies
    # the bail-early precedence.
    from agentworks.errors import NotFoundError

    with pytest.raises(NotFoundError, match="nope"):
        workspace_manager.create_workspace(
            db, config, name="ws1", vm_name="box", template_name="nope", interaction=TtyInteractionPolicy.REFUSE
        )

    assert resolve_counter == []  # no prompt, no backend pass
    assert events == []  # no status probe, no start
    assert db.get_workspace("ws1") is None


def test_create_never_resolves_the_template_env_secret(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    mutation: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """End-to-end hermeticity: driving the real command against an
    env-bearing workspace template never resolves the env secret (a
    runtime input, delivered where sessions run), on top of the
    union-level pin above."""
    config = make_config(manifests=[WORKSPACE_ENV_TEMPLATE])
    _seed_vm(db)
    _reachable(monkeypatch, True)

    workspace_manager.create_workspace(db, config, name="ws1", vm_name="box", interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == [["proxmox-token"]]
    assert all("ws-env-secret" not in burst for burst in resolve_counter), (
        "the template env secret must never join a provisioning pass"
    )
    assert db.get_workspace("ws1") is not None


# -- failure parity -----------------------------------------------------------


def test_create_mutation_failure_cleans_up_and_leaves_no_row(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output,  # noqa: ANN001
) -> None:
    """The imperative rollback window, reproduced: a failure after the
    on-VM directory exists deletes it (the body's own cleanup), wraps
    in the same ExternalError, and no DB row ever exists; nothing else
    is unwound (there is nothing realized to unwind)."""
    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.create_vm_workspace",
        lambda vm, config_, ws_name, template, *, logger=None: f"/srv/{ws_name}",
    )

    def _boom(*a: Any, **k: Any) -> str:
        raise RuntimeError("ssh exploded")

    # Raise AFTER the directory exists (from the VS Code stub step) so
    # the cleanup path has partial state to remove.
    monkeypatch.setattr("agentworks.workspaces.backends.vm.generate_vscode_workspace", _boom)
    deletes: list[str] = []
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.delete_vm_workspace",
        lambda vm, config_, path, linux_group, *, logger=None: deletes.append(path),
    )

    with pytest.raises(ExternalError, match="creating workspace: RuntimeError: ssh exploded"):
        workspace_manager.create_workspace(
            db,
            config,
            name="ws1",
            vm_name="box",
            spec='{"git_user_name":"Ada"}',
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert deletes == ["/srv/ws1"]  # the body's partial-state cleanup ran
    assert db.get_workspace("ws1") is None
    assert db.instance_state.get_desired_overlay("workspace", "ws1") is None


# -- the operation scope reaches readiness ------------------------------------


def test_workspace_scope_reaches_node_readiness(
    db: Database,
    make_config,  # noqa: ANN001
    mutation: dict[str, Any],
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

    workspace_manager.create_workspace(db, config, name="ws1", vm_name="box", interaction=TtyInteractionPolicy.REFUSE)

    (scope,) = scopes
    assert scope is not None
    assert scope.level is ScopeLevel.WORKSPACE
    assert scope.vm == "box" and scope.workspace == "ws1"
    assert scope.agent is None and scope.session is None


def test_workspace_setup_joins_eager_env_and_follows_directory_creation(
    db, make_config, mutation, monkeypatch, resolve_counter, vm_access_recorder
):
    from agentworks.capabilities.harness_integration.shell import ShellIntegration
    from agentworks.harness_setup.state import read_native_setup

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    monkeypatch.setenv("AW_SECRET_PROJECT_TOKEN", "project-private")
    vm_access_recorder.answer = answer_destination_identity
    calls = []

    def setup(self, invocation):
        assert mutation["ws_name"] == "project"
        assert db.get_workspace("project") is None
        assert invocation.environment["PROJECT_TOKEN"] == "project-private"
        assert invocation.environment["AGENTWORKS_WORKSPACE"] == "project"
        assert "AGENTWORKS_AGENT" not in invocation.environment
        assert invocation.root == "/srv/project"
        calls.append(invocation)
        return ArtifactApplication()

    monkeypatch.setattr(ShellIntegration, "workspace_init", setup)
    workspace_manager.create_workspace(
        db,
        config,
        name="project",
        vm_name="box",
        spec='{"harness_integrations": {"shell": {}}, "env": {"PROJECT_TOKEN": {"secret": "project-token"}}}',
        interaction=TtyInteractionPolicy.REFUSE,
    )
    assert len(calls) == 1
    assert len(resolve_counter) == 1 and "project-token" in resolve_counter[0]
    assert read_native_setup(db, "workspace", "project").records[0].complete


def test_native_failure_preserves_workspace_and_continues_sibling_and_grants(
    db, make_config, mutation, monkeypatch, vm_access_recorder
):
    from dataclasses import replace

    from agentworks.capabilities.harness_integration.shell import ShellIntegration
    from agentworks.harness_setup.state import read_native_setup
    from agentworks.plugins.codex.harness_integration import CodexIntegration

    config = make_config()
    config = replace(config, enabled_system_plugins=(*config.enabled_system_plugins, "codex"))
    _seed_vm(db)
    _reachable(monkeypatch, True)
    db.insert_agent("dev", "box", "agt-dev", template="default", grant_all=True)
    vm_access_recorder.answer = answer_destination_identity
    events = []

    def fail_setup(self, invocation):
        assert mutation["ws_name"] == "project"
        events.append("shell")
        raise StateError("fixture native failure")

    def sibling_setup(self, invocation):
        events.append("codex")
        return ArtifactApplication()

    monkeypatch.setattr(ShellIntegration, "workspace_init", fail_setup)
    monkeypatch.setattr(CodexIntegration, "workspace_init", sibling_setup)
    monkeypatch.setattr("agentworks.agents.grants.add_to_workspace_group", lambda *a, **k: events.append("grant"))
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.delete_vm_workspace", lambda *a, **k: pytest.fail("workspace unwound")
    )
    monkeypatch.setattr("agentworks.workspaces.manager.create.resolve_program", lambda name: name)
    monkeypatch.setattr("agentworks.workspaces.manager.create.subprocess.run", lambda *a, **k: events.append("open"))
    with pytest.raises(StateError):
        workspace_manager.create_workspace(
            db,
            config,
            name="project",
            vm_name="box",
            open_vscode=True,
            spec='{"harness_integrations": {"shell": {}, "codex": {}}}',
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert events == ["shell", "codex", "grant", "open"]
    assert db.get_workspace("project") is not None
    assert db.has_any_grant("dev", "project")
    records = {record.integration: record for record in read_native_setup(db, "workspace", "project").records}
    assert not records["shell"].complete
    assert records["codex"].complete
    assert db.instance_state.get_desired_overlay("workspace", "project") is not None


def test_create_refuses_a_vm_layer_replaced_while_its_secrets_resolved(
    db: Database,
    make_config,  # noqa: ANN001
    mutation: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.errors import StateConflictError
    from agentworks.instance_specs import parse_instance_spec
    from agentworks.secrets.resolver import Resolver

    config = make_config()
    _seed_vm(db)
    _reachable(monkeypatch, True)
    resolve = Resolver.resolve

    def resolve_then_the_vm_layer_is_replaced(self: Resolver) -> None:
        resolve(self)
        db.instance_state.put_desired_overlay("vm", "box", parse_instance_spec("vm", '{"env":{"LATER":"y"}}').payload)

    monkeypatch.setattr(Resolver, "resolve", resolve_then_the_vm_layer_is_replaced)

    with pytest.raises(StateConflictError):
        workspace_manager.create_workspace(
            db, config, name="ws1", vm_name="box", interaction=TtyInteractionPolicy.REFUSE
        )

    assert db.get_workspace("ws1") is None
    assert "ws_name" not in mutation


@pytest.mark.parametrize(
    ("before", "after", "usable"),
    [
        (InitStatus.COMPLETE, InitStatus.IN_PROGRESS, False),
        (InitStatus.COMPLETE, InitStatus.FAILED, False),
        (InitStatus.COMPLETE, InitStatus.PARTIAL, True),
        (InitStatus.PARTIAL, InitStatus.COMPLETE, True),
    ],
)
def test_create_checks_vm_usability_after_resolving_secrets(
    db: Database,
    make_config,  # noqa: ANN001
    mutation: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    before: InitStatus,
    after: InitStatus,
    usable: bool,
) -> None:
    from agentworks.native_locks import native_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.secrets.resolver import Resolver

    config = make_config()
    _seed_vm(db)
    db.update_vm_init_status("box", before)
    _reachable(monkeypatch, True)
    resolve = Resolver.resolve

    def resolve_then_change_status(self: Resolver) -> None:
        resolve(self)
        with native_locks(db.path, vm_exclusive("box")):
            db.update_vm_init_status("box", after)

    monkeypatch.setattr(Resolver, "resolve", resolve_then_change_status)

    outcome = nullcontext() if usable else pytest.raises(StateError)
    with outcome as refusal:
        workspace_manager.create_workspace(
            db, config, name="ws1", vm_name="box", interaction=TtyInteractionPolicy.REFUSE
        )

    if refusal is not None:
        assert refusal.type is StateError
        assert (refusal.value.entity_kind, refusal.value.entity_name) == ("vm", "box")
    assert (db.get_workspace("ws1") is not None) is usable
    assert ("ws_name" in mutation) is usable
    current_vm = db.get_vm("box")
    assert current_vm is not None and current_vm.init_status == after.value
