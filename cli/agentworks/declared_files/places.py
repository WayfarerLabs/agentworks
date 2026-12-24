"""Where each scope's declared files land on the VM, and the places their keys may not reach.

Each builder is a pure function of what its caller reads under the lock (the
VM's rows, the config, a rendered dotfiles destination, the selected apt
sources), so a command only gathers those and applies the result
(``declared_files.apply``). :func:`check_agent_dotfiles_destination` is the
one guard that runs elsewhere: agent setup calls it before its dotfiles sync.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentworks.capabilities.vm_platform.sudoers import admin_sudoers_path
from agentworks.declared_files.paths import VM_OUTSIDE, VM_SETUP_WRITTEN
from agentworks.declared_files.record import read_files
from agentworks.errors import ConfigError, StateError, ValidationError
from agentworks.linux_users import managed_home
from agentworks.path_predicates import conflicts, within
from agentworks.sources import DestinationError, expand_destination, normalize_destination
from agentworks.vms import home_layout
from agentworks.vms.system_layout import APT_SOURCES_DIR
from agentworks.workspaces import layout as workspace_layout
from agentworks.workspaces.guest import addressable_workspace_path

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agentworks.apt import AptSourceEntry
    from agentworks.db import AgentRow, Database, VMRow, WorkspaceRow
    from agentworks.declared_files.record import FilesComponent


@dataclass(frozen=True)
class FilesPlace:
    """Where one component's declared files land, as whom, and the places its keys may not reach.

    ``root`` is ``/`` for the VM, the account's home, or the workspace's
    addressable path; a key is absolute for the VM and relative to ``root``
    otherwise. ``owner`` and ``group`` name the owner and group every file
    there converges to; with no ``group``, an account's, it is the owner's
    primary group as the VM resolves it. ``elevated`` writes as root, for VM
    files only. ``forbidden`` holds absolute paths a key may not be, hold, or
    lie inside, compared by spelling, and for those that exist also by
    identity.
    """

    component: FilesComponent
    root: str
    owner: str
    group: str | None
    elevated: bool
    forbidden: tuple[str, ...]

    def path(self, key: str) -> str:
        """The guest path of ``key`` in this place."""
        return key if self.component == "vm" else f"{self.root.rstrip('/')}/{key}"

    @property
    def parent_mode(self) -> int:
        """The mode of a parent directory a write creates, as artifact publication creates them."""
        if self.elevated:
            return 0o755
        return 0o2770 if self.component == "workspace" else 0o700


def vm_place(
    vm: VMRow,
    agents: Iterable[AgentRow],
    workspaces: Iterable[WorkspaceRow],
    *,
    vm_workspaces: str,
    apt_sources: Iterable[AptSourceEntry],
    admin_dotfiles_destination: str | None,
) -> FilesPlace:
    """The VM component's place: root's files under ``/``, kept out of every place another scope owns.

    ``vm_workspaces`` is ``config.paths.vm_workspaces``, ``apt_sources`` the
    sources the step's run selected, and ``admin_dotfiles_destination`` the
    admin's destination as rendered for it, or ``None`` when the admin has
    no dotfiles source. The admin's grant is forbidden by its exact name, so
    the operator's other sudoers fragments stay declarable. Each workspace's
    stored path is read as the file operations address it; one they cannot
    address has no boundary to check, so its refusal is raised naming the
    workspace.
    """
    homes = [managed_home(vm.admin_username), *(managed_home(agent.linux_user) for agent in agents)]
    forbidden = [
        *VM_OUTSIDE,
        *VM_SETUP_WRITTEN,
        vm_workspaces,
        *(workspace_root(workspace.name, workspace.workspace_path) for workspace in workspaces),
        *homes,
        admin_sudoers_path(vm.admin_username),
        *(f"{APT_SOURCES_DIR}/{source.source_file}" for source in apt_sources),
    ]
    if admin_dotfiles_destination is not None:
        checkout = dotfiles_checkout(admin_dotfiles_destination, homes[0])
        if checkout is not None and not within(checkout, homes[0]):
            forbidden.append(checkout)
    return FilesPlace("vm", "/", "root", "root", True, tuple(dict.fromkeys(forbidden)))


def account_place(component: FilesComponent, username: str, *, dotfiles_destination: str | None) -> FilesPlace:
    """The admin's or an agent's place: its home, kept off what setup writes there and its dotfiles checkout.

    Its files are the account's, in its primary group as the VM's account
    database has it, so they converge to whatever group the account has
    rather than one its name implies.

    ``dotfiles_destination`` is the account's destination as rendered for
    it, or ``None`` when it has no dotfiles source. A later sync replaces or
    brings that checkout to its ref, whichever source kind it has, so a file
    declared there would be removed or would fail it.
    """
    if component not in ("admin", "agent"):
        raise ValueError(f"an account place is the admin's or an agent's, not the {component} component's")
    home = managed_home(username)
    forbidden = [f"{home}/{path}" for path in home_layout.SETUP_WRITTEN]
    if dotfiles_destination is not None:
        checkout = dotfiles_checkout(dotfiles_destination, home)
        if checkout is not None:
            forbidden.append(checkout)
    return FilesPlace(component, home, username, None, False, tuple(forbidden))


def workspace_place(root: str, *, group: str, admin_username: str) -> FilesPlace:
    """A workspace's place: its addressable ``root``, the admin's files in the workspace's ``group``."""
    forbidden = tuple(f"{root.rstrip('/')}/{path}" for path in workspace_layout.SETUP_WRITTEN)
    return FilesPlace("workspace", root, admin_username, group, False, forbidden)


