"""Actual-owner routing from immutable captures and persisted native results."""

from __future__ import annotations

from dataclasses import dataclass, replace

import pytest

from agentworks.agents.template import AgentTemplate
from agentworks.artifacts.application import ArtifactDeferral, OwnedArtifactFile
from agentworks.artifacts.bundle import ArtifactBundle
from agentworks.artifacts.declarations import ArtifactsConfig, HintArtifactSpec
from agentworks.artifacts.model import ArtifactGroup, ArtifactInputs, ArtifactOwner
from agentworks.artifacts.routing import (
    available_deferred_inputs,
    inspect_owner_artifacts,
    session_artifacts,
    setup_artifacts,
)
from agentworks.artifacts.state import CapturedArtifacts, capture_owner, read_captures, write_capture
from agentworks.db import Database, VMRow, WorkspaceRow
from agentworks.env.entry import EnvEntry
from agentworks.errors import StateError
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.model import NativeClaim, NativeSetupState, SetupRecord
from agentworks.harness_setup.state import read_native_setup, replace_setup_record, write_native_setup
from agentworks.origin import Origin
from agentworks.resources.registry import Registry
from agentworks.schema import CapabilityConfig
from agentworks.vms.admin import AdminConfig
from agentworks.vms.template import VMTemplate
from agentworks.workspaces.template import WorkspaceTemplate
from tests.artifacts._fixtures import group
from tests.secret_target_support import authored_target


@dataclass
class Graph:
    db: Database
    registry: Registry
    vm: VMRow
    workspace: WorkspaceRow
    owners: dict[str, SetupInputs]
    captures: dict[str, CapturedArtifacts]

    def save(
        self,
        owner: str,
        *,
        inherited: ArtifactGroup | None = None,
        routes: dict[str, str] | None = None,
        complete: bool = True,
        files: tuple[OwnedArtifactFile, ...] = (),
    ) -> SetupRecord:
        inputs = self.owners[owner]
        prepared = ArtifactInputs(
            local=self.captures[owner].inputs, deferred={} if inherited is None else {inherited.owner: inherited}
        )
        record = SetupRecord(
            component=inputs.component,
            integration="shell",
            destination_id="d" * 64,
            declaration=inputs.declaration("shell", CapabilityConfig()),
            complete=complete,
            artifact_inputs=tuple(item.identity for item in prepared.items()),
            artifact_files=files,
            deferred=tuple(
                ArtifactDeferral(input_id=item.identity, destination=routes[item.origin.entry], reason="later")
                for item in prepared.items()
                if routes is not None and item.origin.entry in routes
            ),
        )
        state = replace_setup_record(read_native_setup(self.db, inputs.kind, inputs.name), record)
        write_native_setup(self.db, inputs.kind, inputs.name, state, operation="fixture")
        return record

    def route(self, *, user: str | None = "agent"):
        return session_artifacts(
            self.db,
            self.registry,
            self.vm,
            self.workspace,
            user,
            "shell",
            ArtifactGroup(ArtifactOwner("session", "session", "s1")),
        )


def graph(db: Database, *, active: tuple[str, ...] = (), counts: dict[str, int] | None = None) -> Graph:
    registry = Registry.empty()
    origin = Origin.built_in(source="routing-fixture")
    vm = db.insert_vm("vm", "site", "vm", template="vm", admin_template="admin")
    workspace = db.insert_workspace("workspace", "/work/project", "vm", "project", template="workspace")
    db.insert_agent("agent", "vm", "worker", template="agent")
    owners = {}
    captures = {}
    for component in ("vm", "admin", "agent", "workspace"):
        bundle_name = f"{component}-bundle"
        entries = {
            f"{component}-{index}": HintArtifactSpec(text=f"{component} {index}")
            for index in range((counts or {}).get(component, 1))
        }
        registry.add("artifact-bundle", bundle_name, ArtifactBundle(name=bundle_name, hints=entries), origin)
        config = ArtifactsConfig(bundles=[bundle_name])
        activations = {"shell": CapabilityConfig.model_validate({})} if component in active else {}
        model = {"vm": VMTemplate, "admin": AdminConfig, "agent": AgentTemplate, "workspace": WorkspaceTemplate}[
            component
        ]
        template = model(name=component, artifacts=config, harness_integrations=activations)
        registry.add(f"{component}-template" if component != "admin" else "admin-template", component, template, origin)
        kind = "vm" if component in ("vm", "admin") else component
        name = "vm" if component in ("vm", "admin") else component
        target = authored_target(
            vm={},
            admin={} if component == "admin" else None,
            agent={} if component == "agent" else None,
            workspace={} if component == "workspace" else None,
        )
        inputs = SetupInputs(kind, name, component, activations, target, artifacts=config)
        snapshot = capture_owner(registry, kind, name, component, config)
        write_capture(db, kind, name, component, snapshot, operation="fixture")
        owners[component] = inputs
        captures[component] = snapshot
    return Graph(db, registry, vm, workspace, owners, captures)


