"""Mutation prefixes, retirement order, and destination ownership at dispatch."""

from dataclasses import replace
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agentworks.artifacts.model import ArtifactInputs
from agentworks.artifacts.publication import ROOT_FILE_DIRECTORIES
from agentworks.artifacts.routing import RoutingResult
from agentworks.capabilities.harness_integration import harness_integration_for
from agentworks.capabilities.harness_integration.setup import (
    SetupInvocation,
    UserSetupInvocation,
    VMSetupInvocation,
    WorkspaceSetupInvocation,
)
from agentworks.db import Database
from agentworks.errors import ExternalError, StateError
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.model import NativeClaim, NativeSetupState, SetupRecord
from agentworks.harness_setup.state import read_native_setup, write_native_setup
from agentworks.owner_setup.outcomes import Redactor, SetupFailure
from agentworks.plugins import Plugin, seated_plugin
from agentworks.schema import CapabilityConfig
from tests.nested_locks_support import holding_vm, run_setup_held
from tests.owner_setup_support import harness_plan
from tests.plugins._fixtures import ConformingHarnessIntegration
from tests.reachable_data_support import reachable_data
from tests.secret_target_support import authored_target
from tests.vm_access_support import Admin, RecordingVMAccess


@pytest.fixture
def facet_case(db, monkeypatch, component):
    vm = db.insert_vm("vm", site="local", hostname="vm")
    inputs = SetupInputs(
        kind="vm" if component in {"vm", "admin"} else component,
        name="owner",
        component=component,
        activations={},
        target=authored_target(vm={}),
    )
    common = dict(
        vm=vm,
        access=(recorded := RecordingVMAccess([], Admin())),
        files=recorded.files(),
        prior=None,
        checkpoint=Mock(),
    )
    invocation: SetupInvocation
    if component == "vm":
        invocation = VMSetupInvocation(**common)
    elif component == "workspace":
        invocation = WorkspaceSetupInvocation(
            **common, workspace_name="owner", root="/work/owner", linux_group="workspace"
        )
    else:
        invocation = UserSetupInvocation(**common, username=component, home=f"/home/{component}")
    monkeypatch.setattr("agentworks.harness_setup.dispatch.destination_id", lambda *args, **kwargs: "a" * 64)
    monkeypatch.setattr(
        "agentworks.harness_setup.dispatch.ensure_harness_integration_enabled", lambda registry, name: None
    )
    monkeypatch.setattr("agentworks.artifacts.routing.setup_artifacts", lambda *args: RoutingResult(ArtifactInputs()))
    return inputs, invocation


@pytest.mark.parametrize("component", ["vm", "admin", "agent", "workspace"])
@pytest.mark.parametrize("buffered", [False, True])
def test_unimplemented_activation_fails_without_successful_record(db, facet_case, buffered, monkeypatch):
    class Unsupported(ConformingHarnessIntegration):
        name = "unsupported"
        description = "Session-only test integration"

    integration = "unsupported"
    monkeypatch.setattr("agentworks.harness_setup.dispatch.harness_integration_for", lambda name: Unsupported)
    inputs, invocation = facet_case
    inputs = replace(inputs, activations={integration: CapabilityConfig.model_validate({})})
    monkeypatch.setattr(SetupInputs, "declaration", lambda *args: {})
    failures: list[SetupFailure] = []
    with pytest.raises(StateError) as caught:
        run_setup_held(db, Mock(), inputs, invocation, failures=failures, operation="fixture-setup", buffered=buffered)
    assert caught.value.entity_kind == inputs.kind and caught.value.entity_name == inputs.name
    assert failures == []
    assert read_native_setup(db, inputs.kind, inputs.name).records == ()
    assert cast(RecordingVMAccess, invocation.access).requests() == []


@pytest.mark.parametrize("component", ["vm", "admin", "agent", "workspace"])
def test_inactive_integrations_remain_absent(db, facet_case, monkeypatch):
    inputs, invocation = facet_case
    monkeypatch.setattr(
        "agentworks.harness_setup.dispatch.destination_id", lambda *a, **k: pytest.fail("no active setup")
    )
    state = run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="fixture-setup")
    assert state.records == read_native_setup(db, inputs.kind, inputs.name).records == ()
    assert cast(RecordingVMAccess, invocation.access).requests() == []


