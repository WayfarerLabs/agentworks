"""Env that features emit by secret name, through the commands that collect, resolve and compose it.

Real config, registry, resolver, backend loop (env-var backend), owner setup
and feature engine. The platform, the accesses and each owner's core
mutation are the fakes. A secret here is declared nowhere unless a test says
so: its name comes from an activation's config or from a stored record.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pytest

from agentworks.agents import initializer as agent_initializer
from agentworks.agents import manager as agent_manager
from agentworks.db import InitStatus, ProvisioningStatus, SessionMode, VMStatus
from agentworks.env.applied import applied_scopes
from agentworks.env.entry import SecretEnvEntry
from agentworks.errors import AgentworksError, SecretUnavailableError, StateConflictError, StateError
from agentworks.feature_setup.model import FeatureRecord, FeatureSetupState
from agentworks.feature_setup.state import read_feature_setup, write_feature_setup
from agentworks.plugins import SYSTEM_PLUGINS, Plugin, seated_plugin
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.secrets.orchestration import compute_needed_secrets
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.secrets.resolver import Resolver
from agentworks.sessions import manager as session_manager
from agentworks.sessions import multi_console
from agentworks.vms import manager as vm_manager
from agentworks.workspaces import manager as workspace_manager
from tests.conftest import ManifestDoc, isolate_home, seed_vm_trust, stub_vm_ssh_identity
from tests.declared_files._apply_support import applying_no_files
from tests.feature_fixtures import DoubleFeature, SecondDoubleFeature
from tests.orchestrated_fixtures import proxmox_site, write_operator_config
from tests.vms.test_files_commands import _pass_base_checks

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.secrets.orchestration import SecretTarget
    from tests.vm_access_support import AccessRecorder

REFUSE = TtyInteractionPolicy.REFUSE


@pytest.fixture(autouse=True)
def _doubles(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Seat the doubles and index their plugin, so a real registry publishes their rows."""
    DoubleFeature.observed.clear()
    plugin = Plugin(name="doubles", capabilities={"feature": (DoubleFeature, SecondDoubleFeature)})
    monkeypatch.setitem(SYSTEM_PLUGINS, "doubles", plugin)
    with seated_plugin(plugin):
        yield
    DoubleFeature.observed.clear()


@pytest.fixture
def created(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each owner's first change to the VM, which runs nothing."""
    calls: list[str] = []
    monkeypatch.setattr(agent_initializer, "create_new_agent_user", lambda *a, **k: calls.append("agent-user"))
    monkeypatch.setattr(
        agent_initializer, "create_agent_on_vm", applying_no_files(lambda *a, **k: calls.append("agent-setup"))
    )
    monkeypatch.setattr(agent_initializer, "delete_agent_on_vm", lambda *a, **k: None)
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.create_vm_workspace",
        lambda *a, **k: calls.append("workspace") or "/srv/project",
    )
    return calls


@pytest.fixture
def box(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, vm_access_recorder: AccessRecorder
) -> Callable[..., Config]:
    """A reachable VM ``box`` with agent ``dev`` and workspace ``ws``; returns the config builder, given manifests."""
    isolate_home(monkeypatch, tmp_path / "home")
    stub_vm_ssh_identity(monkeypatch)
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: None)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    monkeypatch.setattr(vm_manager, "verify_tailscale_available", lambda: None)
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *a: VMStatus.RUNNING)
    db.insert_vm("box", site="proxmox", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    db.update_vm_platform_metadata("box", {"vmid": "101"})
    seed_vm_trust("box")
    db.insert_agent("dev", "box", "agt-dev", template="default")
    db.insert_workspace("ws", "/srv/ws", "box", "ws-ws", template="default")
    db.insert_agent_grant("dev", "ws", "explicit")
    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "pve-token")
    monkeypatch.setenv("AW_SECRET_HANDED_ON", "handed-on-value")
    monkeypatch.setenv("AW_SECRET_LATER", "later-value")

    def config(*manifests: ManifestDoc) -> Config:
        plugins = '\n[plugins]\nsystem = ["proxmox", "doubles"]\n'
        return write_operator_config(tmp_path, plugins, manifests=[proxmox_site(), *manifests])

    return config


def _template(kind: str, **features: dict[str, Any]) -> ManifestDoc:
    return ManifestDoc(kind, "default", {"features": features})


def _naming(secret: str = "handed-on", name: str = "TOKEN") -> dict[str, Any]:
    """An activation given ``secret`` that emits it by name."""
    return {"token": secret, "emit_secrets": {name: secret}}


