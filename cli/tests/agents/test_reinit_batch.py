"""Real coordinator/worker ownership with local SQLite and native lock sets."""

from __future__ import annotations

from contextlib import closing, contextmanager, nullcontext
from dataclasses import replace
from threading import Barrier, Event, Thread, get_ident

import pytest

from agentworks.agents import initializer, manager
from agentworks.agents.manager import _batch, _reinit_batch, _reinit_worker
from agentworks.agents.manager._reinit import prepare_setup
from agentworks.agents.manager._reinit_batch_models import failed as failure_result
from agentworks.agents.manager._reinit_batch_models import render
from agentworks.agents.manager._reinit_worker import execute_agent
from agentworks.db import Database, ProvisioningStatus, VersionedPayload, VMStatus, inspect_schema, open_database_safely
from agentworks.errors import NotFoundError, StateError, ValidationError
from agentworks.orchestration.batch import dispatch as original_dispatch
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.secrets.base import SecretDecl
from agentworks.secrets.policy import TtyInteractionPolicy
from tests.conftest import ManifestDoc, isolate_home, seed_vm_trust, stub_vm_ssh_identity
from tests.declared_files._apply_support import applying_no_files
from tests.orchestrated_fixtures import PLUGINS_ENABLED, proxmox_site, write_operator_config
from tests.owner_setup_support import harness_inputs

REFUSE = TtyInteractionPolicy.REFUSE


@pytest.fixture
def config(tmp_path, monkeypatch):
    isolate_home(monkeypatch, tmp_path / "home")
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "provider-canary")
    monkeypatch.setenv("AW_SECRET_GIT_TOKEN_GH", "git-canary")
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda *a: True)
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *a, **kw: None)
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a: None)
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *a: VMStatus.RUNNING)
    monkeypatch.setattr(ProxmoxPlatform, "vm_active", lambda *a, **kw: nullcontext())
    return write_operator_config(
        tmp_path,
        PLUGINS_ENABLED,
        manifests=[
            proxmox_site(),
            ManifestDoc("git-credential", "gh", {"provider": {"name": "github", "source": {"mode": "secret"}}}),
            ManifestDoc("agent-template", "default", {"git_credentials": ["gh"]}),
            ManifestDoc("agent-template", "mixin", {}),
            ManifestDoc("agent-template", "child", {"inherits": ["mixin"]}),
            *(
                ManifestDoc(
                    "git-credential", f"private-{name}", {"provider": {"name": "github", "source": {"mode": "secret"}}}
                )
                for name in ("first", "second")
            ),
            *(
                ManifestDoc(
                    "agent-template",
                    f"scoped-{name}",
                    {
                        "git_credentials": [f"private-{name}"],
                        "harness_integrations": {"shell": {}},
                        "env": {"SETUP_TOKEN": {"secret": f"setup-{name}"}},
                    },
                )
                for name in ("first", "second")
            ),
        ],
    )


@pytest.fixture
def fleet(db):
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    db.update_vm_platform_metadata("box", {"vmid": "101"})
    seed_vm_trust("box")
    for name in ("first", "second"):
        db.insert_agent(name, "box", f"agt-{name}", template="default")


def test_ordinary_name_and_yes_alone_preserve_the_single_service(db, config, fleet, monkeypatch):
    calls = []
    monkeypatch.setattr(manager, "reinit_agent", lambda *a, **kw: calls.append(kw))
    manager.reinit_agents(db, config, names=["first"], yes=True, interaction=REFUSE)
    assert len(calls) == 1 and calls[0]["name"] == "first"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"names": ["first", "first"]},
        {"names": ["first", "missing"]},
        {"names": ["first"], "all_agents": True},
        {"names": ["first"], "jobs": 0},
        {"names": ["first"], "jobs": True},
        {"names": ["first"], "vm_name": "box"},
        {"names": ["first", "second"], "spec": "{}"},
        {"all_agents": True, "update_template": "child"},
        {"all_agents": True, "vm_name": ["box", "missing"]},
        {"all_agents": True, "template_name": ["default", "missing"]},
    ],
)
def test_invalid_selection_refuses_before_confirmation_or_mutation(db, config, fleet, monkeypatch, kwargs):
    changes = db._conn.total_changes
    monkeypatch.setattr("agentworks.output.confirm", lambda *a: pytest.fail("invalid request prompted"))
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda *a, **k: pytest.fail("invalid request mutated"))
    )
    with pytest.raises((ValidationError, NotFoundError)):
        manager.reinit_agents(db, config, interaction=REFUSE, **kwargs)
    assert db._conn.total_changes == changes