def workspace_root(name: str, path: str) -> str:
    """Workspace ``name``'s stored ``path`` as the file operations address it, refusing one they cannot.

    A refusal is ``addressable_workspace_path``'s, naming the workspace: a
    tilde path an earlier release kept, or one with a ``..`` component.
    """
    try:
        return addressable_workspace_path(path)
    except ValidationError as error:
        raise ValidationError(
            f"workspace '{name}': {error}",
            entity_kind="workspace",
            entity_name=name,
            hint=error.hint,
        ) from None


def dotfiles_checkout(destination: str, home: str) -> str | None:
    """The guest path a dotfiles sync for the account whose home is ``home`` places its checkout at.

    ``destination`` is as rendered for the account. ``None`` when the sync
    would refuse it, since a refused destination is never synced.
    """
    try:
        return expand_destination(normalize_destination(destination), home)
    except DestinationError:
        return None


def check_agent_dotfiles_destination(db: Database, vm_name: str, *, destination: str, home: str) -> None:
    """Refuse an agent's dotfiles checkout outside its home that a VM file the VM recorded would share.

    Agent create and reinit call this before the agent's dotfiles sync, with
    the destination as rendered for the agent. Only a checkout outside the
    home is checked, against the VM component's ``files`` record: a key that
    is, holds or lies inside the checkout is a ``ConfigError`` naming both.
    The record changes only under the VM's exclusive lock, which an agent's
    lock excludes, so it holds still while the sync runs. A record that does
    not decode is refused too, naming it, as the VM files step refuses it.
    """
    checkout = dotfiles_checkout(destination, home)
    if checkout is None or within(checkout, home):
        return
    try:
        recorded = read_files(db, "vm", vm_name).get("vm", {})
    except StateError as error:
        raise StateError(
            f"the files record of VM '{vm_name}' does not decode, so the agent's dotfiles destination "
            f"{checkout} cannot be checked against it: {error}",
            entity_kind="vm",
            entity_name=vm_name,
            hint=error.hint,
        ) from None
    for key in sorted(recorded):
        if conflicts(checkout, key):
            kind, declarer = recorded[key].declared_by
            source, removal = (
                (f"feature '{declarer}' keeps on VM '{vm_name}'", "remove that feature's activation from the VM")
                if kind == "feature"
                else (f"VM '{vm_name}' declares or last applied", "remove the file from the VM's files")
            )
            raise ConfigError(
                f"the agent's dotfiles destination {checkout} would share VM file {key}, which {source}",
                hint=f"Change the agent's dotfiles_destination, or {removal} and run 'agw vm reinit {vm_name}' first.",
            )
