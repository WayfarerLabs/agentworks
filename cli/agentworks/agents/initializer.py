"""On-VM agent provisioning: the requests that create, configure, and remove an agent's Linux user.

The agent counterpart of ``agentworks.vms.initializer``. Command orchestration
(validation, gating, DB rows, rollback choreography) lives in
``agentworks.agents.manager`` and ``agents/realize.py``; this module owns the
guest mutations they drive, on the admin's and the agent's ``VMAccess``: the
user bootstrap and self-configure sequence, its install-command / profile /
rc / mise sub-steps, and the user removal.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import agentworks.execution as execution
from agentworks import output
from agentworks.deadline import Deadline
from agentworks.errors import AgentworksError, StateError
from agentworks.execution.access import Admin, Agent
from agentworks.execution.errors import CommandFailed
from agentworks.execution.requests import Command, Script, Shell
from agentworks.git_config import ensure_safe_directory_wildcard
from agentworks.interpolation import runtime_values
from agentworks.interpolation_fields import render_scalar_field
from agentworks.linux_users import managed_home
from agentworks.remote_presence import GETENT_NOT_FOUND_STATUS, TEST_FALSE_STATUS, probe_presence
from agentworks.vms.initializer.dotfiles import sync_dotfiles
from agentworks.vms.initializer.mise import MISE_ACTIVATE_LINES, _write_mise_config, install_mise
from agentworks.vms.initializer.npm import run_npm_install
from agentworks.vms.initializer.packages import _run_install_commands, install_command_paths
from agentworks.vms.initializer.shell_env import (
    _ensure_agentworks_files_sourced,
    _write_agentworks_profile,
    _write_agentworks_rc,
)
from agentworks.vms.initializer.steps import STEP_FAILURES, describe_failure
from agentworks.workspaces.guest import REQUEST_FAILURES

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.config import Config
    from agentworks.db import Database, VMRow
    from agentworks.declared_files.apply import AppliedComponent, Checkpoint
    from agentworks.declared_files.prepare import PreparedFiles
    from agentworks.execution.access import VMAccess
    from agentworks.execution.files import Files
    from agentworks.execution.requests import AccountShell
    from agentworks.git_credentials import CredentialRequest
    from agentworks.resources import Registry
    from agentworks.vms.initializer.steps import InitLog


def passwd_lookup(linux_user: str) -> Command:
    """The account's ``getent passwd`` probe, unelevated: it needs no root, so no sudo refusal can stand in for its
    answer."""
    return Command(("getent", "passwd", linux_user))


def create_new_agent_user(
    vm: VMRow,
    config: Config,
    linux_user: str,
    *,
    shell: AccountShell,
    logger: InitLog,
) -> None:
    """Establish fresh ownership before the caller may arm user rollback.

    Refuse an unowned account or home, including dangling symlinks, and raise
    without creating anything when either probe does not answer. A competing
    useradd fails exclusively; the caller must not delete anything on that failure.
    Existing DB-owned agents instead use create_agent_on_vm's convergence path.
    """
    admin = execution.vm_access(vm, config, Admin(), log=logger.record)
    account = passwd_lookup(linux_user)
    if (
        probe_presence(admin, account, absent_status=GETENT_NOT_FOUND_STATUS) is not None
        or probe_presence(admin, _home_entry(managed_home(linux_user)), absent_status=TEST_FALSE_STATUS) is not None
    ):
        raise StateError(
            f"cannot create agent: unowned user or home already exists for '{linux_user}'",
            entity_kind="agent",
            entity_name=linux_user,
            hint="Choose another agent name or remove the unowned native account and home first.",
        )
    admin.run(Command(("useradd", "-m", "-U", "-s", f"/bin/{shell}", linux_user), elevated=True), check=True)


def _home_entry(home: str) -> Script:
    """Exits 0 when anything, a dangling link included, is at the home path ``home``, as root."""
    import shlex

    return Script(f"test -e {shlex.quote(home)} || test -L {shlex.quote(home)}", Shell.SH, elevated=True)


def _require_retained_group(admin: VMAccess, linux_user: str, gid: str) -> None:
    """Require the guest's named and numeric group lookups to identify the retained group."""
    for key in (linux_user, gid):
        result = admin.run(Command(("getent", "group", key)), check=True)
        fields = result.stdout.decode("utf-8", "replace").strip().split(":")
        if len(fields) != 4 or fields[0] != linux_user or fields[2] != gid:
            raise StateError(f"retained home group identity mismatch for '{linux_user}' at GID {gid}")