def test_filters_keep_stored_binding_distinct_from_inheritance(db, config, fleet):
    db.update_agent_template("second", "child")
    defaults = dict(names=None, all_agents=True, jobs=None, update_template=None, spec=None, vm_name=None)
    exact = _batch._select(db, config, **defaults, template_name="mixin", inherits_from_template=None)
    inherited = _batch._select(db, config, **defaults, template_name=None, inherits_from_template="mixin")
    assert exact == ()
    assert [row.name for row in inherited] == ["second"]


def test_noninteractive_batch_without_yes_never_mutates_or_resolves(db, config, fleet, monkeypatch):
    from agentworks.secrets.resolver import Resolver
    from agentworks.vms import manager as vms

    attempted: list[str] = []

    def forbidden(phase: str) -> None:
        attempted.append(phase)
        raise StateError("unapproved operation")

    monkeypatch.setattr(Resolver, "resolve_gate", lambda *a: forbidden("gate"))
    monkeypatch.setattr(Resolver, "resolve", lambda *a: forbidden("boundary"))
    monkeypatch.setattr(vms, "prepare_vm_runtime", lambda *a, **kw: forbidden("provider"))
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: forbidden("guest")))
    before = db._conn.total_changes
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first", "second"], interaction=REFUSE)
    assert db._conn.total_changes == before
    assert not attempted


def test_independent_targets_overlap_and_use_owned_worker_threads(db, config, fleet, monkeypatch):
    arrived = Barrier(2)
    caller = get_ident()
    calls = []

    def apply(*args, **kwargs):
        arrived.wait(timeout=5)
        credentials = kwargs["credential_requests"]
        calls.append((kwargs["agent_name"], get_ident(), credentials[0].context().secret("git-token-gh")))

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert sorted(name for name, _, _ in calls) == ["first", "second"]
    assert len({thread for _, thread, _ in calls}) == 2
    assert all(thread != caller and token == "git-canary" for _, thread, token in calls)


def test_serial_batch_attempts_later_targets_after_a_failure(db, config, fleet, monkeypatch):
    calls = []

    def apply(*args, **kwargs):
        name = kwargs["agent_name"]
        calls.append(name)
        if name == "first":
            raise StateError("target failed")

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first", "second"], jobs=1, yes=True, interaction=REFUSE)
    assert calls == ["first", "second"]


@pytest.fixture
def outcomes(monkeypatch):
    results = []

    def record(items):
        results.extend(items)
        render(items)

    monkeypatch.setattr(_reinit_batch, "render", record)
    return results


@pytest.mark.windows
def test_sources_read_once_and_workers_own_database_values_and_native_setup(db, config, fleet, monkeypatch, outcomes):
    from agentworks.artifacts.application import ArtifactApplication
    from agentworks.capabilities.harness_integration.shell import ShellIntegration
    from agentworks.capabilities.secret_backend.env_var import _EnvVarClient
    from agentworks.harness_setup.state import read_native_setup
    from agentworks.secrets.resolver import Resolver
    from tests.vm_access_support import answer_destination_identity, install_access_recorder

    caller = get_ident()
    for name in ("first", "second"):
        db.update_agent_template(name, f"scoped-{name}")
        monkeypatch.setenv(f"AW_SECRET_GIT_TOKEN_PRIVATE_{name.upper()}", f"git-{name}-canary")
        monkeypatch.setenv(f"AW_SECRET_SETUP_{name.upper()}", f"setup-{name}-canary")
    install_access_recorder(monkeypatch).answer = answer_destination_identity
    reads: list[str] = []
    opened, closed, projections, native = [], [], [], []
    initialize, resolve, open_database, close, execute = (
        Resolver.__init__,
        _EnvVarClient.resolve,
        open_database_safely,
        Database.close,
        execute_agent,
    )

    def init(resolver, *args, **kwargs):
        assert get_ident() == caller
        return initialize(resolver, *args, **kwargs)

    def source(client, requests):
        reads.extend(request.name for request in requests)
        return resolve(client, requests)

    def owned_open(*args, **kwargs):
        result = open_database(*args, **kwargs)
        assert result.database is not db and get_ident() != caller
        opened.append((id(result.database), get_ident()))
        return result

    def owned_close(database):
        closed.append((id(database), get_ident()))
        return close(database)

    def worker(work, **kwargs):
        other = "second" if work.target.name == "first" else "first"
        assert f"setup-{other}" not in work.values
        assert f"git-token-private-{other}" not in work.values
        projections.append(work.values)
        return execute(work, **kwargs)

    def initialize_user(*args, **kwargs):
        name = kwargs["agent_name"]
        context = kwargs["credential_requests"][0].context()
        assert context.secret(f"git-token-private-{name}") == f"git-{name}-canary"
        with pytest.raises(StateError):
            context.secret("proxmox-token")

    def setup(self, invocation):
        name = invocation.environment["AGENTWORKS_AGENT"]
        assert invocation.environment["SETUP_TOKEN"] == f"setup-{name}-canary"
        other = "second" if name == "first" else "first"
        assert f"setup-{other}" not in invocation.secrets
        native.append(name)
        return ArtifactApplication()

    monkeypatch.setattr(Resolver, "__init__", init)
    monkeypatch.setattr(_EnvVarClient, "resolve", source)
    monkeypatch.setattr(_reinit_worker, "open_database_safely", owned_open)
    monkeypatch.setattr(Database, "close", owned_close)
    monkeypatch.setattr(_reinit_batch, "execute_agent", worker)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(initialize_user))
    monkeypatch.setattr(ShellIntegration, "user_init", setup)
    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert sorted(reads) == [
        "git-token-private-first",
        "git-token-private-second",
        "proxmox-token",
        "setup-first",
        "setup-second",
    ]
    assert len(opened) == 2 and all(item in closed for item in opened)
    assert all(projection == {} for projection in projections)
    assert sorted(native) == ["first", "second"]
    assert [item.status for item in outcomes] == ["success", "success"]
    assert all(read_native_setup(db, "agent", name).records[0].complete for name in native)