def _record(component: str, feature: str = "double", **env: str | SecretEnvEntry) -> FeatureRecord:
    return FeatureRecord(component=component, feature=feature, config={}, complete=True, emitted_env=env)  # type: ignore[arg-type]


def _write(db: Database, kind: str, name: str, *records: FeatureRecord) -> None:
    write_feature_setup(db, kind, name, FeatureSetupState(records=records), operation="fixture")  # type: ignore[arg-type]


def _named(secret: str) -> SecretEnvEntry:
    return SecretEnvEntry(secret=secret)


def _after_resolving(monkeypatch: pytest.MonkeyPatch, change: Callable[[], None]) -> None:
    """Run ``change`` once, when the command's secrets have resolved, as another command finishing then would."""
    resolve, pending = Resolver.resolve, [change]

    def resolving(self: Resolver) -> None:
        resolve(self)
        if pending:
            pending.pop()()

    monkeypatch.setattr(Resolver, "resolve", resolving)


def _environments() -> dict[str, dict[str, str]]:
    """Each facet operation's environment, by ``feature.operation``; the last call of each."""
    return {
        f"{item.feature}.{item.operation}": dict(cast("Any", item.invocation).environment)
        for item in DoubleFeature.observed
    }


def _stored(db: Database, *owners: tuple[str, str]) -> str:
    return "".join(
        str(item.payload.value)
        for kind, name in owners
        for item in db.instance_state.get_applied_slices(kind, name)  # type: ignore[arg-type]
    )


# -- the current value reaches workloads, and is stored nowhere ----------------


