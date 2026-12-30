"""Session features through create, start and restart: when they run, what they see, and what a refusal leaves.

Real config, registry, resolver and backend loop (env-var backend); the
platform, the reachability probe, tmux and the accesses are the fakes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pytest

from agentworks.artifacts.application import ArtifactPublication
from agentworks.artifacts.session import HOME_PROBE
from agentworks.artifacts.state import read_captures
from agentworks.capabilities.feature import Feature, FeatureEmission
from agentworks.capabilities.feature.setup import SessionFeatureInvocation
from agentworks.capabilities.harness_integration import ShellIntegration
from agentworks.db import AppliedStateKey, Database, InitStatus, SessionMode, SessionStatus, VersionedPayload
from agentworks.env.record import emitted_var, read_env
from agentworks.errors import AgentworksError, ExternalError, StateError
from agentworks.execution.access import Admin, Agent
from agentworks.plugins import Plugin, seated_plugin
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.secrets.resolver import Resolver
from agentworks.sessions import manager as session_manager
from agentworks.sessions.manager._queries import session_description_data
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc, stub_vm_ssh_identity
from tests.env_support import emit
from tests.feature_fixtures import DoubleFeature, SecondDoubleFeature, operations
from tests.orchestrated_fixtures import proxmox_site, write_operator_config
from tests.sessions.test_create_start_restart_orchestrated import (
    BOOT_ID,
    _patch_session_ops,
    _route_guests,
    _seed_stopped_proxmox_vm,
    _Target,
)
from tests.vm_access_support import guest_result

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from tests.vm_access_support import AccessRecorder

_SECRETS = {"api-key": "env-private", "feature-token": "token-private", "private-token": "feature-private"}
_SOCKET = "/run/agentworks/admin-tmux-sockets/agentworks/s1.sock"


class UserOnlyFeature(DoubleFeature):
    """A feature with no session facet: its ``session_init`` is the base's refusal."""

    name = "user-only"
    description = "A fixture feature that does not implement the session facet"
    session_init = Feature.session_init


