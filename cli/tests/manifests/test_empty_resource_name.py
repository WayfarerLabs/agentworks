"""Resource names are validated at their carrier before resolution."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from agentworks.bootstrap import build_registry
from agentworks.config import load_config
from agentworks.errors import ConfigError
from agentworks.manifests.emit import document_schema
from agentworks.manifests.envelope import API_VERSION
from agentworks.manifests.spec_model import spec_model
from agentworks.schema import iter_field_docs
from tests.conftest import ManifestDoc, write_cfg

if TYPE_CHECKING:
    from pathlib import Path


_CARRIERS = [
    ("agent-template", "inherits"),
    ("agent-template", "git_credentials"),
    ("agent-template", "user_install_commands"),
    ("apt-package", "apt_sources"),
    ("artifact-bundle", "inherits"),
    ("vm-template", "artifacts.bundles"),
    ("session-template", "inherits"),
    ("admin-template", "git_credentials"),
    ("admin-template", "user_install_commands"),
    ("vm-template", "inherits"),
    ("vm-template", "apt_packages"),
    ("vm-template", "system_install_commands"),
    ("workspace-template", "inherits"),
]


def _spec(kind: str, path: str, names: list[str]) -> dict[str, object]:
    spec: dict[str, object] = {"apt": ["jq"]} if kind == "apt-package" else {}
    parts = path.split(".")
    value: object = names
    for part in reversed(parts[1:]):
        value = {part: value}
    spec[parts[0]] = value
    return spec


@pytest.mark.parametrize(("kind", "path"), _CARRIERS)
@pytest.mark.parametrize("index", [0, 1])
def test_an_empty_resource_name_fails_at_load_with_its_field_and_index(
    tmp_path: Path, kind: str, path: str, index: int
) -> None:
    spec = _spec(kind, path, ["parent"] * index + [""])
    with pytest.raises(ValidationError) as caught:
        spec_model(kind).model_validate({"name": "probe", **spec})
    (error,) = caught.value.errors()
    assert error["loc"] == (*path.split("."), index)
    assert error["type"] == "string_too_short"

    location = f"{kind}/probe.{path}[{index}]"
    with pytest.raises(ConfigError, match=rf"{re.escape(location)}: "):
        build_registry(load_config(write_cfg(tmp_path, ManifestDoc(kind, "probe", spec)), warn_issues=False))


@pytest.mark.parametrize(("kind", "path"), _CARRIERS)
@pytest.mark.parametrize("name", ["parent", " Target.Name "])
def test_nonempty_resource_names_are_preserved_and_documented(kind: str, path: str, name: str) -> None:
    spec = _spec(kind, path, [name])
    model = spec_model(kind)
    value: object = model.model_validate({"name": "probe", **spec}).model_dump()
    for part in path.split("."):
        assert isinstance(value, dict)
        value = value[part]
    assert value == [name]

    field = next(field for field in iter_field_docs(model) if field.path == tuple(path.split(".")))
    assert field.constraints["min_length"] == 1

    schema = Draft202012Validator(document_schema(kind))
    document = {"apiVersion": API_VERSION, "kind": kind, "metadata": {"name": "probe"}, "spec": spec}
    assert schema.is_valid(document)
    document["spec"] = _spec(kind, path, [""])
    assert not schema.is_valid(document)


def test_nonempty_resource_references_still_resolve_at_load(tmp_path: Path) -> None:
    config = write_cfg(
        tmp_path,
        ManifestDoc("vm-template", "probe-base", {}),
        ManifestDoc("apt-package", "probe-tools", {"apt": ["jq"]}),
        ManifestDoc("vm-template", "probe-child", {"inherits": ["probe-base"], "apt_packages": ["probe-tools"]}),
    )
    registry = build_registry(load_config(config, warn_issues=False))
    assert registry.lookup("vm-template", "probe-child").apt_packages == ["probe-tools"]


def test_the_resource_name_floor_does_not_strip_or_refuse_whitespace() -> None:
    model = spec_model("vm-template").model_validate({"name": "probe", "apt_packages": [" "]})
    assert model.model_dump()["apt_packages"] == [" "]