def _create_missing_agent_user(admin: VMAccess, linux_user: str, home: str, shell_path: str) -> None:
    """Recreate a DB-owned account with the retained home's numeric UID and GID."""
    import shlex
    import stat

    home_entry = Script(f"test -e {shlex.quote(home)} || test -L {shlex.quote(home)}", Shell.SH, elevated=True)
    if probe_presence(admin, home_entry, absent_status=TEST_FALSE_STATUS) is None:
        admin.run(Command(("useradd", "-m", "-U", "-s", shell_path, linux_user), elevated=True), check=True)
        return

    # GNU stat does not follow the final symlink. Refuse retained entries
    # other than directories, without changing ownership of their contents.
    retained = admin.run(Command(("stat", "-c", "%f:%u:%g", "--", home), elevated=True), check=True)
    fields = retained.stdout.decode("utf-8", "replace").strip().split(":")
    try:
        mode, uid, gid = fields
        usable = stat.S_ISDIR(int(mode, 16)) and all(value.isascii() and value.isdecimal() for value in (uid, gid))
    except ValueError:
        usable = False
    if not usable:
        raise StateError(
            f"cannot recreate agent '{linux_user}': could not read retained home directory UID/GID at '{home}'"
        )

    # This command holds only this account's exclusive lock, so other
    # accounts are created beside it. What keeps two creations from sharing
    # an ID is exclusive creation: groupadd -g and useradd -u refuse an ID
    # already in use, so the second fails rather than colliding. NSS checks
    # establish the identity used by numeric useradd and by later home/SSH
    # setup, without enumerating NSS.
    try:
        admin.run(Command(("groupadd", "-g", gid, linux_user), elevated=True), check=True)
        _require_retained_group(admin, linux_user, gid)
        admin.run(
            Command(("useradd", "-M", "-d", home, "-u", uid, "-g", gid, "-s", shell_path, linux_user), elevated=True),
            check=True,
        )
        for key in (linux_user, uid):
            account = admin.run(passwd_lookup(key), check=True)
            entry = account.stdout.decode("utf-8", "replace").strip().split(":")
            if len(entry) != 7 or (entry[0], entry[2], entry[3], entry[5], entry[6]) != (
                linux_user,
                uid,
                gid,
                home,
                shell_path,
            ):
                raise StateError(f"retained home account identity mismatch for '{linux_user}' at UID {uid}/GID {gid}")
    except AgentworksError as exc:
        exc.add_hint(
            f"Recreation over retained home '{home}' requires UID {uid} and GID {gid}. "
            f"Account '{linux_user}' and group '{linux_user}' may remain after a failed or uncertain creation; "
            "inspect both on the VM before retrying. Retained ownership has not been changed."
        )
        raise
    output.info(f"Reused retained home UID {uid} and GID {gid} for agent user '{linux_user}'")