@pytest.fixture(autouse=True)
def _seated(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Seat the fixture features and index their plugin, so a real registry publishes their rows."""
    from agentworks.plugins import SYSTEM_PLUGINS

    DoubleFeature.observed.clear()
    features = (DoubleFeature, SecondDoubleFeature, UserOnlyFeature)
    plugin = Plugin(name="doubles", capabilities={"feature": features})
    monkeypatch.setitem(SYSTEM_PLUGINS, "doubles", plugin)
    with seated_plugin(plugin):
        yield
    DoubleFeature.observed.clear()


@pytest.fixture
def launch(db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A reachable VM with one workspace, and a config whose default session template activates ``features``."""
    from agentworks.db import VMStatus
    from agentworks.plugins.proxmox.platform import ProxmoxPlatform

    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "pve-token")
    for name, value in _SECRETS.items():
        monkeypatch.setenv(f"AW_SECRET_{name.upper().replace('-', '_')}", value)
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *a: VMStatus.RUNNING)
    monkeypatch.setattr(vm_manager, "_await_tailnet", lambda *a, **k: None)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    stub_vm_ssh_identity(monkeypatch)
    _seed_stopped_proxmox_vm(db)
    db.update_vm_init_status("box", InitStatus.COMPLETE)

    class Launch:
        events: list[str] = []
        pane_env: dict[str, str] = {}
        contexts: list[Any] = []
        harness_reads: list[str] = []
        recorder: AccessRecorder

        def config(
            self,
            features: dict[str, Any],
            *,
            plugins: str = '"proxmox", "doubles"',
            artifacts: dict[str, Any] | None = None,
        ) -> Any:
            template = {
                "harness_integration": {"name": "shell"},
                "env": {"AUTHORED": "session", "API_KEY": {"secret": "api-key"}},
                "features": features,
                **({} if artifacts is None else {"artifacts": artifacts}),
            }
            manifests = [
                proxmox_site(),
                ManifestDoc("session-template", "default", template),
                *(ManifestDoc("secret", name, description="fixture") for name in _SECRETS),
            ]
            return write_operator_config(tmp_path, f"\n[plugins]\nsystem = [{plugins}]\n", manifests=manifests)

        def running_session(self) -> None:
            db.insert_session("s1", "ws1", "default", SessionMode.ADMIN, socket_path=_SOCKET)
            db.update_session_runtime("s1", socket_path=_SOCKET, pid=4242, boot_id=BOOT_ID, tmux_server_start_ticks=77)
            monkeypatch.setattr(session_manager, "_ensure_pid", lambda session, **kwargs: session)
            monkeypatch.setattr(session_manager, "check_session_status", lambda *a, **k: SessionStatus.RUNNING)
            monkeypatch.setattr(
                session_manager,
                "observe_session_statuses",
                lambda sessions, **kwargs: {session.name: SessionStatus.RUNNING for session in sessions},
            )
            monkeypatch.setattr(
                "agentworks.sessions.manager._teardown_session", lambda *a, **k: self.events.append("kill")
            )

    result = Launch()
    result.events, result.pane_env, result.contexts, result.harness_reads = [], {}, [], []
    _patch_session_ops(monkeypatch, result.events, result.pane_env)

    class Guest(_Target):
        """The launch guest, which also knows its user's home: a session with artifacts asks for it."""

        def answer(self, call: Any) -> Any:
            if call.request == HOME_PROBE:
                return guest_result(stdout="/home/agentworks")
            return super().answer(call)

    result.recorder = _route_guests(monkeypatch, Guest(result.events), Guest(result.events))
    # The guest double has no file system: publication of the staged run is out of these tests' reach.
    monkeypatch.setattr("agentworks.artifacts.session.publish_artifacts", lambda *a, **k: ArtifactPublication())

    start = ShellIntegration.start
    prepare = ShellIntegration.prepare_artifacts

    def recording_start(self: Any, ctx: Any, *args: Any, **kwargs: Any) -> Any:
        DoubleFeature.observed.append(cast("Any", type("Observed", (), {"feature": "shell", "operation": "start"})()))
        # What the harness integration is handed when it asks for a secret only a feature declares.
        try:
            ctx.secret("feature-token")
            result.harness_reads.append("delivered")
        except AgentworksError:
            result.harness_reads.append("refused")
        return start(self, ctx, *args, **kwargs)

    def recording_prepare(self: Any, context: Any) -> Any:
        result.contexts.append(context)
        return prepare(self, context)

    monkeypatch.setattr(ShellIntegration, "start", recording_start)
    monkeypatch.setattr(ShellIntegration, "prepare_artifacts", recording_prepare)
    return result


_EMITTING = {
    "double": {
        "token": "feature-token",
        "env": {"PRIVATE": {"secret": "private-token"}, "LITERAL": "${agw:session_name}"},
        "emit_env": {"FROM_FIRST": "one", "AUTHORED": "emitted"},
        "emit_hints": {"note": "emitted for this launch"},
    },
    "second": {},
}


def _invocations() -> list[SessionFeatureInvocation]:
    return [
        cast("SessionFeatureInvocation", item.invocation)
        for item in DoubleFeature.observed
        if item.operation == "session_init"
    ]