@pytest.mark.parametrize("component", ["admin", "agent", "workspace"])
@pytest.mark.parametrize("integration", ["claude-code", "codex"])
def test_implemented_default_setup_completes_without_native_changes(db, facet_case, integration):
    inputs, invocation = facet_case
    inputs = replace(inputs, activations={integration: CapabilityConfig.model_validate({})})
    for _ in range(2):
        state = run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="fixture-setup")
        (record,) = state.records
        assert record.complete and record.claims == ()
        assert record == read_native_setup(db, inputs.kind, inputs.name).records[0]
    assert cast(RecordingVMAccess, invocation.access).requests() == []


@pytest.mark.parametrize("component", ["vm", "admin", "agent", "workspace"])
def test_retirement_removes_legacy_claim_free_unsupported_record(db, facet_case):
    inputs, invocation = facet_case
    previous = SetupRecord(
        component=inputs.component, integration="shell", destination_id="a" * 64, declaration={}, complete=True
    )
    write_native_setup(db, inputs.kind, inputs.name, NativeSetupState(records=(previous,)), operation="fixture-setup")
    state = run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="fixture-setup")
    assert state.records == read_native_setup(db, inputs.kind, inputs.name).records == ()
    assert cast(RecordingVMAccess, invocation.access).requests() == []


@pytest.fixture
def setup_case(tmp_path, monkeypatch):
    monkeypatch.setattr("agentworks.artifacts.routing.setup_artifacts", lambda *args: RoutingResult(ArtifactInputs()))
    events = []
    failures: set[str] = set()

    class First(ConformingHarnessIntegration):
        name = "first"
        description = "Native dispatch fixture"

        def user_init(self, invocation):
            events.append((self.name, self.retiring))
            claims = () if self.retiring else (NativeClaim(role="plugin", identifier=self.name, destination="home"),)
            invocation.checkpoint(claims)
            if self.name in failures:
                raise ExternalError("injected interruption")
            from agentworks.artifacts.application import ArtifactApplication

            return ArtifactApplication()

    class Second(First):
        name = "second"
        description = "Second dispatch fixture"

    db = Database(tmp_path / "state.db")
    vm = db.insert_vm("vm", site="local", hostname="vm")
    inputs = SetupInputs(
        kind="agent",
        name="agent",
        component="agent",
        activations={"first": CapabilityConfig.model_validate({}), "second": CapabilityConfig.model_validate({})},
        target=authored_target(vm={}, agent={}),
    )
    invocation = UserSetupInvocation(
        vm=vm,
        access=(recorded := RecordingVMAccess([], Admin())),
        files=recorded.files(),
        prior=None,
        checkpoint=lambda claims: None,
        username="user",
        home="/home/user",
    )
    monkeypatch.setattr("agentworks.harness_setup.dispatch.destination_id", lambda *args, **kwargs: "a" * 64)
    monkeypatch.setattr(
        "agentworks.harness_setup.dispatch.ensure_harness_integration_enabled", lambda registry, name: None
    )
    with seated_plugin(Plugin(name="dispatch-fixture", capabilities={"harness-integration": (First, Second)})):
        yield db, inputs, invocation, events, failures
    db.close()


def test_failure_checkpoints_prefix_and_retry_completes(setup_case):
    db, inputs, invocation, events, failures = setup_case
    failures.add("first")
    observed: list[SetupFailure] = []
    run_setup_held(db, Mock(), inputs, invocation, failures=observed, operation="agent-reinit")
    assert [failure.entry for failure in observed] == ["first"]
    state = read_native_setup(db, "agent", "agent")
    assert [record.integration for record in state.records] == ["first", "second"]
    assert state.records[1].complete
    assert not state.records[0].complete
    assert state.records[0].claims[0].identifier == "first"
    assert events == [("first", False), ("second", False)]
    failures.clear()
    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    assert all(record.complete for record in read_native_setup(db, "agent", "agent").records)