def create_agent_on_vm(
    vm: VMRow,
    config: Config,
    registry: Registry,
    agent_tmpl: ResolvedAgentTemplate,
    linux_user: str,
    *,
    db: Database,
    agent_name: str,
    credential_requests: tuple[CredentialRequest, ...],
    logger: InitLog,
    admin_git_force_safe_directory: bool,
    mise_enabled: bool,
    declared_files: PreparedFiles,
    values: Mapping[str, str],
    files_checkpoint: Checkpoint,
) -> AppliedComponent:
    """Create an agent Linux user on a VM and configure their environment.

    Workspace group membership is NOT set here; it is managed by the
    grant system. This function only creates the user and configures
    their tools.

    The work splits cleanly into two phases by who is running each step:

    1. **Bootstrap (admin)**: ``useradd`` / ``usermod``, the home's mode
       and group check, the tmux socket directories under ``/run``, and
       ``authorized_keys``, all as root on the admin's access. The agent's
       ``.ssh`` and ``authorized_keys`` are placed by the file program with
       the agent as owner, through descriptors opened without following a
       link, before the file is published. That last step is what makes the
       agent's own access work from this point onward. This is the only
       admin work in agent create / reinit, and a failure in it raises.
    2. **Self-configure (agent)**: every subsequent step runs on the
       agent's own access, which refuses any elevated request before
       dispatch. In order: the agent's declared files, the profile and rc
       fragments and their source lines, the mise config, git config +
       credentials, dotfiles, the
       mise lockfile and install when enabled, the source lines again, npm
       when enabled, the user install commands, and a final pass over the source lines; the admin's order.
       The agent owns its home, so no root or cross-uid writes are needed
       in this phase, and a failed step warns.

    Keeping these two phases disjoint by access minimizes the code surface
    that runs as root on the agent's behalf and matches the rule that
    operations whose target user is the agent run as the agent's Linux user.

    The declared files are applied with ``values``, which hold every secret
    they registered, against the agent's ``files`` record, each change
    handed to ``files_checkpoint``; a refusal raises, and so does a dotfiles
    checkout outside the home that a recorded VM file would share. Returns
    what the files step left, whose paths the agent's setup leaves alone.
    """
    # Each command entry (agent create/reinit, session create --new-agent)
    # gates the recipe before any guest work reaches this initializer.
    from agentworks.sessions.tmux import (
        cleanup_stale_sockets,
        ensure_agent_socket_dir,
        ensure_agent_socket_root,
    )
    from agentworks.vms.initializer import _reconcile_authorized_keys

    admin = execution.vm_access(vm, config, Admin(), log=logger.record)
    admin_files = admin.files()

    home = managed_home(linux_user)

    agent_shell = agent_tmpl.shell

    # -- Phase 1: bootstrap (admin) ---------------------------------------

    # Create-or-converge the agent's Linux user, reporting the TRUE
    # outcome rather than announcing a create every time. This body is
    # shared by ``agent create`` (user usually absent) and ``agent
    # reinit`` (user usually present), so the message is driven by the
    # DETECTED state, not by which command called us: the case that must
    # not be hidden is a truly-gone agent user being recreated on reinit,
    # which the old unconditional "Creating user..." line silently masked
    # as a converging no-op (issue #252). A single ``getent passwd`` probe
    # yields both existence (exit status) and the current login shell
    # (field 7), the one attribute the ``usermod`` convergence below
    # touches, so the three reported outcomes (created / already-exists /
    # shell-corrected) each reflect what actually happened on the VM.
    shell_path = f"/bin/{agent_shell}" if "/" not in agent_shell else agent_shell
    # ``-U`` (``--user-group``) forces a per-user private primary group
    # regardless of the base image's ``USERGROUPS_ENAB`` setting. This is
    # load-bearing for the 0750 home below: 0750 is only agent-private if
    # the group half grants access to nobody but this user. On an image
    # where new users land in a shared primary group (e.g. ``users``,
    # GID 100), a bare ``useradd`` plus 0750 would GRANT every other agent
    # group read+execute on this home, an inversion of the goal. We do
    # not assume a clean Debian image (see capabilities/vm_platform/README).
    passwd_entry = probe_presence(admin, passwd_lookup(linux_user), absent_status=GETENT_NOT_FOUND_STATUS)
    if passwd_entry is None:
        _create_missing_agent_user(admin, linux_user, home, shell_path)
        output.info(f"Created agent user '{linux_user}' on VM '{vm.name}'")
    else:
        # ``getent passwd`` line is colon-delimited with the login shell
        # last; the leading fields (name, gecos, home) never contain a
        # colon, so the final field is the shell. Take the first line in
        # case NSS ever returns more than one entry for the name.
        current_shell = passwd_entry.stdout.decode("utf-8", "replace").strip().splitlines()[0].rsplit(":", 1)[-1]
        if current_shell != shell_path:
            admin.run(Command(("usermod", "-s", shell_path, linux_user), elevated=True), check=True)
            output.info(f"Fixed agent user '{linux_user}' on VM '{vm.name}': shell {current_shell} -> {shell_path}")
        else:
            output.info(f"Agent user '{linux_user}' already exists on VM '{vm.name}'")

    # Tighten the agent's home to 0750. ``useradd -m`` honors the system
    # umask (022), leaving home world-readable (0755), which lets any
    # other agent user on the VM read this agent's scratch artifacts,
    # logs, shell history, cloned repos, and tool caches. Per-agent Linux
    # users exist to keep agent credentials and state separate, so a
    # world-readable $HOME undercuts the isolation. With the private
    # primary group enforced above, 0750 is effectively owner-only.
    # Idempotent: a no-op when already 0750, so it also fixes pre-existing
    # agents on reinit. Kept in phase 1 on the admin's access: this runs
    # before authorized_keys is installed, so the agent's own access does
    # not work yet.
    admin.run(Command(("chmod", "0750", home), elevated=True), check=True)

    # Post-condition guard: verify the primary group really is private.
    # ``-U`` enforces this on the create path, but reinit, pre-existing
    # agents created before ``-U`` was added, and odd images can still
    # leave a shared primary group, which would make the 0750 home
    # group-readable by whoever shares that group. Warn (do not fail) so
    # the drift is surfaced with a fix hint rather than silently defeating
    # isolation: a hard fail here could block a legitimately custom setup
    # or a partial-state reinit, and ``-U`` already covers fresh creates.
    primary_group = admin.run(Command(("id", "-gn", linux_user), elevated=True))
    group_name = primary_group.stdout.decode("utf-8", "replace").strip()
    if primary_group.require_completed(vm.name) == 0 and group_name != linux_user:
        output.warn(
            f"agent '{linux_user}' primary group is "
            f"'{group_name}', not a private per-user group; "
            f"its home ({home}) cannot be made private and may be readable by "
            f"other members of that group. Fix on the VM with "
            f"'sudo groupadd {linux_user} && sudo usermod -g {linux_user} {linux_user}' "
            f"and reinit, or check the image's group model."
        )

    # Tmux socket infrastructure for the agent (root-owned ``/run/agentworks/``
    # parent; only the admin's access can create it).
    # ensure_agent_socket_root first so this works on VMs that haven't
    # been reinited since the socket feature was added. The per-agent
    # dir won't exist for a brand-new agent, so we suppress the
    # "missing" warning; misconfiguration of an existing dir still warns.
    ensure_agent_socket_root(admin_files)
    ensure_agent_socket_dir(admin_files, linux_user, warn_if_missing=False)
    removed = cleanup_stale_sockets(admin_files, linux_user)
    if removed:
        output.detail(f"Cleaned up {output.count(removed, 'stale socket')}")

    # Reconcile authorized_keys as root, with the agent as owner. The only
    # admin work that lands content INTO the agent's home; everything below
    # is the agent writing to its own home over its own access.
    _reconcile_authorized_keys(admin_files, config, home=home, log=logger, owner=linux_user)

    # -- Phase 2: self-configure (agent) ----------------------------------

    agent_access = execution.vm_access(vm, config, Agent(agent_name, linux_user), log=logger.record)
    agent_files = agent_access.files()

    from agentworks.env import ResourceContext, per_user_identity_env
    from agentworks.resources.access import kind_dict
    from agentworks.vms.initializer.mise import _mise_shims_path
    from agentworks.vms.sites import site_platform_name

    agent_identity_ctx = ResourceContext(
        vm_name=vm.name,
        platform=site_platform_name(vm.site, registry),
        site=vm.site,
        user=linux_user,
        agent_name=agent_name,
    )
    context = runtime_values(agent_identity_ctx)
    dotfiles_destination = None
    if agent_tmpl.dotfiles_source:
        from agentworks.agents.template import AgentTemplate

        dotfiles_destination = render_scalar_field(
            AgentTemplate,
            "dotfiles_destination",
            agent_tmpl.dotfiles_destination,
            context,
            location=f"agent/{agent_name}.dotfiles_destination",
        )

    # The declared files come first, as the agent: no later step runs before
    # them, and a refusal stops setup before it changes anything else. Root
    # observes them, kept off the agent's dotfiles checkout.
    applied = _apply_agent_files(
        db,
        admin_files,
        agent_files,
        agent_name,
        linux_user,
        declared_files,
        values,
        files_checkpoint,
        dotfiles_destination=dotfiles_destination,
    )

    # Provisioning is hermetic: no operator env from [agent_templates.*.env]
    # or [vm_templates.*.env] is injected into the agent's install runners.
    # Static identity (AGENTWORKS_VM via /etc/profile.d/, AGENTWORKS_AGENT
    # via the per-user ~/.agentworks-profile.sh written below, before the
    # dotfiles installer, mise and the install commands run) reaches them
    # through login-shell sourcing. Integration setup receives operator env
    # through its own runner.

    # Write the agent's per-user profile fragment next, as the admin's is, so
    # that AGENTWORKS_AGENT and the declared PATH entries reach every later
    # login shell: enabled mise and npm paths, with the user install
    # commands' own paths ahead of them on PATH. The entries are declarations, written in full
    # here so every install command sees them, which lets reinit clear
    # previously set paths; a command that fails is dropped after the batch.
    agent_identity = per_user_identity_env(agent_identity_ctx)
    user_install_commands = kind_dict(registry, "user-install-command")

    def write_profile(failed: list[str]) -> None:
        paths = (
            (_mise_shims_path(home) if mise_enabled else [])
            + (["~/.local/bin"] if agent_tmpl.npm_enabled and agent_tmpl.npm_packages else [])
            + install_command_paths(
                [name for name in agent_tmpl.user_install_commands if name not in failed],
                user_install_commands,
                context=context,
            )
        )
        _write_agentworks_profile(agent_files, paths, logger, home=home, shell=agent_shell, identity_env=agent_identity)

    write_profile([])

    # Always write ~/.agentworks-rc.sh, even when there are no shell hooks to
    # install: the writer and both ``_ensure_agentworks_files_sourced`` passes
    # below add a ``. ~/.agentworks-rc.sh`` line to the agent's .bashrc/.zshrc
    # unconditionally, so a missing file would break every interactive login.
    snippet = MISE_ACTIVATE_LINES if mise_enabled and agent_tmpl.mise_activate else "# mise activation disabled"
    _write_agentworks_rc(agent_files, [snippet], logger, home=home, shell=agent_shell)

    # No PS1 setup: operators who want an agent indicator can read
    # $AGENTWORKS_AGENT (exported by the per-user profile fragment we
    # just wrote) from their own prompt. A hardcoded PS1 lost against
    # starship / powerlevel10k anyway, and clobbered symlinked dotfiles
    # via scp.

    # The admin's order from here on (docs/guides/mise.md): the mise config,
    # git credentials, dotfiles, the mise lockfile and install, the source
    # lines again, npm, the user install commands, which may depend on both
    # installers' tools, and a last pass over the source lines. Dotfiles may override the
    # config, and an explicit lockfile overrides the dotfiles'.
    if mise_enabled and agent_tmpl.mise_packages:
        _write_mise_config(agent_files, agent_tmpl.mise_packages, agent_tmpl.mise_install_before, home, logger)

    # Git safe.directory wildcard (agents access repos owned by admin).
    # The caller passes the VM's effective admin declaration, including
    # its stored final layer, so this path cannot silently fall back to a
    # plain selected template.
    if admin_git_force_safe_directory:
        try:
            ensure_safe_directory_wildcard(agent_files)
            output.info("Git safe.directory configured for agent")
        except STEP_FAILURES as error:
            output.warn(f"agent git safe.directory setup failed: {describe_failure(error, logger.sanitize)}")

    # Credential reconciliation is unconditional. An empty declared list
    # removes any Agentworks-owned state left by an older template.
    from agentworks.git_credentials import configure_user_git_credentials

    configure_user_git_credentials(
        agent_access,
        credential_requests,
        config,
        logger,
        target_role="agent",
    )

    # Dotfiles: the same sync as the admin's, as the agent, never into a VM file.
    if agent_tmpl.dotfiles_source:
        from agentworks.agents.template import AgentTemplate
        from agentworks.declared_files.places import check_agent_dotfiles_destination

        assert dotfiles_destination is not None
        check_agent_dotfiles_destination(db, vm.name, destination=dotfiles_destination, home=home)
        sync_dotfiles(
            agent_files,
            source=agent_tmpl.dotfiles_source,
            destination=dotfiles_destination,
            install_cmd=render_scalar_field(
                AgentTemplate,
                "dotfiles_install_cmd",
                agent_tmpl.dotfiles_install_cmd,
                context,
                location=f"agent/{agent_name}.dotfiles_install_cmd",
            ),
            shell=agent_shell,
            home=home,
            log=logger,
        )

    if mise_enabled:
        install_mise(
            agent_files,
            packages=agent_tmpl.mise_packages,
            lockfile=agent_tmpl.mise_lockfile,
            allow_unlocked=agent_tmpl.mise_allow_unlocked,
            prune=agent_tmpl.mise_prune_on_reinit,
            shell=agent_shell,
            home=home,
            log=logger,
        )

    # A dotfiles installer can replace an rc file, so the fragments' source
    # lines are ensured again before the install commands' login shells.
    _ensure_agentworks_files_sourced(agent_files, logger, home=home, shell=agent_shell)

    if agent_tmpl.npm_enabled:
        run_npm_install(
            agent_access,
            agent_tmpl.npm_packages,
            agent_shell,
            home,
            agent_tmpl.npm_min_release_age_days,
            logger,
        )

    # User install commands, as the agent, reading the profile fragment written
    # above. This runner consumes
    # user-install-command rows by name and must never run a disabled plugin's
    # row; the recipe gate lives at each command entry that reaches this
    # function.
    failed = _run_install_commands(
        agent_files,
        agent_tmpl.user_install_commands,
        user_install_commands,
        agent_shell,
        home,
        logger,
        label="Agent install command",
        context=context,
    )
    if failed:
        # A failed install command keeps no PATH entry in the profile.
        write_profile(failed)

    # Last pass: an install command can replace a shell rc file too. A file
    # that already names a fragment is left alone.
    _ensure_agentworks_files_sourced(agent_files, logger, home=home, shell=agent_shell)
    return applied


