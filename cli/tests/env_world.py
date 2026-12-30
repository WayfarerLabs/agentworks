"""The ``env`` fleet behind the runtime harness: real commands over fakes of the provider, the guest and tmux.

:data:`SCOPES` gives what each scope of the fleet declares. The VM declares
two managed identity keys as secrets, which reach only a launch without that
identity.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import initializer
from agentworks.bootstrap import build_registry
from agentworks.db import PID_STOPPED, AppliedStateKey, InitStatus, ProvisioningStatus, SessionMode, VersionedPayload
from agentworks.declared_files.apply import AppliedComponent
from agentworks.env.record import EnvRecord, write_env
from agentworks.sessions import tmux
from tests.conftest import ManifestDoc, seed_vm_trust
from tests.env_support import DECLARED, MANIFESTS, Fleet, recorded, seed_fleet
from tests.runtime_state.runtime_support import runtime as runtime
from tests.vm_access_support import answer_destination_identity, route_vm_access_to_guest

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from agentworks.config import Config
    from agentworks.db import AppliedStateSlice, Database
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.merge import EnvScope
    from agentworks.env.record import RecordedVar
    from agentworks.resources.registry import Registry
    from tests.vm_access_support import AccessRecorder

SECRETS = {
    "vm-token": "vm-token-value",
    "agent-token": "agent-token-value",
    "vm-workspace": "authored-ws",
    "vm-session": "authored-session",
    "handed-on": "handed-on-value",
}
IDENTITY = {"AGENTWORKS_WORKSPACE": {"secret": "vm-workspace"}, "AGENTWORKS_SESSION": {"secret": "vm-session"}}

SCOPES: dict[EnvScope, dict[str, RecordedVar]] = {
    **DECLARED,
    "vm": {**DECLARED["vm"], **{key: recorded("vm-template", "dev", entry) for key, entry in IDENTITY.items()}},
}
"""What each scope of the fleet declares, and, once recorded, what it applied."""


def manifests() -> list[ManifestDoc]:
    docs = []
    for doc in MANIFESTS:
        spec = dict(doc.spec)
        if doc.kind != "session-template":
            spec["harness_integrations"] = {"shell": {}}
        if doc.name == "dev":
            spec["env"] = {"VM_HOME": "/dev", **IDENTITY}
        docs.append(replace(doc, spec=spec))
    return docs


@dataclass
class World:
    db: Database
    config: Config
    registry: Registry
    fleet: Fleet
    recorder: AccessRecorder
    monkeypatch: pytest.MonkeyPatch
    launched: list[dict[str, str]] = field(default_factory=list)
    """The environment each session launch hands tmux."""

    def declare(self, make_config: Callable[..., Config], docs: Iterable[ManifestDoc]) -> None:
        """Replace the whole declared config with ``docs``."""
        self.config = make_config(manifests=list(docs))
        self.registry = build_registry(self.config)

    def edit(
        self, make_config: Callable[..., Config], *, files: dict[str, object] | None = None, **env: dict[str, object]
    ) -> None:
        """Replace the ``env`` of each template kind named in ``env`` (its dashes as underscores).

        ``files`` is the agent template's.
        """
        edits = {kind.replace("_", "-"): value for kind, value in env.items()}
        docs = [replace(doc, spec={**doc.spec, "env": edits.get(doc.kind, doc.spec["env"])}) for doc in manifests()]
        if files is not None:
            docs = [
                replace(doc, spec={**doc.spec, "files": files}) if doc.kind == "agent-template" else doc for doc in docs
            ]
        self.declare(make_config, docs)

    def drop_template(self, make_config: Callable[..., Config], name: str) -> None:
        """Remove the template ``name`` from config."""
        self.declare(make_config, [doc for doc in manifests() if doc.name != name])

    def drop_setup(self, make_config: Callable[..., Config], *, and_template: str = "") -> None:
        """Remove every harness integration from config, and the template ``and_template``."""
        self.declare(
            make_config,
            [
                replace(doc, spec={key: value for key, value in doc.spec.items() if key != "harness_integrations"})
                for doc in manifests()
                if doc.name != and_template
            ],
        )

    def applied(self, kind: InstanceKind, name: str) -> AppliedStateSlice | None:
        """The owner's stored ``env`` record, with the operation and the time that wrote it."""
        return self.db.instance_state.get_applied_slice(kind, name, AppliedStateKey.ENV)

    def truncate(self, kind: InstanceKind, name: str, key: AppliedStateKey) -> None:
        """Damage the owner's ``key`` row, storing one first if it has none."""
        self.db.instance_state.replace_applied_slices(kind, name, "fixture", {key: VersionedPayload(1, {})})
        with self.db.transaction():
            self.db._conn.execute(
                "UPDATE instance_records SET value_json = '{\"trunc' "
                "WHERE instance_kind = ? AND instance_name = ? AND record_key = ?",
                (kind, name, key),
            )

    def applied_ancestors(self) -> list[AppliedStateSlice | None]:
        """The fleet VM's, workspace's and agent's stored ``env`` records."""
        return [self.applied("vm", "box"), self.applied("workspace", "work"), self.applied("agent", "builder")]

    def add_session(self, name: str) -> None:
        """Another stopped session of the fleet's agent, on its session template with no instance spec."""
        socket_path = tmux.agent_socket_path("agt-builder", name)
        self.db.insert_session(name, "work", "task", SessionMode.AGENT, agent_name="builder", socket_path=socket_path)
        self.db.update_session_runtime(
            name, socket_path=socket_path, pid=PID_STOPPED, boot_id=None, tmux_server_start_ticks=None
        )

    def setups(self, *, fails: BaseException | None = None) -> None:
        """Fake the account and directory work of creates and reinits, which ``fails`` ends."""

        def configure(*args: Any, **kwargs: Any) -> AppliedComponent:
            if fails is not None:
                raise fails
            return AppliedComponent.nothing()

        patch = self.monkeypatch.setattr
        patch("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: None)
        patch(initializer, "create_new_agent_user", lambda *a, **k: None)
        patch(initializer, "delete_agent_on_vm", lambda *a, **k: None)
        patch(initializer, "create_agent_on_vm", configure)
        patch("agentworks.workspaces.backends.vm.create_vm_workspace", lambda vm, config, name, *a, **k: f"/srv/{name}")
        patch("agentworks.workspaces.backends.vm.delete_vm_workspace", lambda *a, **k: None)
        patch(
            "agentworks.workspaces.backends.vm.generate_vscode_workspace",
            lambda vm, config, name, path: Path(f"/tmp/{name}.code-workspace"),
        )


@pytest.fixture
def world(db: Database, runtime: object, monkeypatch: pytest.MonkeyPatch, make_config: Callable[..., Config]) -> World:
    for name, value in SECRETS.items():
        monkeypatch.setenv(f"AW_SECRET_{name.upper().replace('-', '_')}", value)
    config = make_config(manifests=manifests())
    fleet = seed_fleet(db, site="proxmox")
    db.update_vm_tailscale("box", "100.64.0.9")
    seed_vm_trust("box")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    db.insert_agent_grant("builder", "work", "explicit")
    db.update_session_runtime(
        "run",
        socket_path=fleet.session.socket_path,
        pid=PID_STOPPED,
        boot_id=None,
        tmux_server_start_ticks=None,
    )
    recorder = route_vm_access_to_guest(monkeypatch, answer_destination_identity)
    world = World(db, config, build_registry(config), fleet, recorder, monkeypatch)
    spawn = tmux.create_session

    def recording(*args: Any, **kwargs: Any) -> Any:
        name, _, _, linux_user = args
        world.launched.append(dict(kwargs["env"]))
        _, pid = spawn(*args, **kwargs)
        return (
            tmux.admin_socket_path(linux_user, name) if kwargs["is_admin"] else tmux.agent_socket_path(linux_user, name)
        ), pid

    monkeypatch.setattr(tmux, "create_session", recording)
    return world


def apply_then_edit(world: World, make_config: Callable[..., Config], applies: tuple[str, ...]) -> World:
    """Record every scope, then edit each declaration the site does not apply itself."""
    db = world.db
    owners: tuple[tuple[InstanceKind, str, tuple[EnvScope, ...]], ...] = (
        ("vm", "box", ("vm", "admin")),
        ("workspace", "work", ("workspace",)),
        ("agent", "builder", ("agent",)),
        ("session", "run", ("session",)),
    )
    for kind, name, scopes in owners:
        components = {scope: SCOPES[scope] for scope in scopes}
        write_env(db, kind, name, EnvRecord(components, {} if kind == "session" else None), operation="fixture")
        if kind not in applies and kind != "session":
            db.instance_state.clear_desired_overlay(kind, name)
    edited = [
        doc if doc.kind in applies else replace(doc, spec={**doc.spec, "env": {"SHARED": "edited", "ADDED": "edited"}})
        for doc in manifests()
    ]
    world.declare(make_config, edited)
    return world