def test_an_integration_s_invocation_holds_no_secret_outside_its_declared_ones_and_its_owner_s_environment(
    setup_case, monkeypatch
):
    """The operation's other secrets are redacted for the integration without being handed to it.

    ``environment`` is the owner's composed environment, which carries any secret it references by
    design, so its value is reachable; every other value the operation resolved or logged is not.
    """
    db, inputs, invocation, _, _ = setup_case
    declared, undeclared, logged, environment = (
        f"{label}-{uuid4().hex}" for label in ("declared", "undeclared", "logged", "environment")
    )
    invocation = replace(
        invocation,
        environment={"OWNER_VALUE": environment},
        secrets={"declared": declared, "other": undeclared},
        redactor=Redactor((logged,)),
    )
    first = harness_integration_for("first")
    monkeypatch.setattr(first, "config_secret_refs", lambda self: (SimpleNamespace(name="declared"),))
    received: list[SetupInvocation] = []
    original = first.user_init

    def initialize(self, call):
        received.append(call)
        return original(self, call)

    monkeypatch.setattr(first, "user_init", initialize)

    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")

    assert received
    for call in received:
        assert call.secrets == {"declared": declared}
        assert call.environment == {"OWNER_VALUE": environment}
        exposed = list(reachable_data(call))
        assert declared in exposed and environment in exposed
        assert not any(hidden in text for text in exposed for hidden in (undeclared, logged))
        sanitized = call.redactor.sanitize(f"{declared} {undeclared} {logged}")
        assert not any(value in sanitized for value in (declared, undeclared, logged))


@pytest.mark.parametrize("render", [repr, str])
def test_a_redactor_s_text_form_shows_none_of_its_values(render):
    held, added = f"held-{uuid4().hex}", f"added-{uuid4().hex}"
    text = render(Redactor((held,)).including((added,)))
    assert held not in text and added not in text


def test_retirement_follows_desired_order_and_preserves_other_records(setup_case):
    db, inputs, invocation, events, _ = setup_case
    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    events.clear()
    run_setup_held(
        db,
        Mock(),
        replace(inputs, activations={"second": CapabilityConfig.model_validate({})}),
        invocation,
        failures=[],
        operation="agent-reinit",
    )
    assert events == [("second", False), ("first", True)]
    assert [record.integration for record in read_native_setup(db, "agent", "agent").records] == ["second"]


def test_checkpoint_failure_stops_before_next_integration(setup_case, monkeypatch):
    db, inputs, invocation, events, _ = setup_case
    from agentworks.harness_setup.state import write_native_setup

    original = write_native_setup
    writes = 0

    def fail_second(*args, **kwargs):
        nonlocal writes
        writes += 1
        if writes == 2:
            raise OSError("fixture persistence failure")
        return original(*args, **kwargs)

    monkeypatch.setattr("agentworks.harness_setup.dispatch.write_native_setup", fail_second)
    with pytest.raises(OSError):
        run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    assert events == [("first", False)]
    assert not read_native_setup(db, "agent", "agent").records[0].complete


def test_buffered_creation_does_not_publish_ownerless_applied_state(setup_case):
    db, inputs, invocation, _, _ = setup_case
    state = run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-create", buffered=True)
    assert len(state.records) == 2
    assert read_native_setup(db, "agent", "agent").records == ()


@pytest.mark.parametrize("destination", ["a" * 64, "b" * 64], ids=["unchanged", "changed"])
def test_setup_scopes_prior_artifact_files_to_the_current_destination(setup_case, monkeypatch, destination):
    from agentworks.artifacts.application import ArtifactPublication, OwnedArtifactFile

    db, inputs, invocation, _, _ = setup_case
    inputs = replace(inputs, activations={"first": inputs.activations["first"]})
    old_file = OwnedArtifactFile(path="/home/user/.native/agents/review.md", sha256="c" * 64, origins=("d" * 64,))
    claim = NativeClaim(role="plugin", identifier="first", destination="home", source="legacy-source")
    previous = SetupRecord(
        component="agent",
        integration="first",
        destination_id="a" * 64,
        declaration={"legacy": True},
        complete=True,
        claims=(claim,),
        artifact_files=(old_file,),
    )
    write_native_setup(db, inputs.kind, inputs.name, NativeSetupState(records=(previous,)), operation="fixture")

    first = harness_integration_for("first")
    initialize = Mock(side_effect=first.user_init)
    monkeypatch.setattr(first, "user_init", lambda self, call: initialize(self, call))
    monkeypatch.setattr("agentworks.harness_setup.dispatch.publish_artifacts", lambda *a, **k: ArtifactPublication())
    monkeypatch.setattr(SetupInputs, "declaration", lambda *args: {"updated": True})
    monkeypatch.setattr("agentworks.harness_setup.dispatch.destination_id", lambda *args, **kwargs: destination)
    failures: list[SetupFailure] = []
    state = run_setup_held(db, Mock(), inputs, invocation, failures=failures, operation="agent-reinit")

    assert not failures and state == read_native_setup(db, inputs.kind, inputs.name)
    (record,) = state.records
    assert record.complete and record.destination_id == destination and record.declaration == {"updated": True}
    prior = initialize.call_args.args[1].prior
    assert prior is not None and prior.complete and prior.destination_id == previous.destination_id
    assert prior.claims == (claim,) and prior.declaration == {"legacy": True}
    assert prior.artifact_files == ((old_file,) if destination == previous.destination_id else ())


