"""Captured plugin servers preserve their execution context and managed ownership."""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from agentworks.artifacts.application import OwnedArtifactFile, SessionArtifactContext
from agentworks.artifacts.model import ArtifactInput, ArtifactMember, ArtifactOrigin, ArtifactProvenance
from agentworks.artifacts.native.mcp import apply_mcp, render_mcp, resolve_mcp_user_path, session_mcp_conflicts
from agentworks.artifacts.native.plugin_mcp import (
    MCPPackageLayout,
    plugin_mcp_files,
    session_mcp_packages,
    setup_mcp_packages,
)
from agentworks.artifacts.native.shell import filesystem_artifacts
from agentworks.artifacts.plugin_mcp import content_from_plugin
from agentworks.artifacts.publication import publish_artifacts
from agentworks.artifacts.routing import RoutingResult
from agentworks.capabilities.harness_integration.settings import parse_settings
from agentworks.capabilities.harness_integration.setup import UserSetupInvocation, WorkspaceSetupInvocation
from agentworks.errors import StateError
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.model import NativeSetupState, SetupRecord
from agentworks.harness_setup.state import write_native_setup
from agentworks.plugins import Plugin, seated_plugin
from agentworks.plugins.claude.artifacts import session_artifacts as claude_session
from agentworks.plugins.codex.artifacts import session_artifacts as codex_session
from agentworks.schema import CapabilityConfig
from agentworks.secrets.orchestration import SecretTarget
from tests.artifacts._fixtures import received
from tests.native_setup_fixtures import LocalFixtureAccount
from tests.nested_locks_support import run_setup_held
from tests.plugins._fixtures import ConformingHarnessIntegration

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="POSIX guest package delivery")


_SERVER = b"""#!/bin/sh
printf '%s\\n' "$PWD" "$PLUGIN_ROOT" "$PLUGIN_DATA" "$OPAQUE" "$@"
printf '%s' used > "$PLUGIN_DATA/marker"
"""


def server(*, command="./bin/server", cwd="${PLUGIN_ROOT}", version=b"first", args=(), env=None):
    return ArtifactInput(
        content_from_plugin(
            "inventory",
            {
                "type": "stdio",
                "command": command,
                "args": list(args),
                "env": {"OPAQUE": "${TOKEN}"} if env is None else env,
                "cwd": cwd,
            },
            (
                ArtifactMember("bin/server", _SERVER, executable=True),
                ArtifactMember("state/version", version),
            ),
        ),
        ArtifactProvenance(source="/fixture/plugin"),
        ArtifactOrigin("agent", "agent", "fixture", entry="inventory"),
    )


def publish_local(target, desired, previous=()):
    return publish_artifacts(target.access().files(), desired, previous, lambda owned: None, roots=(str(target.home),))


@pytest.mark.parametrize("cwd", ["${PLUGIN_ROOT}", "./state", "${PLUGIN_DATA}", "./empty", "${PLUGIN_DATA}/child"])
def test_launcher_preserves_cwd_arguments_opaque_env_and_data_across_update_and_withdrawal(tmp_path, cwd):
    target = LocalFixtureAccount(tmp_path / "guest")
    injected = target.home / "must-not-exist"
    arguments = ("one two", "${PLUGIN_ROOT}/state/version", "${PLUGIN_DATA}/file", f"$(touch {injected})", "`false`")
    item = server(cwd=cwd, args=arguments)
    layout = MCPPackageLayout(str(target.home / "packages"))
    publication = publish_local(target, plugin_mcp_files(item, layout))
    marker = Path(layout.data(item)) / "marker"
    assert not marker.exists()
    result = subprocess.run(
        [layout.launcher(item)], env=target.environment, capture_output=True, text=True, check=True, timeout=10
    )
    expected_cwd = cwd.replace("${PLUGIN_ROOT}", layout.package(item)).replace("${PLUGIN_DATA}", layout.data(item))
    if expected_cwd.startswith("./"):
        expected_cwd = layout.package(item) + expected_cwd[1:]
    assert result.stdout.splitlines() == [
        expected_cwd,
        layout.package(item),
        layout.data(item),
        "${TOKEN}",
        "one two",
        layout.package(item) + "/state/version",
        layout.data(item) + "/file",
        f"$(touch {injected})",
        "`false`",
    ]
    assert marker.read_bytes() == b"used" and not injected.exists()
    updated = server(cwd=cwd, version=b"second", args=arguments)
    publication = publish_local(target, plugin_mcp_files(updated, layout), publication.files)
    assert (Path(layout.package(updated)) / "state/version").read_bytes() == b"second"
    assert marker.read_bytes() == b"used"
    retired = publish_local(target, (), publication.files)
    assert retired.files == () and marker.read_bytes() == b"used"
    assert not Path(layout.launcher(item)).exists()
    assert not any((Path(layout.package(item)) / member.path).exists() for member in item.content.members)