def test_inactive_diamond_passes_each_origin_once_without_records(db):
    fixture = graph(db)
    result = fixture.route()
    assert [item.origin.component for item in result.inputs.items()] == ["vm", "agent", "workspace"]
    assert result.active_facets == ()
    assert not result.ancestor_files
    assert not read_native_setup(db, "vm", "vm").records
    admin = fixture.route(user=None)
    assert [item.origin.component for item in admin.inputs.items()] == ["vm", "admin", "workspace"]


@pytest.mark.parametrize("user", ["agent", "admin"])
def test_inactive_vm_inputs_are_handled_by_actual_active_user(db, user):
    fixture = graph(db, active=(user,))
    prepared = setup_artifacts(db, fixture.registry, fixture.owners[user], fixture.vm, "shell").inputs
    assert prepared.local == fixture.captures[user].inputs
    assert prepared.deferred == {fixture.captures["vm"].inputs.owner: fixture.captures["vm"].inputs}
    fixture.save(user, inherited=fixture.captures["vm"].inputs)
    result = fixture.route(user=None if user == "admin" else user)
    assert [item.origin.component for item in result.inputs.items()] == ["workspace"]
    assert result.active_facets == ("user",)
    assert not any(record.component == "vm" for record in read_native_setup(db, "vm", "vm").records)


def test_inactive_vm_routes_only_to_user_and_workspace_keeps_local_inputs(db):
    fixture = graph(db)
    vm = inspect_owner_artifacts(db, fixture.registry, fixture.owners["vm"], "shell")
    assert available_deferred_inputs(vm, "user", "shell") == {
        fixture.captures["vm"].inputs.owner: fixture.captures["vm"].inputs
    }
    assert available_deferred_inputs(vm, "workspace", "shell") == {}
    assert available_deferred_inputs(vm, "session", "shell") == {}
    assert setup_artifacts(
        db, fixture.registry, fixture.owners["workspace"], fixture.vm, "shell"
    ).inputs == ArtifactInputs(local=fixture.captures["workspace"].inputs)


def test_newly_inherited_vm_inputs_are_unknown_until_active_user_setup(db):
    fixture = graph(db, active=("agent",))
    previous = fixture.save("agent")
    inherited = fixture.captures["vm"].inputs
    view = inspect_owner_artifacts(
        db, fixture.registry, fixture.owners["agent"], "shell", inherited={inherited.owner: inherited}
    )
    assert view.status == "stale"
    assert [item.origin.component for item in fixture.route().inputs.items()] == ["workspace"]
    assert read_native_setup(db, "agent", "agent").records == (previous,)
    fixture.save("agent", inherited=inherited)
    assert [item.origin.component for item in fixture.route().inputs.items()] == ["workspace"]


@pytest.mark.parametrize("component", ["agent", "workspace"])
def test_inactive_branch_passes_inherited_and_local_inputs_to_session(db, component):
    fixture = graph(db, active=("vm",))
    owner = fixture.owners[component]
    fixture.save("vm", routes={"vm-0": owner.facet})
    inherited = fixture.captures["vm"].inputs
    view = inspect_owner_artifacts(db, fixture.registry, owner, "shell", inherited={inherited.owner: inherited})
    assert available_deferred_inputs(view, "session", "shell") == {
        inherited.owner: inherited,
        fixture.captures[component].inputs.owner: fixture.captures[component].inputs,
    }
    assert available_deferred_inputs(view, "user", "shell") == {}
    assert available_deferred_inputs(view, "workspace", "shell") == {}
    result = fixture.route()
    assert [item.origin.component for item in result.inputs.items()] == ["vm", "agent", "workspace"]
    assert len({item.identity for item in result.inputs.items()}) == sum(1 for _ in result.inputs.items())


def test_diamond_routes_restore_original_vm_declaration_order(db):
    fixture = graph(db, active=("vm",), counts={"vm": 3})
    fixture.save("vm", routes={"vm-0": "user", "vm-1": "session", "vm-2": "workspace"})
    result = fixture.route()
    assert [item.origin.entry for item in result.inputs.items()] == ["vm-0", "vm-1", "vm-2", "agent-0", "workspace-0"]
    assert len({item.identity for item in result.inputs.items()}) == sum(1 for _ in result.inputs.items())