def test_applied_state_omits_env_values_but_detects_declaration_changes(setup_case):
    from agentworks.env.entry import EnvEntry

    db, inputs, invocation, _, _ = setup_case
    inputs = replace(
        inputs,
        target=authored_target(
            vm={}, agent={"LITERAL": EnvEntry("private-literal"), "TOKEN": EnvEntry({"secret": "token-name"})}
        ),
    )
    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    record = read_native_setup(db, "agent", "agent").records[0]
    encoded = record.model_dump_json()
    assert "private-literal" not in encoded
    assert "token-name" in encoded
    changed = replace(
        inputs,
        target=authored_target(
            vm={}, agent={"LITERAL": EnvEntry("changed-literal"), "TOKEN": EnvEntry({"secret": "token-name"})}
        ),
    )
    assert changed.declaration("first", inputs.activations["first"]) != record.declaration


@pytest.mark.parametrize("component", ["vm", "admin", "agent", "workspace"])
@pytest.mark.parametrize("capture", ["absent", "empty", "nonempty"])
def test_inactive_capture_notice_requires_local_artifacts(db, facet_case, monkeypatch, capture):
    from agentworks.artifacts.model import (
        ArtifactContent,
        ArtifactInput,
        ArtifactOrigin,
        ArtifactProvenance,
        ArtifactType,
    )
    from agentworks.artifacts.state import CapturedArtifacts
    from tests.artifacts._fixtures import group

    inputs, invocation = facet_case
    item = ArtifactInput(
        ArtifactContent(ArtifactType.HINT, "fixture", text="fixture"),
        ArtifactProvenance(),
        ArtifactOrigin(inputs.component, inputs.kind, inputs.name, entry="fixture"),
    )
    snapshot = (
        None
        if capture == "absent"
        else CapturedArtifacts("a" * 64, group(item) if capture == "nonempty" else group(owner=item.origin.owner))
    )
    inputs = replace(inputs, artifact_snapshot=snapshot)
    warning = Mock()
    monkeypatch.setattr("agentworks.harness_setup.dispatch.output.warn", warning)
    state = run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="fixture-setup", buffered=True)
    assert warning.call_count == (1 if capture == "nonempty" else 0)
    assert state.records == ()
    assert cast(RecordingVMAccess, invocation.access).requests() == []


@pytest.mark.parametrize("component", ["vm"])
@pytest.mark.parametrize("outcome", ["deferred", "handled", "hook-failure", "publication-failure", "pending-cleanup"])
def test_deferral_notice_follows_successful_application(db, facet_case, monkeypatch, outcome):
    from agentworks.artifacts.application import (
        ArtifactApplication,
        ArtifactDeferral,
        ArtifactPublication,
        OwnedArtifactFile,
    )
    from agentworks.artifacts.model import (
        ArtifactContent,
        ArtifactInput,
        ArtifactOrigin,
        ArtifactProvenance,
        ArtifactType,
    )
    from tests.artifacts._fixtures import received

    inputs, invocation = facet_case
    artifacts = tuple(
        ArtifactInput(
            ArtifactContent(ArtifactType.HINT, name, text=name),
            ArtifactProvenance(),
            ArtifactOrigin("vm", "vm", "owner", entry=name),
        )
        for name in ("one", "two", "three", "four")
    )
    application = ArtifactApplication(
        deferred=()
        if outcome == "handled"
        else tuple(
            ArtifactDeferral(input_id=item.identity, destination=destination, reason="fixture")
            for item, destination in zip(artifacts, ("user", "workspace", "session", "user"), strict=True)
        )
    )

    class Deferring(ConformingHarnessIntegration):
        name = "deferring"
        description = "Artifact deferral fixture"

        def vm_init(self, invocation):
            if outcome == "hook-failure":
                raise ExternalError("fixture hook failure")
            return application

    monkeypatch.setattr("agentworks.harness_setup.dispatch.harness_integration_for", lambda name: Deferring)
    monkeypatch.setattr(
        "agentworks.artifacts.routing.setup_artifacts", lambda *args: RoutingResult(received(*artifacts))
    )
    monkeypatch.setattr(SetupInputs, "declaration", lambda *args: {})
    inputs = replace(inputs, activations={"deferring": CapabilityConfig.model_validate({})})
    warning = Mock()
    monkeypatch.setattr("agentworks.harness_setup.dispatch.output.warn", warning)
    if outcome == "publication-failure":
        monkeypatch.setattr(
            "agentworks.harness_setup.dispatch.publish_artifacts",
            Mock(side_effect=ExternalError("fixture publication")),
        )
    elif outcome == "pending-cleanup":
        leftover = OwnedArtifactFile(path="/home/fixture/old", sha256="a" * 64, origins=(artifacts[0].origin_identity,))
        monkeypatch.setattr(
            "agentworks.harness_setup.dispatch.publish_artifacts",
            lambda *a, **k: ArtifactPublication(files=(leftover,)),
        )
    if outcome in ("hook-failure", "publication-failure"):
        failures: list[SetupFailure] = []
        state = run_setup_held(
            db, Mock(), inputs, invocation, failures=failures, operation="fixture-setup", buffered=True
        )
        assert len(failures) == 1 and not state.records[0].complete
    else:
        state = run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="fixture-setup", buffered=True)
        assert state.records[0].complete == (outcome != "pending-cleanup")
    assert warning.call_count == (
        len({item.destination for item in application.deferred}) if outcome == "deferred" else 0
    )