def _apply_agent_files(
    db: Database,
    admin_files: Files,
    agent_files: Files,
    agent_name: str,
    linux_user: str,
    declared: PreparedFiles,
    values: Mapping[str, str],
    checkpoint: Checkpoint,
    *,
    dotfiles_destination: str | None,
) -> AppliedComponent:
    """Apply the agent's declared files in its home, written as the agent and observed as root."""
    from agentworks.declared_files.apply import apply_files
    from agentworks.declared_files.places import account_place
    from agentworks.declared_files.record import read_files

    recorded = read_files(db, "agent", agent_name).get("agent", {})
    if declared.plan.files or recorded:
        output.info("Applying the agent's declared files...")
    return apply_files(
        agent_files,
        admin_files,
        account_place("agent", linux_user, dotfiles_destination=dotfiles_destination),
        declared,
        values,
        recorded,
        checkpoint,
    )


ACCOUNT_STOP_SECONDS = 5.0
"""Seconds account removal waits, after signalling them, for the account's processes to end."""

ACCOUNT_STOP_POLL_SECONDS = 0.25
"""Seconds between checks for the account's processes while removal waits."""

USERDEL_ACCOUNT_ABSENT_STATUS = 6
"""The ``userdel -r`` status for an account that does not exist."""

USERDEL_REMOVED_STATUSES = frozenset({0, USERDEL_ACCOUNT_ABSENT_STATUS})
"""The ``userdel -r`` statuses after which the account is gone: 0, removed; 6, it did not exist."""