def test_each_branch_handles_only_its_prepared_inputs(db):
    fixture = graph(db, active=("vm", "agent", "workspace"), counts={"vm": 3})
    fixture.save("vm", routes={"vm-0": "user", "vm-1": "session", "vm-2": "workspace"})
    vm_items = fixture.captures["vm"].inputs
    fixture.save("agent", inherited=group(vm_items.hints["vm-0"]))
    fixture.save("workspace", inherited=group(vm_items.hints["vm-2"]), routes={"workspace-0": "session"})
    result = fixture.route()
    assert [item.origin.entry for item in result.inputs.items()] == ["vm-1", "workspace-0"]
    assert result.active_facets == ("vm", "user", "workspace")


@pytest.mark.parametrize("user", ["agent", "admin"])
def test_delivery_names_keep_original_scope_through_multiple_routes(db, user):
    import json

    from agentworks.artifacts.native.shell import filesystem_artifacts

    fixture = graph(db, active=("vm", user, "workspace"))
    fixture.save("vm", routes={"vm-0": "user"})
    vm_group = fixture.captures["vm"].inputs
    vm_item = vm_group.hints["vm-0"]
    user_inputs = setup_artifacts(db, fixture.registry, fixture.owners[user], fixture.vm, "shell").inputs
    user_plan = filesystem_artifacts(user_inputs, "/user")
    assert any(
        file.path == "/user/scopes/vm/vm/hints/vm-vm-0.md" and file.origins == (vm_item.origin_identity,)
        for file in user_plan.files
    )
    fixture.save(user, inherited=vm_group, routes={"vm-0": "session", f"{user}-0": "session"})
    fixture.save("workspace", routes={"workspace-0": "session"})
    routed = fixture.route(user=None if user == "admin" else user)
    session_plan = filesystem_artifacts(routed.inputs, "/private", session=True)

    index = json.loads(next(file.data for file in session_plan.files if file.path == "/private/index.json"))
    assert {file.path for file in session_plan.files} == {
        "/private/index.json",
        "/private/scopes/vm/vm/hints/vm-vm-0.md",
        f"/private/scopes/{user}/{fixture.owners[user].name}/hints/{user}-{user}-0.md",
        "/private/scopes/workspace/workspace/hints/workspace-workspace-0.md",
    }
    assert [next(iter(entry["hints"])) for entry in index["groups"]] == ["vm-0", f"{user}-0", "workspace-0"]
    assert vm_item == routed.inputs.deferred[vm_group.owner].hints["vm-0"]


def test_setup_routes_only_requested_vm_branch_and_uses_prospective_capture(db):
    fixture = graph(db, active=("vm",), counts={"vm": 2})
    fixture.save("vm", routes={"vm-0": "workspace", "vm-1": "user"})
    owner = replace(fixture.owners["agent"], artifact_snapshot=fixture.captures["agent"])
    result = setup_artifacts(db, fixture.registry, owner, fixture.vm, "shell").inputs
    assert [item.origin.entry for item in result.items()] == ["vm-1", "agent-0"]
    project = setup_artifacts(db, fixture.registry, fixture.owners["workspace"], fixture.vm, "shell").inputs
    assert [item.origin.entry for item in project.items()] == ["vm-0", "workspace-0"]


@pytest.mark.parametrize("condition", ["missing", "incomplete", "stale", "legacy"])
def test_active_noncurrent_results_report_without_blocking_other_branches(db, condition):
    fixture = graph(db, active=("agent",))
    if condition != "missing":
        record = fixture.save("agent", complete=condition != "incomplete")
        if condition in ("stale", "legacy"):
            changed = record.model_copy(update={"artifact_inputs": () if condition == "stale" else None})
            write_native_setup(db, "agent", "agent", NativeSetupState(records=(changed,)), operation="fixture")
    assert [item.origin.component for item in fixture.route().inputs.items()] == ["workspace"]
    view = inspect_owner_artifacts(db, fixture.registry, fixture.owners["agent"], "shell")
    assert view.status == ("missing" if condition == "legacy" else condition)
    assert available_deferred_inputs(view, "session", "shell") == {}


def test_owner_declaration_change_is_not_hidden_by_old_capture(db):
    fixture = graph(db)
    owner = replace(fixture.owners["agent"], artifacts=ArtifactsConfig())
    view = inspect_owner_artifacts(db, fixture.registry, owner, "shell")
    assert view.status == "stale"
    assert view.captured is not None and view.captured.inputs
    assert view.prepared is not None
    with pytest.raises(StateError):
        setup_artifacts(db, fixture.registry, owner, fixture.vm, "shell")


