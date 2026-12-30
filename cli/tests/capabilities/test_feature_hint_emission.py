"""Emitted hints: how they join an owner's captured artifacts, who receives them, and when they leave."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast
from unittest.mock import MagicMock, Mock

import pytest

from agentworks.agents.realize import realize_agent
from agentworks.agents.templates import ResolvedAgentTemplate
from agentworks.artifacts.declarations import ArtifactDefinitions, ArtifactsConfig, HintArtifactSpec
from agentworks.artifacts.inspection import inspect_artifacts
from agentworks.artifacts.model import ArtifactGroup, ArtifactOwner
from agentworks.artifacts.routing import session_artifacts
from agentworks.artifacts.state import capture_owner, read_captures
from agentworks.env.applied import ScopeTable
from agentworks.errors import StateError
from agentworks.feature_setup.hints import capture_with_emitted_hints, without_withdrawn_hints
from agentworks.feature_setup.model import FeatureRecord
from agentworks.feature_setup.state import read_feature_setup
from agentworks.harness_setup.state import read_native_setup
from agentworks.owner_setup.lifecycle import (
    apply_agent_setup,
    prepare_agent_setup,
    prepare_workspace_setup,
    withdraw_outdated_emissions,
)
from agentworks.owner_setup.outcomes import SetupFailure
from agentworks.workspaces.realize import realize_workspace
from agentworks.workspaces.templates import ResolvedTemplate
from tests.capabilities.test_feature_setup_lifecycle import _SHELL, _features, harness_calls, parent, registry
from tests.capabilities.test_native_setup_lifecycle import native, vm
from tests.declared_files._apply_support import no_files
from tests.env_support import prepare_agent, prepare_workspace
from tests.feature_fixtures import doubles
from tests.nested_locks_support import holding_vm

__all__ = ["doubles", "harness_calls", "native", "parent", "registry", "vm"]

pytestmark = pytest.mark.usefixtures("vm_access_recorder", "doubles")

_DECLARED = ArtifactsConfig(declare=ArtifactDefinitions(hints={"shared": HintArtifactSpec(text="declared text")}))


def _record(feature: str, **hints: str) -> tuple[str, dict[str, str]]:
    """One feature and the hints it emitted, as an owner's records or a session's launch supply them."""
    return (feature, hints)


# -- Joining a capture --------------------------------------------------------


def test_an_emitted_hint_joins_the_capture_with_its_feature_as_producer(registry) -> None:
    declared = capture_owner(registry, "agent", "worker", "agent", _DECLARED)
    extended = capture_with_emitted_hints(declared, (_record("double", note="emitted text\n"),))
    assert set(extended.inputs.hints) == {"shared", "note"}
    note = extended.inputs.hints["note"]
    assert note.origin.producer == "feature/double" and note.origin.owner == declared.inputs.owner
    assert note.content.text == "emitted text\n"
    # The fingerprint still describes what the operator declared, and the declared entry is untouched.
    assert extended.declaration == declared.declaration
    assert extended.inputs.hints["shared"] is declared.inputs.hints["shared"]
    assert capture_with_emitted_hints(declared, (_record("double"),)) is declared


def test_a_declared_hint_beats_an_emitted_one_and_a_later_feature_beats_an_earlier(registry, captured_output) -> None:
    declared = capture_owner(registry, "agent", "worker", "agent", _DECLARED)
    records = (
        _record("double", shared="from double", note="first", same="text"),
        _record("second", note="second", same="text"),
    )
    extended = capture_with_emitted_hints(declared, records)
    # One warning: for the hint a feature lost to another feature's different text. The operator's
    # own override and two features that agree are not news.
    assert len(captured_output.warnings) == 1

    shared = extended.inputs.hints["shared"]
    assert shared.content.text == "declared text" and shared.origin.producer == "core"
    assert [item.origin.producer for item in shared.replacements] == ["feature/double"]
    # What was replaced is labeled by who produced it, not as something the operator declared.
    assert "feature/double" in shared.replacements[0].origin.declaration_label
    note = extended.inputs.hints["note"]
    assert note.content.text == "second" and note.origin.producer == "feature/second"
    assert [item.origin.producer for item in note.replacements] == ["feature/double"]
    # Who produced an entry is not part of what it is: the same text from another feature is the same input.
    again = capture_with_emitted_hints(declared, (_record("second", note="second"),))
    assert again.inputs.hints["note"].identity == note.identity


def test_a_capture_the_codec_refuses_fails_naming_the_owner(registry) -> None:
    declared = capture_owner(registry, "vm", "box", "admin", ArtifactsConfig())
    # A record as only a damaged store could hold it: acceptance normalizes line endings.
    stored = _record("double", note="a\r\nb")
    with pytest.raises(StateError) as refused:
        capture_with_emitted_hints(declared, (stored,))
    assert (refused.value.entity_kind, refused.value.entity_name) == ("vm", "box")
    # The admin component's well-formed hint joins the VM's admin capture like any other owner's.
    joined = capture_with_emitted_hints(declared, (_record("double", note="ok"),))
    assert joined.inputs.hints["note"].origin.owner == declared.inputs.owner


def test_a_captured_hint_counts_only_with_the_text_its_features_record_emits(registry) -> None:
    """A feature that succeeds before the operation stops has a new text in its record and the old one captured."""
    declared = capture_owner(registry, "agent", "worker", "agent", _DECLARED)
    captured = capture_with_emitted_hints(declared, (_record("double", note="old", same="text"),))
    record = FeatureRecord(
        component="agent", feature="double", config={}, complete=True, emitted_hints={"note": "new", "same": "text"}
    )
    assert set(without_withdrawn_hints(captured, (record,)).inputs.hints) == {"shared", "same"}


def test_a_hint_emitted_on_workspace_create_commits_with_the_workspace_row(db, registry, vm, native, parent):
    template = ResolvedTemplate("default", features=_features(double={"emit_hints": {"note": "emitted"}}))
    failures: list[SetupFailure] = []
    with holding_vm(db, vm.name, new_workspace="project") as held:
        plan = prepare_workspace(db, registry, vm=vm, name="project", template=template, root="/work/project")
        realize_workspace(
            db,
            MagicMock(paths=MagicMock(vm_workspaces="/srv/workspaces")),
            registry,
            setup_failures=failures,
            name="project",
            vm=vm,
            template=ResolvedTemplate("default"),
            setup_plan=plan,
            setup_values={"vm-secret": "vm-private"},
            declared_files=no_files("workspace"),
            env=ScopeTable({}),
            held=held,
        )
    assert failures == [] and db.get_workspace("project") is not None
    capture = read_captures(db, "workspace", "project")["workspace"]
    assert {name: item.origin.producer for name, item in capture.inputs.hints.items()} == {"note": "feature/double"}


# -- Through an agent's owning operations -------------------------------------


def _create(db: Any, registry: Any, vm: Any, template: ResolvedAgentTemplate) -> list[SetupFailure]:
    failures: list[SetupFailure] = []
    with holding_vm(db, vm.name) as held:
        plan = prepare_agent(db, registry, vm=vm, name="agent", template=template)
        realize_agent(
            db,
            MagicMock(),
            registry,
            setup_failures=failures,
            name="agent",
            vm=vm,
            template=ResolvedAgentTemplate("default"),
            credential_requests=(),
            setup_plan=plan,
            setup_values={"vm-secret": "vm-private"},
            declared_files=no_files("agent"),
            env=ScopeTable({}),
            held=held,
        )
    return failures


def _reinit(db: Any, registry: Any, vm: Any, template: ResolvedAgentTemplate) -> list[SetupFailure]:
    failures: list[SetupFailure] = []
    plan = prepare_agent(db, registry, vm=vm, name="agent", template=template)
    assert plan is not None
    with holding_vm(db, vm.name) as held:
        apply_agent_setup(
            db,
            MagicMock(),
            registry,
            plan=plan,
            vm=vm,
            username="agt-agent",
            values={"vm-secret": "vm-private"},
            logger=Mock(redactions=()),
            held=held,
            operation="agent-reinit",
            failures=failures,
        )
    return failures


def _captured_hints(db: Any) -> dict[str, str]:
    """Each hint in the agent's persisted capture, with its producer."""
    capture = read_captures(db, "agent", "agent").get("agent")
    return {} if capture is None else {name: item.origin.producer for name, item in capture.inputs.hints.items()}


