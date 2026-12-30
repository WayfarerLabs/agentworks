"""One fleet whose five scopes each declare ``env`` in a template and an instance spec, and what each declares."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, NamedTuple, cast

from agentworks.db import SessionMode, VersionedPayload
from agentworks.env import EnvEntry
from agentworks.env.applied import EnvScopes, ScopeTable, applied_scopes
from agentworks.env.record import RecordedVar
from agentworks.feature_setup.model import FeatureComponent, FeatureRecord, FeatureSetupState
from agentworks.feature_setup.state import write_feature_setup
from agentworks.instance_specs import parse_instance_spec, parse_vm_instance_specs
from agentworks.owner_setup.lifecycle import needs_setup, prepare_agent_setup, prepare_workspace_setup
from tests.conftest import ManifestDoc

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.entry import EmittedValue
    from agentworks.env.record import EnvScope
    from agentworks.owner_setup.lifecycle import OwnerSetupPlan
    from agentworks.resources.registry import Registry
    from agentworks.workspaces.templates import ResolvedTemplate

MANIFESTS = (
    ManifestDoc("vm-template", "base", {"env": {"EDITOR": "vim", "SHARED": "vm", "VM_HOME": "/base"}}),
    ManifestDoc("vm-template", "dev", {"inherits": ["base"], "env": {"VM_HOME": "/dev"}}),
    ManifestDoc("admin-template", "ops", {"env": {"SHARED": "admin", "ADMIN_TOKEN": {"secret": "admin-token"}}}),
    ManifestDoc("workspace-template", "team", {"env": {"SHARED": "workspace", "TEAM": "blue"}}),
    ManifestDoc("agent-template", "coder", {"env": {"SHARED": "agent", "HOME_TOOL": "${agw:user_home_dir}/.tool"}}),
    ManifestDoc(
        "session-template",
        "task",
        {"harness_integration": {"name": "shell"}, "env": {"SHARED": "session", "NAME": "${agw:session_name}"}},
    ),
)


def recorded(kind: str, name: str, entry: object) -> RecordedVar:
    """A variable ``kind``/``name`` declares as ``entry``, in its authored shape."""
    return RecordedVar((kind, name), EnvEntry.model_validate(entry))


DECLARED: dict[EnvScope, dict[str, RecordedVar]] = {
    "vm": {
        "EDITOR": recorded("vm-template", "base", "vim"),
        "SHARED": recorded("vm-template", "base", "vm"),
        "VM_HOME": recorded("vm-template", "dev", "/dev"),
        "VM_TOKEN": recorded("vm", "box", {"secret": "vm-token"}),
    },
    "admin": {
        "SHARED": recorded("admin-template", "ops", "admin"),
        "ADMIN_TOKEN": recorded("vm", "box", "overridden"),
    },
    "workspace": {
        "SHARED": recorded("workspace-template", "team", "workspace"),
        "TEAM": recorded("workspace", "work", "green"),
    },
    "agent": {
        "SHARED": recorded("agent-template", "coder", "agent"),
        "HOME_TOOL": recorded("agent-template", "coder", "${agw:user_home_dir}/.tool"),
        "AGENT_TOKEN": recorded("agent", "builder", {"secret": "agent-token"}),
    },
    "session": {
        "SHARED": recorded("session-template", "task", "session"),
        "NAME": recorded("session-template", "task", "${agw:session_name}"),
        "EDITOR": recorded("session", "run", "emacs"),
    },
}
"""Each scope's live declaration under :data:`MANIFESTS` and :func:`seed_fleet`, with each declaring layer."""


class Fleet(NamedTuple):
    vm: VMRow
    workspace: WorkspaceRow
    agent: AgentRow
    session: SessionRow


