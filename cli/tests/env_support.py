"""One fleet whose five scopes each declare ``env`` in a template and an instance spec, and what each declares."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from agentworks.db import SessionMode, VersionedPayload
from agentworks.env import EnvEntry
from agentworks.env.record import RecordedVar
from agentworks.instance_specs import parse_instance_spec, parse_vm_instance_specs
from tests.conftest import ManifestDoc

if TYPE_CHECKING:
    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.env.record import EnvScope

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


def seed_fleet(db: Database) -> Fleet:
    """One owner of each kind, on :data:`MANIFESTS`' templates, each with an instance spec and no ``env`` record."""
    vm = db.insert_vm("box", site="lima-local", hostname="box", template="dev", admin_template="ops")
    workspace = db.insert_workspace("work", "/srv/work", "box", "ws-work", template="team")
    agent = db.insert_agent("builder", "box", "agt-builder", template="coder")
    session = db.insert_session(
        "run", "work", "task", SessionMode.AGENT, agent_name="builder", socket_path="/run/agentworks/run.sock"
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