def test_a_hint_emitted_on_agent_create_is_persisted_and_handed_to_the_users_integration(
    db, registry, vm, native, parent, harness_calls
):
    template = ResolvedAgentTemplate(
        "default",
        features=_features(double={"emit_hints": {"note": "emitted", "shared": "emitted"}}),
        harness_integrations=_SHELL,
        artifacts=_DECLARED,
    )
    assert _create(db, registry, vm, template) == []

    # The capture committed with the agent's row is the one setup used, emitted hints included.
    assert _captured_hints(db) == {"shared": "core", "note": "feature/double"}
    capture = read_captures(db, "agent", "agent")["agent"]
    (harness,) = harness_calls
    received = harness.artifacts.local
    assert received is not None and set(received.hints) == {"shared", "note"}
    # The integration's record names inputs the persisted capture holds.
    (record,) = read_native_setup(db, "agent", "agent").records
    assert record.artifact_inputs is not None
    assert set(record.artifact_inputs) <= {item.identity for item in capture.inputs.items()}
    assert capture.inputs.hints["note"].identity in record.artifact_inputs


def test_an_agent_with_only_a_feature_routes_its_hint_to_a_session_and_inspection_names_the_feature(
    db, registry, vm, native, parent, monkeypatch
):
    template = ResolvedAgentTemplate("default", features=_features(double={"emit_hints": {"note": "emitted"}}))
    assert _create(db, registry, vm, template) == []
    assert _captured_hints(db) == {"note": "feature/double"}

    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES ('project', ?, '/w', 'ws')",
        (vm.name,),
    )
    db._conn.commit()
    monkeypatch.setattr("agentworks.agents.templates.resolve_live_template", lambda *a: template)
    monkeypatch.setattr("agentworks.workspaces.templates.resolve_live_template", lambda *a: ResolvedTemplate("default"))
    workspace = db.get_workspace("project")
    routed = session_artifacts(
        db, registry, vm, workspace, "agent", "shell", ArtifactGroup(ArtifactOwner("session", "session", "s1"))
    )
    assert [(item.content.name, item.origin.producer) for item in routed.inputs.items()] == [("note", "feature/double")]

    (owner,) = (
        item for item in inspect_artifacts(db, registry, agent_name="agent").owners if item.resource_kind == "agent"
    )
    (artifact,) = owner.artifacts
    assert (artifact.entry, artifact.producer, artifact.declared) == ("note", "feature/double", False)
    assert owner.capture_status == "current"


