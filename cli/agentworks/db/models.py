"""Row types for the Agentworks state database: enums, dataclasses, one
TypedDict, and the small constants owned by these types.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, StrEnum
from typing import TYPE_CHECKING, Literal, TypedDict, overload
from uuid import UUID, uuid4

if TYPE_CHECKING:
    from agentworks.debian import DebianRelease


class DesiredRuntimeState(StrEnum):
    RUNNING = "running"
    STOPPED = "stopped"
    ON_DEMAND = "on-demand"


class ProvisioningStatus(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"
    FAILED = "failed"


class InitStatus(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"


class VMStatus(Enum):
    RUNNING = "running"
    STOPPED = "stopped"
    DEALLOCATED = "deallocated"
    UNKNOWN = "unknown"


class SessionMode(Enum):
    ADMIN = "admin"
    AGENT = "agent"


class SessionStatus(Enum):
    """Session liveness state, computed live from has-session + PID/boot_id checks."""

    RUNNING = "running"
    STOPPED = "stopped"
    RESIDUAL = "residual"
    BROKEN = "broken"
    UNKNOWN = "unknown"


# Sentinel PID value: lifecycle last recorded the session stopped. Live
# observation still checks its exact tmux runtime before trusting this evidence.
# Distinct from NULL (never checked / pre-enhancement).
PID_STOPPED = -1


def _validate_session_runtime_fields(
    *, pid: int | None, boot_id: str | None, tmux_server_start_ticks: int | None
) -> None:
    """Validate the desired persisted runtime shape at the database write boundary."""
    if pid is not None and pid != PID_STOPPED and pid <= 0:
        raise ValueError(f"invalid runtime PID: {pid}")
    if (
        pid is not None
        and pid > 0
        and (boot_id is None or tmux_server_start_ticks is None or tmux_server_start_ticks <= 0)
    ):
        raise ValueError("a live runtime requires boot ID and positive process start time")
    if pid == PID_STOPPED and (boot_id is not None or tmux_server_start_ticks is not None):
        raise ValueError("a stopped runtime cannot retain a process fingerprint")
    if pid is None and tmux_server_start_ticks is not None:
        raise ValueError("an unknown runtime cannot retain process start time")


# Settings-table keys (install-level identity). Defined next to the accessors'
# owner so consumers (vms.manager, ssh_config) share one spelling
# without a layering inversion. (A retired key may linger as an orphan
# row in existing DBs, harmless; the settings table is a plain KV.)
SYSTEM_SLUG_KEY = "system_slug"


# -- Row types -------------------------------------------------------------


@dataclass
class VMRow:
    name: str
    # The vm-site the VM was created at (the resource name; resolved to
    # a bound platform via agentworks.vms.sites).
    site: str
    template: str | None
    # The admin-template the VM's admin user was provisioned from (the
    # resource name). NULL means the reserved ``default`` admin-template.
    admin_template: str | None
    extra_packages: list[str]
    provisioning_status: str
    init_status: str
    tailscale_host: str | None
    cpus: int | None
    memory_gib: int | None
    disk_gib: int | None
    swap_gib: int | None
    admin_username: str
    # The VM's OS-level hostname, recorded at create time so later
    # reads (SSH config, prompts) never re-derive it from live config.
    hostname: str
    created_at: str
    last_seen_at: str | None
    # The last release proved from the live guest. Legacy rows remain null
    # until a release-sensitive operation observes them.
    debian_release: DebianRelease | None = None
    debian_release_observed_at: str | None = None
    # Opaque per-platform identifiers (JSON in the column); the owning
    # platform is the only reader (azure resource_id, wsl2 distro_name,
    # proxmox vmid/node, lima instance_name).
    platform_metadata: dict[str, str] = field(default_factory=dict)
    desired_runtime_state: DesiredRuntimeState = DesiredRuntimeState.RUNNING
    vm_uuid: str = field(default_factory=lambda: str(uuid4()))
    # The most recent successful provider create/start observed by Agentworks.
    # NULL is retained for rows created before the observation existed.
    last_started_at: str | None = None


@dataclass
class VMEventRow:
    id: int
    vm_name: str
    event: str
    detail: str | None
    created_at: str


@dataclass
class WorkspaceRow:
    name: str
    vm_name: str
    template: str | None
    workspace_path: str
    created_at: str
    # Linux group on the VM. Set at create time so legacy workspaces
    # (created when the prefix was "ws--") keep their existing group even
    # after the prefix changed to "ws-".
    linux_group: str


@dataclass
class AgentRow:
    name: str
    agent_uuid: str
    vm_name: str
    linux_user: str
    template: str | None
    grant_all: bool
    created_at: str


@dataclass
class AgentGrantRow:
    agent_name: str
    workspace_name: str
    grant_type: str  # 'explicit' or 'implicit'
    session_name: str | None  # NULL for explicit, session name for implicit
    created_at: str


@dataclass
class SessionRow:
    name: str
    workspace_name: str
    template: str
    mode: str
    created_at: str
    updated_at: str
    agent_name: str | None = None
    created_workspace: bool = False
    created_agent: bool = False
    socket_path: str | None = None
    pid: int | None = None
    boot_id: str | None = None
    tmux_server_start_ticks: int | None = None
    # The session's harness-integration-state blob (owned by the harness integration
    # and OPAQUE to the core: JSON object stored as TEXT),
    # namespaced by harness integration name:
    # ``{"<harness-integration-name>": {<that harness integration's keys>}}``.
    # The harness integration reads
    # and mutates only its own namespace during its ops; the session
    # manager persists the full blob back after the op. The seam always
    # materializes the current harness integration's namespace, so a stateless
    # integration persists an empty one (``{"shell": {}}``); ``claude-code``
    # stores its minted Claude session id in its namespace.
    harness_integration_state: dict[str, object] = field(default_factory=dict)
    # The most recent successful managed tmux creation observed by Agentworks.
    last_started_at: str | None = None
    # Stable logical identity, independent of reusable display names.
    session_uuid: str = field(default_factory=lambda: str(uuid4()))
    # Prospective managed launch identity; legacy rows have no recorded run.
    run_id: str | None = None
    desired_runtime_state: DesiredRuntimeState | None = DesiredRuntimeState.RUNNING


@dataclass(frozen=True)
class SessionRuntimeSnapshot:
    """Immutable persisted identity for a conditional runtime update, not native authority."""

    name: str
    session_uuid: str
    run_id: str | None
    socket_path: str | None
    pid: int | None
    boot_id: str | None
    tmux_server_start_ticks: int | None

    @classmethod
    def from_session(cls, session: SessionRow) -> SessionRuntimeSnapshot:
        return cls(
            name=session.name,
            session_uuid=session.session_uuid,
            run_id=session.run_id,
            socket_path=session.socket_path,
            pid=session.pid,
            boot_id=session.boot_id,
            tmux_server_start_ticks=session.tmux_server_start_ticks,
        )


class ShellEntry(TypedDict):
    """One shell pane in a console window. cwd None = workspace root."""

    cwd: str | None
    admin: bool


@dataclass
class ConsoleRow:
    name: str
    vm_name: str
    admin_shell: bool
    created_at: str
    updated_at: str
    # The most recent successful canonical tmux publication observed by Agentworks.
    last_started_at: str | None = None

    desired_runtime_state: DesiredRuntimeState | None = DesiredRuntimeState.RUNNING


@dataclass
class ConsoleSessionRow:
    console_name: str
    session_name: str
    position: int
    shells: list[ShellEntry]


def _canonical_session_identity(value: str) -> str:
    """Validate an identity crossing a DB input or persisted-row boundary."""
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("session identities must be UUID strings") from None


def _canonical_agent_identity(value: object) -> str:
    """Validate a canonical incarnation UUID crossing the persisted-agent boundary."""
    if not isinstance(value, str):
        raise ValueError("agent identities must be canonical UUID strings")
    try:
        canonical = str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("agent identities must be canonical UUID strings") from None
    if canonical != value:
        raise ValueError("agent identities must be canonical UUID strings")
    return canonical


@overload
def _runtime_state(value: object, kind: str, *, nullable: Literal[False] = False) -> DesiredRuntimeState: ...


@overload
def _runtime_state(value: object, kind: str, *, nullable: Literal[True]) -> DesiredRuntimeState | None: ...


def _runtime_state(value: object, kind: str, *, nullable: bool = False) -> DesiredRuntimeState | None:
    """Validate target values crossing database input or persisted-row boundaries."""
    from agentworks.errors import StateError

    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise StateError("desired runtime state is invalid", entity_kind=kind)
    try:
        target = DesiredRuntimeState(value)
    except (ValueError, TypeError):
        raise StateError("desired runtime state is invalid", entity_kind=kind) from None
    if kind != "vm" and target is DesiredRuntimeState.ON_DEMAND:
        raise StateError("desired runtime state is invalid for this resource kind", entity_kind=kind)
    return target


def _canonical_vm_identity(value: str) -> str:
    """Validate VM identity crossing database input or persisted-row boundaries."""
    from agentworks.errors import StateError

    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise StateError("VM identity is malformed", entity_kind="vm") from None
