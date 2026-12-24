"""Retained native consumers keep only the managed files they still require."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

from agentworks.artifacts.application import ArtifactApplication, OwnedArtifactFile
from agentworks.artifacts.mcp import content_from_definition, parse_definition
from agentworks.artifacts.native.layout import NativeUserLayout
from agentworks.artifacts.publication import validate_application
from agentworks.capabilities.harness_integration.settings import parse_settings, serialize_settings
from agentworks.capabilities.harness_integration.setup import UserSetupInvocation
from agentworks.errors import StateError
from agentworks.plugins.codex.harness_integration import CodexIntegration
from tests.artifacts._fixtures import received
from tests.artifacts.test_plugin_mcp_delivery import dispatch, server
from tests.native_setup_fixtures import LocalFixtureAccount

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="POSIX guest package delivery")


@pytest.mark.parametrize("withdrawn", [False, True])
def test_modified_native_entry_keeps_package_and_repair_releases_hold(db, tmp_path, monkeypatch, withdrawn):
    target = LocalFixtureAccount(tmp_path / "guest")
    item = server()
    state, destination, layout = dispatch(db, target, monkeypatch, "codex", [item])
    original = parse_settings(destination.read_bytes(), format="toml")
    modified = parse_settings(destination.read_bytes(), format="toml")
    modified["mcp_servers"]["inventory"]["env"] = {"OPERATOR": "keep"}
    destination.write_bytes(serialize_settings(modified, format="toml"))
    package = Path(layout.package(item)) / "state/version"
    data = Path(layout.data(item)) / "marker"
    data.parent.mkdir(parents=True)
    data.write_bytes(b"runtime")
    pending = [] if withdrawn else [server(version=b"changed")]
    state, _, _ = dispatch(db, target, monkeypatch, "codex", pending)
    assert parse_settings(destination.read_bytes(), format="toml") == modified
    assert package.read_bytes() == b"first" and Path(layout.launcher(item)).is_file()
    assert state.records[0].artifact_files and state.records[0].claims
    assert not state.records[0].complete
    destination.write_bytes(serialize_settings(original, format="toml"))
    state, _, _ = dispatch(db, target, monkeypatch, "codex", pending)
    assert state.records[0].complete
    if withdrawn:
        assert not package.exists() and not Path(layout.launcher(item)).exists()
        assert not state.records[0].artifact_files and not state.records[0].claims
    else:
        assert package.read_bytes() == b"changed"
        assert not state.records[0].skipped and not state.records[0].deferred
    assert data.read_bytes() == b"runtime"


def test_unavailable_mcp_location_returns_exact_prior_package_hold(db, tmp_path, monkeypatch):
    target = LocalFixtureAccount(tmp_path / "guest")
    item = server()
    state, destination, _ = dispatch(db, target, monkeypatch, "codex", [item])
    prior = state.records[0]
    call = UserSetupInvocation(
        vm=db.get_vm("vm"),
        access=(access := target.access()),
        files=access.files(),
        prior=prior,
        checkpoint=lambda claims: None,
        username="fixture",
        home=str(target.home),
        artifacts=received(),
    )
    monkeypatch.setattr(
        "agentworks.plugins.codex.harness_integration.user_layout",
        lambda *args: NativeUserLayout(str(target.home / ".codex"), "/unavailable/config.toml"),
    )
    result = CodexIntegration.for_setup(owner_kind="agent", owner_name="fixture", facet="user", config=None).user_init(
        call
    )
    assert result.retain_file_origins == frozenset({item.origin_identity})
    validate_application(result, received(), "user", integration="codex", previous=prior.artifact_files)
    assert destination.is_file()


def test_file_retention_is_bounded_by_input_or_explicit_prior_ownership():
    item = server()
    application = ArtifactApplication(retain_file_origins=frozenset({item.origin_identity}))
    assert validate_application(application, received(item), "user", integration="fixture") is application
    prior = OwnedArtifactFile(path="/fixture/file", sha256="a" * 64, origins=(item.origin_identity,))
    assert (
        validate_application(application, received(), "user", integration="fixture", previous=(prior,)) is application
    )
    with pytest.raises(StateError):
        validate_application(application, received(), "user", integration="fixture")
    with pytest.raises(StateError):
        validate_application(
            replace(application, retain_file_origins={item.origin_identity}),
            received(item),
            "user",
            integration="fixture",
        )
    with pytest.raises(StateError):
        validate_application(application, received(item), "session", integration="fixture")


def test_withdrawn_unpacked_server_does_not_request_a_hold_without_owned_files(db, tmp_path, monkeypatch):
    target = LocalFixtureAccount(tmp_path / "guest")
    item = replace(
        server(),
        content=content_from_definition("inventory", parse_definition({"type": "stdio", "command": "fixture"})),
    )
    state, destination, _ = dispatch(db, target, monkeypatch, "codex", [item])
    assert not state.records[0].artifact_files
    modified = parse_settings(destination.read_bytes(), format="toml")
    modified["mcp_servers"]["inventory"]["env"] = {"OPERATOR": "keep"}
    destination.write_bytes(serialize_settings(modified, format="toml"))
    state, _, _ = dispatch(db, target, monkeypatch, "codex", [])
    assert state.records[0].claims and not state.records[0].artifact_files
    assert parse_settings(destination.read_bytes(), format="toml") == modified
