"""The session / agent / workspace nodes: the four-way readiness fork,
the one-object-per-node target contract, the derived multi-consumer
graph, and the relocated ephemeral teardown bodies.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Annotated, cast

import pytest

from agentworks.capabilities.base import OperationScope, RunContext, ScopeLevel
from agentworks.capabilities.harness_integration import HarnessIntegration, HarnessLaunchIntent, HarnessStart
from agentworks.errors import ConfigError, StateError
from agentworks.owner_setup.outcomes import Redactor
from agentworks.schema import AgwModel, NonEmptyStr, SecretRef
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions.nodes import pending_session_node
from agentworks.sessions.templates import ResolvedSessionTemplate
from agentworks.vms.nodes import LiveVMNode, VMSiteNode
from tests.conftest import ManifestDoc, write_manifests
from tests.vm_access_support import RecordingVMAccess, command_check_access

if TYPE_CHECKING:
    from agentworks.capabilities.vm_platform import VMPlatform
    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.resources.registry import Registry
    from tests.conftest import CapturedOutput


class _Platform:
    name = "stub"


def _stub_config() -> Config:
    """A minimal config double for node construction. ``paths`` is the one
    attribute the graph reads at construction time (the pending workspace
    node derives its eventual VM-side path from it)."""
    return cast("Config", SimpleNamespace(paths=SimpleNamespace(vm_workspaces="/srv")))


def _vm_node(db: Database, name: str = "box") -> LiveVMNode:
    db.insert_vm(name, site="stub", hostname=name)
    row = db.get_vm(name)
    assert row is not None
    site = VMSiteNode("stub", cast("VMPlatform", _Platform()), (), cast("Registry", object()))
    return LiveVMNode(db, _stub_config(), cast("Registry", object()), row, site)


def _pending_agent(db: Database, vm: LiveVMNode, name: str = "dev"):
    from agentworks.agents.nodes import AgentTemplateNode, pending_agent_node
    from agentworks.agents.templates import ResolvedAgentTemplate

    template = AgentTemplateNode(ResolvedAgentTemplate(name="default"), ())
    return pending_agent_node(db, _stub_config(), name, template, vm, interaction=TtyInteractionPolicy.REFUSE)


def _session(
    db: Database,
    *,
    required: tuple[str, ...] = ("claude",),
    agent: object | None = None,
    admin: bool = False,
    vm: LiveVMNode | None = None,
):
    from agentworks.workspaces.nodes import pending_workspace_node

    vm_node = vm if vm is not None else _vm_node(db)
    workspace = pending_workspace_node(
        db, _stub_config(), "ws1", vm_node, None, interaction=TtyInteractionPolicy.REFUSE
    )
    template = ResolvedSessionTemplate(name="claude", harness_integration_config={"required_commands": list(required)})
    return pending_session_node(
        db,
        _stub_config(),
        "s1",
        template,
        agent=agent,  # type: ignore[arg-type]
        admin=admin,
        workspace=workspace,
        vm=vm_node,
        features=(),
    )


def _ctx(
    level: ScopeLevel = ScopeLevel.SESSION,
    *,
    agent_access: RecordingVMAccess | None = None,
    admin_access: RecordingVMAccess | None = None,
    agent: str | None = "dev",
    admin: bool = False,
) -> RunContext:
    if level is ScopeLevel.SESSION:
        scope = OperationScope(
            level=level,
            vm="box",
            workspace="ws1",
            session="s1",
            agent=agent,
            admin=admin,
        )
    else:
        scope = OperationScope(level=level)
    return RunContext(
        operation_scope=scope,
        agent_access=agent_access,
        admin_access=admin_access,
    )


# -- the four-way readiness fork ---------------------------------------------


def test_system_level_scan_skips_the_check(db: Database) -> None:
    """The level-driven SKIP branch's first real exercise: a
    system-scoped doctor scan reaching a session no-ops the
    required-commands check, even with no target at all, rather than
    erroring: out of scope for the level is legitimate, not a bug."""
    session = _session(db, agent=None, admin=True)
    session.preflight(_ctx(ScopeLevel.SYSTEM))  # no probe, no raise
    session.runup(_ctx(ScopeLevel.SYSTEM))  # still nothing


def test_scope_less_context_is_a_loud_error(db: Database) -> None:
    """A context with NO scope is an orchestrator bug, not an
    out-of-scope level: skipping would silently disable the check
    forever (the imperative call always ran)."""
    session = _session(db, agent=None, admin=True)
    with pytest.raises(StateError, match="no operation scope"):
        session.preflight(RunContext())


def test_pending_target_defers_then_probes_after_the_flip(db: Database) -> None:
    """Defer-then-probe, and the one-object contract in action: the
    check watches the SAME agent object the log flips, so realization
    is observed without rewiring."""
    vm = _vm_node(db)
    agent = _pending_agent(db, vm)
    session = _session(db, agent=agent, vm=vm)
    probe = command_check_access()

    session.preflight(_ctx(agent_access=probe))
    assert probe.requests() == []  # pending target: deferred

    agent.mark_realized()  # the orchestrator's flip, same object
    session.runup(_ctx(agent_access=probe))
    assert len(probe.requests()) == 1  # probed exactly once, post-flip


def test_realized_target_probes_at_preflight(db: Database) -> None:
    """The earlier-failure win for existing agents: in scope and
    realized probes NOW, pre-resolve, and fires only once."""
    vm = _vm_node(db)
    agent = _pending_agent(db, vm)
    agent.mark_realized()
    session = _session(db, agent=agent, vm=vm)
    probe = command_check_access()

    session.preflight(_ctx(agent_access=probe))
    assert len(probe.requests()) == 1
    session.runup(_ctx(agent_access=probe))
    assert len(probe.requests()) == 1  # fired once


def test_missing_command_is_a_typed_error(db: Database) -> None:
    vm = _vm_node(db)
    agent = _pending_agent(db, vm)
    agent.mark_realized()
    session = _session(db, required=("claude", "rg"), agent=agent, vm=vm)
    probe = command_check_access(missing={"rg"})

    with pytest.raises(StateError, match="requires 'rg'") as exc:
        session.preflight(_ctx(agent_access=probe))
    assert "agent 'dev'" in str(exc.value)
    assert "--template" in (exc.value.hint or "")


def test_admin_mode_probes_through_the_admin_access(db: Database) -> None:
    session = _session(db, agent=None, admin=True)
    probe = command_check_access()
    session.preflight(_ctx(agent=None, admin=True, admin_access=probe))
    assert len(probe.requests()) == 1


def test_admin_mode_error_names_the_vm(db: Database) -> None:
    """Label parity with the imperative call sites: admin sessions
    name the VM, not the agent."""
    session = _session(db, agent=None, admin=True)
    probe = command_check_access(missing={"claude"})
    with pytest.raises(StateError, match="requires 'claude'") as exc:
        session.preflight(_ctx(agent=None, admin=True, admin_access=probe))
    assert "for VM 'box'." in str(exc.value)


@pytest.mark.parametrize("admin_mode", [False, True])
def test_missing_transport_defers_at_preflight_and_is_loud_at_runup(db: Database, admin_mode: bool) -> None:
    """A probe-ready target with no transport on the command-start
    context defers (the stage's timing did not carry it); the op-start
    context must carry it, so runup without one is a loud error. Same
    shape in agent and admin mode."""
    vm = _vm_node(db)
    if admin_mode:
        session = _session(db, agent=None, admin=True, vm=vm)
        ctx = _ctx(agent=None, admin=True)
    else:
        agent = _pending_agent(db, vm)
        agent.mark_realized()
        session = _session(db, agent=agent, vm=vm)
        ctx = _ctx()

    session.preflight(ctx)  # no transport: defer, no raise
    with pytest.raises(StateError, match="op-start context"):
        session.runup(ctx)


# -- the factory contracts ---------------------------------------------------


def test_session_factory_requires_exactly_one_launch_identity(
    db: Database,
) -> None:
    vm = _vm_node(db)
    with pytest.raises(StateError, match="exactly one"):
        _session(db, agent=None, admin=False, vm=vm)
    agent = _pending_agent(db, vm)
    with pytest.raises(StateError, match="exactly one"):
        _session(db, agent=agent, admin=True, vm=vm)


def test_session_deps_carry_the_same_agent_object(db: Database) -> None:
    vm = _vm_node(db)
    agent = _pending_agent(db, vm)
    session = _session(db, agent=agent, vm=vm)
    assert session.deps()[0] is agent


# -- the derived multi-consumer graph ----------------------------------------


def test_session_create_graph_shares_one_vm_node(db: Database) -> None:
    """The first true diamond: workspace, agent, and session all reach
    the SAME VM node object; the walk visits it once and yields
    dependencies before dependents. The agent's git-credential edges
    enter through its template (the graph replaces the hand-rolled
    ephemeral fold)."""
    from agentworks.agents.nodes import AgentTemplateNode, pending_agent_node
    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.git_credentials.nodes import GitCredentialNode
    from agentworks.orchestration.walk import walk
    from agentworks.workspaces.nodes import pending_workspace_node

    vm = _vm_node(db)
    provider = SimpleNamespace(
        owner_name="gh",
        secret_name="git-token-gh",
        preflight=lambda ctx: None,
        runup=lambda ctx: None,
    )
    cred = GitCredentialNode(
        "gh",
        provider,  # type: ignore[arg-type]
        (SimpleNamespace(name="git-token-gh", usage="the auth token"),),  # type: ignore[arg-type]
        cast("Registry", object()),
    )
    template = AgentTemplateNode(ResolvedAgentTemplate(name="default", git_credentials=["gh"]), (cred,))
    agent = pending_agent_node(db, _stub_config(), "dev", template, vm, interaction=TtyInteractionPolicy.REFUSE)
    workspace = pending_workspace_node(db, _stub_config(), "ws1", vm, None, interaction=TtyInteractionPolicy.REFUSE)
    session = pending_session_node(
        db,
        _stub_config(),
        "s1",
        ResolvedSessionTemplate(name="claude"),
        agent=agent,
        admin=False,
        workspace=workspace,
        vm=vm,
        features=(),
    )

    nodes = walk(session)
    assert [n.key for n in nodes] == [
        "git-credential/gh",
        "agent-template/default",
        "vm-site/stub",
        "vm/box",
        "agent/dev",
        "workspace/ws1",
        "session/s1",
    ]
    from agentworks.orchestration.secrets import secret_union

    assert secret_union(nodes) == ("git-token-gh",)


# -- the harness_integration_config secret references (#305) -----------------


class _ScannerConfig(AgwModel):
    """A harness config that NAMES a secret, with a constant default."""

    api_key: Annotated[
        NonEmptyStr,
        SecretRef(usage="the scanner API key", default_template="scanner-api-key"),
    ]


class _SecretHarnessIntegration(HarnessIntegration):
    """A registered secret-declaring harness integration double: both built-ins
    declare no secrets, so pinning the reference derivation and the
    sweep's prediction needs one that does."""

    name = "scanner"
    description = "test double harness that declares a config secret"
    contract_version = 3
    config_model = _ScannerConfig

    def start(  # type: ignore[no-untyped-def]
        self,
        ctx,
        *,
        intent=HarnessLaunchIntent.RESUME_OR_NEW,
    ):
        return HarnessStart("")

    def _probe_target(self, access):  # type: ignore[no-untyped-def]
        return None


_EXPECTED_USAGE = "the scanner API key, from the harness_integration of session-template 'scan'"
"""The usage text a harness integration's declared secret carries.

It named ``harness_integration_config`` until the row started carrying one
tagged ``harness_integration`` table; there is no such field now, so the
old text pointed an operator at a key they cannot write."""


def _scanner_session(db: Database, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN202
    """A pending admin session whose template selects the
    secret-declaring harness integration double."""
    from agentworks.capabilities.harness_integration import HARNESS_INTEGRATION_REGISTRY
    from agentworks.workspaces.nodes import pending_workspace_node

    monkeypatch.setitem(HARNESS_INTEGRATION_REGISTRY, "scanner", _SecretHarnessIntegration)
    vm = _vm_node(db)
    workspace = pending_workspace_node(db, _stub_config(), "ws1", vm, None, interaction=TtyInteractionPolicy.REFUSE)
    template = ResolvedSessionTemplate(name="scan", harness_integration="scanner")
    return pending_session_node(
        db,
        _stub_config(),
        "s1",
        template,
        agent=None,
        admin=True,
        workspace=workspace,
        vm=vm,
        features=(),
    )


def test_session_node_exposes_the_harness_integration_config_secret_refs(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The #305 derivation pin: the held harness integration declares FULL
    references (sourced to the session template, with the usage naming
    the harness_integration_config declaration site), the node exposes them as its
    ``config_secret_refs``, and the bare-name ``secret_refs`` union
    derives from them (one source, no duplicated list)."""
    from agentworks.resources.reference import SecretReference

    session = _scanner_session(db, monkeypatch)
    (ref,) = session.config_secret_refs()
    assert isinstance(ref, SecretReference)
    assert ref.name == "scanner-api-key"
    assert ref.kind == "secret"
    assert ref.usage == _EXPECTED_USAGE
    assert ref.source == ("session-template", "scan")
    assert session.secret_refs() == ("scanner-api-key",)


def test_live_session_node_exposes_the_same_harness_integration_refs(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live half of the derivation pin: the live node's methods are
    a separate code path from the pending node's, so both are held to
    the same harness-integration-declared references."""
    from agentworks.capabilities.harness_integration import HARNESS_INTEGRATION_REGISTRY
    from agentworks.sessions.nodes import live_session_node

    monkeypatch.setitem(HARNESS_INTEGRATION_REGISTRY, "scanner", _SecretHarnessIntegration)
    vm = _vm_node(db)
    session = live_session_node(
        _session_row(agent_name=None),  # type: ignore[arg-type]
        ResolvedSessionTemplate(name="scan", harness_integration="scanner"),
        agent=None,
        workspace=_live_workspace(db, vm),
        vm=vm,
        features=(),
    )
    (ref,) = session.config_secret_refs()
    assert (ref.name, ref.usage, ref.source) == (
        "scanner-api-key",
        _EXPECTED_USAGE,
        ("session-template", "scan"),
    )
    assert session.secret_refs() == ("scanner-api-key",)


@pytest.mark.parametrize("declared", [True, False], ids=["declared", "undeclared"])
def test_sweep_predicts_a_harness_integration_config_secret_with_owner_usage_framing(
    db: Database, tmp_path, monkeypatch: pytest.MonkeyPatch, declared: bool
) -> None:
    """The sweep predicts a harness secret from source metadata alone.

    Parametrized over the registry's knowledge of the secret. The
    ``declared`` case is the path a real session create takes: the
    operator config declares the template, finalize walks its harness integration
    ``dependencies`` and auto-declares the secret row, and the sweep's
    ``secret_declarations`` finds that row. The ``undeclared`` case
    (no template in the config) drives the lookup-or-synthesize
    fallback instead, pinning that the framing is identical either way
    without probing either registry shape for a current env value."""
    from agentworks.bootstrap import build_registry
    from agentworks.capabilities.harness_integration import HARNESS_INTEGRATION_REGISTRY
    from agentworks.orchestration.readiness import preflight_all
    from agentworks.secrets.kinds import SECRET_KIND_NAME
    from tests.orchestrated_fixtures import write_operator_config

    # Registered BEFORE the registry builds: in the declared case,
    # finalize reaches through HARNESS_INTEGRATION_REGISTRY to walk the template's
    # harness_integration_config dependencies (the auto-declaration input).
    monkeypatch.setitem(HARNESS_INTEGRATION_REGISTRY, "scanner", _SecretHarnessIntegration)
    template = (
        [ManifestDoc("session-template", "scan", {"harness_integration": {"name": "scanner"}})] if declared else []
    )
    config = write_operator_config(tmp_path, '[secret_config]\nsources = ["env-var"]\n', manifests=template)
    registry = build_registry(config)
    # Prove the parametrization actually forks the declaration path: a
    # real auto-declared row versus the synthesize fallback's KeyError.
    if declared:
        registry.lookup(SECRET_KIND_NAME, "scanner-api-key")
    else:
        with pytest.raises(KeyError):
            registry.lookup(SECRET_KIND_NAME, "scanner-api-key")
    monkeypatch.delenv("AW_SECRET_SCANNER_API_KEY", raising=False)
    session = _scanner_session(db, monkeypatch)
    scope = OperationScope(level=ScopeLevel.SESSION, vm="box", workspace="ws1", session="s1", admin=True)

    with pytest.raises(ConfigError):
        preflight_all(
            [session],
            RunContext(config=config, operation_scope=scope),
            registry=registry,
            interaction=TtyInteractionPolicy.REFUSE,
        )


def test_sweep_passes_a_resolvable_harness_integration_config_secret(
    db: Database, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The happy-path half: a resolvable harness_integration_config secret passes
    the sweep, and the name still joins the boundary union exactly as
    before (prediction widened; resolution did not move)."""
    from agentworks.bootstrap import build_registry
    from agentworks.orchestration.readiness import preflight_all
    from agentworks.orchestration.secrets import secret_union
    from tests.orchestrated_fixtures import write_operator_config

    config = write_operator_config(tmp_path, '[secret_config]\nsources = ["env-var"]\n')
    registry = build_registry(config)
    monkeypatch.setenv("AW_SECRET_SCANNER_API_KEY", "sk-123")
    session = _scanner_session(db, monkeypatch)
    scope = OperationScope(level=ScopeLevel.SESSION, vm="box", workspace="ws1", session="s1", admin=True)

    preflight_all(
        [session],
        RunContext(config=config, operation_scope=scope),
        registry=registry,
        interaction=TtyInteractionPolicy.REFUSE,
    )

    assert secret_union([session]) == ("scanner-api-key",)


# -- the relocated ephemeral teardown bodies ---------------------------------


def test_pending_agent_teardown_is_todays_rollback_body(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    from agentworks.agents import manager as agents_manager

    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        agents_manager,
        "delete_agent",
        lambda db_, config, **kw: calls.append(dict(kw)),
    )
    vm = _vm_node(db)
    agent = _pending_agent(db, vm)
    agent.mark_realized()
    agent.teardown()
    (call,) = calls
    assert call["name"] == "dev"
    assert call["force"] is True and call["yes"] is True
    assert call["vm_node"] is vm


def test_pending_agent_teardown_failure_names_the_artifact_and_its_removal(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.agents import manager as agents_manager

    def _boom(*a: object, **k: object) -> None:
        raise RuntimeError("ssh down")

    monkeypatch.setattr(agents_manager, "delete_agent", _boom)
    vm = _vm_node(db)
    agent = _pending_agent(db, vm)
    with pytest.raises(StateError) as exc:
        agent.teardown()
    assert "agent 'dev'" in str(exc.value)
    assert "agw agent delete --force dev" in str(exc.value.hint)


def test_pending_workspace_teardown_is_todays_rollback_body(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    from agentworks.workspaces import manager as workspaces_manager
    from agentworks.workspaces.nodes import pending_workspace_node

    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        workspaces_manager,
        "delete_workspace",
        lambda db_, config, **kw: calls.append(dict(kw)),
    )
    vm = _vm_node(db)
    workspace = pending_workspace_node(db, _stub_config(), "ws1", vm, None, interaction=TtyInteractionPolicy.REFUSE)
    workspace.mark_realized()
    workspace.teardown()
    (call,) = calls
    assert call["name"] == "ws1"
    assert call["force"] is True and call["yes"] is True
    assert call["vm_node"] is vm


def _seed_session_partial_state(db: Database, *, with_grant: bool = True) -> None:
    """Seed the artifacts a mid-slice failure can leave behind: the
    workspace row (pre-existing), the agent row, the implicit grant,
    and the session row."""
    from agentworks.db import SessionMode

    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) "
        "VALUES ('ws1', 'box', '/srv/ws1', 'ws-ws1')"
    )
    db._conn.commit()
    db.insert_agent("dev", "box", "agt-dev")
    if with_grant:
        db.insert_agent_grant("dev", "ws1", "implicit", session_name="s1")
    db.insert_session(
        "s1",
        "ws1",
        "claude",
        SessionMode.AGENT,
        agent_name="dev",
        socket_path="/tmp/s1.sock",
    )


def test_pending_session_cleanup_is_todays_rollback_body(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """The session's partial-state cleaner: delete the row, revoke the
    implicit grant, and (no other grant remaining) remove the agent
    from the workspace group, exactly the imperative session-internal
    rollback."""
    from agentworks.agents import grants as agents_grants

    removed: list[tuple[str, str]] = []
    monkeypatch.setattr(
        agents_grants,
        "remove_from_workspace_group",
        lambda vm, config, db_, linux_user, ws, **k: removed.append((linux_user, ws)),
    )
    vm = _vm_node(db)
    agent = _pending_agent(db, vm)
    session = _session(db, agent=agent, vm=vm)
    _seed_session_partial_state(db)

    session.clean_partial_state(Redactor())

    assert db.get_session("s1") is None
    assert not db.has_any_grant("dev", "ws1")
    assert removed == [("agt-dev", "ws1")]


def test_pending_session_cleanup_keeps_group_with_other_grants(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit grant survives the implicit revoke, so the group
    membership stays (it backs the remaining grant)."""
    from agentworks.agents import grants as agents_grants

    removed: list[tuple[str, str]] = []
    monkeypatch.setattr(
        agents_grants,
        "remove_from_workspace_group",
        lambda *a, **k: removed.append(("called", "")),
    )
    vm = _vm_node(db)
    agent = _pending_agent(db, vm)
    session = _session(db, agent=agent, vm=vm)
    _seed_session_partial_state(db)
    db.insert_agent_grant("dev", "ws1", "explicit")

    session.clean_partial_state(Redactor())

    assert db.get_session("s1") is None
    assert db.has_any_grant("dev", "ws1")  # the explicit grant remains
    assert removed == []


def test_pending_session_cleanup_keeps_its_rows_when_the_membership_removal_fails(
    db: Database, monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput
) -> None:
    """The membership goes before the rows: a removal that fails keeps the
    session and its implicit grant, and a rerun removes the membership and
    then both rows."""
    from agentworks.agents import grants as agents_grants
    from agentworks.execution.errors import CommandFailed
    from agentworks.execution.results import Completed, Result

    failure = CommandFailed("box", 10, Result(Completed(10)), streams_logged=True)
    failure.args = (f"{failure} for membership-secret",)
    failures = [failure]
    removed: list[str] = []

    def remove(vm: object, config: object, db_: object, linux_user: str, ws: str, **k: object) -> None:
        if failures:
            raise failures.pop()
        removed.append(ws)

    monkeypatch.setattr(agents_grants, "remove_from_workspace_group", remove)
    vm = _vm_node(db)
    agent = _pending_agent(db, vm)
    session = _session(db, agent=agent, vm=vm)
    _seed_session_partial_state(db)

    session.clean_partial_state(Redactor(["membership-secret"]))

    assert db.get_session("s1") is not None
    assert db.has_any_grant("dev", "ws1")
    assert removed == []
    (warning,) = captured_output.warnings
    assert "membership-secret" not in warning

    session.clean_partial_state(Redactor())

    assert db.get_session("s1") is None
    assert not db.has_any_grant("dev", "ws1")
    assert removed == ["ws1"]


def test_pending_session_cleanup_admin_mode_deletes_only_the_row(
    db: Database,
) -> None:
    from agentworks.db import SessionMode

    session = _session(db, agent=None, admin=True)
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) "
        "VALUES ('ws1', 'box', '/srv/ws1', 'ws-ws1')"
    )
    db._conn.commit()
    db.insert_session("s1", "ws1", "claude", SessionMode.ADMIN)

    session.clean_partial_state(Redactor())

    assert db.get_session("s1") is None


def test_pending_session_cleanup_warns_and_never_raises(
    db: Database, monkeypatch: pytest.MonkeyPatch, captured_output
) -> None:
    """The cleaner runs inside an exception path on PARTIAL state, so a
    failing step warns and the cleanup continues; raising would mask
    the original error."""
    from agentworks.agents import grants as agents_grants

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("db locked for cleanup-secret")

    monkeypatch.setattr(agents_grants, "remove_from_workspace_group", lambda *args, **kwargs: None)
    monkeypatch.setattr(db, "delete_session", fail)
    monkeypatch.setattr(db, "delete_agent_grant", fail)
    vm = _vm_node(db)
    session = _session(db, agent=_pending_agent(db, vm), vm=vm)
    _seed_session_partial_state(db)

    session.clean_partial_state(Redactor(["cleanup-secret"]))  # no raise

    row, grant = captured_output.warnings
    assert "'s1'" in row and "'dev'" in grant
    for warning in (row, grant):
        assert "db locked" in warning and "cleanup-secret" not in warning


def test_reverse_realization_order_reproduces_rollback_order(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """The unwind oracle for the ephemeral fold: agent BEFORE workspace
    (reverse of workspace-then-agent creation), so the agent's
    workspace-group membership is cleaned before the group goes away."""
    from agentworks.agents import manager as agents_manager
    from agentworks.orchestration.unwind import RealizationLog
    from agentworks.workspaces import manager as workspaces_manager
    from agentworks.workspaces.nodes import pending_workspace_node

    order: list[str] = []
    monkeypatch.setattr(
        agents_manager,
        "delete_agent",
        lambda *a, **k: order.append("agent"),
    )
    monkeypatch.setattr(
        workspaces_manager,
        "delete_workspace",
        lambda *a, **k: order.append("workspace"),
    )
    vm = _vm_node(db)
    workspace = pending_workspace_node(db, _stub_config(), "ws1", vm, None, interaction=TtyInteractionPolicy.REFUSE)
    agent = _pending_agent(db, vm)
    log = RealizationLog(Redactor())
    log.mark_realized(workspace)  # creation order: workspace, then agent
    log.mark_realized(agent)
    log.unwind()
    assert order == ["agent", "workspace"]


# -- the live halves ---------------------------------------------------------


def _live_agent(db: Database, vm: LiveVMNode, name: str = "dev"):
    from agentworks.agents.nodes import live_agent_node
    from agentworks.db import AgentRow

    row = AgentRow(
        name=name,
        agent_uuid="f034c74d-1b42-4dcf-9cd6-44d5231a0f44",
        vm_name=vm.row.name,
        linux_user=f"agw-{name}",
        template=None,
        grant_all=False,
        created_at="",
    )
    return live_agent_node(row, vm)


def _session_row(*, agent_name: str | None) -> object:
    from agentworks.db import SessionRow

    return SessionRow(
        name="s1",
        workspace_name="ws1",
        template="claude",
        mode="agent" if agent_name else "admin",
        created_at="",
        updated_at="",
        agent_name=agent_name,
    )


def _live_workspace(db: Database, vm: LiveVMNode):
    from agentworks.db import WorkspaceRow
    from agentworks.workspaces.nodes import live_workspace_node

    row = WorkspaceRow(
        name="ws1",
        vm_name=vm.row.name,
        template=None,
        workspace_path="/srv/ws1",
        created_at="",
        linux_group="ws-ws1",
    )
    return live_workspace_node(row, vm)


def test_live_agent_and_workspace_nodes_shape(db: Database) -> None:
    vm = _vm_node(db)
    agent = _live_agent(db, vm)
    workspace = _live_workspace(db, vm)
    assert agent.key == "agent/dev"
    assert agent.realized is True  # a live node IS realized
    assert agent.deps() == (vm,)
    assert workspace.key == "workspace/ws1"
    assert workspace.deps() == (vm,)


def test_live_session_probes_its_realized_agent_at_preflight(
    db: Database,
) -> None:
    from agentworks.sessions.nodes import live_session_node

    vm = _vm_node(db)
    agent = _live_agent(db, vm)
    session = live_session_node(
        _session_row(agent_name="dev"),  # type: ignore[arg-type]
        ResolvedSessionTemplate(name="claude", harness_integration_config={"required_commands": ["claude"]}),
        agent=agent,
        workspace=_live_workspace(db, vm),
        vm=vm,
        features=(),
    )
    probe = command_check_access()
    session.preflight(_ctx(agent_access=probe))
    assert len(probe.requests()) == 1  # realized target: the early probe


def test_live_session_admin_mode_comes_from_the_row(db: Database) -> None:
    from agentworks.sessions.nodes import live_session_node

    vm = _vm_node(db)
    session = live_session_node(
        _session_row(agent_name=None),  # type: ignore[arg-type]
        ResolvedSessionTemplate(name="claude", harness_integration_config={"required_commands": ["claude"]}),
        agent=None,
        workspace=_live_workspace(db, vm),
        vm=vm,
        features=(),
    )
    probe = command_check_access(missing={"claude"})
    with pytest.raises(StateError, match="for VM 'box'"):
        session.preflight(_ctx(agent=None, admin=True, admin_access=probe))


def test_live_session_agent_row_with_no_agent_node_is_loud(
    db: Database,
) -> None:
    """The fork's loud branch must survive the live factory: an
    agent-mode row handed no agent node is a lookup bug, never a
    silent fall-back to admin."""
    from agentworks.sessions.nodes import live_session_node

    vm = _vm_node(db)
    with pytest.raises(StateError, match="refusing to fall back"):
        live_session_node(
            _session_row(agent_name="dev"),  # type: ignore[arg-type]
            ResolvedSessionTemplate(name="claude"),
            agent=None,
            workspace=_live_workspace(db, vm),
            vm=vm,
            features=(),
        )


def test_live_session_admin_row_with_an_agent_node_is_loud(
    db: Database,
) -> None:
    from agentworks.sessions.nodes import live_session_node

    vm = _vm_node(db)
    with pytest.raises(StateError, match="admin session"):
        live_session_node(
            _session_row(agent_name=None),  # type: ignore[arg-type]
            ResolvedSessionTemplate(name="claude"),
            agent=_live_agent(db, vm),
            workspace=_live_workspace(db, vm),
            vm=vm,
            features=(),
        )


def test_live_session_agent_name_mismatch_is_loud(db: Database) -> None:
    from agentworks.sessions.nodes import live_session_node

    vm = _vm_node(db)
    with pytest.raises(StateError, match="must agree"):
        live_session_node(
            _session_row(agent_name="dev"),  # type: ignore[arg-type]
            ResolvedSessionTemplate(name="claude"),
            agent=_live_agent(db, vm, name="other"),
            workspace=_live_workspace(db, vm),
            vm=vm,
            features=(),
        )


# -- the agent-template factory (declared references become edges) -----------


def test_agent_template_node_derives_credential_edges(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The factory obligation, proven through real declared resources:
    one git-credential node per declared name, in declaration order,
    each carrying its token secret."""
    from agentworks.agents.nodes import agent_template_node
    from agentworks.agents.templates import resolve_template
    from agentworks.bootstrap import build_registry
    from agentworks.config import load_config

    key = tmp_path / "id_ed25519"
    key.write_text("private")
    (tmp_path / "id_ed25519.pub").write_text("public")
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'[operator]\nssh_public_key = "{key.as_posix()}.pub"\nssh_private_key = "{key.as_posix()}"\n')
    write_manifests(
        tmp_path,
        ManifestDoc("git-credential", "gh", {"provider": {"name": "github", "source": {"mode": "secret"}}}),
        ManifestDoc("git-credential", "gh2", {"provider": {"name": "github", "source": {"mode": "secret"}}}),
        ManifestDoc("agent-template", "default", {"git_credentials": ["gh", "gh2"]}),
    )
    config = load_config(cfg, warn_issues=False, warn_deprecations=False)
    registry = build_registry(config)
    tmpl = resolve_template(registry, None)
    node = agent_template_node(registry, tmpl)
    assert node.key == "agent-template/default"
    assert [c.key for c in node.deps()] == [
        "git-credential/gh",
        "git-credential/gh2",
    ]
    assert node.credentials[0].secret_refs() == ("git-token-gh",)
    assert node.credentials[1].secret_refs() == ("git-token-gh2",)
    assert node.secret_refs() == ()  # tokens ride the credential nodes


# -- the harness_integration_state namespacing seam --------------------------------------


def _toy_harness_integration(harness_integration_name: str) -> type:
    """A minimal stateful harness integration whose ops write ``session_id`` (the same
    key ``claude-code`` uses) into its own state, to prove the seam keeps
    same-key writers structurally apart."""
    from typing import ClassVar

    from agentworks.capabilities.harness_integration import HarnessIntegration

    class _ToyConfig(AgwModel):
        """The toy integration takes no config."""

    class _ToyIntegration(HarnessIntegration):
        name: ClassVar[str] = harness_integration_name
        description: ClassVar[str] = "toy"
        contract_version: ClassVar[int] = 3
        config_model: ClassVar[type[AgwModel]] = _ToyConfig

        def start(
            self,
            ctx: RunContext,
            *,
            intent: HarnessLaunchIntent = HarnessLaunchIntent.RESUME_OR_NEW,
        ) -> HarnessStart:
            del intent
            self._state["session_id"] = f"{harness_integration_name}-id"
            return HarnessStart("")

        def _probe_target(self, access: object) -> None:
            return None

    return _ToyIntegration


def _seam_harness_integration(db: Database, blob: dict[str, object], harness_integration_name: str):
    """Drive ``_harness_integration_for_template`` (the ONE construction point, and the
    namespacing seam) for ``harness_integration_name`` over the full blob ``blob``."""
    from agentworks.sessions.nodes import _harness_integration_for_template
    from agentworks.workspaces.nodes import pending_workspace_node

    vm_node = _vm_node(db)
    workspace = pending_workspace_node(
        db, _stub_config(), "ws1", vm_node, None, interaction=TtyInteractionPolicy.REFUSE
    )
    template = ResolvedSessionTemplate(name="t", harness_integration=harness_integration_name)
    return _harness_integration_for_template(
        template,
        session_name="s1",
        target=None,
        admin=True,
        vm=vm_node,
        workspace=workspace,
        state=blob,
    )


def test_same_key_writers_land_in_distinct_namespaces(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """The collision the namespacing exists to prevent: two harness integrations
    writing the SAME state key (a template re-pointed between stateful
    harness integrations) land in distinct per-integration namespaces, so neither ever
    inherits the other's value."""
    from agentworks.capabilities.harness_integration import HARNESS_INTEGRATION_REGISTRY
    from agentworks.sessions.nodes import _harness_integration_for_template
    from agentworks.workspaces.nodes import pending_workspace_node

    vm_node = _vm_node(db)
    workspace = pending_workspace_node(
        db, _stub_config(), "ws1", vm_node, None, interaction=TtyInteractionPolicy.REFUSE
    )
    for hname in ("toy-a", "toy-b"):
        monkeypatch.setitem(HARNESS_INTEGRATION_REGISTRY, hname, _toy_harness_integration(hname))
    blob: dict[str, object] = {}
    for hname in ("toy-a", "toy-b"):
        harness_integration = _harness_integration_for_template(
            ResolvedSessionTemplate(name="t", harness_integration=hname),
            session_name="s1",
            target=None,
            admin=True,
            vm=vm_node,
            workspace=workspace,
            state=blob,
        )
        harness_integration.start(cast("RunContext", object()))
    assert blob == {
        "toy-a": {"session_id": "toy-a-id"},
        "toy-b": {"session_id": "toy-b-id"},
    }


def test_a_non_dict_namespace_value_degrades_to_empty_with_a_warning(
    db: Database, monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput
) -> None:
    """A stored namespace value that is not a dict (a hand-edited DB, a
    future bug) degrades to empty at the seam WITH a warning naming the
    session and the namespace, mirroring the malformed-blob philosophy of
    ``db/converters._parse_harness_integration_state``; the replacement dict is the
    live shared object, so mutations still reach the full blob."""
    from agentworks.capabilities.harness_integration import HARNESS_INTEGRATION_REGISTRY

    monkeypatch.setitem(HARNESS_INTEGRATION_REGISTRY, "toy-a", _toy_harness_integration("toy-a"))
    blob: dict[str, object] = {"toy-a": "garbage"}
    harness_integration = _seam_harness_integration(db, blob, "toy-a")
    assert harness_integration.state == {}
    assert blob["toy-a"] is harness_integration.state
    assert any("'s1'" in msg and "'toy-a'" in msg and "got str" in msg for msg in captured_output.warnings)
    harness_integration.start(cast("RunContext", object()))
    assert blob == {"toy-a": {"session_id": "toy-a-id"}}


def test_seam_hoists_legacy_claude_state_before_the_split(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """Compatibility (pre-namespacing harness_integration_state): DELETE with the
    hoist on the next major release. The seam calls the hoist hook with
    the FULL blob before splitting, so a pre-namespacing row's flat
    ``session_id`` reaches the constructed harness integration as its own namespaced
    state (the same shared object the full blob now holds)."""
    from agentworks.capabilities.harness_integration import HARNESS_INTEGRATION_REGISTRY
    from agentworks.plugins.claude.harness_integration import ClaudeCodeIntegration

    monkeypatch.setitem(HARNESS_INTEGRATION_REGISTRY, "claude-code", ClaudeCodeIntegration)
    sid = "939b1597-7c61-5ace-80f4-14617b7b4257"
    blob: dict[str, object] = {"session_id": sid}
    harness_integration = _seam_harness_integration(db, blob, "claude-code")
    assert harness_integration.state == {"session_id": sid}
    assert blob == {"claude-code": {"session_id": sid}}
    assert blob["claude-code"] is harness_integration.state
