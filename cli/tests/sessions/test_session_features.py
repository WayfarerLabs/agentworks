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
from agentworks.db import Database, InitStatus, SessionMode, SessionStatus
from agentworks.errors import AgentworksError, StateError
from agentworks.plugins import Plugin, seated_plugin
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions import manager as session_manager
from agentworks.sessions.manager._queries import session_description_data
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc, stub_vm_ssh_identity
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

        def config(self, features: dict[str, Any], *, plugins: str = '"proxmox", "doubles"') -> Any:
            template = {
                "harness_integration": {"name": "shell"},
                "env": {"AUTHORED": "session", "API_KEY": {"secret": "api-key"}},
                "features": features,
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
    result.events, result.pane_env, result.contexts = [], {}, []
    _patch_session_ops(monkeypatch, result.events, result.pane_env)

    class Guest(_Target):
        """The launch guest, which also knows its user's home: a session with artifacts asks for it."""

        def answer(self, call: Any) -> Any:
            if call.request == HOME_PROBE:
                return guest_result(stdout="/home/agentworks")
            return super().answer(call)

    _route_guests(monkeypatch, Guest(result.events), Guest(result.events))
    # The guest double has no file system: publication of the staged run is out of these tests' reach.
    monkeypatch.setattr("agentworks.artifacts.session.publish_artifacts", lambda *a, **k: ArtifactPublication())

    start = ShellIntegration.start
    prepare = ShellIntegration.prepare_artifacts

    def recording_start(self: Any, *args: Any, **kwargs: Any) -> Any:
        DoubleFeature.observed.append(cast("Any", type("Observed", (), {"feature": "shell", "operation": "start"})()))
        return start(self, *args, **kwargs)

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

    message = str(refused.value)
    assert "double" in message and "s1" in message and "token-private" not in message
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
    node = live_session_node(
        row,
        resolve_template(registry, "default"),
        agent=None,
        workspace=live_workspace_node(workspace, vm_node),
        vm=vm_node,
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


def test_two_sessions_of_one_user_each_run_their_own_launch(db: Database, launch: Any) -> None:
    config = launch.config({"double": {"emit_env": {"FROM_FIRST": "one"}}})

    for name in ("s1", "s2"):
        session_manager.create_session(
            db, config, name=name, workspace="ws1", admin=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert [invocation.session_name for invocation in _invocations()] == ["s1", "s2"]
    assert [invocation.environment["AGENTWORKS_SESSION"] for invocation in _invocations()] == ["s1", "s2"]
