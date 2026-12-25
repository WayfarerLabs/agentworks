"""The applied reader: which table each scope composes, and that collection, composition and winners agree."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.bootstrap import build_registry
from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.env import ResourceContext
from agentworks.env.applied import EnvScopes, ScopeTable, applied_scopes
from agentworks.env.record import EnvRecord, write_env
from agentworks.errors import AgentworksError, NotFoundError, StateError
from tests.env_support import DECLARED, MANIFESTS, Fleet, put_workspace_spec, recorded, seed_fleet

if TYPE_CHECKING:
    from agentworks.db import Database
    from agentworks.env.record import EnvScope
    from agentworks.resources.registry import Registry
    from tests.conftest import CapturedOutput

REFUSED_SPEC = VersionedPayload(1, {"harness_integrations": ["codex"]})
FUTURE_SPEC = VersionedPayload(99, {})


@pytest.fixture
def fleet(db: Database) -> Fleet:
    return seed_fleet(db)


@pytest.fixture
def registry(make_config: Any) -> Registry:
    return build_registry(make_config(manifests=list(MANIFESTS)))


def _table(scope: EnvScope, *, unrecorded: bool = False) -> ScopeTable:
    return ScopeTable(DECLARED[scope], unrecorded=unrecorded)


# The upgrade fallback


def test_an_unrecorded_scope_reads_its_live_declaration_with_its_layers(
    db: Database, registry: Registry, fleet: Fleet, captured_output: CapturedOutput
) -> None:
    agent_mode = applied_scopes(
        db, registry, fleet.vm, workspace=fleet.workspace, agent=fleet.agent, session=fleet.session
    )
    admin_mode = applied_scopes(db, registry, fleet.vm, admin=True)

    assert agent_mode == EnvScopes(
        vm=_table("vm", unrecorded=True),
        workspace=_table("workspace", unrecorded=True),
        agent=_table("agent", unrecorded=True),
        session=_table("session", unrecorded=True),
    )
    assert admin_mode == EnvScopes(vm=_table("vm", unrecorded=True), admin=_table("admin", unrecorded=True))
    assert captured_output.warnings == []


@pytest.fixture
def registry_without_team(make_config: Any) -> Registry:
    return build_registry(make_config(manifests=[doc for doc in MANIFESTS if doc.name != "team"]))


def test_a_workspace_whose_template_is_gone_raises_unless_the_reader_is_tolerant(
    db: Database, registry_without_team: Registry, fleet: Fleet
) -> None:
    db.instance_state.clear_desired_overlay("workspace", "work")

    with pytest.raises(NotFoundError):
        applied_scopes(db, registry_without_team, fleet.vm, workspace=fleet.workspace)
    tolerant = applied_scopes(db, registry_without_team, fleet.vm, workspace=fleet.workspace, tolerant_workspace=True)
    assert tolerant.workspace == ScopeTable({}, unrecorded=True)


@pytest.mark.parametrize("tolerant", [False, True])
def test_a_stored_spec_still_contributes_when_its_workspace_s_template_is_gone(
    db: Database, registry_without_team: Registry, fleet: Fleet, tolerant: bool
) -> None:
    scopes = applied_scopes(db, registry_without_team, fleet.vm, workspace=fleet.workspace, tolerant_workspace=tolerant)
    assert scopes.workspace == ScopeTable({"TEAM": recorded("workspace", "work", "green")}, unrecorded=True)


@pytest.mark.parametrize("stored", [REFUSED_SPEC, FUTURE_SPEC], ids=["needs-replacement", "future-version"])
def test_an_unusable_workspace_spec_raises_unless_the_reader_is_tolerant(
    db: Database, registry: Registry, fleet: Fleet, stored: VersionedPayload, captured_output: CapturedOutput
) -> None:
    put_workspace_spec(db, stored)

    with pytest.raises(AgentworksError):
        applied_scopes(db, registry, fleet.vm, workspace=fleet.workspace)
    assert captured_output.warnings == []
    tolerant = applied_scopes(db, registry, fleet.vm, workspace=fleet.workspace, tolerant_workspace=True)

    assert tolerant.workspace == ScopeTable(
        {
            "SHARED": recorded("workspace-template", "team", "workspace"),
            "TEAM": recorded("workspace-template", "team", "blue"),
        },
        unrecorded=True,
    )
    assert len(captured_output.warnings) == 1


def test_an_unusable_workspace_spec_over_a_missing_template_reads_empty_when_tolerant(
    db: Database, registry_without_team: Registry, fleet: Fleet
) -> None:
    put_workspace_spec(db, REFUSED_SPEC)
    scopes = applied_scopes(db, registry_without_team, fleet.vm, workspace=fleet.workspace, tolerant_workspace=True)
    assert scopes.workspace == ScopeTable({}, unrecorded=True)


# Recorded and applying scopes


def test_a_recorded_scope_reads_its_record_and_not_its_edited_declaration(
    db: Database, make_config: Any, fleet: Fleet
) -> None:
    write_env(db, "vm", "box", EnvRecord({"vm": DECLARED["vm"], "admin": {}}), operation="vm-create")
    write_env(db, "agent", "builder", EnvRecord({"agent": DECLARED["agent"]}), operation="agent-create")
    write_env(db, "workspace", "work", EnvRecord({"workspace": DECLARED["workspace"]}), operation="workspace-create")
    write_env(db, "session", "run", EnvRecord({"session": DECLARED["session"]}, {}), operation="session-create")
    edited = build_registry(
        make_config(manifests=[replace(doc, spec={**doc.spec, "env": {"EDITED": "yes"}}) for doc in MANIFESTS])
    )

    assert applied_scopes(
        db, edited, fleet.vm, workspace=fleet.workspace, agent=fleet.agent, session=fleet.session
    ) == EnvScopes(vm=_table("vm"), workspace=_table("workspace"), agent=_table("agent"), session=_table("session"))
    # The admin applied an empty table, which is not the same as never having applied one.
    assert applied_scopes(db, edited, fleet.vm, admin=True) == EnvScopes(vm=_table("vm"), admin=ScopeTable({}))


def test_a_malformed_record_refuses_to_compose(db: Database, registry: Registry, fleet: Fleet) -> None:
    db.instance_state.replace_applied_slices(
        "vm", "box", "fixture", {AppliedStateKey.ENV: VersionedPayload(1, {"components": {}})}
    )
    with pytest.raises(StateError):
        applied_scopes(db, registry, fleet.vm)


def test_an_applying_scope_takes_its_planned_table_and_reads_no_record_or_row(
    db: Database, registry: Registry, fleet: Fleet
) -> None:
    db.instance_state.replace_applied_slices(
        "session", "run", "fixture", {AppliedStateKey.ENV: VersionedPayload(1, {"components": {}})}
    )
    planned = ScopeTable({"NEW": recorded("session", "run", "yes")})
    new_agent = ScopeTable({"FRESH": recorded("agent-template", "coder", "yes")})

    scopes = applied_scopes(
        db, registry, fleet.vm, session=fleet.session, applying={"session": planned, "agent": new_agent}
    )

    assert scopes == EnvScopes(vm=_table("vm", unrecorded=True), agent=new_agent, session=planned)


# One value for the secret target, the composition and the winners

SECRETS = {"vm-token": "v1", "agent-token": "a1"}


def _context(**names: Any) -> ResourceContext:
    return ResourceContext(vm_name="box", platform="lima", site="lima-local", user="agt-builder", **names)


SESSION_CONTEXT = _context(
    workspace_name="work", workspace_dir="/srv/work", agent_name="builder", session_name="run", session_kind="agent"
)


def test_a_launch_composes_the_ladder_and_reports_each_winner() -> None:
    scopes = EnvScopes(vm=_table("vm"), workspace=_table("workspace"), agent=_table("agent"), session=_table("session"))

    composed = scopes.compose(SECRETS, SESSION_CONTEXT)

    assert {key: value for key, value in composed.items() if not key.startswith("AGENTWORKS_")} == {
        "EDITOR": "emacs",
        "SHARED": "session",
        "VM_HOME": "/dev",
        "VM_TOKEN": "v1",
        "TEAM": "green",
        "HOME_TOOL": "/home/agt-builder/.tool",
        "AGENT_TOKEN": "a1",
        "NAME": "run",
    }
    assert scopes.winners() == {
        "EDITOR": ("session", DECLARED["session"]["EDITOR"]),
        "SHARED": ("session", DECLARED["session"]["SHARED"]),
        "NAME": ("session", DECLARED["session"]["NAME"]),
        "VM_HOME": ("vm", DECLARED["vm"]["VM_HOME"]),
        "VM_TOKEN": ("vm", DECLARED["vm"]["VM_TOKEN"]),
        "TEAM": ("workspace", DECLARED["workspace"]["TEAM"]),
        "HOME_TOOL": ("agent", DECLARED["agent"]["HOME_TOOL"]),
        "AGENT_TOKEN": ("agent", DECLARED["agent"]["AGENT_TOKEN"]),
    }


@pytest.mark.parametrize(
    ("scopes", "context", "winner"),
    [
        (EnvScopes(vm=_table("vm")), _context(), "vm"),
        (EnvScopes(vm=_table("vm"), admin=_table("admin")), _context(), "admin"),
        (
            EnvScopes(vm=_table("vm"), workspace=_table("workspace")),
            _context(workspace_name="work", workspace_dir="/srv/work"),
            "workspace",
        ),
        (
            EnvScopes(vm=_table("vm"), workspace=_table("workspace"), admin=_table("admin")),
            _context(workspace_name="work", workspace_dir="/srv/work"),
            "admin",
        ),
    ],
    ids=["vm", "admin", "workspace", "workspace-and-admin"],
)
def test_the_most_specific_scope_wins_a_shared_key(scopes: EnvScopes, context: ResourceContext, winner: str) -> None:
    assert scopes.winners()["SHARED"][0] == winner
    assert scopes.compose(SECRETS, context)["SHARED"] == winner


def test_a_managed_identity_key_wins_nowhere_and_its_secret_is_never_needed() -> None:
    """Composing from exactly the secrets the target collects never trips ``compose_env``'s drift check."""
    managed = ("AGENTWORKS_WORKSPACE", "AGENTWORKS_WORKSPACE_DIR", "AGENTWORKS_SESSION", "AGENTWORKS_SESSION_KIND")
    ignored = {key: recorded("vm-template", "base", {"secret": f"ignored-{key.lower()}"}) for key in managed}
    scopes = EnvScopes(
        vm=ScopeTable({**DECLARED["vm"], **ignored}),
        workspace=_table("workspace"),
        agent=_table("agent"),
        session=ScopeTable({**DECLARED["session"], **ignored}),
    )

    effective = scopes.target().effective_env()
    needed = {entry.secret for entry in effective.values() if entry.secret is not None}
    composed = scopes.compose({name: SECRETS[name] for name in needed}, SESSION_CONTEXT)

    assert needed == set(SECRETS)
    assert {key: var.entry for key, (_, var) in scopes.winners().items()} == effective
    assert not effective.keys() & set(managed)
    assert (composed["AGENTWORKS_SESSION"], composed["AGENTWORKS_WORKSPACE"]) == ("run", "work")


def test_a_launch_records_its_session_s_table_and_what_its_ancestors_won() -> None:
    scopes = EnvScopes(vm=_table("vm"), workspace=_table("workspace"), agent=_table("agent"), session=_table("session"))
    assert scopes.launch_record() == EnvRecord(
        {"session": DECLARED["session"]},
        {
            "VM_HOME": ("vm", DECLARED["vm"]["VM_HOME"]),
            "VM_TOKEN": ("vm", DECLARED["vm"]["VM_TOKEN"]),
            "TEAM": ("workspace", DECLARED["workspace"]["TEAM"]),
            "HOME_TOOL": ("agent", DECLARED["agent"]["HOME_TOOL"]),
            "AGENT_TOKEN": ("agent", DECLARED["agent"]["AGENT_TOKEN"]),
        },
    )


def test_a_launch_runs_as_the_admin_or_an_agent_and_never_both() -> None:
    with pytest.raises(ValueError):
        EnvScopes(vm=_table("vm"), admin=_table("admin"), agent=_table("agent"))