@pytest.mark.windows
@pytest.mark.parametrize("kind", ["account", "workspace"])
def test_external_contention_blocks_only_its_dependent_target(db, config, fleet, monkeypatch, outcomes, kind):
    from agentworks.agents.locks import agent_reinit_request
    from agentworks.native_locks import LockRequest, native_locks, workspace_entity

    if kind == "workspace":
        db.insert_workspace("work", "/work", "box", "work")
        db.insert_agent_grant("first", "work", "explicit")
    ready, release = Event(), Event()
    errors, calls = [], []
    request = (
        agent_reinit_request(db, db.get_agent("first"))
        if kind == "account"
        else LockRequest(exclusive=(workspace_entity("box", "work"),))
    )

    def hold():
        try:
            with closing(Database(db.path)) as other, native_locks(other.path, request):
                ready.set()
                assert release.wait(15)
        except BaseException as error:
            errors.append(error)

    thread = Thread(target=hold)
    thread.start()
    try:
        assert ready.wait(10)
        monkeypatch.setattr(
            initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: calls.append(kw["agent_name"]))
        )
        with pytest.raises(StateError):
            manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    finally:
        release.set()
        thread.join(timeout=10)
    assert not thread.is_alive() and not errors
    assert calls == ["second"]
    assert [(item.name, item.status) for item in outcomes] == [("first", "blocked"), ("second", "success")]


@pytest.mark.windows
@pytest.mark.parametrize("drift", ["incarnation", "route", "declaration", "request"])
def test_pre_dispatch_drift_refuses_before_guest_work(db, config, fleet, monkeypatch, outcomes, drift):
    original = original_dispatch
    calls = []
    identity = db.get_agent("first").agent_uuid

    def dispatch(*args, **kwargs):
        with closing(Database(db.path)) as other:
            if drift == "incarnation":
                other.delete_agent("first")
                other.insert_agent("first", "box", "agt-first", template="default")
            elif drift == "route":
                other.update_vm_tailscale("box", "100.64.0.10")
            elif drift == "declaration":
                other.instance_state.put_desired_overlay(
                    "agent", "first", VersionedPayload(1, {"env": {"CHANGED": "yes"}})
                )
            else:
                other.insert_workspace("late", "/late", "box", "late")
                other.insert_agent_grant("first", "late", "explicit")
        return original(*args, **kwargs)

    monkeypatch.setattr(_reinit_batch, "dispatch", dispatch)
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: calls.append(kw["agent_name"]))
    )
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert not calls and outcomes[0].status == "failed" and outcomes[0].log_path is None
    assert (db.get_agent("first").agent_uuid != identity) is (drift == "incarnation")


@pytest.mark.windows
def test_same_name_replacement_during_confirmation_never_accepts_the_old_spec(db, config, fleet, monkeypatch, outcomes):
    original = db.get_agent("first").agent_uuid

    def confirm(*args):
        with closing(Database(db.path)) as other:
            other.delete_agent("first")
            other.insert_agent("first", "box", "agt-first", template="default")
        return True

    monkeypatch.setattr("agentworks.output.confirm", confirm)
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: pytest.fail("replaced target executed"))
    )
    with pytest.raises(StateError):
        manager.reinit_agents(
            db, config, names=["first"], jobs=1, spec='{"shell":"bash"}', interaction=TtyInteractionPolicy.ALLOW
        )
    assert db.get_agent("first").agent_uuid != original
    assert db.instance_state.get_desired_overlay("agent", "first") is None
    assert outcomes[0].status == "skipped"