@pytest.mark.parametrize("component", ["vm"])
def test_vm_publication_uses_root_and_records_skips_without_rerouting(db, facet_case, monkeypatch):
    from agentworks.artifacts.application import ArtifactApplication, ArtifactFile, ArtifactPublication, ArtifactSkip
    from agentworks.artifacts.model import (
        ArtifactContent,
        ArtifactInput,
        ArtifactOrigin,
        ArtifactProvenance,
        ArtifactType,
    )
    from agentworks.harness_setup.state import read_native_setup
    from tests.artifacts._fixtures import received

    inputs, invocation = facet_case
    item = ArtifactInput(
        ArtifactContent(ArtifactType.RULE, "policy", text="rule"),
        ArtifactProvenance(),
        ArtifactOrigin("vm", "vm", "owner", entry="policy"),
    )
    desired = ArtifactFile("/etc/codex/AGENTS.md", b"rule", (item.origin_identity,), generated_section=True)
    skip = ArtifactSkip(path=desired.path, origins=desired.origins, reason="partial section")

    class Applying(ConformingHarnessIntegration):
        name = "applying"
        description = "Machine artifact fixture"

        def vm_init(self, invocation):
            return ArtifactApplication(files=(desired,))

    publish = Mock(return_value=ArtifactPublication(skipped=(skip,)))
    monkeypatch.setattr("agentworks.harness_setup.dispatch.harness_integration_for", lambda name: Applying)
    monkeypatch.setattr("agentworks.harness_setup.dispatch.publish_artifacts", publish)
    monkeypatch.setattr("agentworks.artifacts.routing.setup_artifacts", lambda *args: RoutingResult(received(item)))
    monkeypatch.setattr(SetupInputs, "declaration", lambda *args: {})
    inputs = replace(inputs, activations={"applying": CapabilityConfig.model_validate({})})
    state = run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="fixture-setup")
    assert publish.call_args.kwargs["roots"] == ROOT_FILE_DIRECTORIES
    assert publish.call_args.kwargs["root"] is True
    record = state.records[0]
    assert not record.complete and not record.pending_cleanup
    assert not record.artifact_files and not record.deferred
    assert record.skipped == (skip,)
    assert read_native_setup(db, inputs.kind, inputs.name).records[0].skipped == (skip,)