def test_missing_capture_is_unknown_and_empty_legacy_owner_is_empty(db):
    fixture = graph(db)
    db.insert_agent("other", "vm", "other")
    owner = replace(fixture.owners["agent"], name="other")
    view = inspect_owner_artifacts(db, fixture.registry, owner, "shell")
    assert view.status == "missing" and view.captured is None
    empty = inspect_owner_artifacts(db, fixture.registry, replace(owner, artifacts=ArtifactsConfig()), "shell")
    assert empty.status == "inactive" and not empty.prepared


def test_removed_activation_with_owned_artifacts_requires_retirement(db):
    fixture = graph(db)
    item = tuple(fixture.captures["agent"].inputs.items())[0]
    file = OwnedArtifactFile(path="/home/worker/.agents/rule.md", sha256="a" * 64, origins=(item.origin_identity,))
    fixture.save("agent", files=(file,))
    view = inspect_owner_artifacts(db, fixture.registry, fixture.owners["agent"], "shell")
    assert view.status == "retirement"
    result = fixture.route()
    assert [item.origin.component for item in result.inputs.items()] == ["vm", "agent", "workspace"]
    assert result.ancestor_files == (file,)


def test_unrelated_plugin_claims_do_not_block_passthrough(db):
    fixture = graph(db)
    record = fixture.save("agent")
    plugin = NativeClaim(role="plugin", identifier="one", destination="native")
    changed = record.model_copy(update={"claims": (plugin,), "complete": False, "pending_cleanup": True})
    write_native_setup(db, "agent", "agent", NativeSetupState(records=(changed,)), operation="fixture")
    assert sum(1 for _ in fixture.route().inputs.items()) == 3


def test_workspace_only_vm_change_does_not_stale_user_branch(db):
    fixture = graph(db, active=("vm", "agent"), counts={"vm": 2})
    fixture.save("vm", routes={"vm-0": "user", "vm-1": "workspace"})
    first, second = fixture.captures["vm"].inputs.items()
    fixture.save("agent", inherited=group(first))
    changed = replace(second, content=replace(second.content, text="changed workspace-only input"))
    previous = fixture.captures["vm"]
    current = replace(previous, inputs=group(first, changed))
    fixture.captures["vm"] = current
    write_capture(db, "vm", "vm", "vm", current, operation="fixture")
    fixture.save("vm", routes={"vm-0": "user", "vm-1": "workspace"})
    result = fixture.route()
    assert [item.origin.entry for item in result.inputs.items()] == ["vm-1", "workspace-0"]
    assert tuple(result.inputs.items())[0].content.text == "changed workspace-only input"


def test_config_and_env_freshness_still_apply(db):
    fixture = graph(db, active=("agent",))
    fixture.save("agent")
    changed = replace(
        fixture.owners["agent"],
        target=authored_target(vm={}, agent={"ENV_KEY_NEVER": EnvEntry.model_validate("operator-private-value")}),
    )
    view = inspect_owner_artifacts(db, fixture.registry, changed, "shell")
    assert view.status == "stale"
    assert "operator-private-value" not in view.reason


def test_inactive_session_with_stale_capture_has_no_setup_obligation(db):
    fixture = graph(db)
    owner = SetupInputs("session", "review", "session", {}, authored_target(vm={}, session={}))
    stale_capture = replace(fixture.captures["agent"], declaration="outdated")
    owner = replace(owner, artifact_snapshot=stale_capture)
    view = inspect_owner_artifacts(db, fixture.registry, owner, "shell")
    assert view.capture_status == "stale"
    assert view.status == "inactive"

    item = tuple(fixture.captures["agent"].inputs.items())[0]
    file = OwnedArtifactFile(path="/home/worker/.agents/rule.md", sha256="a" * 64, origins=(item.origin_identity,))
    record = SetupRecord(
        component="session",
        integration="shell",
        destination_id="d" * 64,
        declaration={},
        artifact_files=(file,),
    )
    write_native_setup(db, "session", "review", NativeSetupState(records=(record,)), operation="fixture")
    retirement = inspect_owner_artifacts(db, fixture.registry, owner, "shell")
    assert retirement.capture_status == "stale"
    assert retirement.status == "retirement"


