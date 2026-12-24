"""Artifact file bases participate in ordinary inheritance and lifecycle comparison."""

from __future__ import annotations

import pytest

from agentworks.artifacts.bundle import ArtifactBundle
from agentworks.artifacts.declarations import RuleArtifactSpec
from agentworks.artifacts.source_projection import project_declaration
from agentworks.source_location import SourceLocation
from agentworks.sources import SourceRefError

pytestmark = pytest.mark.windows


def test_file_relative_projection_preserves_raw_sources(tmp_path, monkeypatch):
    declaration = ArtifactBundle(
        name="team",
        declared_at=SourceLocation(tmp_path / "one" / "bundle.yaml", 0),
        rules={"team": RuleArtifactSpec(source="../rules/team.md")},
    )
    monkeypatch.chdir(tmp_path)
    projected = project_declaration(declaration)
    assert projected.rules["team"].source == str(tmp_path / "rules" / "team.md")
    assert declaration.rules["team"].source == "../rules/team.md"
    with pytest.raises(SourceRefError):
        project_declaration(ArtifactBundle(name="team", rules=declaration.rules))


@pytest.mark.parametrize(
    "kind", ["vm-template", "admin-template", "agent-template", "workspace-template", "session-template"]
)
def test_each_scope_preserves_inherited_declaring_file_base(tmp_path, kind):
    from agentworks.schema import CapabilityBlock
    from agentworks.vms.admin import AdminConfig
    from agentworks.vms.admin_templates import resolve_from_dict_with_provenance as resolve_admin
    from tests.artifacts.test_declarations import KINDS

    kinds = {key: (model, resolve) for key, model, resolve in KINDS}
    kinds["admin-template"] = (AdminConfig, resolve_admin)
    model, resolve = kinds[kind]
    parent = model.model_validate(
        {
            "name": "parent",
            "declared_at": SourceLocation(tmp_path / "parent" / "spec.yaml", 8),
            "artifacts": {"declare": {"rules": {"kept": {"source": "kept.md"}}}},
        }
    )
    if kind == "session-template":
        parent = parent.model_copy(update={"harness_integration": CapabilityBlock.of("shell")})
    child = model.model_validate(
        {
            "name": "child",
            **({"inherits": ["parent"]} if kind != "admin-template" else {}),
            "declared_at": SourceLocation(tmp_path / "child" / "spec.yaml", 3),
            "artifacts": {"declare": {"rules": {"added": {"source": "added.md"}}}},
        }
    )
    resolved = (
        resolve({"parent": parent}, "parent", overlay=child)
        if kind == "admin-template"
        else resolve({"parent": parent, "child": child}, "child")
    ).value
    assert resolved.artifacts.declare.rules["kept"].source == str(tmp_path / "parent" / "kept.md")
    assert resolved.artifacts.declare.rules["added"].source == str(tmp_path / "child" / "added.md")
    assert parent.artifacts.declare.rules["kept"].source == "kept.md"


def test_lifecycle_declaration_recheck_tracks_base_without_acquiring(tmp_path, monkeypatch):
    from agentworks.origin import Origin
    from agentworks.package_sources import PackageCapture
    from agentworks.resources.declaration_inputs import declaration_inputs

    def forbidden(*args, **kwargs):
        raise AssertionError("declaration comparison acquired content")

    monkeypatch.setattr(PackageCapture, "capture", forbidden)
    monkeypatch.setattr(PackageCapture, "directory_children", forbidden)

    def inputs(file, line):
        from tests.conftest import registry_with_shell

        registry = registry_with_shell()
        resource = ArtifactBundle(
            name="team", declared_at=SourceLocation(file, line), source={"format": "directory", "location": "content"}
        )
        registry.add("artifact-bundle", "team", resource, Origin.operator_declared(file=file, line=line))
        registry.finalize()
        return declaration_inputs(registry, [("artifact-bundle", "team")])

    first = inputs(tmp_path / "one" / "bundle.yaml", 1)
    assert first == inputs(tmp_path / "one" / "renamed.yaml", 8)
    assert first != inputs(tmp_path / "two" / "bundle.yaml", 1)