@pytest.mark.parametrize("component", ["agent"])
@pytest.mark.parametrize("activated", [False, True])
def test_malformed_obsolete_section_only_blocks_removal_of_entire_activation(db, facet_case, monkeypatch, activated):
    from agentworks.artifacts.application import (
        ArtifactApplication,
        ArtifactPublication,
        ArtifactSkip,
        OwnedArtifactFile,
    )

    inputs, invocation = facet_case
    old = OwnedArtifactFile(
        path="/home/agent/AGENTS.md",
        sha256="a" * 64,
        origins=("b" * 64,),
        generated_section=True,
    )
    skipped = ArtifactSkip(path=old.path, origins=old.origins, reason="partial section")
    previous = SetupRecord(
        component=inputs.component,
        integration="fixture",
        destination_id="a" * 64,
        declaration={},
        complete=True,
        artifact_files=(old,),
        artifact_inputs=(),
    )
    write_native_setup(db, inputs.kind, inputs.name, NativeSetupState(records=(previous,)), operation="fixture")

    class SectionOwner(ConformingHarnessIntegration):
        name = "fixture"
        description = "Section cleanup fixture"

        def user_init(self, invocation):
            return ArtifactApplication()

    monkeypatch.setattr("agentworks.harness_setup.dispatch.harness_integration_for", lambda name: SectionOwner)
    monkeypatch.setattr(SetupInputs, "declaration", lambda *args: {})
    monkeypatch.setattr(
        "agentworks.harness_setup.dispatch.publish_artifacts",
        lambda *args, **kwargs: ArtifactPublication(files=(old,), skipped=(skipped,)),
    )
    inputs = replace(inputs, activations={"fixture": CapabilityConfig()} if activated else {})
    record = run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="fixture").records[0]
    assert record.artifact_files == (old,) and record.skipped == (skipped,)
    assert not record.complete and record.pending_cleanup != activated


def test_partial_native_setup_preserves_incomplete_evidence_and_continues_publication(setup_case, monkeypatch):
    from agentworks.artifacts.application import ArtifactPublication
    from agentworks.capabilities.harness_integration import harness_integration_for

    db, inputs, invocation, events, _ = setup_case
    first = harness_integration_for("first")
    original = first.user_init
    partial = True

    def initialize(self, call):
        application = original(self, call)
        if self.name == "first" and partial:
            call.report_incomplete("fixture native conflict")
        return application

    monkeypatch.setattr(first, "user_init", initialize)
    publish = Mock(return_value=ArtifactPublication())
    monkeypatch.setattr("agentworks.harness_setup.dispatch.publish_artifacts", publish)
    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    assert events == [("first", False), ("second", False)]
    assert publish.call_count == 2
    records = read_native_setup(db, "agent", "agent").records
    assert not records[0].complete and records[1].complete
    assert records[0].incomplete_reasons == ("fixture native conflict",)
    assert records[0].claims[0].identifier == "first"
    partial = False
    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    assert all(item.complete for item in read_native_setup(db, "agent", "agent").records)
    assert all(not item.incomplete_reasons for item in read_native_setup(db, "agent", "agent").records)


@pytest.mark.parametrize("interrupted", [False, True])
def test_callback_reasons_checkpoint_before_return_and_clear_at_next_attempt(setup_case, monkeypatch, interrupted):
    from uuid import uuid4

    from agentworks.capabilities.harness_integration import harness_integration_for

    db, inputs, invocation, events, _ = setup_case
    first = harness_integration_for("first")
    original = first.user_init
    reasons = tuple(f"plugin-{uuid4().hex}: association mismatch" for _ in range(2))
    attempt = 0

    def initialize(self, call):
        nonlocal attempt
        if self.name == "first":
            attempt += 1
            current = read_native_setup(db, "agent", "agent").records[0]
            assert not current.complete and current.incomplete_reasons == ()
            if attempt == 1:
                for reason in (*reasons, reasons[0]):
                    call.report_incomplete(reason)
                current = read_native_setup(db, "agent", "agent").records[0]
                assert not current.complete and current.incomplete_reasons == reasons
                if interrupted:
                    raise ExternalError("fixture interruption after diagnostics")
        return original(self, call)

    monkeypatch.setattr(first, "user_init", initialize)
    if interrupted:
        failures: list[SetupFailure] = []
        run_setup_held(db, Mock(), inputs, invocation, failures=failures, operation="agent-reinit")
        assert len(failures) == 1
        assert events == [("second", False)]
    else:
        run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
        assert events == [("first", False), ("second", False)]
    assert read_native_setup(db, "agent", "agent").records[0].incomplete_reasons[:2] == reasons
    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    records = read_native_setup(db, "agent", "agent").records
    assert all(record.complete and not record.incomplete_reasons for record in records)


