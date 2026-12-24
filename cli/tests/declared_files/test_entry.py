"""R1: the ``files`` table on the four declarations that carry ``env``.

Each takes the three content forms and refuses any other shape, a workspace
refuses a secret wherever it is declared, a session template takes no
``files``, layers merge by key with whole-entry replacement, and a secret
entry is an edge attributed to the layer that declared it.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError as PydanticValidationError

from agentworks.agents.template import AgentTemplate
from agentworks.agents.templates import resolve_from_dict as resolve_agent
from agentworks.bootstrap import build_registry
from agentworks.config import load_config
from agentworks.declared_files.entry import FileEntry, SecretFileEntry, SourceFileEntry, TextFileEntry
from agentworks.errors import ConfigError, ValidationError
from agentworks.instance_specs import parse_instance_spec
from agentworks.resources.graph import FinalizeContext
from agentworks.sessions.template import SessionTemplate
from agentworks.vms.admin import AdminConfig
from agentworks.vms.admin_templates import resolve_from_dict_with_provenance as resolve_admin
from agentworks.vms.template import VMTemplate
from agentworks.vms.templates import resolve_from_dict as resolve_vm
from agentworks.workspaces.template import WorkspaceTemplate
from agentworks.workspaces.templates import resolve_from_dict as resolve_workspace
from tests.conftest import ManifestDoc, write_cfg

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.declared_resource import DeclaredResource

TEXT = {"text": "line\n"}
SECRET = {"secret": "kubeconfig"}
SOURCE = {"source": "file::~/team/settings.json"}

# Each declaration with a key its scope accepts.
SCOPES = {
    "vm-template": (VMTemplate, "/etc/team/settings.json"),
    "admin-template": (AdminConfig, ".config/team/settings.json"),
    "agent-template": (AgentTemplate, ".config/team/settings.json"),
    "workspace-template": (WorkspaceTemplate, ".team/settings.json"),
}
_SCOPE = pytest.mark.parametrize(("model", "key"), SCOPES.values(), ids=list(SCOPES))


def _declare(model: type[DeclaredResource], files: dict[str, Any], **fields: object) -> Any:
    return model.model_validate({"name": "dev", "files": files, **fields})


FORMS: dict[str, tuple[dict[str, str], type]] = {
    "text": (TEXT, TextFileEntry),
    "secret": (SECRET, SecretFileEntry),
    "source": (SOURCE, SourceFileEntry),
}


@pytest.mark.parametrize(
    ("model", "key", "content", "arm"),
    [
        pytest.param(model, key, content, arm, id=f"{scope}-{form}")
        for scope, (model, key) in SCOPES.items()
        for form, (content, arm) in FORMS.items()
        if not (scope == "workspace-template" and form == "secret")
    ],
)
def test_each_declaration_accepts_each_content_form(
    model: type[DeclaredResource], key: str, content: dict[str, str], arm: type
) -> None:
    """A workspace's refusal of a secret is covered below."""
    declared = _declare(model, {key: content})
    assert isinstance(declared.files[key].root, arm)


@_SCOPE
@pytest.mark.parametrize(
    "content",
    [{}, {"text": "a", "source": SOURCE["source"]}, {"text": "a", "secret": "b"}, "bare string"],
    ids=["none", "text-and-source", "text-and-secret", "scalar"],
)
def test_each_declaration_refuses_zero_or_two_content_forms(
    model: type[DeclaredResource], key: str, content: object
) -> None:
    with pytest.raises(PydanticValidationError):
        _declare(model, {key: content})


def test_a_source_must_be_a_credential_free_reference() -> None:
    with pytest.raises(PydanticValidationError):
        FileEntry.model_validate({"source": "git::https://user:token@example.com/repo.git//a"})


def test_text_is_bounded_by_the_capture_member_limit() -> None:
    from agentworks.package_sources import DEFAULT_CAPTURE_LIMITS

    limit = DEFAULT_CAPTURE_LIMITS.member_bytes
    assert FileEntry.model_validate({"text": "x" * limit})
    with pytest.raises(PydanticValidationError):
        FileEntry.model_validate({"text": "x" * (limit + 1)})


def test_a_workspace_template_refuses_a_secret_at_load(tmp_path: Path) -> None:
    cfg = write_cfg(
        tmp_path,
        ManifestDoc("workspace-template", "team", {"files": {".env.local": SECRET}}),
        filename="c.toml",
    )
    with pytest.raises(ConfigError, match=r"\.env\.local"):
        build_registry(load_config(cfg, warn_issues=False))


