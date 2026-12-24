"""Collection acquisition contracts using inert workstation and committed fixtures."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from agentworks.artifacts.bundle import ArtifactBundle
from agentworks.artifacts.capture import capture_artifacts
from agentworks.artifacts.codec import decode_inputs, encode_inputs
from agentworks.artifacts.collection_evidence import CollectionEvidence
from agentworks.artifacts.declarations import RuleArtifactSpec
from agentworks.artifacts.model import ArtifactOrigin
from agentworks.package_sources import CaptureLimits
from agentworks.sources import SourceRefError

pytestmark = pytest.mark.windows
ORIGIN = ArtifactOrigin("agent", "agent", "worker")


def bundle(root: Path, format: str = "directory", **options: object) -> ArtifactBundle:
    return ArtifactBundle.model_validate(
        {"name": "team", "source": {"format": format, "location": str(root), **options}}
    )


def skill(root: Path) -> None:
    root.mkdir(parents=True)
    (root / "SKILL.md").write_bytes(b"---\r\nname: review\r\ndescription: Review code\r\n---\r\nRead it.\r\n")
    (root / "asset.bin").write_bytes(b"raw\r\n")


def test_mixed_collection_canonical_content_and_explicit_override(tmp_path):
    (tmp_path / "rules").mkdir()
    (tmp_path / "rules" / "team.md").write_bytes(b"Original\r\n")
    (tmp_path / "rules" / "ignored.txt").write_text("neighbor")
    skill(tmp_path / "skills" / "review")
    source = bundle(tmp_path).model_copy(update={"rules": {"team": RuleArtifactSpec(text="Replacement")}})
    evidence: list[CollectionEvidence] = []
    group = capture_artifacts([("team", source)], ORIGIN, evidence=evidence)
    assert set(group.rules) == {"team"}
    assert group.rules["team"].content.text == "Replacement"
    assert len(group.rules["team"].replacements) == 1
    assert all(b"\r" not in member.data for member in group.skills["review"].content.members if member.text)
    assert {(item.type, item.name) for item in evidence[0].discovered} == {("rule", "team"), ("skill", "review")}
    assert decode_inputs(encode_inputs(group)) == (4, group)


def test_empty_collection_is_known_but_missing_root_is_failure(tmp_path):
    evidence: list[CollectionEvidence] = []
    group = capture_artifacts([("team", bundle(tmp_path))], ORIGIN, evidence=evidence)
    assert not tuple(group.items())
    assert evidence[0].discovered == ()
    assert evidence[0].collection is not None
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", bundle(tmp_path / "missing"))], ORIGIN)


def test_exact_case_fixed_location_and_wrong_kind(tmp_path):
    (tmp_path / "Rules").mkdir()
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", bundle(tmp_path))], ORIGIN)
    (tmp_path / "Rules").rmdir()
    (tmp_path / "rules").write_text("not a directory")
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", bundle(tmp_path))], ORIGIN)


def test_all_mcp_entries_count_before_later_overrides(tmp_path):
    servers = {f"server-{index}": {"type": "stdio", "command": "inert"} for index in range(6)}
    (tmp_path / "mcp.json").write_text(json.dumps({"mcpServers": servers}))
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", bundle(tmp_path))], ORIGIN, limits=CaptureLimits(members=5))
    (tmp_path / "mcp.jsonc").write_text("{}")
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", bundle(tmp_path))], ORIGIN)


def test_definition_discovery_then_imported_then_wrapper(tmp_path):
    (tmp_path / "rules").mkdir()
    (tmp_path / "rules" / "team.md").write_text("discovered")
    definition = tmp_path / "bundle.yaml"
    definition.write_text(
        "apiVersion: agentworks/v1\nkind: artifact-bundle\nmetadata:\n  name: remote\nspec:\n"
        "  source:\n    format: directory\n    location: .\n  rules:\n    team:\n      text: imported\n"
    )
    wrapper = bundle(definition, "definition").model_copy(update={"rules": {"team": RuleArtifactSpec(text="wrapper")}})
    evidence: list[CollectionEvidence] = []
    group = capture_artifacts([("team", wrapper)], ORIGIN, evidence=evidence)
    assert group.rules["team"].content.text == "wrapper"
    assert len(group.rules["team"].replacements) == 2
    assert [(item.type, item.name) for item in evidence[0].imported] == [("rule", "team")]
    assert evidence[0].definition_digest
    assert evidence[0].definition and evidence[0].definition.source == str(definition)


@pytest.mark.parametrize(
    "body",
    [
        "rules: &x {}\nhints: *x",
        "rules: {}\nrules: {}",
        "inherits: [other]",
        "source:\n  format: definition\n  location: other.yaml",
    ],
)
def test_import_rejects_ambiguous_or_nested_yaml(tmp_path, body):
    definition = tmp_path / "bundle.yaml"
    definition.write_text(
        "apiVersion: agentworks/v1\nkind: artifact-bundle\nmetadata:\n  name: remote\nspec:\n"
        + "\n".join("  " + line for line in body.splitlines())
    )
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", bundle(definition, "definition"))], ORIGIN)


def plugin(root: Path, servers: dict[str, object]) -> ArtifactBundle:
    (root / "plugin.json").write_text(
        json.dumps({"$schema": "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json", "name": "example.plugin"})
    )
    (root / "mcp.json").write_text(
        json.dumps({"$schema": "https://agent-plugins.org/schemas/1.1.0/mcp.schema.json", "mcpServers": servers})
    )
    return bundle(root, "agent-plugins")


def test_plugin_stdio_captures_runtime_context_without_execution(tmp_path):
    source = plugin(
        tmp_path,
        {
            "search": {
                "type": "stdio",
                "command": "npx",
                "args": ["inert", "${PLUGIN_ROOT}/config"],
                "env": {"VALUE": "${OTHER}"},
            }
        },
    )
    (tmp_path / "config").write_bytes(b"opaque\r\n")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "private").write_text("not shipped")
    group = capture_artifacts([("team", source)], ORIGIN)
    content = group.mcp_servers["search"].content
    assert content.metadata["plugin"] == {"version": "1.1.0", "cwd": "${PLUGIN_ROOT}"}
    assert content.metadata["env"] == {"VALUE": "${OTHER}"}
    assert all(not member.path.startswith(".git") for member in content.members)
    assert decode_inputs(encode_inputs(group)) == (5, group)


@pytest.mark.parametrize(
    "definition",
    [
        {"type": "stdio", "command": "../escape"},
        {"type": "stdio", "command": "NAME=value"},
        {"type": "stdio", "command": "./name=value"},
        {"type": "stdio", "command": "npx", "cwd": "${PLUGIN_DATA}/../../escape"},
        {"type": "streamable-http", "url": "http://example.com/mcp"},
        {"type": "streamable-http", "url": "https://example.com/mcp#fragment"},
        {"type": "streamable-http", "url": "https://example.com/mcp", "headers": {"Authorization": "Bearer ${TOKEN}"}},
    ],
)
def test_plugin_refuses_unsupported_or_escaping_semantics(tmp_path, definition):
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", plugin(tmp_path, {"search": definition}))], ORIGIN)


def test_documented_readme_neighbor_is_accounted_but_not_selected(tmp_path):
    (tmp_path / "rules").mkdir()
    (tmp_path / "rules" / "README.md").write_text("Operator notes")
    group = capture_artifacts([("team", bundle(tmp_path))], ORIGIN)
    assert not tuple(group.items())
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", bundle(tmp_path))], ORIGIN, limits=CaptureLimits(member_bytes=2))


@pytest.mark.parametrize("servers", [{}, {"search": {"type": "stdio", "command": "uvx"}}])
def test_plugin_fixed_skill_location_rejects_case_alias_even_with_stdio(tmp_path, servers):
    source = plugin(tmp_path, servers)
    (tmp_path / "Skills").mkdir()
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", source)], ORIGIN)


def test_plugin_extension_values_are_objects(tmp_path):
    source = plugin(tmp_path, {})
    path = tmp_path / "plugin.json"
    value = json.loads(path.read_text())
    value["extensions"] = {"org.example": True}
    path.write_text(json.dumps(value))
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", source)], ORIGIN)


def test_packaged_stdio_text_normalization_preserves_opaque_assets(tmp_path):
    source = plugin(tmp_path, {"search": {"type": "stdio", "command": "./server.sh"}})
    (tmp_path / "server.sh").write_bytes(b"#!/bin/sh\r\nprintf 'inert'\r\n")
    (tmp_path / "opaque.bin").write_bytes(b"original\r\n")
    group = capture_artifacts([("team", source)], ORIGIN)
    members = {member.path: member for member in group.mcp_servers["search"].content.members}
    assert members["server.sh"].data == b"#!/bin/sh\nprintf 'inert'\n"
    assert members["server.sh"].text
    assert members["opaque.bin"].data == b"original\r\n"
    assert not members["opaque.bin"].text
    assert decode_inputs(encode_inputs(group)) == (5, group)


def test_source_selector_replaces_whole_value_and_null_clears(tmp_path):
    from agentworks.artifacts.bundle import resolve_bundle
    from agentworks.origin import Origin
    from agentworks.resources.registry import Registry

    registry = Registry.empty()
    parent = bundle(tmp_path, artifact_type="skill")
    child = ArtifactBundle.model_validate(
        {"name": "child", "inherits": ["team"], "source": {"format": "directory", "location": str(tmp_path / "other")}}
    )
    cleared = ArtifactBundle(name="cleared", inherits=["child"], source=None)
    for value in (parent, child, cleared):
        registry.add("artifact-bundle", value.name, value, Origin.built_in(source="fixture"))
    assert resolve_bundle(registry, "child").value.source.artifact_type is None
    assert resolve_bundle(registry, "cleared").value.source is None
    assert bool(parent)


def test_collection_evidence_roundtrip_and_failed_refresh_preserves_saved_capture(db, tmp_path):
    from agentworks.artifacts.declarations import ArtifactsConfig
    from agentworks.artifacts.state import capture_owner, read_captures, write_capture
    from agentworks.errors import StateError
    from agentworks.origin import Origin
    from agentworks.resources.registry import Registry

    registry = Registry.empty()
    selected = bundle(tmp_path)
    registry.add("artifact-bundle", "team", selected, Origin.built_in(source="fixture"))
    db.insert_vm("vm", "local", "vm")
    config = ArtifactsConfig(bundles=["team"])
    saved = capture_owner(registry, "vm", "vm", "vm", config)
    assert saved.codec_version == 4 and len(saved.collections) == 1
    write_capture(db, "vm", "vm", "vm", saved, operation="vm-reinit")
    assert read_captures(db, "vm", "vm") == {"vm": saved}
    (tmp_path / "rules").write_text("wrong kind")
    with pytest.raises(StateError):
        capture_owner(registry, "vm", "vm", "vm", config)
    assert read_captures(db, "vm", "vm") == {"vm": saved}


def test_contextual_mcp_without_collections_envelope_roundtrips(tmp_path):
    from agentworks.artifacts.state import CapturedArtifacts, decode_captures, encode_captures
    from agentworks.db import AppliedStateKey, AppliedStateSlice

    source = plugin(tmp_path, {"search": {"type": "stdio", "command": "uvx"}})
    inputs = capture_artifacts([("team", source)], ORIGIN)
    capture = CapturedArtifacts("a" * 64, inputs, 5)
    payload = encode_captures({"agent": capture})
    record = AppliedStateSlice("agent", "worker", AppliedStateKey.ARTIFACT_INPUTS, payload, "agent-reinit", "fixture")
    assert payload.payload_version == 5
    assert decode_captures(record) == {"agent": capture}


def test_offline_collection_membership_is_unknown_until_captured(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from agentworks.artifacts.declarations import ArtifactsConfig
    from agentworks.artifacts.inspection import _artifact_metadata, _collection_metadata
    from agentworks.artifacts.state import CapturedArtifacts
    from agentworks.origin import Origin
    from agentworks.package_sources import PackageCapture
    from agentworks.resources.registry import Registry

    registry = Registry.empty()
    selected = bundle(tmp_path)
    registry.add("artifact-bundle", "team", selected, Origin.built_in(source="fixture"))
    (tmp_path / "rules").mkdir()
    (tmp_path / "rules" / "team.md").write_text("captured")
    evidence: list[CollectionEvidence] = []
    group = capture_artifacts([("team", selected)], ORIGIN, evidence=evidence)
    config = ArtifactsConfig(bundles=["team"])
    view = SimpleNamespace(captured=CapturedArtifacts("a" * 64, group, collections=tuple(evidence)))

    def forbidden(*args, **kwargs):
        raise AssertionError("inspection acquired sources")

    monkeypatch.setattr(PackageCapture, "capture", forbidden)
    monkeypatch.setattr(PackageCapture, "directory_children", forbidden)
    assert _collection_metadata(registry, config, view)[0].membership_status == "captured"
    assert _artifact_metadata(registry, config, view)[0].declared
    empty_view = SimpleNamespace(captured=None)
    assert _collection_metadata(registry, config, empty_view)[0].membership_status == "unknown"
    assert _artifact_metadata(registry, config, empty_view) == ()


@pytest.fixture
def git_collection(tmp_path, monkeypatch):
    import subprocess

    from tests.artifacts.test_capture import git

    root = tmp_path / "git-content"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.test")
    (root / "rules").mkdir()
    (root / "rules" / "team.md").write_text("first")
    (root / "definitions").mkdir()
    (root / "definitions" / "bundle.yaml").write_text(
        "apiVersion: agentworks/v1\nkind: artifact-bundle\nmetadata:\n  name: imported\nspec:\n"
        "  source:\n    format: directory\n    location: ..\n"
    )
    git(root, "add", ".")
    git(root, "commit", "-qm", "fixture")
    original = subprocess.Popen

    def local(command, *args, **kwargs):
        command = [str(root) if item == "https://fixture.invalid/collection.git" else item for item in command]
        command = ["protocol.file.allow=always" if item == "protocol.file.allow=never" else item for item in command]
        return original(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", local)
    return root


def test_remote_definition_uses_single_pinned_commit_when_ref_moves(git_collection, monkeypatch):
    from agentworks.package_sources import PackageCapture
    from tests.artifacts.test_capture import git

    before = git(git_collection, "rev-parse", "HEAD").decode().strip()
    selected = ArtifactBundle(
        name="team",
        source={
            "format": "definition",
            "location": "git::https://fixture.invalid/collection.git//definitions/bundle.yaml",
        },
    )
    capture = PackageCapture.capture
    moved = False

    def move_after_document(operation, source, **kwargs):
        nonlocal moved
        package = capture(operation, source, **kwargs)
        if source.endswith("bundle.yaml") and not moved:
            moved = True
            (git_collection / "rules" / "team.md").write_text("second")
            git(git_collection, "add", ".")
            git(git_collection, "commit", "-qm", "moved")
        return package

    monkeypatch.setattr(PackageCapture, "capture", move_after_document)
    evidence: list[CollectionEvidence] = []
    group = capture_artifacts([("team", selected)], ORIGIN, evidence=evidence)
    assert moved and group.rules["team"].content.text == "first"
    assert group.rules["team"].provenance.commit == before
    assert evidence[0].definition.commit == evidence[0].collection.commit == before


def test_git_and_local_discovery_have_same_native_identity(git_collection):
    selected = ArtifactBundle(
        name="team", source={"format": "directory", "location": "git::https://fixture.invalid/collection.git"}
    )
    remote = capture_artifacts([("team", selected)], ORIGIN)
    local = capture_artifacts([("team", bundle(git_collection))], ORIGIN)
    assert remote.rules["team"].identity == local.rules["team"].identity


@pytest.mark.parametrize(
    "source", ["../../../escape", "~/private", "/etc/private", "git::https://other.invalid/repo.git//secret"]
)
def test_remote_definition_refuses_escape_before_new_acquisition(source):
    from agentworks.artifacts.source_projection import relative_source

    with pytest.raises(SourceRefError):
        relative_source(source, "git::https://fixture.invalid/collection.git//definitions/bundle.yaml?ref=main")


def test_explicit_equivalence_and_discovered_add_remove(tmp_path):
    (tmp_path / "rules").mkdir()
    path = tmp_path / "rules" / "team.md"
    path.write_text("same")
    first = capture_artifacts([("team", bundle(tmp_path))], ORIGIN)
    explicit = capture_artifacts(
        [("team", ArtifactBundle(name="team", rules={"team": RuleArtifactSpec(source=str(path))}))], ORIGIN
    )
    assert first.rules["team"].identity == explicit.rules["team"].identity
    (tmp_path / "rules" / "new.md").write_text("new")
    second = capture_artifacts([("team", bundle(tmp_path))], ORIGIN)
    assert set(second.rules) == {"team", "new"}
    path.unlink()
    third = capture_artifacts([("team", bundle(tmp_path))], ORIGIN)
    assert set(third.rules) == {"new"}


def test_import_errors_do_not_expose_rejected_document_values(tmp_path):
    marker = "private-fixture-value"
    path = tmp_path / "bundle.yaml"
    path.write_text("apiVersion: " + marker + "\nkind: artifact-bundle\nmetadata:\n  name: imported\nspec: {}")
    with pytest.raises(SourceRefError) as error:
        capture_artifacts([("team", bundle(path, "definition"))], ORIGIN)
    assert marker not in str(error.value)


@pytest.mark.parametrize(
    "selector",
    [
        {"format": "definition", "location": "/bundle.yaml", "artifact_type": "skill"},
        {"format": "agent-plugins", "location": "/plugin", "artifact_type": "skill"},
        {"format": "directory", "location": "/content", "artifact_type": "unknown"},
        {"format": "directory", "location": "/content", "unexpected": True},
    ],
)
def test_source_selector_refuses_unsupported_structure(selector):
    from jsonschema import Draft202012Validator
    from pydantic import ValidationError

    from agentworks.manifests.emit import document_schema

    with pytest.raises(ValidationError):
        ArtifactBundle(name="team", source=selector)
    validator = Draft202012Validator(document_schema("artifact-bundle"))
    document = {
        "apiVersion": "agentworks/v1",
        "kind": "artifact-bundle",
        "metadata": {"name": "team"},
        "spec": {"source": selector},
    }
    assert list(validator.iter_errors(document))


def test_inherited_explicit_entry_wins_after_child_replaces_collection(tmp_path):
    from agentworks.artifacts.bundle import resolve_bundle
    from agentworks.origin import Origin
    from agentworks.resources.registry import Registry

    (tmp_path / "rules").mkdir()
    (tmp_path / "rules" / "team.md").write_text("discovered")
    parent = ArtifactBundle(name="parent", rules={"team": RuleArtifactSpec(text="parent explicit")})
    child = bundle(tmp_path).model_copy(update={"inherits": ["parent"]})
    registry = Registry.empty()
    for selected in (parent, child):
        registry.add("artifact-bundle", selected.name, selected, Origin.built_in(source="fixture"))
    resolved = resolve_bundle(registry, "team").value
    group = capture_artifacts([("team", resolved)], ORIGIN)
    assert group.rules["team"].content.text == "parent explicit"
    assert len(group.rules["team"].replacements) == 1


@pytest.mark.skipif(os.name == "nt", reason="POSIX traversal-only parent permissions")
def test_directory_collection_can_traverse_unreadable_ancestor(tmp_path):
    parent = tmp_path / "traverse"
    root = parent / "content"
    (root / "rules").mkdir(parents=True)
    (root / "rules" / "team.md").write_text("allowed")
    parent.chmod(0o111)
    try:
        captured = capture_artifacts([("team", bundle(root))], ORIGIN)
        assert captured.rules["team"].content.text == "allowed"
    finally:
        parent.chmod(0o700)


@pytest.mark.skipif(os.name == "nt", reason="case-distinct directory fixture")
def test_plugin_package_members_cannot_bypass_fixed_location_case_check(tmp_path, monkeypatch):
    from agentworks.package_sources import PackageCapture

    source = plugin(tmp_path, {"search": {"type": "stdio", "command": "npx"}})
    (tmp_path / "skills").mkdir()
    original = PackageCapture.capture

    def introduce_alias(operation, location, **kwargs):
        if location == str(tmp_path) and kwargs.get("exclude_root_git"):
            skill(tmp_path / "Skills" / "review")
        return original(operation, location, **kwargs)

    monkeypatch.setattr(PackageCapture, "capture", introduce_alias)
    with pytest.raises(SourceRefError):
        capture_artifacts([("team", source)], ORIGIN)