def seed_fleet(db: Database, *, site: str = "lima-local") -> Fleet:
    """One owner of each kind, on :data:`MANIFESTS`' templates, each with an instance spec and no ``env`` record."""
    vm = db.insert_vm("box", site=site, hostname="box", template="dev", admin_template="ops")
    workspace = db.insert_workspace("work", "/srv/work", "box", "ws-work", template="team")
    agent = db.insert_agent("builder", "box", "agt-builder", template="coder")
    session = db.insert_session(
        "run",
        "work",
        "task",
        SessionMode.AGENT,
        agent_name="builder",
        socket_path="/run/agentworks/agent-tmux-sockets/agt-builder/run.sock",
    )
    overlays = parse_vm_instance_specs(
        '{"env":{"VM_TOKEN":{"secret":"vm-token"}}}', '{"env":{"ADMIN_TOKEN":"overridden"}}'
    )
    assert overlays is not None
    db.instance_state.put_desired_overlay("vm", "box", overlays.payload)
    put_workspace_spec(db, '{"env":{"TEAM":"green"}}')
    db.instance_state.put_desired_overlay(
        "agent",
        "builder",
        parse_instance_spec("agent", '{"env":{"AGENT_TOKEN":{"secret":"agent-token"}}}').payload,
    )
    db.instance_state.put_desired_overlay(
        "session", "run", parse_instance_spec("session", '{"env":{"EDITOR":"emacs"}}').payload
    )
    return Fleet(vm, workspace, agent, session)


def put_workspace_spec(db: Database, spec: str | VersionedPayload) -> None:
    """Store the fleet workspace's instance spec, as authored or as a raw stored payload."""
    payload = parse_instance_spec("workspace", spec).payload if isinstance(spec, str) else spec
    db.instance_state.put_desired_overlay("workspace", "work", payload)


def table(env: Mapping[str, EnvEntry]) -> ScopeTable:
    """``env`` as a table one template declares."""
    return ScopeTable({key: RecordedVar(("vm-template", "fixture"), entry) for key, entry in env.items()})


def emit(db: Database, kind: InstanceKind, name: str, **components: dict[str, dict[str, EmittedValue]]) -> None:
    """Record what each feature of an owner emitted, by component, in place of its whole feature setup record."""
    records = tuple(
        FeatureRecord(
            component=cast("FeatureComponent", component), feature=feature, config={}, complete=True, emitted_env=env
        )
        for component, features in components.items()
        for feature, env in features.items()
    )
    write_feature_setup(db, kind, name, FeatureSetupState(records=records), operation="fixture")


def _setup_scopes(
    db: Database,
    registry: Registry,
    vm: VMRow,
    kind: Literal["agent", "workspace"],
    name: str,
    template: ResolvedAgentTemplate | ResolvedTemplate,
    vm_env: Mapping[str, EnvEntry] | None,
) -> EnvScopes | None:
    if not needs_setup(db, kind, name, template):
        return None
    applying: dict[EnvScope, ScopeTable] = {kind: table(template.env)}
    if vm_env is not None:
        applying["vm"] = table(vm_env)
    return applied_scopes(db, registry, vm, applying=applying)


def prepare_agent(
    db: Database,
    registry: Registry,
    *,
    vm: VMRow,
    name: str,
    template: ResolvedAgentTemplate,
    vm_env: Mapping[str, EnvEntry] | None = None,
) -> OwnerSetupPlan | None:
    """An agent's setup as its verbs prepare it, applying ``template``'s env over the VM's, or over ``vm_env``."""
    scopes = _setup_scopes(db, registry, vm, "agent", name, template, vm_env)
    return prepare_agent_setup(db, registry, vm=vm, name=name, template=template, scopes=scopes)


def prepare_workspace(
    db: Database,
    registry: Registry,
    *,
    vm: VMRow,
    name: str,
    template: ResolvedTemplate,
    root: str | None = None,
    vm_env: Mapping[str, EnvEntry] | None = None,
) -> OwnerSetupPlan | None:
    """:func:`prepare_agent`'s counterpart for a workspace."""
    scopes = _setup_scopes(db, registry, vm, "workspace", name, template, vm_env)
    return prepare_workspace_setup(db, registry, vm=vm, name=name, template=template, scopes=scopes, root=root)