@pytest.mark.parametrize("active_vm", [False, True])
def test_independent_consumers_do_not_discharge_other_users(db, active_vm):
    fixture = graph(db, active=("vm", "agent") if active_vm else ("agent",))
    if active_vm:
        fixture.save("vm", routes={"vm-0": "user"})
    fixture.save("agent", inherited=fixture.captures["vm"].inputs)
    first = fixture.route()
    assert [item.origin.component for item in first.inputs.items()] == ["workspace"]
    db.insert_agent("other", "vm", "other", template="agent")
    other = capture_owner(fixture.registry, "agent", "other", "agent", fixture.owners["agent"].artifacts)
    write_capture(db, "agent", "other", "agent", other, operation="fixture")
    assert (
        tuple(other.inputs.items())[0].origin_identity
        != tuple(fixture.captures["agent"].inputs.items())[0].origin_identity
    )
    assert [item.origin.component for item in fixture.route(user="other").inputs.items()] == ["workspace"]
    fixture.owners["other"] = replace(fixture.owners["agent"], name="other")
    fixture.captures["other"] = other
    fixture.save("other", inherited=fixture.captures["vm"].inputs)
    assert fixture.route(user="other").inputs == first.inputs
    assert fixture.route() == first


def test_actual_lineage_conflicts_are_rejected(db):
    fixture = graph(db)
    other_vm = db.insert_vm("other", "site", "other")
    db.insert_agent("foreign", other_vm.name, "foreign", template="agent")
    with pytest.raises(StateError):
        fixture.route(user="foreign")
    with pytest.raises(StateError):
        session_artifacts(
            db,
            fixture.registry,
            other_vm,
            fixture.workspace,
            None,
            "shell",
            ArtifactGroup(ArtifactOwner("session", "session", "s1")),
        )


def test_duplicate_input_paths_are_refused(db):
    fixture = graph(db)
    with pytest.raises(ValueError):
        inspect_owner_artifacts(
            db,
            fixture.registry,
            fixture.owners["agent"],
            "shell",
            inherited={fixture.captures["agent"].inputs.owner: fixture.captures["agent"].inputs},
        )


def test_illegal_persisted_route_is_not_reused(db):
    fixture = graph(db, active=("agent",))
    fixture.save("agent", routes={"agent-0": "workspace"})
    view = inspect_owner_artifacts(db, fixture.registry, fixture.owners["agent"], "shell")
    assert view.status == "unavailable"
    assert [item.origin.component for item in fixture.route().inputs.items()] == ["workspace"]


def test_session_projection_shares_canonical_diamond_order(db):
    from agentworks.artifacts.routing import session_inherited_inputs
    from agentworks.db import SessionMode

    fixture = graph(db, active=("vm",), counts={"vm": 3})
    fixture.save("vm", routes={"vm-0": "user", "vm-1": "session", "vm-2": "workspace"})
    vm = inspect_owner_artifacts(db, fixture.registry, fixture.owners["vm"], "shell")
    user = inspect_owner_artifacts(
        db, fixture.registry, fixture.owners["agent"], "shell", inherited=available_deferred_inputs(vm, "user", "shell")
    )
    workspace = inspect_owner_artifacts(
        db,
        fixture.registry,
        fixture.owners["workspace"],
        "shell",
        inherited=available_deferred_inputs(vm, "workspace", "shell"),
    )
    inherited = session_inherited_inputs(vm, user, workspace, integration_name="shell").inputs.deferred
    assert inherited == fixture.route().inputs.deferred
    db.insert_session(
        "session",
        "workspace",
        "session",
        SessionMode.AGENT,
        agent_name="agent",
        socket_path="/run/user/1000/session.socket",
    )
    local = capture_owner(fixture.registry, "session", "session", "session", fixture.owners["agent"].artifacts)
    write_capture(db, "session", "session", "session", local, operation="fixture")
    inputs = SetupInputs(
        "session",
        "session",
        "session",
        {"shell": CapabilityConfig.model_validate({})},
        authored_target(vm={}, agent={}, workspace={}, session={}),
        artifacts=fixture.owners["agent"].artifacts,
    )
    assert inherited is not None
    record = SetupRecord(
        component="session",
        integration="shell",
        destination_id="d" * 64,
        declaration=inputs.declaration("shell", CapabilityConfig()),
        complete=True,
        artifact_inputs=tuple(item.identity for item in ArtifactInputs(local=local.inputs, deferred=inherited).items()),
    )
    write_native_setup(db, "session", "session", NativeSetupState(records=(record,)), operation="fixture")
    result = inspect_owner_artifacts(db, fixture.registry, inputs, "shell", inherited=inherited)
    assert result.status == "current"
    assert result.prepared == ArtifactInputs(local=local.inputs, deferred=inherited)
    changed = replace(
        inputs, target=authored_target(vm={}, agent={}, workspace={}, session={"NEW": EnvEntry.model_validate("value")})
    )
    assert inspect_owner_artifacts(db, fixture.registry, changed, "shell", inherited=inherited).status == "stale"