def test_create_runs_session_features_before_the_harness_starts_and_applies_what_they_emit(
    db: Database, launch: Any, resolve_counter: list[list[str]]
) -> None:
    config = launch.config(_EMITTING)

    session_manager.create_session(
        db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
    )

    assert operations() == [("double", "session_init"), ("second", "session_init"), ("shell", "start")]
    first, second = _invocations()
    assert isinstance(first, SessionFeatureInvocation)
    assert (first.session_name, first.workspace_name, first.root) == ("s1", "ws1", "/home/me/ws1")
    # The composed session env, and the activation's own private env and secrets beside it.
    assert (first.environment["AUTHORED"], first.environment["API_KEY"]) == ("session", "env-private")
    assert first.environment["AGENTWORKS_SESSION"] == "s1"
    assert first.private_environment == {"PRIVATE": "feature-private", "LITERAL": "s1"}
    assert first.secrets == {"feature-token": "token-private", "private-token": "feature-private"}
    assert "PRIVATE" not in first.environment and "FROM_FIRST" not in first.environment
    # The next feature sees what the first emitted, except a name the session's own template authors.
    assert (second.environment["FROM_FIRST"], second.environment["AUTHORED"]) == ("one", "session")
    assert second.private_environment == {} and second.secrets == {}

    # The emission reaches this launch: the pane env, and the harness's artifact context with the hint.
    assert (launch.pane_env["FROM_FIRST"], launch.pane_env["AUTHORED"]) == ("one", "session")
    assert "PRIVATE" not in launch.pane_env and "feature-private" not in launch.pane_env.values()
    (context,) = launch.contexts
    assert context.environment["FROM_FIRST"] == "one"
    assert [(item.content.name, item.origin.producer) for item in context.inputs.items()] == [
        ("note", "feature/double")
    ]
    # The hint is stored with the session's other artifact inputs.
    assert set(read_captures(db, "session", "s1")["session"].inputs.hints) == {"note"}

    # Every secret joined the one boundary resolution, once.
    resolved = [name for batch in resolve_counter for name in batch]
    assert sorted(name for name in resolved if name in _SECRETS) == sorted(_SECRETS)
    # The harness integration is refused a secret only a session feature declares.
    assert launch.harness_reads == ["refused"]
    # No private value is kept in the session's state.
    stored = "".join(str(item.payload.value) for item in db.instance_state.get_applied_slices("session", "s1"))
    assert not any(value in stored for value in _SECRETS.values())
    assert db.get_session("s1") is not None and "tmux_create" in launch.events

    # Describe lists the activated features, in launch order, and shows no private value.
    description = session_manager.session_description(db, config, name="s1")
    assert description.features == ("double", "second")
    rendered = str(session_description_data(description))
    assert not any(value in rendered for value in _SECRETS.values())


def test_a_feature_that_fails_on_create_refuses_the_launch_and_leaves_no_session(db: Database, launch: Any) -> None:
    config = launch.config({"double": {"token": "feature-token", "fail": "refused"}, "second": {}})

    with pytest.raises(AgentworksError) as refused:
        session_manager.create_session(
            db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
        )

    # The feature's own error type survives, naming the session, with the secret it quoted redacted.
    assert isinstance(refused.value, ExternalError)
    assert (refused.value.entity_kind, refused.value.entity_name) == ("session", "s1")
    assert "token-private" not in str(refused.value)
    # Nothing after the failing feature ran, and nothing of the session exists.
    assert operations() == [("double", "session_init")]
    assert db.get_session("s1") is None and "tmux_create" not in launch.events
    assert read_captures(db, "session", "s1") == {}


