"""R7 and R9 on describe and show: a scope's declared files against its record, and no ``text`` value shown.

Describe compares each component's declared references with its record and
lists the record as lifecycle evidence; it resolves no secret, captures no
source and connects to nothing. A secret or source whose content changed
behind an unchanged reference is not drift.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.declared_files.inspection import files_remedy
from agentworks.declared_files.record import (
    PlaintextContent,
    RecordedFile,
    SecretContent,
    SourceContent,
    write_files,
)
from agentworks.execution.files import FileIdentity
from agentworks.instance_description import InstanceStateIssueCode, instance_state_data, render_instance_state
from agentworks.instance_specs import parse_instance_spec
from tests.conftest import ManifestDoc

if TYPE_CHECKING:
    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.instance_description import InstanceComparison, InstanceStateDescription
    from tests.conftest import CapturedOutput
    from tests.vm_access_support import AccessRecorder

TEXT_SENTINEL = "text-content-sentinel"
SOURCE = "file::~/team/settings.json"
AGENT_LAYER = ("agent-template", "default")
_LISTED_LAYER = {"kind": "agent-template", "name": "default"}


def _sha256(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def _agent_files(files: dict[str, object]) -> ManifestDoc:
    return ManifestDoc("agent-template", "default", {"files": files})


def _seed(db: Database, *, workspace_template: str | None = None) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    db.insert_agent("dev", "box", "agt-dev", template="default")
    db.insert_workspace("work", "/srv/work", "box", "ws-work", template=workspace_template)


def _shown(captured_output: CapturedOutput) -> str:
    return "\n".join(line.message for line in captured_output.emissions)


def _record_agent(db: Database, entries: dict[str, RecordedFile]) -> None:
    write_files(db, "agent", "dev", "agent", entries, operation="agent-create")


def _agent_state(db: Database, config: Config) -> InstanceStateDescription:
    from agentworks.agents.manager import agent_description

    return agent_description(db, config, name="dev").instance_state


def _comparison(state: InstanceStateDescription, key: str) -> InstanceComparison:
    return next(item for item in state.comparisons if item.key == key)


def test_describe_shows_each_added_changed_and_removed_path_with_the_remedy_and_connects_to_nothing(
    db: Database,
    make_config,  # noqa: ANN001
    vm_access_recorder: AccessRecorder,
) -> None:
    config = make_config(
        manifests=[
            _agent_files(
                {
                    ".config/same": {"text": "same\n"},
                    ".config/edited": {"text": f"{TEXT_SENTINEL}\n"},
                    ".config/added": {"source": SOURCE},
                    ".kube/config": {"secret": "kubeconfig"},
                }
            )
        ]
    )
    _seed(db)
    _record_agent(
        db,
        {
            ".config/same": RecordedFile(0o600, AGENT_LAYER, PlaintextContent(_sha256("same\n"))),
            ".config/edited": RecordedFile(0o600, AGENT_LAYER, PlaintextContent(_sha256("before\n"))),
            ".config/removed": RecordedFile(0o600, AGENT_LAYER, PlaintextContent(_sha256("gone\n"))),
            ".kube/config": RecordedFile(0o600, AGENT_LAYER, SecretContent("kubeconfig", FileIdentity(1, 2, 3))),
        },
    )

    state = _agent_state(db, config)

    comparison = _comparison(state, "files")
    assert comparison.state == "drift"
    assert comparison.remedy == files_remedy("agent", "dev")
    assert [(item.field, item.recorded is None, item.current is None) for item in comparison.differences] == [
        (".config/added", True, False),
        (".config/edited", False, False),
        (".config/removed", False, True),
    ]
    edited = comparison.differences[1]
    assert edited.recorded == {"mode": "0600", "kind": "plaintext", "sha256": _sha256("before\n")}
    assert edited.current == {"mode": "0600", "kind": "plaintext", "sha256": _sha256(f"{TEXT_SENTINEL}\n")}
    evidence = next(fact for fact in state.lifecycle_evidence if fact.key == "files")
    assert evidence.status == "recorded"
    assert evidence.operation == "agent-create"
    assert evidence.value == {
        "agent": [
            {"path": ".config/edited", "kind": "plaintext", "mode": "0600", "declared_by": _LISTED_LAYER},
            {"path": ".config/removed", "kind": "plaintext", "mode": "0600", "declared_by": _LISTED_LAYER},
            {"path": ".config/same", "kind": "plaintext", "mode": "0600", "declared_by": _LISTED_LAYER},
            {"path": ".kube/config", "kind": "secret", "mode": "0600", "declared_by": _LISTED_LAYER},
        ]
    }
    assert instance_state_data(state)["comparisons"][-1]["remedy"] == comparison.remedy  # type: ignore[index,call-overload]
    assert vm_access_recorder.calls == []


def test_a_rotated_secret_or_changed_source_content_is_not_drift(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    config = make_config(
        manifests=[_agent_files({".kube/config": {"secret": "kubeconfig"}, ".tool": {"source": SOURCE}})]
    )
    _seed(db)
    _record_agent(
        db,
        {
            ".kube/config": RecordedFile(0o600, AGENT_LAYER, SecretContent("kubeconfig", FileIdentity(9, 9, 9))),
            ".tool": RecordedFile(0o600, ("agent-template", "older"), SourceContent(SOURCE, "f" * 64)),
        },
    )

    comparison = _comparison(_agent_state(db, config), "files")

    assert (comparison.state, comparison.differences, comparison.remedy) == ("match", (), None)


def test_describe_shows_what_a_secret_file_was_last_read_from_only_when_recorded(
    db: Database,
    make_config,  # noqa: ANN001
    captured_output: CapturedOutput,
) -> None:
    config = make_config(
        manifests=[_agent_files({".kube/config": {"secret": "kubeconfig"}, ".token": {"secret": "t"}})]
    )
    _seed(db)
    _record_agent(
        db,
        {
            ".kube/config": RecordedFile(
                0o600, AGENT_LAYER, SecretContent("kubeconfig", FileIdentity(1, 2, 3), "kube--20261211")
            ),
            ".token": RecordedFile(0o600, AGENT_LAYER, SecretContent("t", FileIdentity(1, 2, 4))),
        },
    )

    state = _agent_state(db, config)
    render_instance_state(state)

    # A selection is no part of the declaration, so it is never drift.
    assert _comparison(state, "files").state == "match"
    data = json.loads(json.dumps(instance_state_data(state)))
    [fact] = [item for item in data["lifecycle_evidence"] if item["key"] == "files"]
    assert fact["value"] == {
        "agent": [
            {
                "path": ".kube/config",
                "kind": "secret",
                "mode": "0600",
                "declared_by": _LISTED_LAYER,
                "last_selected_identifier": "kube--20261211",
            },
            {"path": ".token", "kind": "secret", "mode": "0600", "declared_by": _LISTED_LAYER},
        ]
    }
    assert _shown(captured_output).count("kube--20261211") == 1


def test_a_recorded_mode_that_differs_from_the_scope_mode_is_drift(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    config = make_config(manifests=[_agent_files({".config/same": {"text": "same\n"}})])
    _seed(db)
    _record_agent(db, {".config/same": RecordedFile(0o644, AGENT_LAYER, PlaintextContent(_sha256("same\n")))})

    assert [item.field for item in _comparison(_agent_state(db, config), "files").differences] == [".config/same"]


@pytest.mark.parametrize("version", [1, 99])
def test_an_unreadable_record_is_unverifiable(
    db: Database,
    make_config,  # noqa: ANN001
    version: int,
) -> None:
    config = make_config(manifests=[_agent_files({".config/a": {"text": "a\n"}})])
    _seed(db)
    db.instance_state.replace_applied_slices(
        "agent", "dev", "fixture", {AppliedStateKey.FILES: VersionedPayload(version, {"invalid": True})}
    )

    state = _agent_state(db, config)

    assert _comparison(state, "files").state == "unverifiable"
    assert next(fact for fact in state.lifecycle_evidence if fact.key == "files").status == "unavailable"
    expected = (
        InstanceStateIssueCode.APPLIED_RECORD_MALFORMED
        if version == 1
        else InstanceStateIssueCode.APPLIED_RECORD_UNSUPPORTED
    )
    assert [(issue.code, issue.record_key) for issue in state.issues] == [(expected, "files")]


def test_a_workspace_whose_base_template_is_gone_is_unverifiable_by_strict_selection(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    from agentworks.workspaces.manager import workspace_description

    _seed(db, workspace_template="gone")
    overlay = parse_instance_spec("workspace", '{"files":{"notes.md":{"text":"n\\n"}}}')
    db.instance_state.put_desired_overlay("workspace", "work", overlay.payload)
    write_files(
        db,
        "workspace",
        "work",
        "workspace",
        {"base.md": RecordedFile(0o660, ("workspace-template", "gone"), PlaintextContent(_sha256("b\n")))},
        operation="workspace-create",
    )

    state = workspace_description(db, make_config(), "work").instance_state

    assert _comparison(state, "files").state == "unverifiable"
    assert (InstanceStateIssueCode.CURRENT_DECLARATION_UNRESOLVED, "workspace") in [
        (issue.code, issue.slot) for issue in state.issues
    ]


def test_vm_and_admin_files_compare_as_separate_components(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    from agentworks.instance_description import load_instance_description_registry
    from agentworks.vms.manager.inspect import _vm_instance_state

    config = make_config(
        manifests=[
            ManifestDoc("vm-template", "default", {"files": {"/etc/team.conf": {"text": "vm\n"}}}),
            ManifestDoc("admin-template", "default", {"files": {".config/admin": {"text": "admin\n"}}}),
        ]
    )
    _seed(db)
    write_files(
        db,
        "vm",
        "box",
        "vm",
        {"/etc/team.conf": RecordedFile(0o644, ("vm-template", "default"), PlaintextContent(_sha256("vm\n")))},
        operation="vm-create",
    )

    registry = load_instance_description_registry(db, config, "vm", "box")
    state, _ = _vm_instance_state(registry, db.get_vm("box"), db.instance_state.inspect_owner_state("vm", "box"))  # type: ignore[arg-type]

    assert _comparison(state, "vm-files").state == "match"
    admin = _comparison(state, "admin-files")
    assert (admin.state, [item.field for item in admin.differences]) == ("drift", [".config/admin"])
    assert admin.remedy == files_remedy("vm", "box")


def test_describe_never_prints_a_text_value(
    db: Database,
    make_config,  # noqa: ANN001
    captured_output: CapturedOutput,
) -> None:
    config = make_config(manifests=[_agent_files({".config/template": {"text": f"{TEXT_SENTINEL}-template"}})])
    _seed(db)
    overlay = parse_instance_spec(
        "agent", json.dumps({"files": {".config/instance": {"text": f"{TEXT_SENTINEL}-spec", "mode": "0640"}}})
    )
    db.instance_state.put_desired_overlay("agent", "dev", overlay.payload)

    state = _agent_state(db, config)
    render_instance_state(state)

    assert TEXT_SENTINEL not in json.dumps(instance_state_data(state))
    assert TEXT_SENTINEL not in _shown(captured_output)
    current = state.declarations[0].current
    assert current.status == "resolved"
    assert current.spec["files"][".config/instance"] == {  # type: ignore[index,call-overload]
        "text": {"kind": "plaintext", "sha256": _sha256(f"{TEXT_SENTINEL}-spec")},
        "mode": "0640",
    }


def test_vm_describe_never_prints_a_vm_or_admin_text_value(
    db: Database,
    make_config,  # noqa: ANN001
) -> None:
    from agentworks.instance_description import load_instance_description_registry
    from agentworks.instance_specs import parse_vm_instance_specs
    from agentworks.vms.manager.inspect import _vm_instance_state

    config = make_config(
        manifests=[ManifestDoc("vm-template", "default", {"files": {"/etc/a": {"text": TEXT_SENTINEL}}})]
    )
    _seed(db)
    overlays = parse_vm_instance_specs(
        json.dumps({"files": {"/etc/b": {"text": f"{TEXT_SENTINEL}-vm"}}}),
        json.dumps({"files": {".config/c": {"text": f"{TEXT_SENTINEL}-admin"}}}),
    )
    assert overlays is not None
    db.instance_state.put_desired_overlay("vm", "box", overlays.payload)

    registry = load_instance_description_registry(db, config, "vm", "box")
    state, _ = _vm_instance_state(registry, db.get_vm("box"), db.instance_state.inspect_owner_state("vm", "box"))  # type: ignore[arg-type]

    assert [slot.instance_spec.status for slot in state.declarations] == ["present", "present"]
    assert TEXT_SENTINEL not in json.dumps(instance_state_data(state))


def test_resource_show_and_its_raw_declaration_never_print_a_text_value(
    tmp_path,  # noqa: ANN001
    captured_output: CapturedOutput,
) -> None:
    from agentworks.bootstrap import build_registry
    from agentworks.capabilities.secret_backend import TtyInteractionAccess
    from agentworks.config import load_config
    from agentworks.resources.access import ResourceIdentity
    from agentworks.resources.show import render_resource_show, resource_show_data, show_resource
    from tests.conftest import write_cfg

    config = load_config(
        write_cfg(
            tmp_path,
            ManifestDoc("vm-template", "team", {"files": {"/etc/team.conf": {"text": TEXT_SENTINEL, "mode": "0640"}}}),
        ),
        warn_issues=False,
    )
    registry = build_registry(config, probe_host_readiness=False)

    shown = show_resource(
        config, registry, ResourceIdentity("vm-template", "team"), tty_access=TtyInteractionAccess.UNAVAILABLE
    )
    render_resource_show(shown)

    assert shown.declaration is not None and shown.resolution is not None
    assert TEXT_SENTINEL not in json.dumps(resource_show_data(shown))
    assert TEXT_SENTINEL not in _shown(captured_output)
    projected = {"text": {"kind": "plaintext", "sha256": _sha256(TEXT_SENTINEL)}, "mode": "0640"}
    assert shown.declaration["spec"]["files"]["/etc/team.conf"] == projected  # type: ignore[index,call-overload]
    assert shown.resolution.spec["files"]["/etc/team.conf"] == projected  # type: ignore[index,call-overload]