@pytest.mark.windows
@pytest.mark.parametrize("phase", ["provider", "preflight", "resolve", "refresh"])
def test_common_failures_never_dispatch_and_preserve_accepted_intent(db, config, fleet, monkeypatch, outcomes, phase):
    from agentworks.secrets.resolver import Resolver

    original = Resolver.resolve
    owned = []
    initialize = Resolver.__init__

    def init(resolver, *args, **kwargs):
        initialize(resolver, *args, **kwargs)
        owned.append(resolver)

    def fail(*args, **kwargs) -> None:
        raise StateError("common failure git-canary")

    def resolve(resolver):
        original(resolver)
        fail()

    monkeypatch.setattr(Resolver, "__init__", init)
    monkeypatch.setattr(_reinit_batch, "dispatch", lambda *a, **kw: pytest.fail("common failure dispatched"))
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: pytest.fail("common failure mutated"))
    )
    if phase == "provider":
        monkeypatch.setattr("agentworks.vms.manager.prepare_vm_runtime", fail)
    elif phase == "preflight":
        monkeypatch.setattr("agentworks.orchestration.readiness.preflight_all", fail)
    elif phase == "resolve":
        monkeypatch.setattr(Resolver, "resolve", resolve)
    else:
        monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", fail)
    with pytest.raises(StateError):
        manager.reinit_agents(
            db, config, names=["first"], jobs=1, yes=True, spec='{"shell":"bash"}', interaction=REFUSE
        )
    assert db.instance_state.get_desired_overlay("agent", "first") is not None
    assert outcomes[0].status == "skipped" and outcomes[0].log_path is None
    assert all(resolver._closed and resolver._values is None and not resolver._gate_values for resolver in owned)
    if phase in {"resolve", "refresh"}:
        assert "git-canary" not in outcomes[0].reason


@pytest.mark.windows
def test_blocked_worker_clears_even_an_unexpected_owned_projection(db, config, fleet, monkeypatch):
    from agentworks.agents.manager._reinit import prepare_candidate, prepare_setup
    from agentworks.agents.manager._reinit_batch_models import AgentWork, snapshot

    setup = prepare_setup(db, config, prepare_candidate(db, config, name="first"))
    target = snapshot(setup, {}, blocked="blocked-canary")
    work = AgentWork(target, {"private": "blocked-canary"}, {})
    monkeypatch.setattr(_reinit_worker, "inspect_schema", lambda *a: pytest.fail("blocked target opened database"))
    result = _reinit_worker.execute_agent(work, database_path=db.path, config=config)
    assert result.status == "blocked" and not work.values
    assert "blocked-canary" not in repr(result)


@pytest.mark.windows
@pytest.mark.parametrize("phase", ["setup", "log-close", "terminal"])
def test_failure_metadata_and_log_paths_are_frozen_while_account_is_held(
    db, config, fleet, monkeypatch, outcomes, phase
):
    from agentworks.agents.locks import agent_reinit_request
    from agentworks.execution.oplog import OperationLogFile
    from agentworks.native_locks import NativeLockBusyError, probe_locks

    request = agent_reinit_request(db, db.get_agent("first"))
    freeze, close = failure_result, OperationLogFile.close
    paths, frozen = [], []

    def apply(*args, **kwargs):
        log = kwargs["logger"]
        paths.append(log.path)
        log.output("git-canary")
        if phase == "setup":
            raise StateError("setup git-canary")
        if phase == "terminal":
            with closing(Database(db.path)) as other:
                other.delete_agent("first")
                other.insert_agent("first", "box", "agt-first", template="default")

    def close_log(log):
        close(log)
        if phase == "log-close":
            raise OSError("close git-canary")

    def failed(*args, **kwargs):
        with pytest.raises(NativeLockBusyError):
            probe_locks(db.path, request)
        result = freeze(*args, **kwargs)
        frozen.append(result)
        return result

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    monkeypatch.setattr(_reinit_worker, "failed", failed)
    monkeypatch.setattr(OperationLogFile, "close", close_log)
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    probe_locks(db.path, request)
    assert len(frozen) == 1 and frozen == outcomes
    assert paths[0].is_file() and outcomes[0].log_path is not None
    assert "git-canary" not in paths[0].read_text() and "git-canary" not in repr(outcomes)
    assert outcomes[0].status == "failed"


@pytest.mark.windows
def test_completed_target_releases_before_the_remaining_batch_finishes(db, config, fleet, monkeypatch, outcomes):
    from agentworks.agents.locks import agent_reinit_request
    from agentworks.native_locks import probe_locks

    both = Barrier(2)
    first_released, probes = Event(), []
    request = agent_reinit_request(db, db.get_agent("first"))
    execute = execute_agent

    def apply(*args, **kwargs):
        both.wait(timeout=10)
        if kwargs["agent_name"] == "second":
            assert first_released.wait(10)
            probe_locks(db.path, request)
            probes.append(True)

    def worker(work, **kwargs):
        result = execute(work, **kwargs)
        if work.target.name == "first":
            first_released.set()
        return result

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    monkeypatch.setattr(_reinit_batch, "execute_agent", worker)
    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert probes == [True] and all(item.status == "success" for item in outcomes)


