"""A declared file's ``mode``: what loads, the mode each layer plans, and what applying it writes and warns.

The mode is an entry's own, so it travels with the entry: a later layer that
declares the key replaces the whole entry, mode included.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents.template import AgentTemplate
from agentworks.agents.templates import resolve_from_dict_with_provenance
from agentworks.bootstrap import build_registry
from agentworks.config import load_config
from agentworks.declared_files.apply import apply_files
from agentworks.declared_files.entry import FileEntry, declared_mode
from agentworks.declared_files.permissions import MODE_HINT, permission_changes
from agentworks.declared_files.places import FilesPlace
from agentworks.declared_files.prepare import CapturedSource, PreparedFiles, files_plan
from agentworks.declared_files.record import PlaintextContent, RecordedFile, write_files
from agentworks.errors import ConfigError, ValidationError
from agentworks.execution.files import Absent, FilesObservation, ObservedPath
from agentworks.instance_specs import parse_instance_spec
from agentworks.resources.registry import Registry
from agentworks.workspaces.templates import resolve_strict_template_with_provenance
from tests.conftest import ManifestDoc, write_cfg
from tests.declared_files._apply_support import ModeledGuest, digest, plan

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.applied_set import ProvisionedScope
    from agentworks.db import Database
    from agentworks.declared_files.record import ComponentFiles
    from tests.conftest import CapturedOutput

CONTENT = "never-echoed"
EXECUTABLE = "file::~/bin/tool"
VM_PLACE = FilesPlace("vm", "/", "root", "root", True, ())


def _refusal(kind: str, key: str, entry: dict[str, Any]) -> str:
    """The message refusing an instance spec declaring ``entry`` at ``key``."""
    with pytest.raises(ValidationError) as refused:
        parse_instance_spec(kind, json.dumps({"files": {key: entry}}))
    return str(refused.value)


# -- Load -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("mode", "bits"), [("0755", 0o755), ("755", 0o755), ("0600", 0o600), ("0400", 0o400)])
def test_a_mode_is_three_octal_digits_its_owner_can_read(mode: str, bits: int) -> None:
    assert FileEntry.model_validate({"text": "t", "mode": mode}).root.permission_bits() == bits


@pytest.mark.parametrize(
    "mode",
    [
        *("4755", "2755", "1777", "7777"),
        *("0000", "0200", "0100", "0377"),
        *("rwxr-xr-x", "0o755", "0855", "75", "07555", ""),
        *(755, 0o755, True),
    ],
    ids=lambda mode: repr(mode),
)
def test_a_special_bit_owner_unreadable_or_malformed_mode_is_refused_naming_the_key(mode: object) -> None:
    message = _refusal("agent", ".config/tool", {"text": CONTENT, "mode": mode})

    assert ".config/tool" in message
    assert CONTENT not in message


@pytest.mark.parametrize("mode", ["0640", "0604", "0660", "0644", "0610"])
def test_a_secret_files_mode_grants_no_group_or_other_permission(mode: str) -> None:
    for kind, key in (("agent", ".kube/config"), ("vm", "/etc/team/key")):
        assert key in _refusal(kind, key, {"secret": "kubeconfig", "mode": mode})


@pytest.mark.parametrize("mode", ["0600", "0400", "0700"])
def test_a_secret_file_may_declare_an_owner_only_mode(mode: str) -> None:
    assert parse_instance_spec("agent", json.dumps({"files": {".kube/config": {"secret": "kubeconfig", "mode": mode}}}))


@pytest.mark.parametrize("mode", ["0660", "0770", "0670", "0460"])
def test_a_workspace_file_may_declare_a_mode_its_acl_keeps(mode: str) -> None:
    assert parse_instance_spec("workspace", json.dumps({"files": {"bin/tool": {"text": "t", "mode": mode}}}))


@pytest.mark.parametrize("mode", ["0644", "0600", "0750", "0640", "0661", "0060", "0270"])
def test_a_workspace_file_mode_its_acl_would_change_or_its_owner_cannot_read_is_refused(mode: str) -> None:
    message = _refusal("workspace", "bin/tool", {"text": CONTENT, "mode": mode})

    assert "bin/tool" in message
    assert CONTENT not in message


def test_a_template_mode_yaml_reads_as_a_number_is_refused_at_load_naming_the_key(tmp_path: Path) -> None:
    cfg = write_cfg(
        tmp_path,
        ManifestDoc("agent-template", "team", {"files": {"bin/tool": {"text": CONTENT, "mode": 0o755}}}),
        filename="c.toml",
    )
    with pytest.raises(ConfigError, match=re.escape("bin/tool")) as refused:
        build_registry(load_config(cfg, warn_issues=False))

    assert CONTENT not in str(refused.value)


# -- The effective mode -------------------------------------------------------------------------


@pytest.mark.parametrize("component", ["vm", "admin", "agent", "workspace"])
def test_a_declared_mode_takes_the_place_of_the_scopes(component: ProvisionedScope) -> None:
    assert declared_mode(component, FileEntry.model_validate({"text": "t", "mode": "0660"})) == 0o660


def _agent_plan_modes(template: dict[str, Any], overlay: dict[str, Any]) -> dict[str, tuple[int, tuple[str, str]]]:
    team = AgentTemplate.model_validate({"name": "team", "files": template})
    instance = AgentTemplate.model_validate({"name": "dev", "files": overlay}, context={"partial_declaration": True})
    resolution = resolve_from_dict_with_provenance({"team": team}, "team", overlay=instance, instance_name="dev")
    return {
        key: (planned.mode, planned.declared_by)
        for key, planned in files_plan(Registry.empty(), "agent", "dev", resolution).files.items()
    }


def test_an_instance_spec_entry_replaces_the_templates_whole_entry_mode_included() -> None:
    template = {
        "bin/declared": {"source": EXECUTABLE, "mode": "0700"},
        "bin/overridden": {"source": EXECUTABLE, "mode": "0700"},
        "bin/forced": {"source": EXECUTABLE},
    }
    overlay = {"bin/overridden": {"source": EXECUTABLE}, "bin/forced": {"source": EXECUTABLE, "mode": "0750"}}

    assert _agent_plan_modes(template, overlay) == {
        "bin/declared": (0o700, ("agent-template", "team")),
        "bin/overridden": (0o600, ("agent", "dev")),
        "bin/forced": (0o750, ("agent", "dev")),
    }


def test_an_instance_spec_entry_with_a_mode_alone_is_refused() -> None:
    with pytest.raises(ValidationError):
        parse_instance_spec("agent", json.dumps({"files": {"bin/tool": {"mode": "0700"}}}))


def test_a_stored_instance_spec_mode_is_planned(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.insert_workspace("work", "/srv/work", "box", "ws-work", template="team")
    overlay = parse_instance_spec("workspace", json.dumps({"files": {"bin/run": {"text": "r\n", "mode": "0770"}}}))
    db.instance_state.put_desired_overlay("workspace", "work", overlay.payload)
    config = make_config(manifests=[ManifestDoc("workspace-template", "team", {"files": {"base": {"text": "b\n"}}})])
    workspace = db.get_workspace("work")
    assert workspace is not None
    registry = build_registry(config)

    planned = files_plan(
        registry,
        "workspace",
        workspace.name,
        resolve_strict_template_with_provenance(db, registry, workspace.name, workspace.template),
    ).files

    assert {key: entry.mode for key, entry in planned.items()} == {"base": 0o660, "bin/run": 0o770}


def test_a_changed_mode_is_drift_in_describe(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    from agentworks.agents.manager import agent_description

    template = ManifestDoc("agent-template", "default", {"files": {"bin/tool": {"text": "t\n", "mode": "0700"}}})
    config = make_config(manifests=[template])
    db.insert_vm("box", site="proxmox", hostname="box")
    db.insert_agent("dev", "box", "agt-dev", template="default")
    layer = ("agent-template", "default")
    write_files(
        db,
        "agent",
        "dev",
        "agent",
        {"bin/tool": RecordedFile(0o600, layer, PlaintextContent(digest(b"t\n")))},
        operation="agent-create",
    )

    files = next(
        item for item in agent_description(db, config, name="dev").instance_state.comparisons if item.key == "files"
    )

    assert files.state == "drift"
    [difference] = files.differences
    assert (difference.field, difference.recorded["mode"], difference.current["mode"]) == ("bin/tool", "0600", "0700")  # type: ignore[index,call-overload]


# -- Applying it ------------------------------------------------------------------------------


def _prepared(entries: dict[str, dict[str, str]]) -> PreparedFiles:
    return PreparedFiles(plan("vm", entries), {EXECUTABLE: CapturedSource(b"#!/bin/sh\n", True)})


def _apply(guest: ModeledGuest, files: PreparedFiles, recorded: ComponentFiles | None = None) -> ComponentFiles:
    applied = apply_files(guest.files(), guest.files(), VM_PLACE, files, {}, recorded or {}, lambda _: None)
    return dict(applied.entries)


def test_a_declared_mode_is_written_recorded_and_applied_again_when_it_changes_without_a_warning(
    captured_output: CapturedOutput,
) -> None:
    guest = ModeledGuest()

    recorded = _apply(guest, _prepared({"/usr/local/bin/tool": {"source": EXECUTABLE, "mode": "0755"}}))
    recorded = _apply(guest, _prepared({"/usr/local/bin/tool": {"source": EXECUTABLE, "mode": "0750"}}), recorded)

    assert (guest.states["/usr/local/bin/tool"]["mode"], recorded["/usr/local/bin/tool"].mode) == (0o750, 0o750)
    assert captured_output.warnings == []


def test_healing_a_declared_mode_changed_on_the_guest_warns(captured_output: CapturedOutput) -> None:
    guest = ModeledGuest()
    files = _prepared({"/usr/local/bin/tool": {"source": EXECUTABLE, "mode": "0755"}})
    recorded = _apply(guest, files)
    guest.states["/usr/local/bin/tool"]["mode"] = 0o700

    _apply(guest, files, recorded)

    [healed] = captured_output.warnings
    assert "/usr/local/bin/tool" in healed
    assert healed.endswith(MODE_HINT)
    assert guest.states["/usr/local/bin/tool"]["mode"] == 0o755


def test_only_a_source_declaring_no_mode_draws_the_executable_warning() -> None:
    files = _prepared(
        {
            "/usr/local/bin/kept": {"source": EXECUTABLE, "mode": "0755"},
            "/usr/local/bin/chosen": {"source": EXECUTABLE, "mode": "0644"},
            "/usr/local/bin/assumed": {"source": EXECUTABLE},
        }
    )
    keys = sorted(files.plan.files)
    observation = FilesObservation({key: ObservedPath(Absent(), ()) for key in keys}, 0, 0)

    changes = permission_changes(VM_PLACE, files, observation, (0, 0), {}, written=keys)

    assert changes.unexecutable == {"/usr/local/bin/assumed": EXECUTABLE}