def test_a_workspace_instance_spec_refuses_a_secret() -> None:
    with pytest.raises(ValidationError):
        parse_instance_spec("workspace", json.dumps({"files": {".env.local": SECRET}}))
    assert parse_instance_spec("workspace", json.dumps({"files": {".env.local": TEXT}}))


@pytest.mark.parametrize(
    "kind,key",
    [("vm", "/home/admin/.profile"), ("agent", "/etc/motd"), ("agent", ".gitconfig"), ("workspace", ".git/config")],
)
def test_an_instance_spec_names_the_key_its_rules_refuse_and_echoes_no_content(kind: str, key: str) -> None:
    with pytest.raises(ValidationError, match=re.escape(repr(key))) as refused:
        parse_instance_spec(kind, json.dumps({"files": {key: {"text": "never-echoed"}}}))

    assert "never-echoed" not in str(refused.value)


def test_a_session_template_takes_no_files() -> None:
    with pytest.raises(PydanticValidationError):
        SessionTemplate.model_validate({"name": "dev", "files": {"a": TEXT}})


@pytest.mark.parametrize(
    ("model", "resolve", "base_key", "shared_key"),
    [
        (VMTemplate, resolve_vm, "/etc/base.conf", "/etc/shared.conf"),
        (AgentTemplate, resolve_agent, ".base.conf", ".shared.conf"),
        (WorkspaceTemplate, resolve_workspace, ".base.conf", ".shared.conf"),
    ],
    ids=["vm-template", "agent-template", "workspace-template"],
)
def test_template_layers_merge_by_key_replacing_whole_entries(
    model: type[DeclaredResource], resolve: Any, base_key: str, shared_key: str
) -> None:
    rows = {
        "base": _declare(model, {base_key: TEXT, shared_key: TEXT}, name="base"),
        "dev": _declare(model, {shared_key: SOURCE}, inherits=["base"]),
    }
    files = resolve(rows, "dev").files
    assert files == {base_key: FileEntry.model_validate(TEXT), shared_key: FileEntry.model_validate(SOURCE)}


def test_an_admin_instance_spec_merges_onto_its_template_by_key() -> None:
    template = AdminConfig.model_validate({"name": "default", "files": {".a": TEXT, ".b": TEXT}})
    overlay = AdminConfig.model_validate(
        {"name": "box", "files": {".b": SOURCE}}, context={"partial_declaration": True}
    )
    files = resolve_admin({"default": template}, overlay=overlay, instance_name="box").value.files
    assert files == {".a": FileEntry.model_validate(TEXT), ".b": FileEntry.model_validate(SOURCE)}


def _secret_edges(row: DeclaredResource, context: FinalizeContext) -> set[tuple[str, tuple[str, str] | None]]:
    return {(ref.name, ref.declared_by) for ref in row.dependencies(context) if ref.kind == "secret"}


@pytest.mark.parametrize(
    ("model", "kind", "inherited", "own"),
    [
        (VMTemplate, "vm-template", "/etc/kubeconfig", "/etc/own"),
        (AgentTemplate, "agent-template", ".kube/config", ".own"),
    ],
    ids=["vm-template", "agent-template"],
)
def test_a_secret_file_is_an_edge_attributed_to_the_layer_that_declared_it(
    model: type[DeclaredResource], kind: str, inherited: str, own: str
) -> None:
    base = _declare(model, {inherited: SECRET}, name="base")
    child = _declare(model, {own: {"secret": "own"}}, inherits=["base"])
    edges = _secret_edges(child, FinalizeContext(rows={kind: {"base": base, "dev": child}}))
    assert {("kubeconfig", (kind, "base")), ("own", (kind, "dev"))} <= edges


def test_text_and_source_files_add_no_edge() -> None:
    template = _declare(AgentTemplate, {".a": TEXT, ".b": SOURCE})
    assert _secret_edges(template, FinalizeContext()) == set()


def test_a_secret_file_auto_declares_its_secret(tmp_path: Path) -> None:
    cfg = write_cfg(
        tmp_path,
        ManifestDoc("agent-template", "dev", {"files": {".kube/config": SECRET}}),
        filename="c.toml",
    )
    registry = build_registry(load_config(cfg, warn_issues=False))
    declared = registry.lookup("secret", "kubeconfig")
    assert declared.origin is not None
    assert declared.origin.variant == "auto-declared"
    assert declared.origin.source == ("agent-template", "dev")