@pytest.mark.windows
def test_late_grant_is_joined_without_creating_an_uncovered_workspace_group(db, config, fleet, monkeypatch, outcomes):
    from agentworks.agents import grants
    from agentworks.execution.access import VMAccess

    joined, created = [], []
    monkeypatch.setattr(VMAccess, "run", lambda *a, **kw: created.append(True))
    monkeypatch.setattr(
        grants, "add_existing_group_member", lambda access, user, group: joined.append((user, group)) or True
    )

    def apply(*args, **kwargs):
        with closing(Database(db.path)) as other:
            other.insert_workspace("late", "/late", "box", "existing-late-group")
            other.insert_agent_grant("first", "late", "explicit")

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert joined == [("agt-first", "existing-late-group")] and not created
    assert outcomes[0].status == "success" and db.list_granted_workspaces("first") == ["late"]


@pytest.mark.windows
@pytest.mark.parametrize("state", ["ABSENT", "STALE", "FUTURE", "BUSY", "MALFORMED"])
def test_worker_refuses_noncurrent_schema_without_open_or_migration(db, config, fleet, monkeypatch, outcomes, state):
    from agentworks.db import SchemaState

    inspection = inspect_schema(db.path)
    opened, attempted = [], []

    def writable_open(*args, **kwargs):
        opened.append(True)
        raise StateError("noncurrent schema reached writable open")

    monkeypatch.setattr(_reinit_worker, "inspect_schema", lambda *a: replace(inspection, state=SchemaState[state]))
    monkeypatch.setattr(_reinit_worker, "open_database_safely", writable_open)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: attempted.append(True)))
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert outcomes[0].status == "failed" and outcomes[0].log_path is None
    assert not opened and not attempted


@pytest.mark.windows
@pytest.mark.parametrize("failure", [StateError, KeyboardInterrupt])
def test_completed_vm_start_is_reported_and_a_notice_failure_preserves_primary_control(
    db, config, fleet, monkeypatch, outcomes, failure
):
    from agentworks.vms import manager as vms

    primary = failure("after start")
    notices, starts = [], []
    power = VMStatus.STOPPED

    def start(*args):
        nonlocal power
        starts.append(True)
        power = VMStatus.RUNNING

    def readiness(*args, **kwargs):
        raise primary

    def notice(message):
        notices.append(message)
        raise RuntimeError("notice failed")

    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *a: power)
    monkeypatch.setattr(ProxmoxPlatform, "start", start)
    monkeypatch.setattr(vms, "_await_tailnet", readiness)
    monkeypatch.setattr("agentworks.output.notice", notice)
    monkeypatch.setattr(_reinit_batch, "dispatch", lambda *a, **kw: pytest.fail("failed activation dispatched"))
    with pytest.raises(failure) as caught:
        manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert caught.value is primary and len(notices) == 1 and "box" in notices[0]
    assert starts == [True] and db.get_vm("box").last_started_at is not None
    assert outcomes[0].status == ("canceled" if failure is KeyboardInterrupt else "skipped")


@pytest.mark.windows
def test_shared_workspace_peers_overlap_under_their_actual_requests(db, config, fleet, monkeypatch, outcomes):
    from agentworks.agents import grants
    from agentworks.native_locks import LockMode
    from agentworks.native_locks.rows import workspace_entity_for

    db.insert_workspace("work", "/work", "box", "work")
    for name in ("first", "second"):
        db.insert_agent_grant(name, "work", "explicit")
    both = Barrier(2)
    joined = []

    def join(access, held, workspace, name, user):
        assert held.covers(workspace_entity_for(workspace), LockMode.SHARED)
        joined.append(name)
        return True

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: both.wait(timeout=10)))
    monkeypatch.setattr(grants, "join_workspace_group", join)
    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert sorted(joined) == ["first", "second"] and all(item.status == "success" for item in outcomes)


def test_implicit_binding_inherits_default_but_does_not_exactly_match_it(db, config, fleet):
    db.update_agent_template("first", None)
    defaults = dict(names=None, all_agents=True, jobs=None, update_template=None, spec=None, vm_name=None)
    exact = _batch._select(db, config, **defaults, template_name="default", inherits_from_template=None)
    inherited = _batch._select(db, config, **defaults, template_name=None, inherits_from_template="default")
    assert [row.name for row in exact] == ["second"]
    assert [row.name for row in inherited] == ["first", "second"]