def delete_agent_on_vm(
    vm: VMRow,
    config: Config,
    linux_user: str,
    *,
    agent_name: str,
    logger: InitLog | None = None,
) -> None:
    """Remove agent ``agent_name``'s Linux user from a VM, along with related on-VM
    state: their processes are stopped, their tmux socket directory and
    their directory of features' private files are removed, and the user and
    home directory are removed.

    Runs as root on the admin's access. Any failure raises its typed error,
    with a hint naming the tool and where its output is, and leaves the
    account for a rerun: a process still alive :data:`ACCOUNT_STOP_SECONDS`
    after the signal, or a private-files directory that was not removed,
    refuses the removal before ``userdel`` runs, and a
    ``userdel -r`` status outside :data:`USERDEL_REMOVED_STATUSES` raises
    ``CommandFailed``. When the account was already gone but its home is
    not (an earlier ``userdel -r`` that removed the account and failed on
    the home), it warns and names the home. A caller that tracks the
    account in a row drops it only once this returns.
    """
    from agentworks.feature_setup.private_files import user_private_files_dir
    from agentworks.sessions.tmux import agent_socket_dir

    admin = execution.vm_access(vm, config, Admin(), log=None if logger is None else logger.record)
    # Signal any running processes for the user. This also frees any live
    # tmux sockets under the per-agent socket dir removed next.
    admin.run(Command(("pkill", "-u", linux_user), elevated=True)).require_completed(vm.name)
    # Remove the per-agent tmux socket directory (created by
    # ``ensure_agent_socket_dir`` at create time). It lives on tmpfs
    # under /run, is owned by the agent uid, and would otherwise linger
    # until reboot. Done BEFORE userdel and best-effort (its status is
    # not read) so that a userdel failure (e.g. exit 12, home or
    # mail-spool cleanup) cannot skip it and re-orphan the dir under the
    # freed uid. The dir is separate from the home directory userdel
    # removes, and the sockets are already dead from the pkill above, so
    # this ordering is safe.
    admin.run(Command(("rm", "-rf", "--", agent_socket_dir(linux_user)), elevated=True)).require_completed(vm.name)
    _await_account_stopped(admin, vm.name, linux_user, agent_name=agent_name)
    # Remove the directory features' private files go in, which holds whatever
    # an interrupted run left, secrets among it. It is on tmpfs under /run, not
    # in the home userdel removes, and belongs to the agent uid, so a later
    # account given that uid could read it. Unlike the socket directory's, this
    # removal is checked: the account stays until the directory is gone.
    private_files = user_private_files_dir(linux_user)
    request = Command(("rm", "-rf", "--", private_files), elevated=True)
    result = admin.run(request)
    status = result.require_completed(vm.name)
    if status != 0:
        error = CommandFailed(vm.name, status, result, streams_logged=request.log_streams)
        error.add_hint(
            f"The Linux user '{linux_user}' was kept, because {private_files}, which can hold features' private "
            f"files, was not removed; run 'agw vm logs {vm.name}' for the output."
        )
        raise error
    # Remove the user and their home directory
    request = Command(("userdel", "-r", linux_user), elevated=True)
    result = admin.run(request)
    status = result.require_completed(vm.name)
    if status not in USERDEL_REMOVED_STATUSES:
        error = CommandFailed(vm.name, status, result, streams_logged=request.log_streams)
        error.add_hint(
            f"'userdel -r {linux_user}' did not remove the Linux user and its home; "
            f"run 'agw vm logs {vm.name}' for its output."
        )
        raise error
    if status == USERDEL_ACCOUNT_ABSENT_STATUS:
        _warn_leftover_home(admin, vm.name, linux_user)