def test_capture_projection_and_routing_do_not_mutate_or_acquire(db, monkeypatch):
    from agentworks.package_sources import PackageCapture

    fixture = graph(db)

    def forbidden(*args, **kwargs):
        raise AssertionError("read-only inspection attempted mutation or source acquisition")

    monkeypatch.setattr(PackageCapture, "capture", forbidden)
    monkeypatch.setattr(type(db.instance_state), "replace_applied_slices", forbidden)
    result = fixture.route()
    assert sum(1 for _ in result.inputs.items()) == 3
    view = inspect_owner_artifacts(db, fixture.registry, fixture.owners["agent"], "shell")
    assert view.status == "inactive"


def test_artifact_free_active_facets_retain_existing_plugin_readiness_semantics(db):
    fixture = graph(db, active=("vm", "agent", "workspace"), counts={"vm": 0, "agent": 0, "workspace": 0})
    result = fixture.route()
    assert not result.inputs
    assert result.active_facets == ()


def test_upstream_owned_files_survive_handled_payload_elision(db):
    fixture = graph(db, active=("agent",))
    item = tuple(fixture.captures["agent"].inputs.items())[0]
    file = OwnedArtifactFile(
        path="/home/worker/.agents/skills/review/SKILL.md",
        sha256="a" * 64,
        origins=(item.origin_identity,),
        native_identity="skill:review",
    )
    fixture.save("agent", inherited=fixture.captures["vm"].inputs, files=(file,))
    result = fixture.route()
    assert item.identity not in {value.identity for value in result.inputs.items()}
    assert result.ancestor_files == (file,)
    assert result.active_facets == ("user",)


def test_removed_bundle_declaration_remains_inspectable(db):
    fixture = graph(db)
    owner = replace(fixture.owners["agent"], artifacts=ArtifactsConfig(bundles=["removed"]))
    view = inspect_owner_artifacts(db, fixture.registry, owner, "shell")
    assert view.status == "unavailable"
    assert view.captured is not None and view.captured.inputs
    assert view.prepared is not None


def test_provenance_only_capture_refresh_uses_current_winner_with_retained_handling(db):
    from agentworks.artifacts.inspection import _artifact_metadata

    fixture = graph(db, active=("vm",))
    previous = fixture.captures["vm"]
    item = next(previous.inputs.items())
    record = fixture.save("vm", routes={item.content.name: "session"})
    fixture.registry.add(
        "artifact-bundle",
        "replacement",
        ArtifactBundle(name="replacement", hints={item.content.name: HintArtifactSpec(text=item.content.text)}),
        Origin.built_in(source="replacement-fixture"),
    )
    config = ArtifactsConfig(bundles=["replacement"])
    fixture.owners["vm"] = replace(fixture.owners["vm"], artifacts=config)
    refreshed = capture_owner(fixture.registry, "vm", "vm", "vm", config)
    newer = next(refreshed.inputs.items())
    assert newer.identity == item.identity
    write_capture(db, "vm", "vm", "vm", refreshed, operation="refresh")
    view = inspect_owner_artifacts(db, fixture.registry, fixture.owners["vm"], "shell")
    assert view.status == "current" and view.record == record
    assert view.prepared is not None and next(view.prepared.items()) == newer
    rows = _artifact_metadata(fixture.registry, config, view)
    assert rows[0].bundle == "replacement" and rows[0].declared
    assert read_native_setup(db, "vm", "vm").records == (record,)


def test_database_round_trip_retains_map_order_and_current_routing(db):
    from agentworks.artifacts.state import read_captures

    fixture = graph(db, active=("vm",))
    fixture.registry.add(
        "artifact-bundle",
        "ordered",
        ArtifactBundle(
            name="ordered", hints={"zebra": HintArtifactSpec(text="zebra"), "alpha": HintArtifactSpec(text="alpha")}
        ),
        Origin.built_in(source="ordered-fixture"),
    )
    config = ArtifactsConfig(bundles=["ordered"])
    fixture.owners["vm"] = replace(fixture.owners["vm"], artifacts=config)
    capture = capture_owner(fixture.registry, "vm", "vm", "vm", config)
    fixture.captures["vm"] = capture
    write_capture(db, "vm", "vm", "vm", capture, operation="setup")
    record = fixture.save("vm", routes={"zebra": "session", "alpha": "session"})
    loaded = read_captures(db, "vm", "vm")["vm"]
    assert list(loaded.inputs.hints) == ["zebra", "alpha"]
    view = inspect_owner_artifacts(db, fixture.registry, fixture.owners["vm"], "shell")
    assert view.status == "current" and view.record == record
    assert view.prepared is not None
    assert [item.content.name for item in view.prepared.items()] == ["zebra", "alpha"]
    deferred = available_deferred_inputs(view, "session", "shell")
    assert list(deferred[capture.inputs.owner].hints) == ["zebra", "alpha"]