def test_a_withdrawn_hint_is_not_routed_and_others_still_are(db, registry, vm, native, parent, monkeypatch):
    """A reinit that stops after withdrawing leaves the hint in the capture, and no session receives it."""
    template = ResolvedAgentTemplate(
        "default",
        features=_features(double={"emit_hints": {"note": "emitted"}}, second={"emit_hints": {"other": "kept"}}),
        artifacts=_DECLARED,
    )
    assert _create(db, registry, vm, template) == []
    db._conn.execute(
        "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES ('project', ?, '/w', 'ws')",
        (vm.name,),
    )
    db._conn.commit()
    monkeypatch.setattr("agentworks.workspaces.templates.resolve_live_template", lambda *a: ResolvedTemplate("default"))
    monkeypatch.setattr("agentworks.agents.templates.resolve_live_template", lambda *a: template)

    def routed() -> set[str]:
        result = session_artifacts(
            db,
            registry,
            vm,
            db.get_workspace("project"),
            "agent",
            "shell",
            ArtifactGroup(ArtifactOwner("session", "session", "s1")),
        )
        return {item.content.name for item in result.inputs.items()}

    assert routed() == {"shared", "note", "other"}
    template = replace(template, features=_features(second={"emit_hints": {"other": "kept"}}))
    plan = prepare_agent_setup(db, registry, vm=vm, name="agent", template=template)
    assert plan is not None
    withdraw_outdated_emissions(db, registry, (plan,), operation="agent-reinit")

    assert routed() == {"shared", "other"}
    # The capture keeps it, as the evidence that a file placed for it is this owner's to remove.
    assert set(_captured_hints(db)) == {"shared", "note", "other"}
    assert _reinit(db, registry, vm, template) == []
    assert routed() == set(_captured_hints(db)) == {"shared", "other"}


def test_a_hint_follows_its_features_record_through_failure_and_retirement(db, registry, vm, native, parent):
    db.insert_agent("agent", vm.name, "agt-agent")

    def template(**double: Any) -> ResolvedAgentTemplate:
        return ResolvedAgentTemplate("default", features=_features(double=double) if double else {})

    assert _reinit(db, registry, vm, template(emit_hints={"note": "first"})) == []
    assert _captured_hints(db) == {"note": "feature/double"}
    # A failed run keeps the hint the record holds, as it keeps the env.
    failures = _reinit(db, registry, vm, template(emit_hints={"other": "second"}, fail="refused"))
    assert [failure.entry for failure in failures] == ["double"]
    assert _captured_hints(db) == {"note": "feature/double"}
    # Dropping the activation removes the hint from the capture in the operation that retires it.
    assert _reinit(db, registry, vm, ResolvedAgentTemplate("default")) == []
    assert _captured_hints(db) == {}
    assert read_feature_setup(db, "agent", "agent").records == ()


def test_a_first_attempt_that_fails_leaves_no_hint(db, registry, vm, native, parent):
    db.insert_agent("agent", vm.name, "agt-agent")
    template = ResolvedAgentTemplate(
        "default", features=_features(double={"emit_hints": {"note": "never"}, "fail": "refused"})
    )
    assert len(_reinit(db, registry, vm, template)) == 1
    assert _captured_hints(db) == {}
    assert cast("Any", read_feature_setup(db, "agent", "agent").records[0]).emitted_hints == {}