def _warn_leftover_home(admin: VMAccess, vm_name: str, linux_user: str) -> None:
    """Warn when the account was already gone but its home remains, which refuses a new agent of the same name."""
    home = managed_home(linux_user)
    try:
        present = probe_presence(admin, _home_entry(home), absent_status=TEST_FALSE_STATUS) is not None
    except REQUEST_FAILURES:
        output.warn(f"Linux user '{linux_user}' was already gone; could not check whether its home {home} remains.")
        return
    if present:
        output.warn(
            f"Linux user '{linux_user}' was already gone, but its home {home} remains on VM '{vm_name}'. "
            "Inspect it and remove it; an agent of the same name cannot be created while it is there."
        )


def _await_account_stopped(admin: VMAccess, vm_name: str, linux_user: str, *, agent_name: str) -> None:
    """Wait for ``pkill``'s signal to end the account's processes, raising when one outlives the wait.

    ``pgrep -u`` exits 0 while a process runs, 1 when none does and 2 when
    the user does not exist (a rerun after the account went); any other
    status raises ``CommandFailed``.
    """
    deadline = Deadline.after(ACCOUNT_STOP_SECONDS)
    request = Command(("pgrep", "-u", linux_user), elevated=True)
    while True:
        result = admin.run(request)
        status = result.require_completed(vm_name)
        if status in (1, 2):
            return
        if status != 0:
            raise CommandFailed(vm_name, status, result, streams_logged=request.log_streams)
        if deadline.expired:
            raise StateError(
                f"agent '{agent_name}' still has processes running as '{linux_user}' on VM '{vm_name}', "
                "so its Linux user was not removed",
                entity_kind="agent",
                entity_name=agent_name,
                hint=(
                    f"Stop the processes 'pgrep -u {linux_user}' lists on the VM "
                    f"('agw vm logs {vm_name}' has its output)."
                ),
            )
        time.sleep(ACCOUNT_STOP_POLL_SECONDS)