def test_skipped_reapplication_keeps_cleanup_evidence_without_ancestor_delivery(db):
    from agentworks.artifacts.application import ArtifactSkip

    fixture = graph(db, active=("agent",))
    item = tuple(fixture.captures["agent"].inputs.items())[0]
    prior = OwnedArtifactFile(
        path="/home/worker/AGENTS.md",
        sha256="a" * 64,
        origins=(item.origin_identity,),
        generated_section=True,
    )
    record = fixture.save("agent", inherited=fixture.captures["vm"].inputs, files=(prior,))
    skipped = ArtifactSkip(path=prior.path, origins=prior.origins, reason="partial section")
    state = replace_setup_record(
        read_native_setup(db, "agent", "agent"), record.model_copy(update={"skipped": (skipped,)})
    )
    write_native_setup(db, "agent", "agent", state, operation="fixture")
    result = fixture.route()
    assert result.ancestor_files == ()
    assert item.identity not in {value.identity for value in result.inputs.items()}
    assert read_native_setup(db, "agent", "agent").records[0].artifact_files == (prior,)


@pytest.mark.parametrize("active", [False, True])
def test_stale_capture_reuses_only_known_routes_without_mutation(db, monkeypatch, active):
    from agentworks import output

    fixture = graph(db, active=("vm",) if active else ())
    if active:
        fixture.save("vm", routes={"vm-0": "session"})
    fixture.registry.lookup("vm-template", "vm").artifacts.bundles.clear()
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    previous = read_native_setup(db, "vm", "vm")
    result = fixture.route()
    assert [item.origin.component for item in result.inputs.items()] == ["vm", "agent", "workspace"]
    assert warnings
    assert read_native_setup(db, "vm", "vm") == previous
    assert read_captures(db, "vm", "vm")["vm"] == fixture.captures["vm"]


def test_incomplete_ancestor_still_forwards_its_recorded_deferrals(db, monkeypatch):
    from agentworks import output

    fixture = graph(db, active=("agent",))
    record = fixture.save(
        "agent", inherited=fixture.captures["vm"].inputs, routes={"agent-0": "session"}, complete=False
    )
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    assert [item.origin.entry for item in fixture.route().inputs.items()] == ["agent-0", "workspace-0"]
    assert warnings and read_native_setup(db, "agent", "agent").records == (record,)


@pytest.mark.parametrize("slice_key", ["artifact-inputs", "harness-native-setup"])
def test_unreadable_ancestor_state_preserves_healthy_branches(db, monkeypatch, slice_key):
    from agentworks import output
    from agentworks.db import AppliedStateKey, VersionedPayload

    fixture = graph(db, active=("vm",))
    fixture.save("vm", routes={"vm-0": "session"})
    key = AppliedStateKey(slice_key)
    db.instance_state.replace_applied_slices("vm", "vm", "fixture", {key: VersionedPayload(999, {})})
    previous = db.instance_state.get_applied_slices("vm", "vm")
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    assert [item.origin.entry for item in fixture.route().inputs.items()] == ["agent-0", "workspace-0"]
    assert warnings and db.instance_state.get_applied_slices("vm", "vm") == previous


def test_stale_route_with_missing_content_is_reported_without_inventing_delivery(db, monkeypatch):
    from agentworks import output

    fixture = graph(db, active=("vm",))
    record = fixture.save("vm", routes={"vm-0": "session"})
    previous = fixture.captures["vm"]
    item = tuple(previous.inputs.items())[0]
    refreshed = replace(previous, inputs=group(replace(item, content=replace(item.content, text="new content"))))
    write_capture(db, "vm", "vm", "vm", refreshed, operation="fixture")
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    assert [item.origin.entry for item in fixture.route().inputs.items()] == ["agent-0", "workspace-0"]
    assert warnings and read_native_setup(db, "vm", "vm").records == (record,)


def test_overlapping_stale_diamond_routes_deliver_same_input_once(db, monkeypatch):
    from agentworks import output
    from agentworks.artifacts.routing import session_inherited_inputs

    fixture = graph(db, active=("vm", "agent"))
    source = fixture.captures["vm"].inputs
    fixture.save("vm", routes={"vm-0": "session"})
    fixture.save("agent", inherited=source, routes={"vm-0": "session"})
    vm = inspect_owner_artifacts(db, fixture.registry, fixture.owners["vm"], "shell")
    user = inspect_owner_artifacts(
        db, fixture.registry, fixture.owners["agent"], "shell", inherited={source.owner: source}
    )
    workspace = inspect_owner_artifacts(db, fixture.registry, fixture.owners["workspace"], "shell")
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    result = session_inherited_inputs(vm, user, workspace, integration_name="shell", report=True).inputs.deferred
    assert [item.origin.entry for group in result.values() for item in group.items()] == ["vm-0", "workspace-0"]
    assert len(warnings) == 1