def test_an_agents_feature_hands_its_secret_on_to_later_setup_and_exec_without_storing_it(
    db: Database,
    box: Callable[..., Config],
    created: list[str],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = box(_template("agent-template", double=_naming(), second={}))
    agent_manager.create_agent(db, config, name="fresh", vm_name="box", interaction=REFUSE)

    environments = _environments()
    assert "TOKEN" not in environments["double.user_init"]
    assert environments["second.user_init"]["TOKEN"] == "handed-on-value"
    assert read_feature_setup(db, "agent", "fresh").emitted_env("agent") == {"TOKEN": _named("handed-on")}
    assert "handed-on-value" not in _stored(db, ("agent", "fresh"))

    def exec_token() -> str:
        assert agent_manager.exec_agent(db, config, name="fresh", command=["true"], interaction=REFUSE) == 0
        return str(vm_access_recorder.requests("stream")[-1].env["TOKEN"])

    assert exec_token() == "handed-on-value"
    # A rotated value is used by the next command, with no reinit.
    monkeypatch.setenv("AW_SECRET_HANDED_ON", "rotated-value")
    assert exec_token() == "rotated-value"


@pytest.mark.parametrize("command", ["agent-exec", "agent-shell", "vm-exec", "vm-shell"])
def test_a_direct_command_composes_the_emission_it_collected_secrets_for(
    db: Database,
    box: Callable[..., Config],
    vm_access_recorder: AccessRecorder,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    config = box()
    _write(db, "vm", "box", _record("vm", FROM_VM=_named("handed-on")), _record("admin", WHO=_named("handed-on")))
    _write(db, "agent", "dev", _record("agent", WHO=_named("handed-on")))

    def rewrite() -> None:
        # Another command finishes while this one resolves, and names a secret this one never asked for.
        _write(db, "vm", "box", _record("vm", FROM_VM=_named("later")), _record("admin", WHO=_named("later")))
        _write(db, "agent", "dev", _record("agent", WHO=_named("later")))

    _after_resolving(monkeypatch, rewrite)
    kind, _, verb = command.partition("-")
    options: dict[str, Any] = {"workspace_name": "ws", "interaction": REFUSE}
    if kind == "agent":
        if verb == "exec":
            agent_manager.exec_agent(db, config, name="dev", command=["true"], **options)
        else:
            agent_manager.shell_agent(db, config, name="dev", **options)
    elif verb == "exec":
        vm_manager.exec_vm(db, config, "box", ["true"], **options)
    else:
        vm_manager.shell_vm(db, config, "box", **options)

    (request,) = vm_access_recorder.requests("stream" if verb == "exec" else "attach")
    assert (request.env["FROM_VM"], request.env["WHO"]) == ("handed-on-value", "handed-on-value")


# -- every other site: what is collected covers what is composed ---------------


@pytest.mark.parametrize("site", ["agent-session", "admin-session", "agent-pane", "admin-pane", "admin-shell"])
def test_the_secrets_a_site_collects_are_all_it_needs_to_compose(
    db: Database, box: Callable[..., Config], site: str
) -> None:
    from agentworks.bootstrap import build_registry

    registry = build_registry(box())
    as_admin = site.startswith("admin")
    _write(
        db,
        "vm",
        "box",
        _record("vm", FROM_VM=_named("on-vm"), WHO=_named("hidden")),
        _record("admin", WHO=_named("on-admin")),
    )
    _write(db, "agent", "dev", _record("agent", WHO=_named("on-agent")))
    db.insert_session(
        "s1",
        "ws",
        "default",
        SessionMode.ADMIN if as_admin else SessionMode.AGENT,
        None if as_admin else "dev",
        socket_path="/run/s1.sock",
    )
    vm, session, workspace = db.get_vm("box"), db.get_session("s1"), db.get_workspace("ws")
    assert vm is not None and session is not None and workspace is not None
    linux_user = vm.admin_username if as_admin else "agt-dev"

    target: SecretTarget | None
    compose: Callable[[dict[str, str]], dict[str, str]]
    if site.endswith("session"):
        scopes = applied_scopes(
            db,
            registry,
            vm,
            workspace=workspace,
            agent=None if as_admin else db.get_agent("dev"),
            admin=as_admin,
            session=session,
        )
        target = scopes.collection_target()

        def compose(values: dict[str, str]) -> dict[str, str]:
            return session_manager._compose_session_env(
                registry,
                scopes,
                values=values,
                vm=vm,
                ws=workspace,
                session_name="s1",
                mode=SessionMode(session.mode),
                agent_name=session.agent_name,
                linux_user=linux_user,
            )

    elif site.endswith("pane"):
        target = multi_console._pane_secret_target(db, registry, vm=vm, session=session, is_admin_pane=as_admin)

        def compose(values: dict[str, str]) -> dict[str, str]:
            return multi_console._resolve_pane_env(
                db, registry, values=values, vm=vm, session=session, pane_user=linux_user, is_admin_pane=as_admin
            )

    else:
        target = multi_console._admin_only_secret_target(db, registry, vm, label="fixture")

        def compose(values: dict[str, str]) -> dict[str, str]:
            return multi_console._resolve_admin_env(db, registry, values=values, vm=vm)

    assert target is not None
    own = "on-admin" if as_admin else "on-agent"
    collected = {decl.name for decl in compute_needed_secrets([target], registry)}
    # The VM's emission of WHO is hidden by the user's, so its secret is not asked for.
    assert collected == {"on-vm", own}
    env = compose({name: f"value of {name}" for name in collected})
    assert (env["FROM_VM"], env["WHO"]) == ("value of on-vm", f"value of {own}")


# -- a record that changed while the command resolved --------------------------


def _setup_command(db: Database, config: Config, command: str) -> None:
    options: dict[str, Any] = {"interaction": REFUSE}
    if command == "agent-create":
        agent_manager.create_agent(db, config, name="fresh", vm_name="box", **options)
    elif command == "agent-reinit":
        agent_manager.reinit_agent(db, config, name="dev", **options)
    elif command == "agent-reinit-batch":
        agent_manager.reinit_agents(db, config, names=["dev", "other"], jobs=1, yes=True, **options)
    elif command == "workspace-create":
        workspace_manager.create_workspace(db, config, name="project", vm_name="box", **options)
    else:
        session_manager.create_session(
            db, config, name="s1", new_workspace=True, new_agent=True, vm_name="box", **options
        )


@pytest.mark.parametrize(
    "command", ["agent-create", "agent-reinit", "agent-reinit-batch", "workspace-create", "session-create"]
)
def test_a_setup_command_whose_ancestor_changed_refuses_before_it_changes_anything(
    db: Database, box: Callable[..., Config], created: list[str], monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    config = box(
        _template("agent-template", double={}),
        # The session's new workspace has no setup: only its agent's could refuse, once the workspace exists.
        _template("workspace-template", **({} if command == "session-create" else {"double": {}})),
        # The session authors the name itself, so only the setup of its new owners needs the VM's secret.
        ManifestDoc("session-template", "default", {"harness_integration": {"name": "shell"}, "env": {"TOKEN": "x"}}),
    )
    db.insert_agent("other", "box", "agt-other", template="default")
    before = _record("agent", KEPT="x")
    _write(db, "agent", "dev", before)
    _write(db, "vm", "box", _record("vm", TOKEN=_named("handed-on")))
    _after_resolving(monkeypatch, lambda: _write(db, "vm", "box", _record("vm", TOKEN=_named("later"))))

    with pytest.raises(StateError) as refused:
        _setup_command(db, config, command)

    # A batch reports its targets' refusals together, under one error.
    assert command == "agent-reinit-batch" or isinstance(refused.value, StateConflictError)
    assert created == [] and DoubleFeature.observed == []
    assert db.get_agent("fresh") is None and db.get_workspace("project") is None and db.get_session("s1") is None
    assert read_feature_setup(db, "agent", "dev").records == (before,)


def test_a_batch_reinit_composes_what_the_vm_emits_once_its_targets_run(
    db: Database, box: Callable[..., Config], created: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = box(_template("agent-template", double={}))
    db.insert_agent("other", "box", "agt-other", template="default")
    _write(db, "vm", "box", _record("vm", TOKEN=_named("handed-on"), PLAIN="old"))
    # No new secret is needed, so nothing about the change concerns the batch.
    _after_resolving(monkeypatch, lambda: _write(db, "vm", "box", _record("vm", PLAIN="new")))

    _setup_command(db, config, "agent-reinit-batch")

    environments = [cast("Any", item.invocation).environment for item in DoubleFeature.observed]
    assert [(env["PLAIN"], "TOKEN" in env) for env in environments] == [("new", False), ("new", False)]


def test_a_session_for_a_new_agent_asks_for_none_of_the_admins_emitted_secrets(
    db: Database, box: Callable[..., Config], monkeypatch: pytest.MonkeyPatch, resolve_counter: list[list[str]]
) -> None:
    config = box(ManifestDoc("session-template", "default", {"harness_integration": {"name": "shell"}}))
    _write(db, "vm", "box", _record("vm", FROM_VM=_named("handed-on")), _record("admin", WHO=_named("later")))

    def stop() -> None:
        raise StateError("resolved")

    _after_resolving(monkeypatch, stop)
    with pytest.raises(StateError):
        _setup_command(db, config, "session-create")
    asked = {name for batch in resolve_counter for name in batch}
    assert "handed-on" in asked and "later" not in asked


# -- a secret nobody supplies: who named it, and what replaces the entry -------


@pytest.mark.parametrize(
    ("command", "emitter"),
    [
        ("agent-exec", ("agent", "dev")),
        ("agent-create", ("vm", "box")),
        ("agent-reinit", ("vm", "box")),
        ("agent-reinit-batch", ("vm", "box")),
        ("session-create", ("vm", "box")),
    ],
)
def test_a_retired_emitted_secret_is_reported_with_its_owner_and_the_command_that_replaces_it(
    db: Database, box: Callable[..., Config], created: list[str], command: str, emitter: tuple[str, str]
) -> None:
    config = box(_template("agent-template", double={}))
    db.insert_agent("other", "box", "agt-other", template="default")
    kind, name = emitter
    _write(db, kind, name, _record(kind, TOKEN=_named("retired")))

    with pytest.raises(SecretUnavailableError) as refused:
        if command == "agent-exec":
            agent_manager.exec_agent(db, config, name="dev", command=["true"], interaction=REFUSE)
        else:
            _setup_command(db, config, command)

    assert (refused.value.entity_kind, refused.value.entity_name) == emitter
    assert "TOKEN" in str(refused.value) and f"agw {kind} reinit {name}" in (refused.value.hint or "")
    assert created == []


def test_a_prompt_for_a_retired_emitted_secret_says_where_its_name_came_from(
    db: Database, box: Callable[..., Config], monkeypatch: pytest.MonkeyPatch, vm_access_recorder: AccessRecorder
) -> None:
    config = box()
    _write(db, "agent", "dev", _record("agent", TOKEN=_named("retired")))
    prompts: list[str] = []

    def prompt(message: str, *, hint: str | None = None) -> str:
        prompts.append(f"{message} {hint}")
        return "typed"

    monkeypatch.setattr("agentworks.output.prompt_secret", prompt)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    allow = TtyInteractionPolicy.ALLOW
    assert agent_manager.exec_agent(db, config, name="dev", command=["true"], interaction=allow) == 0
    (shown,) = prompts
    assert "TOKEN" in shown and "agw agent reinit dev" in shown


# -- an owner's own previous emission never stands in its reinit's way ----------


def test_an_agent_reinit_replaces_a_record_that_names_a_retired_secret(
    db: Database, box: Callable[..., Config], created: list[str], vm_access_recorder: AccessRecorder
) -> None:
    config = box(_template("agent-template", double=_naming()))
    _write(db, "agent", "dev", _record("agent", TOKEN=_named("retired")))
    # Nothing can supply the retired secret, so what composes the agent's env is refused.
    with pytest.raises(SecretUnavailableError):
        agent_manager.exec_agent(db, config, name="dev", command=["true"], interaction=REFUSE)

    agent_manager.reinit_agent(db, config, name="dev", interaction=REFUSE)

    assert read_feature_setup(db, "agent", "dev").emitted_env("agent") == {"TOKEN": _named("handed-on")}
    assert agent_manager.exec_agent(db, config, name="dev", command=["true"], interaction=REFUSE) == 0


def test_an_agents_old_literal_does_not_hide_an_ancestors_secret_from_its_reinit(
    db: Database, box: Callable[..., Config], created: list[str]
) -> None:
    config = box(_template("agent-template", double={"emit_env": {"TOKEN": "new literal"}}, second={}))
    _write(db, "vm", "box", _record("vm", TOKEN=_named("handed-on")))
    _write(db, "agent", "dev", _record("agent", TOKEN="old literal"))

    agent_manager.reinit_agent(db, config, name="dev", interaction=REFUSE)

    environments = _environments()
    # The first feature runs before this run emitted anything, so it sees the VM's.
    assert environments["double.user_init"]["TOKEN"] == "handed-on-value"
    assert environments["second.user_init"]["TOKEN"] == "new literal"


@pytest.fixture
def vm_core(monkeypatch: pytest.MonkeyPatch, vm_access_recorder: AccessRecorder) -> None:
    """VM initialization's core steps, which run nothing; its owner setup is the real one."""
    from agentworks.vms.initializer.ssh_keys import AuthorizedKeysUnproven

    monkeypatch.setattr("agentworks.vms.initializer.driver._phase_b_setup", lambda *a, **k: frozenset())
    monkeypatch.setattr(
        "agentworks.vms.initializer.driver._reconcile_authorized_keys", lambda *a, **k: AuthorizedKeysUnproven()
    )
    _pass_base_checks(vm_access_recorder)


@pytest.mark.usefixtures("vm_core")
def test_a_vm_reinit_collects_nothing_from_the_records_it_replaces_and_the_admin_gets_the_new_emission(
    db: Database, box: Callable[..., Config], resolve_counter: list[list[str]]
) -> None:
    config = box(_template("vm-template", double=_naming()), _template("admin-template", second={}))
    _write(
        db,
        "vm",
        "box",
        _record("vm", TOKEN=_named("retired")),
        _record("admin", "second", OWN=_named("retired-too")),
    )

    vm_manager.reinit_vm(db, config, "box", interaction=REFUSE)

    assert not {"retired", "retired-too"} & {name for batch in resolve_counter for name in batch}
    environment = _environments()["second.user_init"]
    assert environment["TOKEN"] == "handed-on-value" and "OWN" not in environment
    state = read_feature_setup(db, "vm", "box")
    assert (state.emitted_env("vm"), state.emitted_env("admin")) == ({"TOKEN": _named("handed-on")}, {})
    assert "handed-on-value" not in _stored(db, ("vm", "box"))


@pytest.mark.usefixtures("vm_core")
def test_a_vm_feature_that_fails_keeps_only_the_secret_names_its_activation_may_still_hand_on(
    db: Database, box: Callable[..., Config]
) -> None:
    config = box(
        _template("vm-template", double={"token": "handed-on", "env": {"P": {"secret": "later"}}, "fail": "refused"}),
        _template("admin-template", second={}),
    )
    previous = _record("vm", KEPT=_named("handed-on"), GONE=_named("retired"), PRIVATE=_named("later"), LITERAL="x")
    _write(db, "vm", "box", previous)

    with pytest.raises(AgentworksError):
        vm_manager.reinit_vm(db, config, "box", interaction=REFUSE)

    state = read_feature_setup(db, "vm", "box")
    assert state.emitted_env("vm") == {"KEPT": _named("handed-on"), "LITERAL": "x"}
    # The admin's setup ran with what was kept, whose secret the operation had resolved.
    environment = _environments()["second.user_init"]
    assert environment["KEPT"] == "handed-on-value" and "GONE" not in environment