@pytest.mark.parametrize("reason", [None, "", "  \n", 42])
def test_registered_plugin_cannot_checkpoint_invalid_incomplete_reasons(setup_case, monkeypatch, reason):
    from agentworks.capabilities.harness_integration import harness_integration_for

    db, inputs, invocation, events, _ = setup_case

    def initialize(self, call):
        call.report_incomplete(reason)
        pytest.fail("invalid callback returned")

    monkeypatch.setattr(harness_integration_for("first"), "user_init", initialize)
    failures: list[SetupFailure] = []
    run_setup_held(db, Mock(), inputs, invocation, failures=failures, operation="agent-reinit")
    assert len(failures) == 2
    assert events == []
    records = read_native_setup(db, "agent", "agent").records
    assert all(not record.complete and record.incomplete_reasons for record in records)


def test_retirement_keeps_callback_diagnostics_until_owning_retry_converges(setup_case, monkeypatch):
    from uuid import uuid4

    from agentworks.capabilities.harness_integration import harness_integration_for

    db, inputs, invocation, _, _ = setup_case
    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    first = harness_integration_for("first")
    original = first.user_init
    reason = f"plugin-{uuid4().hex}: retained association differs"
    partial = True
    retirement_calls = 0

    def initialize(self, call):
        nonlocal retirement_calls
        application = original(self, call)
        if self.name == "first":
            retirement_calls += 1
            assert self.retiring
            current = next(
                item for item in read_native_setup(db, "agent", "agent").records if item.integration == "first"
            )
            assert not current.incomplete_reasons
            if partial:
                call.report_incomplete(reason)
        return application

    monkeypatch.setattr(first, "user_init", initialize)
    inputs = replace(inputs, activations={"second": CapabilityConfig()})
    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    record = next(item for item in read_native_setup(db, "agent", "agent").records if item.integration == "first")
    assert not record.complete and record.pending_cleanup and not record.claims
    assert record.incomplete_reasons == (reason,)
    assert retirement_calls == 1
    partial = False
    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="agent-reinit")
    assert retirement_calls == 2
    assert [record.integration for record in read_native_setup(db, "agent", "agent").records] == ["second"]


def test_a_failed_integration_reaches_the_operation_log_through_a_lifecycle_entry_point(
    setup_case, monkeypatch, tmp_path
):
    from agentworks.execution.oplog import OperationLogFile
    from agentworks.owner_setup.lifecycle import apply_agent_setup
    from tests.vm_access_support import install_access_recorder

    db, inputs, _, _, failures = setup_case
    failures.add("first")
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path / "logs")
    install_access_recorder(monkeypatch)
    monkeypatch.setattr("agentworks.owner_setup.lifecycle.site_platform_name", lambda *args: "fixture")
    logger = OperationLogFile("agent", "agent-reinit")
    observed: list[SetupFailure] = []
    with holding_vm(db, "vm") as held:
        apply_agent_setup(
            db,
            Mock(),
            Mock(),
            plan=harness_plan(inputs),
            vm=db.get_vm("vm"),
            username="user",
            values={},
            logger=logger,
            held=held,
            operation="agent-reinit",
            failures=observed,
        )
    logger.close()
    (failure,) = observed
    assert failure.reason in logger.path.read_text()


@pytest.mark.parametrize("component", ["workspace"])
def test_a_workspace_s_declared_files_are_reserved_from_its_publication_and_its_git_exclusions(
    db, facet_case, monkeypatch
):
    from agentworks.artifacts.application import ArtifactApplication, ArtifactPublication

    inputs, invocation = facet_case
    reserved = frozenset({"/work/owner/notes.md"})
    invocation = replace(invocation, reserved=reserved)

    class Applying(ConformingHarnessIntegration):
        name = "applying"
        description = "Workspace artifact fixture"

        def workspace_init(self, invocation):
            return ArtifactApplication()

    publish = Mock(return_value=ArtifactPublication())
    excludes = Mock()
    monkeypatch.setattr("agentworks.harness_setup.dispatch.harness_integration_for", lambda name: Applying)
    monkeypatch.setattr("agentworks.harness_setup.dispatch.publish_artifacts", publish)
    monkeypatch.setattr("agentworks.harness_setup.dispatch.reconcile_workspace_excludes", excludes)
    monkeypatch.setattr(SetupInputs, "declaration", lambda *args: {})
    inputs = replace(inputs, activations={"applying": CapabilityConfig.model_validate({})})

    run_setup_held(db, Mock(), inputs, invocation, failures=[], operation="fixture-setup")

    assert publish.call_args.kwargs["reserved"] == reserved
    assert excludes.call_args.kwargs["reserved"] == reserved