@pytest.mark.parametrize("receiver", ["agent", "workspace"])
def test_recorded_session_deferral_survives_changed_vm_route(db, monkeypatch, receiver):
    from agentworks import output
    from agentworks.artifacts.routing import session_ancestor_views

    fixture = graph(db, active=("vm", "agent", "workspace"), counts={"agent": 0, "workspace": 0})
    other = "workspace" if receiver == "agent" else "agent"
    source = fixture.captures["vm"].inputs
    fixture.save("vm", routes={"vm-0": fixture.owners[receiver].facet})
    recorded = fixture.save(receiver, inherited=source, routes={"vm-0": "session"})
    fixture.save("vm", routes={"vm-0": fixture.owners[other].facet})
    fixture.save(other, inherited=source)
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    before = db.instance_state.get_applied_slices(fixture.owners[receiver].kind, fixture.owners[receiver].name)

    result = fixture.route()
    assert tuple(result.inputs.items()) == tuple(source.items())
    views = session_ancestor_views(db, fixture.registry, fixture.vm, fixture.workspace, "agent", "shell")
    view = next(view for view in views if view.owner.component == receiver)
    assert view.status == "stale" and not view.prepared
    assert view.record == recorded and warnings
    assert db.instance_state.get_applied_slices(view.owner.kind, view.owner.name) == before
    assert read_captures(db, "vm", "vm")["vm"] == fixture.captures["vm"]


@pytest.mark.parametrize("receiver", ["vm", "agent", "workspace"])
def test_empty_replacement_capture_keeps_deferral_history_stale_and_reports_unresolved_route(db, monkeypatch, receiver):
    from agentworks import output
    from agentworks.artifacts.routing import session_ancestor_views, session_inherited_inputs

    fixture = graph(db, active=("vm", "agent", "workspace"), counts={"agent": 0, "workspace": 0})
    source = fixture.captures["vm"].inputs
    fixture.save("vm", routes={"vm-0": "session" if receiver == "vm" else fixture.owners[receiver].facet})
    for component in ("agent", "workspace"):
        fixture.save(
            component,
            inherited=source if receiver == component else None,
            routes={"vm-0": "session"} if receiver == component else None,
        )
    fixture.registry.lookup("artifact-bundle", "vm-bundle").hints.clear()
    empty = capture_owner(fixture.registry, "vm", "vm", "vm", fixture.owners["vm"].artifacts)
    assert not empty.inputs
    write_capture(db, "vm", "vm", "vm", empty, operation="fixture")
    views = session_ancestor_views(db, fixture.registry, fixture.vm, fixture.workspace, "agent", "shell")
    assert views[0].capture_status == "current" and views[0].status == "stale"
    assert next(view for view in views if view.owner.component == receiver).status == "stale"
    warnings: list[str] = []
    repairs: list[SetupInputs] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    monkeypatch.setattr(
        "agentworks.artifacts.routing.owner_remediation", lambda view: repairs.append(view.owner) or "fixture repair"
    )

    result = session_inherited_inputs(*views, integration_name="shell", report=True).inputs.deferred
    assert not result and len(warnings) == 1
    assert repairs == [fixture.owners[receiver]]
    assert read_captures(db, "vm", "vm")["vm"] == empty


def test_runtime_deduplicates_recorded_and_new_vm_session_routes(db, monkeypatch):
    from agentworks import output
    from agentworks.artifacts.routing import session_ancestor_views, session_inherited_inputs

    fixture = graph(db, active=("vm", "agent", "workspace"), counts={"agent": 0, "workspace": 0})
    source = fixture.captures["vm"].inputs
    fixture.save("vm", routes={"vm-0": "user"})
    fixture.save("agent", inherited=source, routes={"vm-0": "session"})
    fixture.save("workspace")
    fixture.save("vm", routes={"vm-0": "session"})
    views = session_ancestor_views(db, fixture.registry, fixture.vm, fixture.workspace, "agent", "shell")
    assert views[1].status == "stale" and not views[1].prepared
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)

    result = session_inherited_inputs(*views, integration_name="shell", report=True).inputs.deferred
    assert result == {source.owner: source} and len(warnings) == 1