@pytest.mark.parametrize("invalid", ["cycle", "dangling", "unmatched-csv"])
def test_inheritance_errors_and_entire_filter_inventory_refuse_before_prompt(
    db, config, fleet, tmp_path, monkeypatch, invalid
):
    from agentworks.errors import AgentworksError

    ancestor: str | list[str]
    if invalid == "cycle":
        config = write_operator_config(
            tmp_path,
            PLUGINS_ENABLED,
            manifests=[
                proxmox_site(),
                ManifestDoc("agent-template", "cycle-a", {"inherits": ["cycle-b"]}),
                ManifestDoc("agent-template", "cycle-b", {"inherits": ["cycle-a"]}),
            ],
        )
        ancestor = "cycle-a"
        db.update_agent_template("first", "cycle-a")
    elif invalid == "dangling":
        db.update_agent_template("first", "missing-binding")
        ancestor = "default"
    else:
        ancestor = ["mixin", "missing-filter"]
    before = db._conn.total_changes
    monkeypatch.setattr("agentworks.output.confirm", lambda *a: pytest.fail("invalid filter prompted"))
    with pytest.raises(AgentworksError):
        manager.reinit_agents(
            db,
            config,
            all_agents=True,
            template_name="default" if invalid == "unmatched-csv" else None,
            inherits_from_template=ancestor,
            interaction=TtyInteractionPolicy.ALLOW,
        )
    assert db._conn.total_changes == before


@pytest.mark.windows
def test_worker_refuses_changed_required_footprint_without_sources_or_setup(db, config, fleet, monkeypatch, outcomes):
    original = prepare_setup

    def prepare(*args, **kwargs):
        setup = original(*args, **kwargs)
        return replace(setup, secrets=(*setup.secrets, SecretDecl(name="unprepared-secret", description="")))

    monkeypatch.setattr(_reinit_worker, "prepare_setup", prepare)
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: pytest.fail("stale footprint mutated"))
    )
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert outcomes[0].status == "failed" and outcomes[0].log_path is None


@pytest.mark.windows
def test_ordinary_reinit_adopts_only_the_activation_established_address(db, config, fleet, monkeypatch):
    calls = []
    identity = db.get_vm("box").vm_uuid

    @contextmanager
    def activate(node, resolve):
        db.update_vm_tailscale("box", "100.64.0.10")
        node.reload_row()
        yield

    monkeypatch.setattr("agentworks.orchestration.activation.activation_gate", activate)
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda vm, *a, **kw: calls.append(vm.tailscale_host))
    )
    manager.reinit_agent(db, config, name="first", interaction=REFUSE)
    assert calls == ["100.64.0.10"] and db.get_vm("box").vm_uuid == identity


@pytest.mark.windows
@pytest.mark.parametrize("spec", ["{}", ""])
def test_one_named_batch_clears_an_unsupported_old_overlay_without_decoding_it(
    db, config, fleet, monkeypatch, outcomes, spec
):
    db.instance_state.put_desired_overlay("agent", "first", VersionedPayload(999, {"future": True}))
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: None))
    manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, spec=spec, interaction=REFUSE)
    assert db.instance_state.get_desired_overlay("agent", "first") is None
    assert outcomes[0].status == "success"


@pytest.mark.windows
def test_batch_legacy_conversion_uses_its_own_terminal_declaration_evidence(db, config, fleet, monkeypatch, outcomes):
    from agentworks.legacy_claude import legacy_component

    db.instance_state.put_desired_overlay("agent", "first", VersionedPayload(1, {"claude_plugins": [], "shell": "zsh"}))
    identity = db.get_agent("first").agent_uuid
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: None))
    manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    overlay = db.instance_state.get_desired_overlay("agent", "first")
    assert overlay is not None and legacy_component(overlay) is None
    assert overlay.payload.value == {"shell": "zsh"}
    assert outcomes[0].status == "success" and db.get_agent("first").agent_uuid == identity


@pytest.mark.windows
def test_failed_native_batch_checkpoint_is_retained_and_recovered_by_the_same_incarnation(
    db, config, fleet, monkeypatch, outcomes
):
    from agentworks.artifacts.application import ArtifactApplication
    from agentworks.capabilities.harness_integration.shell import ShellIntegration
    from agentworks.harness_setup.state import read_native_setup
    from tests.vm_access_support import answer_destination_identity, install_access_recorder

    db.update_agent_template("first", "scoped-first")
    identity = db.get_agent("first").agent_uuid
    monkeypatch.setenv("AW_SECRET_GIT_TOKEN_PRIVATE_FIRST", "private-first")
    monkeypatch.setenv("AW_SECRET_SETUP_FIRST", "private-setup")
    install_access_recorder(monkeypatch).answer = answer_destination_identity
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: None))

    def failure(*args):
        raise StateError("native setup refused")

    monkeypatch.setattr(ShellIntegration, "user_init", failure)
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert not read_native_setup(db, "agent", "first").records[0].complete
    monkeypatch.setattr(ShellIntegration, "user_init", lambda *a: ArtifactApplication())
    manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert read_native_setup(db, "agent", "first").records[0].complete
    assert db.get_agent("first").agent_uuid == identity
    assert [item.status for item in outcomes] == ["failed", "success"]