@pytest.mark.parametrize("command", ["npx", "uvx"])
def test_bare_plugin_commands_remain_runtime_path_dependencies(tmp_path, command):
    item = server(command=command, args=("fixture-package",))
    layout = MCPPackageLayout(str(tmp_path / "packages"))
    files = plugin_mcp_files(item, layout)
    launcher = next(file for file in files if file.path == layout.launcher(item))
    # A local inert executable proves PATH dispatch without contacting a registry.
    executable = tmp_path / "bin" / command
    executable.parent.mkdir()
    executable.write_text('#!/bin/sh\nprintf "%s\\n" "$1"\n')
    executable.chmod(0o700)
    for file in files:
        path = Path(file.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(file.data)
        path.chmod(0o700 if file.executable else 0o600)
    result = subprocess.run(
        [launcher.path], env={"PATH": str(executable.parent) + ":/bin"}, capture_output=True, check=True, timeout=10
    )
    assert result.stdout == b"fixture-package\n"


def dispatch(db, target, monkeypatch, tool, items, *, reserved=frozenset(), extra_files=(), facet="user"):
    vm = db.get_vm("vm") or db.insert_vm("vm", site="fixture", hostname="vm")
    access = target.access()
    common = dict(
        vm=vm,
        access=access,
        files=access.files(),
        prior=None,
        checkpoint=lambda claims: None,
        artifacts=received(*items),
        reserved=reserved,
    )
    if facet == "user":
        invocation = UserSetupInvocation(username="fixture", home=str(target.home), **common)
        destination = target.home / (
            ".claude.json"
            if tool == "claude"
            else ".antigravity/mcp.json"
            if tool == "antigravity"
            else f".{tool}/config.toml"
        )
    else:
        workspace = target.root / "workspace"
        workspace.mkdir(exist_ok=True)
        if not (workspace / ".git").exists():
            subprocess.run(["git", "init", "-q", str(workspace)], check=True, env=target.environment)
        invocation = WorkspaceSetupInvocation(workspace_name="fixture", root=str(workspace), linux_group="", **common)
        destination = workspace / (".mcp.json" if tool == "claude" else f".{tool}/config.toml")
    name = "package-delivery-fixture"
    monkeypatch.setattr("agentworks.artifacts.routing.setup_artifacts", lambda *args: RoutingResult(received(*items)))
    monkeypatch.setattr("agentworks.harness_setup.dispatch.destination_id", lambda *args, **kwargs: "a" * 64)
    monkeypatch.setattr("agentworks.harness_setup.dispatch.ensure_harness_integration_enabled", lambda *args: None)

    class FixtureIntegration(ConformingHarnessIntegration):
        name = "package-delivery-fixture"
        description = "Package publication fixture"

        def user_init(self, call):
            application = apply_mcp(tool, call, destination=str(destination))
            return replace(application, files=(*extra_files, *application.files))

        workspace_init = user_init

    inputs = SetupInputs(
        kind="agent" if facet == "user" else "workspace",
        name="fixture",
        component="agent" if facet == "user" else "workspace",
        activations={name: CapabilityConfig.model_validate({})},
        target=SecretTarget(vm={}),
    )
    with seated_plugin(
        Plugin(name="package-delivery-plugin", capabilities={"harness-integration": (FixtureIntegration,)})
    ):
        failures = []
        state = run_setup_held(db, Mock(), inputs, invocation, operation="fixture", failures=failures)
    assert failures == [], target.logged_output[-4:]
    return state, destination, setup_mcp_packages(tool, invocation)


@pytest.mark.parametrize("tool", ["claude", "codex", "grok", "antigravity"])
def test_dispatch_publishes_before_registration_preserves_unrelated_prefix_and_tracks_cleanup(
    db, tmp_path, monkeypatch, tool
):
    target = LocalFixtureAccount(tmp_path / "guest")
    item = server()
    unrelated = target.home / "unrelated"
    unrelated.write_bytes(b"previous")
    unrelated.chmod(0o600)
    import hashlib

    previous = SetupRecord(
        component="agent",
        integration="package-delivery-fixture",
        destination_id="a" * 64,
        declaration={},
        artifact_files=(
            OwnedArtifactFile(path=str(unrelated), sha256=hashlib.sha256(b"previous").hexdigest(), origins=("b" * 64,)),
        ),
    )
    write_native_setup(db, "agent", "fixture", NativeSetupState(records=(previous,)), operation="fixture")
    from agentworks.execution.files import Files

    original = Files.write_if
    checked = []

    def observe(self, path, data, **kwargs):
        if path.endswith(("config.toml", "mcp.json", ".claude.json")):
            layout = MCPPackageLayout(str(target.home / ".agentworks-artifacts/user" / tool / "mcp"))
            assert Path(layout.launcher(item)).exists()
            assert (Path(layout.package(item)) / "state/version").read_bytes() == b"first"
            assert unrelated.read_bytes() == b"previous"
            checked.append(path)
        return original(self, path, data, **kwargs)

    monkeypatch.setattr(Files, "write_if", observe)
    state, destination, layout = dispatch(db, target, monkeypatch, tool, [item])
    assert checked and not unrelated.exists()
    assert {file.path for file in state.records[0].artifact_files} == {
        file.path for file in plugin_mcp_files(item, layout)
    }
    key = "mcpServers" if tool in {"claude", "antigravity"} else "mcp_servers"
    format = "json" if tool in {"claude", "antigravity"} else "toml"
    assert parse_settings(destination.read_bytes(), format=format)[key] == {
        "inventory": render_mcp(item, tool, packages=layout)
    }
    monkeypatch.setattr(Files, "write_if", original)
    state, _, _ = dispatch(db, target, monkeypatch, tool, [])
    assert not state.records[0].artifact_files and not state.records[0].claims
    assert not Path(layout.launcher(item)).exists()


def test_reserved_package_file_prevents_registration_and_preserves_existing_entry(db, tmp_path, monkeypatch):
    target = LocalFixtureAccount(tmp_path / "guest")
    item = server()
    _, destination, layout = dispatch(db, target, monkeypatch, "codex", [item])
    before = destination.read_bytes()
    launcher = Path(layout.launcher(item))
    launcher.write_bytes(b"operator-owned")
    state, _, _ = dispatch(
        db, target, monkeypatch, "codex", [server(version=b"changed")], reserved=frozenset({str(launcher)})
    )
    assert destination.read_bytes() == before and launcher.read_bytes() == b"operator-owned"
    assert state.records[0].deferred and state.records[0].claims
    assert str(launcher) not in {file.path for file in state.records[0].artifact_files}


def test_staging_checkpoint_failure_aborts_before_registration(db, tmp_path, monkeypatch):
    target = LocalFixtureAccount(tmp_path / "guest")
    import agentworks.harness_setup.dispatch as module

    original = module.write_native_setup

    def fail_on_file(db, kind, name, state, **kwargs):
        if state.records and state.records[0].artifact_files:
            raise StateError("fixture checkpoint failure")
        return original(db, kind, name, state, **kwargs)

    monkeypatch.setattr(module, "write_native_setup", fail_on_file)
    with pytest.raises(StateError):
        dispatch(db, target, monkeypatch, "codex", [server()])
    assert not (target.home / ".codex/config.toml").exists()


@pytest.mark.parametrize(
    ("render", "tool", "workaround"),
    [(claude_session, "claude", "session-mcp-config"), (codex_session, "codex", "session-mcp-overrides")],
)
def test_session_files_precede_launch_plan_and_data_stays_stable_across_runs(tmp_path, render, tool, workaround):
    item = server()
    context = SessionArtifactContext(
        inputs=received(item),
        home=str(tmp_path / "home"),
        directory=str(tmp_path / "home/run-one"),
        session_uuid="session-id",
        run_id="run-one",
    )
    plans = []
    for current in (context, replace(context, directory=str(tmp_path / "home/run-two"), run_id="run-two")):
        plan = render(current, extra_args=[], enabled_workarounds=[workaround])
        layout = session_mcp_packages(tool, current)
        assert not plan.application.deferred and plan.argv
        assert set(plugin_mcp_files(item, layout)) <= set(plan.application.files)
        assert all(file.path.startswith(current.directory + "/") for file in plan.application.files)
        assert not any(Path(file.path).exists() for file in plan.application.files)
        if tool == "claude":
            config = next(file for file in plan.application.files if file.path.endswith("mcp.json"))
            entry = json.loads(config.data)["mcpServers"]["inventory"]
        else:
            entry = tomllib.loads(plan.argv[-1])["mcp_servers"]["inventory"]
        assert entry["command"] == layout.launcher(item)
        plans.append(layout)
    assert plans[0].data(item) == plans[1].data(item)
    assert plans[0].launcher(item) != plans[1].launcher(item)


def test_shell_preserves_package_members_and_indexes_every_file(tmp_path):
    item = server()
    result = filesystem_artifacts(received(item), str(tmp_path / "shell"))
    assert not result.deferred
    index = json.loads(next(file.data for file in result.files if file.path.endswith("/index.json")))
    recorded = index["groups"][0]["mcp_servers"]["inventory"]["files"]
    assert set(recorded) == {
        file.path.removeprefix(str(tmp_path / "shell") + "/")
        for file in result.files
        if not file.path.endswith("/index.json")
    }
    assert any(file.data == _SERVER for file in result.files)
    assert not any(Path(file.path).exists() for file in result.files)


@pytest.mark.parametrize("tool", ["claude", "codex", "grok", "antigravity"])
def test_workspace_package_publication_stays_in_project_and_uses_project_mcp_role(db, tmp_path, monkeypatch, tool):
    target = LocalFixtureAccount(tmp_path / "guest")
    item = server()
    state, destination, layout = dispatch(db, target, monkeypatch, tool, [item], facet="workspace")
    assert state.records[0].complete
    assert Path(layout.launcher(item)).is_file() and destination.is_file()
    assert all(file.path.startswith(str(target.root / "workspace") + "/") for file in state.records[0].artifact_files)
    assert not (target.home / ".agentworks-artifacts").exists()


def test_plugin_environment_is_applied_after_launcher_preparation_without_shell_variable_semantics(tmp_path):
    import shutil

    executable = tmp_path / "only-command" / "probe"
    executable.parent.mkdir()
    shutil.copyfile("/usr/bin/env", executable)
    executable.chmod(0o700)
    values = {"PATH": str(executable.parent), "PPID": "literal-parent", "PWD": "literal-directory"}
    item = server(command="probe", args=("-0",), env=values)
    layout = MCPPackageLayout(str(tmp_path / "packages"))
    for file in plugin_mcp_files(item, layout):
        path = Path(file.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(file.data)
        path.chmod(0o700 if file.executable else 0o600)
    result = subprocess.run(
        [layout.launcher(item)], env={"PATH": "/missing"}, capture_output=True, check=True, timeout=10
    )
    actual = dict(value.split("=", 1) for value in result.stdout.decode().split("\0") if value)
    assert all(actual[name] == value for name, value in values.items())
    assert actual["PLUGIN_ROOT"] == layout.package(item) and actual["PLUGIN_DATA"] == layout.data(item)


@pytest.mark.parametrize("tool", ["claude", "codex"])
def test_native_session_collision_comparison_uses_the_rendered_package_location(tmp_path, tool):
    from agentworks.capabilities.harness_integration.settings import serialize_settings

    target = LocalFixtureAccount(tmp_path / "guest")
    item = server()
    context = SessionArtifactContext(
        inputs=received(item),
        home=str(target.home),
        directory=str(target.home / "run"),
        session_uuid="fixture",
        run_id="run",
    )
    layout = session_mcp_packages(tool, context)
    path = Path(resolve_mcp_user_path(tool, target.access(), home=context.home, environment={}))
    path.parent.mkdir(parents=True, exist_ok=True)
    key, format = ("mcpServers", "json") if tool == "claude" else ("mcp_servers", "toml")
    entry = render_mcp(item, tool, packages=layout)
    path.write_bytes(serialize_settings({key: {"inventory": entry}}, format=format))
    kwargs = dict(home=context.home, environment={}, workspace=str(target.root / "workspace"), context=context)
    assert session_mcp_conflicts(tool, target.access(), context.inputs, **kwargs) == {}
    path.write_bytes(serialize_settings({key: {"inventory": {**entry, "command": "/other/launcher"}}}, format=format))
    assert set(session_mcp_conflicts(tool, target.access(), context.inputs, **kwargs)) == {item.identity}


def test_unsafe_resolved_plugin_command_is_deferred_before_registration_or_launch(db, tmp_path, monkeypatch):
    target = LocalFixtureAccount(tmp_path / "guest=unsupported")
    item = server()
    state, destination, _ = dispatch(db, target, monkeypatch, "codex", [item])
    assert not destination.exists() and not state.records[0].artifact_files
    assert {entry.input_id for entry in state.records[0].deferred} == {item.identity}
    context = SessionArtifactContext(
        inputs=received(item),
        home=str(target.home),
        directory=str(target.home / "run"),
        session_uuid="fixture",
        run_id="run",
    )
    result = codex_session(context, extra_args=[], enabled_workarounds=["session-mcp-overrides"])
    assert not result.argv and not result.application.files
    assert {entry.input_id for entry in result.application.deferred} == {item.identity}


def test_plugin_cwd_collision_does_not_replace_a_regular_file_or_start_the_server(tmp_path):
    target = LocalFixtureAccount(tmp_path / "guest")
    item = server(cwd="./state/version")
    layout = MCPPackageLayout(str(target.home / "packages"))
    publish_local(target, plugin_mcp_files(item, layout))
    result = subprocess.run(
        [layout.launcher(item)], env=target.environment, capture_output=True, check=False, timeout=10
    )
    assert result.returncode != 0
    assert (Path(layout.package(item)) / "state/version").read_bytes() == b"first"
    assert not (Path(layout.data(item)) / "marker").exists()
