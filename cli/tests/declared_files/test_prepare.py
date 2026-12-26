"""Preparation before the lock: the plan, its captured sources, its secrets and its redactions.

Building a plan takes only a resolved declaration, so it resolves, prompts
for and requests nothing; capture reads only the workstation.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, cast

import pytest

from agentworks.agents.template import AgentTemplate
from agentworks.agents.templates import resolve_from_dict_with_provenance
from agentworks.declared_files.prepare import (
    CapturedSource,
    FilesPlan,
    PreparedFiles,
    capture_files,
    files_plan,
    prepare_files,
)
from agentworks.errors import ConfigError, NotFoundError
from agentworks.instance_specs import parse_instance_spec
from agentworks.package_sources import PackageCapture
from agentworks.sources import SourceRefError
from agentworks.workspaces.templates import resolve_strict_template_with_provenance
from tests.conftest import ManifestDoc

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.db import Database
    from agentworks.package_sources import CapturedPackage
    from agentworks.secrets.resolver import Resolver


def _agent_plan(files: dict[str, object], *, overlay: dict[str, object] | None = None) -> FilesPlan:
    """The plan of agent ``dev``, whose template ``team`` declares ``files`` and whose instance spec ``overlay``."""
    team = AgentTemplate.model_validate({"name": "team", "files": files})
    instance = None if overlay is None else AgentTemplate.model_validate({"name": "dev", "files": overlay})
    return files_plan(
        "agent", resolve_from_dict_with_provenance({"team": team}, "team", overlay=instance, instance_name="dev")
    )


def test_each_key_carries_its_scope_mode_and_its_declaring_layer() -> None:
    plan = _agent_plan({".config/tool": {"text": "t\n"}}, overlay={".kube/config": {"secret": "kubeconfig"}})

    assert {key: (planned.mode, planned.declared_by) for key, planned in plan.files.items()} == {
        ".config/tool": (0o600, ("agent-template", "team")),
        ".kube/config": (0o600, ("agent", "dev")),
    }


@pytest.mark.parametrize(("above", "beneath"), [("tool", "tool/settings"), ("tool/settings", "tool")])
def test_merged_keys_that_nest_are_refused_naming_both_keys_and_their_layers(above: str, beneath: str) -> None:
    with pytest.raises(ConfigError) as refused:
        _agent_plan({above: {"text": "t\n"}, "tool-other": {"text": "o\n"}}, overlay={beneath: {"text": "s\n"}})

    message = str(refused.value)
    for named in ("tool/settings", "team", "dev"):
        assert named in message


def test_sibling_keys_sharing_a_prefix_do_not_nest() -> None:
    plan = _agent_plan({"tool": {"text": "t\n"}, "tool-other/x": {"text": "o\n"}, "tools/x": {"text": "s\n"}})

    assert set(plan.files) == {"tool", "tool-other/x", "tools/x"}


def test_contents_take_text_from_the_plan_secrets_as_utf8_and_sources_verbatim() -> None:
    plan = _agent_plan(
        {
            "notes.md": {"text": "literal ${agw:vm_name}\n"},
            ".kube/config": {"secret": "kubeconfig"},
            ".config/a": {"source": "file::~/team/a"},
        }
    )

    contents = PreparedFiles(plan, {"file::~/team/a": CapturedSource(b"\x00raw\r\n", executable=False)}).contents(
        {"kubeconfig": "k\u00e9y", "unrelated": "x"}
    )

    assert contents == {
        "notes.md": b"literal ${agw:vm_name}\n",
        ".kube/config": "k\u00e9y".encode(),
        ".config/a": b"\x00raw\r\n",
    }


def test_a_secret_read_from_bytes_that_are_not_utf8_gives_those_bytes() -> None:
    data = b"key\xff\xfe\n"

    contents = PreparedFiles(_agent_plan({"token": {"secret": "tok"}}), {}).contents(
        {"tok": data.decode("utf-8", "surrogateescape")}
    )

    assert contents == {"token": data}


def test_secrets_register_by_name_once_and_redactions_hold_their_values_alone() -> None:
    plan = _agent_plan(
        {".kube/config": {"secret": "kubeconfig"}, ".kube/copy": {"secret": "kubeconfig"}, "token": {"secret": "tok"}}
    )
    registered: list[str] = []

    class _Resolver:
        def register_name(self, name: str) -> None:
            registered.append(name)

    plan.register_secrets(cast("Resolver", _Resolver()))

    assert registered == ["kubeconfig", "tok"]
    assert set(
        PreparedFiles(plan, {}).redactions({"kubeconfig": "kube-value", "tok": "tok-value", "env-only": "other"})
    ) == {
        "kube-value",
        "tok-value",
    }


def test_each_source_is_captured_once_however_many_keys_declare_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared, single = tmp_path / "shared.conf", tmp_path / "single.conf"
    shared.write_bytes(b"shared\n")
    single.write_bytes(b"single\n")
    captured: list[str] = []
    real = PackageCapture.capture

    def counting(self: PackageCapture, source: str) -> CapturedPackage:
        captured.append(source)
        return real(self, source)

    monkeypatch.setattr(PackageCapture, "capture", counting)
    plan = _agent_plan(
        {
            "a": {"source": f"file::{shared.as_posix()}"},
            "b": {"source": f"file::{shared.as_posix()}"},
            "c": {"source": f"file::{single.as_posix()}"},
            "d": {"text": "t\n"},
        }
    )

    bytes_by_source = capture_files(plan)

    assert sorted(captured) == sorted({f"file::{shared.as_posix()}", f"file::{single.as_posix()}"})
    assert PreparedFiles(plan, bytes_by_source).contents({}) == {
        "a": b"shared\n",
        "b": b"shared\n",
        "c": b"single\n",
        "d": b"t\n",
    }


@pytest.mark.skipif(sys.platform == "win32", reason="a Windows file has no executable bit to capture")
@pytest.mark.parametrize("mode", [0o755, 0o644])
def test_a_source_entry_carries_its_captures_executable_bit_and_keeps_the_scopes_mode(
    tmp_path: Path, mode: int
) -> None:
    source = tmp_path / "tool"
    source.write_bytes(b"#!/bin/sh\n")
    source.chmod(mode)
    plan = _agent_plan({"bin/tool": {"source": f"file::{source.as_posix()}"}, "notes": {"text": "n\n"}})

    prepared = prepare_files(plan)

    assert prepared.captured[f"file::{source.as_posix()}"].executable is (mode == 0o755)
    assert {planned.mode for planned in prepared.plan.files.values()} == {0o600}


def test_a_plan_without_sources_captures_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: PackageCapture, source: str) -> CapturedPackage:
        raise AssertionError("nothing to capture")

    monkeypatch.setattr(PackageCapture, "capture", refuse)

    assert capture_files(_agent_plan({"a": {"text": "t\n"}, "b": {"secret": "s"}})) == {}


def test_a_directory_source_is_refused_naming_its_keys(tmp_path: Path) -> None:
    (tmp_path / "tree").mkdir()
    (tmp_path / "tree" / "member").write_bytes(b"m\n")
    plan = _agent_plan({".config/tool": {"source": f"file::{(tmp_path / 'tree').as_posix()}"}})

    with pytest.raises(SourceRefError) as refused:
        capture_files(plan)

    assert "'.config/tool'" in str(refused.value)


@pytest.mark.windows
def test_a_workstation_source_captures_through_the_host_path_keeping_every_byte(tmp_path: Path) -> None:
    """On Windows the source reads ``file::C:/...``, captured through the Windows path; CRLF stays CRLF."""
    source = tmp_path / "settings.json"
    source.write_bytes(b'{\r\n  "a": 1\r\n}\r\n')
    plan = _agent_plan({".config/tool/settings.json": {"source": f"file::{source.as_posix()}"}})

    assert prepare_files(plan).contents({}) == {".config/tool/settings.json": b'{\r\n  "a": 1\r\n}\r\n'}


def _seed_workspace(db: Database, template: str) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.insert_workspace("work", "/srv/work", "box", "ws-work", template=template)
    overlay = parse_instance_spec("workspace", '{"files":{"notes.md":{"text":"n\\n"}}}')
    db.instance_state.put_desired_overlay("workspace", "work", overlay.payload)


def test_a_workspace_plan_joins_its_template_and_its_stored_overlay(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    from agentworks.bootstrap import build_registry

    _seed_workspace(db, "team")
    config = make_config(manifests=[ManifestDoc("workspace-template", "team", {"files": {"base.md": {"text": "b\n"}}})])
    workspace = db.get_workspace("work")
    assert workspace is not None

    plan = files_plan(
        "workspace",
        resolve_strict_template_with_provenance(db, build_registry(config), workspace.name, workspace.template),
    )

    assert {key: (planned.mode, planned.declared_by) for key, planned in plan.files.items()} == {
        "base.md": (0o660, ("workspace-template", "team")),
        "notes.md": (0o660, ("workspace", "work")),
    }


def test_a_workspace_plan_refuses_a_missing_template_instead_of_planning_its_overlay_alone(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    from agentworks.bootstrap import build_registry

    _seed_workspace(db, "gone")
    workspace = db.get_workspace("work")
    assert workspace is not None

    with pytest.raises(NotFoundError):
        resolve_strict_template_with_provenance(db, build_registry(make_config()), workspace.name, workspace.template)