@pytest.mark.windows
@pytest.mark.parametrize("ordinary", [True, False])
def test_a_binding_changed_between_candidate_reads_never_authorizes_the_old_template(
    db, config, fleet, monkeypatch, ordinary
):
    get_vm = db.get_vm
    changed: list[bool] = []
    calls = []

    def read_vm(name):
        row = get_vm(name)
        if not changed:
            # prepare_candidate has already read the agent, but has not yet
            # captured the declaration it will compare under account authority.
            with closing(Database(db.path)) as other:
                other.update_agent_template("first", "child")
            changed.append(True)
        return row

    monkeypatch.setattr(db, "get_vm", read_vm)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: calls.append(kw)))
    with pytest.raises(StateError):
        if ordinary:
            manager.reinit_agent(db, config, name="first", interaction=REFUSE)
        else:
            manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert changed == [True] and not calls
    assert db.get_agent("first").template == "child"


@pytest.mark.windows
@pytest.mark.parametrize("ordinary", [True, False])
def test_setup_input_refusal_precedes_batch_consent_but_preserves_ordinary_accepted_intent(
    db, config, fleet, monkeypatch, ordinary
):
    from agentworks.errors import AgentworksError

    spec = '{"harness_integrations":{"shell":{}},"env":{"BAD":"${agw:session_name}"}}'
    confirmations: list[bool] = []
    monkeypatch.setattr("agentworks.output.confirm", lambda *a: confirmations.append(True) or False)
    monkeypatch.setattr(
        initializer,
        "create_agent_on_vm",
        applying_no_files(lambda *a, **kw: pytest.fail("invalid setup input executed")),
    )
    with pytest.raises(AgentworksError):
        if ordinary:
            manager.reinit_agent(db, config, name="first", spec=spec, interaction=REFUSE)
        else:
            manager.reinit_agents(
                db, config, names=["first"], jobs=1, spec=spec, interaction=TtyInteractionPolicy.ALLOW
            )
    assert (db.instance_state.get_desired_overlay("agent", "first") is not None) is ordinary
    assert not confirmations


@pytest.mark.windows
def test_common_activation_hold_and_ssh_refresh_happen_once_before_dispatch(db, config, fleet, monkeypatch, outcomes):
    from agentworks.vms import manager as vms

    activate = vms.activate_vm_runtime
    activations, refreshes, holds, workers = [], [], [], []
    active = 0
    caller = get_ident()

    @contextmanager
    def hold(*args, **kwargs):
        nonlocal active
        assert get_ident() == caller
        active += 1
        holds.append("open")
        try:
            yield
        finally:
            active -= 1
            holds.append("close")

    def activation(context):
        assert get_ident() == caller
        activations.append(context.vm.name)
        return activate(context)

    def refresh(*args):
        assert get_ident() == caller and active == 1
        refreshes.append(True)

    def apply(*args, **kwargs):
        assert get_ident() != caller and active == 1 and refreshes == [True]
        workers.append(kwargs["agent_name"])

    monkeypatch.setattr(ProxmoxPlatform, "vm_active", hold)
    monkeypatch.setattr(vms, "activate_vm_runtime", activation)
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", refresh)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert activations == ["box"] and refreshes == [True]
    assert active == 0 and sorted(workers) == ["first", "second"]
    assert holds == ["open", "close", "open", "close"]


@pytest.mark.windows
def test_coordinator_errors_preserve_frozen_outcomes_without_fetching_blocked_secrets(
    db, config, fleet, monkeypatch, outcomes
):
    from agentworks.agents.locks import agent_reinit_request
    from agentworks.native_locks import native_locks
    from agentworks.orchestration.batch import CoordinatorError
    from agentworks.secrets.resolver import Resolver

    db.update_agent_template("first", "scoped-first")
    blocked_names = {"git-token-private-first", "setup-first"}
    get = Resolver.get
    before: list[object] = []
    warnings: list[str] = []

    def cached(resolver, name):
        assert name not in blocked_names
        return get(resolver, name)

    def dispatch(*args, **kwargs):
        result = original_dispatch(*args, **kwargs)
        before.extend(item.value for item in result.outcomes)
        return replace(
            result,
            coordinator_errors=(
                CoordinatorError(0, "complete", OSError("blocked reporting failed")),
                CoordinatorError(1, "complete", OSError("report git-canary")),
            ),
        )

    monkeypatch.setattr(Resolver, "get", cached)
    monkeypatch.setattr(_reinit_batch, "dispatch", dispatch)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: None))
    monkeypatch.setattr("agentworks.output.warn", warnings.append)
    with native_locks(db.path, agent_reinit_request(db, db.get_agent("first"))), pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert [result.status for result in outcomes] == ["blocked", "success"]
    assert all(rendered is original for rendered, original in zip(outcomes, before, strict=True))
    assert len(warnings) == 2 and "git-canary" not in repr(warnings)