@pytest.mark.parametrize("operation", ["start_session", "restart_session"])
def test_start_and_restart_run_session_features_before_the_old_runtime_is_touched(
    db: Database, launch: Any, resolve_counter: list[list[str]], monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    config = launch.config(_EMITTING)
    launch.running_session()
    options: dict[str, Any] = {"yes": True}
    if operation == "start_session":
        monkeypatch.setattr(session_manager, "check_session_status", lambda *a, **k: SessionStatus.STOPPED)
        monkeypatch.setattr(
            session_manager,
            "observe_session_statuses",
            lambda sessions, **kwargs: {session.name: SessionStatus.STOPPED for session in sessions},
        )
        options = {}
    order: list[str] = launch.events
    original = DoubleFeature.session_init

    def ordered(self: Any, invocation: Any) -> FeatureEmission:
        order.append(f"feature:{self.name}")
        return original(self, invocation)

    monkeypatch.setattr(DoubleFeature, "session_init", ordered)

    getattr(session_manager, operation)(db, config, name="s1", interaction=TtyInteractionPolicy.REFUSE, **options)

    assert order.index("feature:double") < order.index("feature:second") < order.index("tmux_create")
    if operation == "restart_session":
        assert order.index("feature:second") < order.index("kill")
    assert launch.pane_env["FROM_FIRST"] == "one"
    resolved = [name for batch in resolve_counter for name in batch]
    assert sorted(name for name in resolved if name in _SECRETS) == sorted(_SECRETS)
    assert launch.harness_reads == ["refused"]


def test_what_a_session_feature_set_for_its_launch_never_reads_as_stale(db: Database, launch: Any) -> None:
    config = launch.config(_EMITTING)
    launch.running_session()
    emit(db, "vm", "box", vm={"cloud": {"FROM_FIRST": "vm", "AUTHORED": "vm", "OTHER": "vm"}})

    session_manager.restart_session(db, config, name="s1", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert launch.pane_env["FROM_FIRST"] == "one"
    record = read_env(db, "session", "s1")
    assert record is not None and record.ancestors is not None
    # The session's template authors AUTHORED, so its feature's emission of that name was not used.
    assert record.launch_only == {"FROM_FIRST"}
    assert (record.ancestors["OTHER"], "FROM_FIRST" in record.ancestors) == (("vm", emitted_var("cloud", "vm")), False)

    def stale() -> list[str]:
        state = session_manager.session_description(db, config, name="s1").instance_state
        [comparison] = [item for item in state.comparisons if item.key == "launch-env"]
        return [item.field for item in comparison.differences]

    assert stale() == []
    emit(db, "vm", "box", vm={"cloud": {"FROM_FIRST": "changed", "OTHER": "vm"}})
    assert stale() == []
    emit(db, "vm", "box", vm={"cloud": {"OTHER": "changed"}})
    assert stale() == ["OTHER"]


def test_an_ancestor_s_unreadable_feature_record_leaves_a_restarted_session_running(
    db: Database, launch: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = launch.config(_EMITTING)
    launch.running_session()
    damaged = {AppliedStateKey.FEATURE_SETUP: VersionedPayload(99, {})}
    db.instance_state.replace_applied_slices("vm", "box", "fixture", damaged)
    monkeypatch.setattr(Resolver, "resolve", lambda self: pytest.fail("the launch's secrets were resolved"))

    with pytest.raises(AgentworksError):
        session_manager.restart_session(db, config, name="s1", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    # Not even a session feature ran.
    assert operations() == []
    assert "kill" not in launch.events and "tmux_create" not in launch.events
    assert read_env(db, "session", "s1") is None


def test_a_feature_that_fails_on_restart_leaves_the_running_session_untouched(db: Database, launch: Any) -> None:
    config = launch.config({"double": {"fail": "refused"}})
    launch.running_session()
    before = db.get_session("s1")

    with pytest.raises(AgentworksError):
        session_manager.restart_session(db, config, name="s1", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert "kill" not in launch.events and "tmux_create" not in launch.events
    after = db.get_session("s1")
    assert after is not None and before is not None
    assert (after.pid, after.boot_id, after.tmux_server_start_ticks) == (
        before.pid,
        before.boot_id,
        before.tmux_server_start_ticks,
    )


def test_a_feature_without_a_session_facet_is_refused_before_any_secret_resolves(
    db: Database, launch: Any, resolve_counter: list[list[str]]
) -> None:
    config = launch.config({"user-only": {"token": "feature-token"}})

    with pytest.raises(StateError):
        session_manager.create_session(
            db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert resolve_counter == [] and DoubleFeature.observed == []
    assert db.get_session("s1") is None


def test_a_feature_of_a_disabled_plugin_is_refused_before_any_secret_resolves(
    db: Database, launch: Any, resolve_counter: list[list[str]]
) -> None:
    config = launch.config({"double": {"token": "feature-token"}}, plugins='"proxmox"')

    with pytest.raises(AgentworksError):
        session_manager.create_session(
            db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert resolve_counter == [] and DoubleFeature.observed == []
    assert db.get_session("s1") is None


def test_a_session_nodes_secret_references_are_its_harness_integrations_and_its_features(
    db: Database, launch: Any
) -> None:
    """What every launch path resolves and preflight predicts: create, start, restart and the batch restore."""
    from agentworks.bootstrap import load_request_registry
    from agentworks.feature_setup.session import bind_session_features
    from agentworks.sessions.nodes import live_session_node
    from agentworks.sessions.templates import resolve_template
    from agentworks.vms.nodes import live_vm_node
    from agentworks.workspaces.nodes import live_workspace_node

    config = launch.config(_EMITTING)
    launch.running_session()
    registry = load_request_registry(config)
    row = db.get_session("s1")
    vm, workspace = db.get_vm("box"), db.get_workspace("ws1")
    assert row is not None and vm is not None and workspace is not None
    vm_node = live_vm_node(db, config, registry, vm)
    template = resolve_template(registry, "default")
    node = live_session_node(
        row,
        template,
        agent=None,
        workspace=live_workspace_node(workspace, vm_node),
        vm=vm_node,
        features=bind_session_features(registry, "s1", template.features),
    )

    assert set(node.secret_refs()) == {"feature-token", "private-token"}
    assert {(ref.name, ref.source) for ref in node.config_secret_refs()} == {
        ("feature-token", ("session", "s1")),
        ("private-token", ("session", "s1")),
    }
    assert [feature.name for feature in node.features] == ["double", "second"]


def test_an_emission_core_refuses_also_refuses_the_launch(db: Database, launch: Any) -> None:
    config = launch.config({"double": {"token": "feature-token", "emit_env": {"LEAK": "token-private"}}})

    with pytest.raises(AgentworksError) as refused:
        session_manager.create_session(
            db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert "token-private" not in str(refused.value)
    assert db.get_session("s1") is None and "tmux_create" not in launch.events


def test_a_session_feature_may_emit_a_value_the_operator_also_keeps_as_another_secret(
    db: Database, launch: Any
) -> None:
    # ``api-key`` is in the session's own env, and not among the feature's secrets.
    config = launch.config({"double": {"token": "feature-token", "emit_env": {"SAME": "env-private"}}})
    session_manager.create_session(
        db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
    )
    assert launch.pane_env["SAME"] == launch.pane_env["API_KEY"] == "env-private"


def test_two_sessions_of_one_user_each_run_their_own_launch(db: Database, launch: Any) -> None:
    config = launch.config({"double": {"emit_env": {"FROM_FIRST": "one"}}})

    for name in ("s1", "s2"):
        session_manager.create_session(
            db, config, name=name, workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert [invocation.session_name for invocation in _invocations()] == ["s1", "s2"]
    assert [invocation.environment["AGENTWORKS_SESSION"] for invocation in _invocations()] == ["s1", "s2"]


@pytest.mark.parametrize("operation", ["create_session", "start_session"])
def test_a_private_env_placeholder_that_cannot_render_is_refused_before_any_secret_resolves(
    db: Database, launch: Any, resolve_counter: list[list[str]], monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    config = launch.config({"double": {"token": "feature-token", "env": {"BAD": "${agw:not_a_value}"}}})
    options: dict[str, Any] = {"workspace": "ws1", "admin": True}
    if operation == "start_session":
        launch.running_session()
        monkeypatch.setattr(session_manager, "check_session_status", lambda *a, **k: SessionStatus.STOPPED)
        monkeypatch.setattr(
            session_manager,
            "observe_session_statuses",
            lambda sessions, **kwargs: {session.name: SessionStatus.STOPPED for session in sessions},
        )
        options = {}

    with pytest.raises(AgentworksError):
        getattr(session_manager, operation)(db, config, name="s1", interaction=TtyInteractionPolicy.REFUSE, **options)

    assert resolve_counter == [] and DoubleFeature.observed == []
    assert "tmux_create" not in launch.events


@pytest.mark.parametrize(
    ("feature", "plugins"),
    [("user-only", '"proxmox", "doubles"'), ("double", '"proxmox"')],
    ids=["no-facet", "disabled"],
)
def test_a_spec_that_activates_a_feature_the_session_cannot_run_is_not_accepted(
    db: Database, launch: Any, feature: str, plugins: str
) -> None:
    import json

    config = launch.config({}, plugins=plugins)
    launch.running_session()

    with pytest.raises(AgentworksError):
        session_manager.restart_session(
            db,
            config,
            name="s1",
            spec=json.dumps({"features": {feature: {}}}),
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert db.instance_state.get_desired_overlay("session", "s1") is None
    assert "kill" not in launch.events and "tmux_create" not in launch.events


def test_a_failing_feature_unwinds_the_workspace_the_same_create_made(
    db: Database, launch: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = launch.config({"double": {"fail": "refused"}})

    def realize_workspace(db_: Any, config_: Any, registry: Any, **kwargs: Any) -> None:
        db_._conn.execute(
            "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES (?, ?, ?, ?)",
            # At the path the create planned and locked.
            (kwargs["name"], kwargs["vm"].name, f"{config_.paths.vm_workspaces}/{kwargs['name']}", "ws-s1"),
        )
        db_._conn.commit()
        launch.events.append("workspace_created")

    monkeypatch.setattr("agentworks.workspaces.realize.realize_workspace", realize_workspace)

    with pytest.raises(AgentworksError):
        session_manager.create_session(
            db,
            config,
            name="s1",
            new_workspace=True,
            admin=True,
            vm_name="box",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    # The workspace existed when the feature ran, and the failed create took it away again.
    assert "workspace_created" in launch.events and operations() == [("double", "session_init")]
    assert db.get_workspace("s1") is None and db.get_session("s1") is None


def test_an_agent_sessions_features_run_as_the_agent(
    db: Database, launch: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = launch.config({"double": {}})
    db.insert_agent("a1", "box", "agt-a1", template="default")
    monkeypatch.setattr("agentworks.agents.grants.add_to_workspace_group", lambda *a, **k: None)

    session_manager.create_session(
        db, config, name="s1", workspace="ws1", agent="a1", interaction=TtyInteractionPolicy.REFUSE
    )

    (invocation,) = _invocations()
    assert (invocation.username, invocation.home) == ("agt-a1", "/home/agt-a1")
    assert invocation.access.identity == Agent("a1", "agt-a1")
    assert invocation.environment["AGENTWORKS_SESSION_KIND"] == "agent"


def test_an_agent_sessions_private_files_are_the_agents_and_gone_before_the_harness_starts(
    db: Database, launch: Any, monkeypatch: pytest.MonkeyPatch, resolve_counter: list[list[str]]
) -> None:
    config = launch.config({"double": {"files": {"key": {"secret": "private-token"}}}})
    db.insert_agent("a1", "box", "agt-a1", template="default")
    monkeypatch.setattr("agentworks.agents.grants.add_to_workspace_group", lambda *a, **k: None)
    calls = launch.recorder.calls
    at_facet: list[int] = []
    original = DoubleFeature.session_init

    def marking(self: Any, invocation: Any) -> FeatureEmission:
        at_facet.append(len(calls))
        return original(self, invocation)

    at_start: list[int] = []
    start = ShellIntegration.start

    def marking_start(self: Any, *args: Any, **kwargs: Any) -> Any:
        at_start.append(len(calls))
        return start(self, *args, **kwargs)

    monkeypatch.setattr(DoubleFeature, "session_init", marking)
    monkeypatch.setattr(ShellIntegration, "start", marking_start)

    session_manager.create_session(
        db, config, name="s1", workspace="ws1", agent="a1", interaction=TtyInteractionPolicy.REFUSE
    )

    (invocation,) = _invocations()
    assert invocation.secrets == {"private-token": "feature-private"}
    assert "private-token" in [name for batch in resolve_counter for name in batch]
    directory = invocation.private_files["key"].removesuffix("/key")
    before, after = calls[: at_facet[0]], calls[at_facet[0] : at_start[0]]
    # The agent's own directory is made for it as root, on the admin's access; the agent does the rest.
    assert [(call.identity, call.request.elevated) for call in before[-4:]] == [
        (Admin(), True),
        (Admin(), True),
        (Agent("a1", "agt-a1"), False),
        (Agent("a1", "agt-a1"), False),
    ]
    assert before[-1].request.stdin.data.endswith(b"feature-private")
    removal = next(call for call in after if getattr(call.request, "argv", ())[-1:] == (directory,))
    assert removal.identity == Agent("a1", "agt-a1")
    # Neither the files nor their content outlive the facet in what the session is launched with.
    assert not any(value in str(launch.pane_env) for value in ("feature-private", directory))
    stored = "".join(str(item.payload.value) for item in db.instance_state.get_applied_slices("session", "s1"))
    assert "feature-private" not in stored and directory not in stored


def test_a_hint_the_session_template_declares_beats_one_a_feature_emits(db: Database, launch: Any) -> None:
    declared = {"declare": {"hints": {"note": {"text": "declared by the operator"}}}}
    config = launch.config({"double": {"emit_hints": {"note": "emitted", "other": "emitted too"}}}, artifacts=declared)

    session_manager.create_session(
        db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
    )

    (context,) = launch.contexts
    hints = {item.content.name: item for item in context.inputs.items()}
    assert (hints["note"].content.text.strip(), hints["note"].origin.producer) == ("declared by the operator", "core")
    assert [item.origin.producer for item in hints["note"].replacements] == ["feature/double"]
    assert hints["other"].origin.producer == "feature/double"


@pytest.mark.parametrize("operation", ["create_session", "restart_session"])
def test_an_artifact_source_that_cannot_be_read_refuses_the_launch_before_any_feature_runs(
    db: Database, launch: Any, tmp_path: Path, operation: str
) -> None:
    missing = {"declare": {"hints": {"note": {"source": str(tmp_path / "missing.md")}}}}
    config = launch.config({"double": {}}, artifacts=missing)
    options: dict[str, Any] = {"workspace": "ws1", "admin": True}
    if operation == "restart_session":
        launch.running_session()
        options = {"yes": True}

    with pytest.raises(AgentworksError):
        getattr(session_manager, operation)(db, config, name="s1", interaction=TtyInteractionPolicy.REFUSE, **options)

    assert operations() == []
    assert "kill" not in launch.events and "tmux_create" not in launch.events


def test_two_session_features_emitting_one_name_warn_at_the_launch(db: Database, launch: Any, captured_output) -> None:
    config = launch.config({"double": {"emit_env": {"SHARED": "first"}}, "second": {"emit_env": {"SHARED": "second"}}})

    session_manager.create_session(
        db, config, name="s1", workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
    )

    assert launch.pane_env["SHARED"] == "second"
    assert len([warning for warning in captured_output.warnings if "SHARED" in warning]) == 1


def test_a_spec_with_a_bad_feature_field_is_refused_under_that_features_path(db: Database, launch: Any) -> None:
    import json

    config = launch.config({})
    launch.running_session()

    with pytest.raises(AgentworksError) as refused:
        session_manager.restart_session(
            db,
            config,
            name="s1",
            spec=json.dumps({"features": {"double": {"no_such_field": 1}}}),
            yes=True,
            interaction=TtyInteractionPolicy.REFUSE,
        )

    # The path locates the field for an operator with several features: the map, then the feature.
    assert "features.double" in str(refused.value)
    assert db.instance_state.get_desired_overlay("session", "s1") is None


# -- env that names a secret --------------------------------------------------


def _vm_emits(db: Database, secret: str) -> None:
    from agentworks.env.entry import SecretEnvEntry
    from agentworks.feature_setup.model import FeatureRecord, FeatureSetupState
    from agentworks.feature_setup.state import write_feature_setup

    record = FeatureRecord(
        component="vm",
        feature="double",
        config={},
        complete=True,
        emitted_env={"FROM_VM": SecretEnvEntry(secret=secret)},
    )
    write_feature_setup(db, "vm", "box", FeatureSetupState(records=(record,)), operation="fixture")


def _launch_session(db: Database, launch: Any, config: Any, operation: str) -> None:
    options: dict[str, Any] = {"interaction": TtyInteractionPolicy.REFUSE}
    if operation == "create":
        session_manager.create_session(db, config, name="s1", workspace="ws1", admin=True, **options)
    else:
        session_manager.restart_session(db, config, name="s1", yes=True, **options)


@pytest.mark.parametrize("operation", ["create", "restart"])
def test_a_launch_receives_the_current_value_of_a_secret_an_owner_or_its_own_feature_names(
    db: Database, launch: Any, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    monkeypatch.setenv("AW_SECRET_HANDED_ON", "handed-on-private")
    _vm_emits(db, "handed-on")
    naming = {"token": "feature-token", "emit_secrets": {"OWN": "feature-token", "AUTHORED": "feature-token"}}
    config = launch.config({"double": naming, "second": {}})
    if operation == "restart":
        launch.running_session()

    _launch_session(db, launch, config, operation)

    assert (launch.pane_env["FROM_VM"], launch.pane_env["OWN"]) == ("handed-on-private", "token-private")
    assert launch.pane_env["AUTHORED"] == "session"
    second = _invocations()[-1]
    assert (second.environment["OWN"], second.secrets) == ("token-private", {})
    owners = (("vm", "box"), ("session", "s1"))
    stored = "".join(
        str(item.payload.value)
        for kind, name in owners
        for item in db.instance_state.get_applied_slices(kind, name)  # type: ignore[arg-type]
    )
    assert "handed-on-private" not in stored and "token-private" not in stored


def _vm_emits_another_once_resolved(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    """Have the VM name ``handed-on``, which can be supplied, and ``later`` once the launch's secrets have resolved."""
    from agentworks.secrets.resolver import Resolver

    monkeypatch.setenv("AW_SECRET_HANDED_ON", "handed-on-private")
    _vm_emits(db, "handed-on")
    resolve = Resolver.resolve

    def resolving(self: Resolver) -> None:
        resolve(self)
        _vm_emits(db, "later")

    monkeypatch.setattr(Resolver, "resolve", resolving)


def test_a_create_whose_owner_changed_while_it_resolved_is_refused_and_touches_nothing(
    db: Database, launch: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.errors import StateConflictError

    config = launch.config({"double": {}})
    _vm_emits_another_once_resolved(db, monkeypatch)

    with pytest.raises(StateConflictError):
        _launch_session(db, launch, config, "create")

    assert "tmux_create" not in launch.events and operations() == []
    assert db.get_session("s1") is None


def test_a_restart_composes_the_emission_it_collected_secrets_for(
    db: Database, launch: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It resolves under the set it launches from, so it reads its owners' emission once, before it resolves."""
    config = launch.config({"double": {}})
    launch.running_session()
    _vm_emits_another_once_resolved(db, monkeypatch)

    _launch_session(db, launch, config, "restart")

    assert launch.pane_env["FROM_VM"] == "handed-on-private"


@pytest.mark.parametrize("operation", ["create", "restart"])
def test_a_launch_that_needs_a_retired_emitted_secret_names_the_owner_to_reinit(
    db: Database, launch: Any, operation: str
) -> None:
    from agentworks.errors import SecretUnavailableError

    _vm_emits(db, "retired")
    config = launch.config({"double": {}})
    if operation == "restart":
        launch.running_session()

    with pytest.raises(StateError if operation == "restart" else SecretUnavailableError) as refused:
        _launch_session(db, launch, config, operation)

    # A restart reports its targets' refusals together, so the owner and its repair are in the text.
    assert "agw vm reinit box" in f"{refused.value} {refused.value.hint}"
    if operation == "create":
        assert (refused.value.entity_kind, refused.value.entity_name) == ("vm", "box")
    assert "kill" not in launch.events and "tmux_create" not in launch.events


@pytest.mark.parametrize("named", ["api-key", "private-token"])
def test_a_session_feature_may_name_only_a_secret_its_own_config_shares(db: Database, launch: Any, named: str) -> None:
    # The session's own secret, then one the activation has only in its private env.
    private = {"PRIVATE": {"secret": "private-token"}}
    config = launch.config({"double": {"env": private, "emit_secrets": {"OWN": named}}})
    with pytest.raises(StateError):
        _launch_session(db, launch, config, "create")
    assert db.get_session("s1") is None and "tmux_create" not in launch.events
