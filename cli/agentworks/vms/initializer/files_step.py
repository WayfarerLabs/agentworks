"""Phase B's files steps: the VM's declared files, then the admin's, before any other setup step.

The VM's files are applied again once the packages are installed, since
apt's ``--force-confnew`` replaces a declared file a package ships with the
package's version (:func:`apply_vm_files`). Each step reads its component's ``files`` record and the rows its place is
built from under the caller's VM exclusive, applies the prepared plan through
the admin's ``Files`` (root's for the VM, the admin's own for its home), and
records each change directly, since the VM row exists. A refusal raises, which
fails initialization.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks import output
from agentworks.declared_files.apply import AppliedComponent, apply_files, direct_checkpoint
from agentworks.declared_files.places import account_place, vm_place
from agentworks.declared_files.record import read_files

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from agentworks.apt import AptSourceEntry
    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.declared_files.prepare import PreparedFiles
    from agentworks.execution.files import Files

    from .steps import InitLog


def apply_vm_files(
    db: Database,
    config: Config,
    files: Files,
    vm_name: str,
    prepared: PreparedFiles,
    values: Mapping[str, str],
    log: InitLog,
    *,
    apt_sources: Iterable[AptSourceEntry],
    admin_dotfiles_destination: str | None,
    operation: str,
    after_packages: bool = False,
) -> AppliedComponent:
    """Apply the VM's declared files as root, kept out of every place another scope or Agentworks owns.

    ``apt_sources`` are the sources this run selected and
    ``admin_dotfiles_destination`` the admin's destination as setup renders
    it, or ``None`` without a dotfiles source. With nothing declared or
    recorded no place is built, so a stored workspace path the file
    operations cannot address refuses only a VM that has files.

    ``after_packages`` is the second pass, once the packages are installed:
    it converges a file a package installation replaced, changing nothing
    otherwise, and warns of a ``.dpkg-old`` copy beside a declared secret
    file, which it leaves in place.
    """
    log.step("VM files after packages" if after_packages else "VM files")
    recorded = read_files(db, "vm", vm_name).get("vm", {})
    if not prepared.plan.files and not recorded:
        return AppliedComponent.nothing()
    output.info(
        "Checking the VM's declared files after package installation..."
        if after_packages
        else "Applying the VM's declared files..."
    )
    vm = db.get_vm(vm_name)
    assert vm is not None, f"VM '{vm_name}' missing from DB mid-init"
    place = vm_place(
        vm,
        db.list_agents(vm_name=vm_name),
        db.list_workspaces(vm_name=vm_name),
        vm_workspaces=config.paths.vm_workspaces,
        apt_sources=apt_sources,
        admin_dotfiles_destination=admin_dotfiles_destination,
    )
    return apply_files(
        files,
        files,
        place,
        prepared.plan,
        prepared.contents(values),
        recorded,
        direct_checkpoint(db, "vm", vm_name, "vm", operation=operation),
        dpkg_leftovers=after_packages,
    )


def apply_admin_files(
    db: Database,
    files: Files,
    vm_name: str,
    admin_username: str,
    prepared: PreparedFiles,
    values: Mapping[str, str],
    log: InitLog,
    *,
    dotfiles_destination: str | None,
    operation: str,
) -> AppliedComponent:
    """Apply the admin's declared files in its home, as the admin, kept off its dotfiles checkout."""
    log.step("Admin files")
    recorded = read_files(db, "vm", vm_name).get("admin", {})
    if not prepared.plan.files and not recorded:
        return AppliedComponent.nothing()
    output.info("Applying the admin's declared files...")
    return apply_files(
        files,
        files,
        account_place("admin", admin_username, dotfiles_destination=dotfiles_destination),
        prepared.plan,
        prepared.contents(values),
        recorded,
        direct_checkpoint(db, "vm", vm_name, "admin", operation=operation),
    )