@pytest.mark.windows
def test_raising_final_sink_cannot_abandon_workers_or_their_value_copies(db, config, fleet, monkeypatch):
    from agentworks.agents.locks import agent_reinit_request
    from agentworks.native_locks import probe_locks
    from agentworks.secrets.resolver import Resolver

    attempted: list[str] = []
    projections, closed = [], []
    close = Resolver.close

    def worker(work, **kwargs):
        projections.append(work.values)
        return execute_agent(work, **kwargs)

    def render(items):
        assert len(items) == len(attempted) == 2
        raise OSError("output unavailable")

    def close_resolver(resolver):
        assert len(attempted) == 2 and all(not values for values in projections)
        close(resolver)
        closed.append(True)

    monkeypatch.setattr(_reinit_batch, "execute_agent", worker)
    monkeypatch.setattr(_reinit_batch, "render", render)
    monkeypatch.setattr(Resolver, "close", close_resolver)
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: attempted.append(kw["agent_name"]))
    )
    with pytest.raises(OSError):
        manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert closed == [True]
    for row in db.list_agents():
        probe_locks(db.path, agent_reinit_request(db, row))


@pytest.mark.windows
def test_incomplete_actual_secret_union_never_dispatches_a_partial_target(db, config, fleet, monkeypatch, outcomes):
    from agentworks.capabilities.secret_backend.env_var import _EnvVarClient
    from agentworks.errors import AgentworksError
    from agentworks.secrets.resolver import Resolver

    for name in ("first", "second"):
        db.update_agent_template(name, f"scoped-{name}")
        monkeypatch.setenv(f"AW_SECRET_GIT_TOKEN_PRIVATE_{name.upper()}", f"git-{name}-canary")
        monkeypatch.setenv(f"AW_SECRET_SETUP_{name.upper()}", f"setup-{name}-canary")
    resolve, source, close = Resolver.resolve, _EnvVarClient.resolve, Resolver.close
    reads: list[str] = []
    closed = []

    def boundary(resolver):
        # A real source changes after readiness prediction. Complete resolution
        # must refuse the whole union, not dispatch the available first target.
        monkeypatch.delenv("AW_SECRET_SETUP_SECOND")
        return resolve(resolver)

    def read(client, requests):
        reads.extend(request.name for request in requests)
        return source(client, requests)

    def dispose(resolver):
        close(resolver)
        assert resolver._values is None and not resolver._gate_values
        closed.append(True)

    monkeypatch.setattr(Resolver, "resolve", boundary)
    monkeypatch.setattr(_EnvVarClient, "resolve", read)
    monkeypatch.setattr(Resolver, "close", dispose)
    monkeypatch.setattr(_reinit_batch, "dispatch", lambda *a, **kw: pytest.fail("partial union dispatched"))
    with pytest.raises(AgentworksError):
        manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert sorted(reads) == [
        "git-token-private-first",
        "git-token-private-second",
        "proxmox-token",
        "setup-first",
        "setup-second",
    ]
    assert [result.status for result in outcomes] == ["skipped", "skipped"] and closed == [True]


@pytest.mark.windows
def test_setup_inputs_and_layer_evidence_share_a_read_snapshot(db, config, fleet, monkeypatch):
    from agentworks.owner_setup import lifecycle

    before = VersionedPayload(2, {"vm": {"env": {"PARENT_VALUE": {"value": "before"}}}, "admin": {}})
    after = VersionedPayload(2, {"vm": {"env": {"PARENT_VALUE": {"value": "after"}}}, "admin": {}})
    db.instance_state.put_desired_overlay("vm", "box", before)
    prepare = lifecycle.prepare_agent_setup
    seen: list[str | None] = []
    changed: list[bool] = []

    def prepare_inputs(*args, **kwargs):
        inputs = prepare(*args, **kwargs)
        assert inputs is not None
        seen.append(harness_inputs(inputs).target.vm["PARENT_VALUE"].value)
        with closing(Database(db.path)) as other:
            other.instance_state.put_desired_overlay("vm", "box", after)
        changed.append(True)
        return inputs

    monkeypatch.setattr(lifecycle, "prepare_agent_setup", prepare_inputs)
    monkeypatch.setattr(
        initializer,
        "create_agent_on_vm",
        applying_no_files(lambda *a, **kw: pytest.fail("stale setup inputs executed")),
    )
    with pytest.raises(StateError) as caught:
        manager.reinit_agent(db, config, name="first", spec='{"harness_integrations":{"shell":{}}}', interaction=REFUSE)
    assert seen == ["before"] and changed == [True], str(caught.value)
    assert db.instance_state.get_desired_overlay("vm", "box").payload == after
