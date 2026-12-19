"""The two-phase init driver: Phase A (first contact and the VM contract) and
Phase B (setup, non-fatal-on-failure), both over ``agentworks.execution``.

Phase A is provisioning: after the platform completes create-time bootstrap,
``bootstrap_vm`` runs ``phase_a.bootstrap`` (record the address, enroll the
host key, check the contract) and syncs SSH config, then returns the admin's
``VMAccess`` and home for Phase B. Every Phase B request runs on that one
access, each bounded by ``steps.STEP_DEADLINE`` unless it has a bound of its
own. Phase B is initialization: ``run_initialization`` runs it, both after
``bootstrap_vm`` on ``vm create`` and standalone on ``vm reinit``, with the
access reinit built for the VM contract.

``create_vm`` (in ``vms.manager.lifecycle``) drives ``bootstrap_vm`` inside
its ``Provisioning`` output section and ``run_initialization`` after it, so
the phase boundary matches the section boundary; it also owns the keepalive
hold spanning both phases and the create-vs-init error mapping. This driver
owns only the per-phase step sequences and status/event bookkeeping.
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

import agentworks.execution as execution
from agentworks import output
from agentworks.db import InitStatus
from agentworks.env import ResourceContext, vm_stable_identity_env
from agentworks.execution.access import Admin
from agentworks.execution.requests import Command
from agentworks.git_config import ensure_safe_directory_wildcard
from agentworks.git_credentials import configure_user_git_credentials
from agentworks.interpolation import context_values
from agentworks.interpolation_fields import render_scalar_field
from agentworks.linux_users import managed_home

from . import phase_a
from .dotfiles import sync_dotfiles
from .files_step import apply_admin_files, apply_vm_files
from .mise import (
    MISE_ACTIVATE_LINES,
    _mise_shims_path,
    _write_mise_config,
    install_mise,
)
from .npm import run_npm_install
from .packages import (
    _configure_apt_sources,
    _install_apt_packages,
    _install_system_packages,
    _resolve_apt_sources,
    _run_install_commands,
    install_command_paths,
)
from .shell_env import (
    _ensure_agentworks_files_sourced,
    _harden_admin_home,
    _remove_retired_sudoers_fragments,
    _remove_sshd_accept_env,
    _repair_admin_sudoers,
    _set_login_shell,
    _write_agentworks_identity_profile,
    _write_agentworks_profile,
    _write_agentworks_rc,
    _write_skel_seeds,
)
from .ssh_keys import (
    AuthorizedKeysApplied,
    AuthorizedKeysUnproven,
    _apply_sve_mask,
    _preserve_ssh_host_keys,
    _reconcile_authorized_keys,
)
from .steps import STEP_DEADLINE, STEP_FAILURES, InitLog, warn, warn_step
from .workspaces_dir import _setup_workspaces_directory

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.capabilities.base import RunContext
    from agentworks.capabilities.vm_platform import VMPlatform
    from agentworks.config import Config
    from agentworks.db import Database, DesiredOverlayRecord
    from agentworks.db.instance_state import VersionedPayload
    from agentworks.debian import DebianRelease
    from agentworks.declared_files.prepare import PreparedFiles
    from agentworks.execution.access import VMAccess
    from agentworks.execution.files import Files
    from agentworks.git_credentials import CredentialRequest
    from agentworks.harness_setup.inputs import SetupInputs
    from agentworks.harness_setup.outcomes import SetupFailure
    from agentworks.native_locks import NativeLockSet
    from agentworks.resources.registry import Registry
    from agentworks.vms.admin import AdminConfig
    from agentworks.vms.templates import ResolvedVMTemplate


class VMInitializationOperation(StrEnum):
    """Closed lifecycle operations that can establish VM applied state."""

    VM_CREATE = "vm-create"
    VM_REINIT = "vm-reinit"


def bootstrap_vm(
    db: Database,
    config: Config,
    vm_name: str,
    platform: VMPlatform,
    ctx: RunContext,
    logger: InitLog,
    *,
    admin_username: str,
    tailnet_address: str,
    expected_release: DebianRelease,
) -> tuple[VMAccess, str, DebianRelease]:
    """Run Phase A (``phase_a.bootstrap``), then hand Phase B the admin's access.

    Phase A records the platform's address, makes the first contact in Enroll
    mode and runs the VM contract, release first, all over
    ``agentworks.execution``; see :mod:`.phase_a` for its fail-closed span.
    The non-fatal SSH-config sync follows.

    Returns ``(access, home, release)``: the admin's access, built from the
    row Phase A recorded the address on, the home for
    ``run_initialization``, and the release Phase A attested. The caller owns
    the availability hold spanning both phases, the ``Provisioning`` output
    section and ``logger``'s lifetime.
    """
    address, release = phase_a.bootstrap(
        db,
        config,
        vm_name,
        platform,
        ctx,
        logger,
        admin_username=admin_username,
        tailnet_address=tailnet_address,
        expected_release=expected_release,
    )

    # The operator's ``ssh awvm--<name>`` aliases go in before Phase B's many
    # connections, and a failed write continues into Phase B.
    from agentworks.ssh_config import sync_ssh_config_or_warn

    sync_ssh_config_or_warn(config, db)

    vm = db.get_vm(vm_name)
    assert vm is not None, f"VM '{vm_name}' missing from DB after Phase A"
    access = execution.vm_access(vm, config, Admin(), log=logger.record)
    return access, managed_home(admin_username), release


def run_initialization(
    db: Database,
    config: Config,
    registry: Registry,
    vm_template: ResolvedVMTemplate,
    admin: AdminConfig,
    vm_name: str,
    access: VMAccess,
    credential_requests: tuple[CredentialRequest, ...],
    home: str,
    admin_username: str,
    logger: InitLog,
    *,
    debian_release: DebianRelease,
    operation: VMInitializationOperation,
    setup_failures: list[SetupFailure],
    setup_inputs: tuple[SetupInputs, ...] = (),
    declared_vm_files: PreparedFiles,
    declared_admin_files: PreparedFiles,
    held: NativeLockSet,
    setup_values: Mapping[str, str] | None = None,
    accept_routes: bool = True,
    requested_hostname: str | None = None,
    legacy_conversion: tuple[DesiredOverlayRecord, VersionedPayload] | None = None,
) -> None:
    """Run Phase B (initialization) with status tracking and event logging.

    This is called both from ``create_vm`` (after ``bootstrap_vm``) and
    from ``reinit_vm`` for repeatable re-initialization. The closed
    ``operation`` value also drives create-only setup behavior.
    Each credential request carries the provider's scoped context assembler.
    Native setup failures join the caller's collector and leave initialization
    partial after terminal key reconciliation and checkpointing. The caller
    reports them after its remaining command bookkeeping.

    ``access`` is the admin's, and every step's requests run on it, bounded
    by ``STEP_DEADLINE`` through one ``Files``. Initialization runs under
    the caller's ``held`` set, which must hold the vm exclusive.

    ``declared_vm_files`` and ``declared_admin_files`` are the prepared
    files of the VM and the admin, applied first with ``setup_values``,
    which hold every secret they registered; native setup leaves their
    paths alone.
    """
    from agentworks.native_locks.rows import vm_exclusive

    held.require(vm_exclusive(vm_name), database_path=db.path)
    from agentworks.harness_setup.lifecycle import require_prepared_setup

    require_prepared_setup(db, "vm", vm_name, ("vm", "admin"), setup_inputs)
    db.insert_vm_event(vm_name, "init_started")

    files = access.files(deadline=STEP_DEADLINE)
    try:
        reserved = _phase_b_setup(
            db,
            config,
            registry,
            vm_template,
            admin,
            vm_name,
            files,
            credential_requests,
            home,
            admin_username,
            logger,
            debian_release=debian_release,
            operation=operation,
            accept_routes=accept_routes,
            requested_hostname=requested_hostname,
            declared_vm_files=declared_vm_files,
            declared_admin_files=declared_admin_files,
            values=setup_values or {},
        )
        if setup_inputs:
            from agentworks.harness_setup.lifecycle import apply_vm_setup

            vm = db.get_vm(vm_name)
            assert vm is not None
            apply_vm_setup(
                db,
                files,
                registry,
                inputs=setup_inputs,
                vm=vm,
                values=setup_values or {},
                logger=logger,
                held=held,
                operation=operation.value,
                failures=setup_failures,
                reserved=reserved,
            )
        # Terminal guest mutation follows every integration's setup.
        authorized_keys = _reconcile_authorized_keys(files, config, home, logger)
    except Exception as e:
        with db.transaction():
            db.update_vm_init_status(vm_name, InitStatus.FAILED)
            db.insert_vm_event(vm_name, "init_failed", logger.sanitize(str(e)))
        raise

    if isinstance(authorized_keys, AuthorizedKeysUnproven):
        output.warn(
            f"SSH identity evidence for VM '{vm_name}' is unknown, so ordinary SSH commands "
            "will refuse to connect. If the configured key still works, retry with "
            f"'agw vm reinit {vm_name}'. Otherwise, run 'agw vm recover {vm_name}', which "
            "restores the configured key through the platform's own channel, then reinitialize. "
            "If recovery cannot reach the VM, recreate it."
        )

    from agentworks.db.instance_state import AppliedStateKey
    from agentworks.vms.applied_state import build_vm_initialization_slices

    applied_proof = authorized_keys if isinstance(authorized_keys, AuthorizedKeysApplied) else None
    slices = build_vm_initialization_slices(
        applied_proof,
        include_hardware=operation is VMInitializationOperation.VM_CREATE,
    )
    ssh_identity_proven = AppliedStateKey.SSH_IDENTITY in slices
    if applied_proof is not None and not ssh_identity_proven:
        # File-system identity cannot be checkpointed atomically with the
        # remote write. A changed or unreadable carrier leaves the remote
        # result unknown, so remove any older proof.
        msg = "configured SSH identity changed or became unavailable after authorized_keys update"
        logger.warning(msg)
        output.warn(msg)

    partial = bool(setup_failures) or logger.has_warnings
    final_status = InitStatus.PARTIAL if partial else InitStatus.COMPLETE
    final_event = "init_partial" if partial else "init_complete"
    details = []
    if setup_failures:
        details.append(f"{len(setup_failures)} setup failure(s)")
    if logger.has_warnings:
        details.append(f"{len(logger.warnings)} warning(s)")
    final_detail = "; ".join(details) or None

    # Do not include this checkpoint in the Phase B exception arm above: a
    # local database failure must roll back the complete terminal result and
    # propagate, leaving the earlier in-progress evidence intact.
    with db.transaction():
        if legacy_conversion is not None and final_status is InitStatus.COMPLETE:
            from agentworks.legacy_claude import checkpoint_conversion

            checkpoint_conversion(db, *legacy_conversion)
        db.update_vm_init_status(vm_name, final_status)
        db.insert_vm_event(vm_name, final_event, final_detail)
        if slices:
            db.instance_state.replace_applied_slices(
                "vm",
                vm_name,
                operation.value,
                slices,
            )
        if not ssh_identity_proven:
            db.instance_state.clear_applied_slice(
                "vm",
                vm_name,
                AppliedStateKey.SSH_IDENTITY,
            )


def _retire_workspace_tmuxinator_projects(db: Database, vm_name: str, files: Files, log: InitLog) -> None:
    """Remove the workspace tmuxinator projects and admin discovery links earlier
    releases generated, for every workspace on this VM. Non-fatal: a failure
    warns once and reinit continues.

    A workspace whose ``files`` record holds the project file is left out, since
    that file is a declared file's now; so is one whose record does not decode,
    with a warning, since it may hold it.
    """
    from agentworks.declared_files.record import read_files
    from agentworks.errors import StateError
    from agentworks.workspaces.retired_tmuxinator import PROJECT_NAME, retire_tmuxinator_projects

    log.step("Remove leftover workspace tmuxinator projects")
    paths: list[str] = []
    for workspace in db.list_workspaces(vm_name=vm_name):
        try:
            declared = PROJECT_NAME in read_files(db, "workspace", workspace.name).get("workspace", {})
        except StateError:
            warn(
                log,
                f"The declared files record of workspace '{workspace.name}' could not be read, so a leftover "
                f"tmuxinator project in it was left in place. Inspect it with 'agw workspace describe "
                f"{workspace.name}'.",
            )
            continue
        except ValueError:
            # The state tables refuse a name a damaged row can carry, so no record can hold its project.
            declared = False
        if not declared:
            paths.append(workspace.workspace_path)
    failures = retire_tmuxinator_projects(files.access, paths)
    if failures:
        warn(
            log,
            f"Leftover workspace tmuxinator projects were not all removed ({'; '.join(failures)}); what "
            f"could not be checked or removed stays in place. Inspect it, then rerun 'agw vm reinit {vm_name}'.",
        )


def _converge_agent_sockets(files: Files, linux_users: list[str], log: InitLog, *, warn_if_missing: bool) -> None:
    """Repair the agent socket root and each of ``linux_users``' directories, then retire the shared group if all were.

    Each directory is tried even when an earlier one fails, each failure
    warning on its own. The group goes only once none of these can still
    carry it: a directory left in the earlier layout keeps the group's ID
    and its group bits, and a later ``useradd -U`` could give that ID to a
    new agent's private group. So a failed repair keeps the group, with a
    warning, for a later reinit to retire. Only the listed agents'
    directories are checked: one a failed agent delete left behind is not.
    """
    from agentworks.sessions.tmux import (
        RETIRED_AGENT_SOCKET_GROUP,
        cleanup_stale_sockets,
        ensure_agent_socket_dir,
        ensure_agent_socket_root,
        retire_agent_socket_group,
    )

    log.step("Agent tmux socket directories")
    output.info("Setting up agent tmux socket infrastructure...")
    repaired = True
    try:
        ensure_agent_socket_root(files, warn_if_missing=warn_if_missing)
    except STEP_FAILURES as error:
        warn_step(log, "agent tmux socket root setup failed", error)
        repaired = False
    for linux_user in linux_users:
        try:
            ensure_agent_socket_dir(files, linux_user)
        except STEP_FAILURES as error:
            warn_step(log, f"tmux socket directory setup for {linux_user} failed", error)
            repaired = False
            continue
        try:
            removed = cleanup_stale_sockets(files, linux_user)
        except STEP_FAILURES as error:
            warn_step(log, f"stale tmux socket cleanup for {linux_user} failed", error)
            continue
        if removed:
            output.detail(f"Cleaned up {output.count(removed, 'stale socket')} for {linux_user}")

    log.step("Retired tmux socket group")
    if not repaired:
        warn(
            log,
            f"kept the retired {RETIRED_AGENT_SOCKET_GROUP} group, since a socket directory above was not "
            "repaired; the next 'agw vm reinit' retires it once that directory is repaired",
        )
        return
    try:
        retire_agent_socket_group(files)
    except STEP_FAILURES as error:
        warn_step(
            log,
            f"deleting the retired {RETIRED_AGENT_SOCKET_GROUP} group failed; if an account has it as its "
            "primary group, give that account another, then run 'agw vm reinit'",
            error,
        )


def _phase_b_setup(
    db: Database,
    config: Config,
    registry: Registry,
    vm_template: ResolvedVMTemplate,
    admin: AdminConfig,
    vm_name: str,
    files: Files,
    credential_requests: tuple[CredentialRequest, ...],
    home: str,
    admin_username: str,
    logger: InitLog,
    *,
    debian_release: DebianRelease,
    operation: VMInitializationOperation,
    declared_vm_files: PreparedFiles,
    declared_admin_files: PreparedFiles,
    values: Mapping[str, str],
    accept_routes: bool = True,
    requested_hostname: str | None = None,
) -> frozenset[str]:
    """Phase B: setup on the admin's ``files.access``. Non-fatal steps warn and continue.

    The VM's declared files and then the admin's are applied first, once
    the selected APT sources resolve, and a refusal raises. Returns the
    paths of both components' declared files, which native setup leaves
    alone.
    """
    with output.section("VM Initialization"):
        from agentworks.resources.access import kind_dict

        output.info(f"vm: {vm_name}")
        db.update_vm_init_status(vm_name, InitStatus.IN_PROGRESS)
        # Reference validation lives in the framework (the apt / install-command
        # kinds' error miss policy fires at build_registry time, which the
        # manager-entry hoist runs before reaching this point). Read the kinds
        # this phase drives directly from the finalized registry.
        apt_sources = kind_dict(registry, "apt-source")
        apt_packages = kind_dict(registry, "apt-package")
        system_install_commands = kind_dict(registry, "system-install-command")
        user_install_commands = kind_dict(registry, "user-install-command")

        # Resolve every selected release map before Phase B touches the
        # guest. A missing mapping is a configuration boundary, not a
        # partial initialization after unrelated convergence already ran.
        resolved_apt_sources = _resolve_apt_sources(
            vm_template,
            apt_packages,
            apt_sources,
            debian_release=debian_release,
        )

        # The declared files come before every other step, so nothing a later
        # step installs runs before them, and a refusal stops initialization
        # before it changes anything else. The VM's place is kept off the
        # selected sources' lists and the admin's dotfiles checkout.
        setup_context = context_values(vm_name=vm_name, user=admin_username)
        admin_dotfiles_destination = (
            render_scalar_field(
                type(admin),
                "dotfiles_destination",
                admin.dotfiles_destination,
                setup_context,
                location=f"admin/{admin_username}.dotfiles_destination",
            )
            if admin.dotfiles_source
            else None
        )
        vm_files = apply_vm_files(
            db,
            config,
            files,
            vm_name,
            declared_vm_files,
            values,
            logger,
            apt_sources=[source for source, _ in resolved_apt_sources.values()],
            admin_dotfiles_destination=admin_dotfiles_destination,
            operation=operation.value,
        )
        admin_files = apply_admin_files(
            db,
            files,
            vm_name,
            admin_username,
            declared_admin_files,
            values,
            logger,
            dotfiles_destination=admin_dotfiles_destination,
            operation=operation.value,
        )

        # Routing belongs to initialization, after provisioning has joined.
        from agentworks.vms.tailscale_settings import configure_tailscale

        try:
            configure_tailscale(
                files.access,
                accept_routes=accept_routes,
                requested_hostname=requested_hostname,
                log=logger,
                deadline=STEP_DEADLINE,
            )
        except STEP_FAILURES as error:
            warn_step(logger, "Tailscale preference or status update failed", error)

        # Non-fatal: ensure cloud-init won't regenerate SSH host keys on reboot.
        # Runs early so VMs predating the create-time bootstrap step are
        # repaired on reinit even if a later step warns. Idempotent overwrite
        # with identical content.
        _preserve_ssh_host_keys(files, logger)

        # Non-fatal: repair the Apple-vz SVE trap (arm64.nosve grub drop-in) on
        # VMs provisioned before the create-time bootstrap mask existed. Runs
        # early, before the crypto-dependent apt/source steps, so a broken VM at
        # least gets the fix installed this pass; it needs a restart plus one
        # more reinit to converge. A silent no-op on every non-Apple host and on
        # already-masked VMs.
        _apply_sve_mask(files, logger)

        # Non-fatal: VM hardening (sysctl baseline + /proc hidepid>=1).
        # Runs before the rest of init so subsequent steps execute under the
        # hardened baseline. Depends only on coreutils + procps (always
        # present); nothing here needs apt-installed packages. Idempotent on
        # reinit.
        from agentworks.vms.hardening import apply_vm_hardening

        apply_vm_hardening(files, logger)

        # Check VM DNS works before subsequent steps that need external
        # resolution (apt-get update, source fetches, etc.) fail cryptically.
        # When DNS is broken AND the failure matches the known issue #117
        # latched shape AND the heal applies to this resolver setup, raises
        # StateError with the manual heal block as a hint. When DNS is broken
        # for any other reason, surfaces a non-fatal warning so the operator
        # has a visible link to the apt failure that will follow.
        from agentworks.vms.tailscale_dns import (
            apply_tailscaled_dns_fix,
            check_vm_dns,
        )

        check_vm_dns(files, logger)

        # Non-fatal: tailscaled cold-boot DNS race fix (GitHub issue #117).
        # Drops in a systemd override that orders tailscaled after the DNS
        # layer is up so its DNS-manager probe finds a resolver instead of
        # falling back to direct mode. Applied early in Phase B so existing
        # VMs pick up the fix on the first reinit. Does not restart
        # tailscaled (would disconnect us); takes effect on next cold boot.
        apply_tailscaled_dns_fix(files, logger)

        # Non-fatal: remove the sshd and sudoers fragments earlier releases
        # installed to carry environment that now travels in each request, and
        # repair the mode of the admin's own sudo grant.
        _remove_sshd_accept_env(files, logger)
        _remove_retired_sudoers_fragments(files, logger)
        _repair_admin_sudoers(files, logger, admin_username)
        vm_row = db.get_vm(vm_name)
        # Init runs against a VM that exists in the DB (bootstrap_vm fetches the
        # row up front). A None here is an internal invariant violation, not a
        # recoverable state, so surface it loudly.
        assert vm_row is not None, f"VM '{vm_name}' missing from DB mid-init"
        # The platform name resolves through the site declaration at this
        # composition root (a stranded remote-Lima VM already failed reinit
        # at the earlier bind, before any env baking).
        from agentworks.vms.sites import site_platform_name

        identity_ctx = ResourceContext(
            vm_name=vm_row.name,
            platform=site_platform_name(vm_row.site, registry),
            site=vm_row.site,
            user=admin_username,
        )

        # Provisioning is hermetic: no operator env, no per-context identity,
        # no secrets from env tables are injected into install commands. Static
        # identity (AGENTWORKS_VM / SITE / PLATFORM) reaches install commands
        # via /etc/profile.d/agentworks-identity.sh sourcing. Tailscale auth key
        # and git credentials -- the only provisioning-time secrets -- have
        # their own dedicated config paths outside [admin.env]. Operator env
        # only reaches RUNTIME shells (vm shell, agent shell, sessions,
        # consoles), never build-time install machinery.

        # Required system packages must succeed before dependent setup runs.
        _install_system_packages(files, logger, mise_enabled=vm_template.mise_enabled)

        # Non-fatal: apt sources required by selected apt_packages
        _configure_apt_sources(
            files,
            vm_template,
            apt_packages,
            apt_sources,
            logger,
            debian_release=debian_release,
            resolved_sources=resolved_apt_sources,
        )

        # Non-fatal: apt packages (direct list + apt-package entries)
        _install_apt_packages(files, vm_template, apt_packages, logger)

        # The VM's declared files again: apt's `--force-confnew` replaces a
        # declared file a package ships, keeping ours as `.dpkg-old`, so this
        # pass rewrites it, and warns of that copy beside a secret file. It
        # changes nothing when no installation touched a declared file.
        apply_vm_files(
            db,
            config,
            files,
            vm_name,
            declared_vm_files,
            values,
            logger,
            apt_sources=[source for source, _ in resolved_apt_sources.values()],
            admin_dotfiles_destination=admin_dotfiles_destination,
            operation=operation.value,
            after_packages=True,
        )

        # Identity profile fragments. Runs AFTER apt install because apt uses
        # `--force-confnew`, which would replace the agentworks block in
        # `/etc/zsh/zprofile` with zsh-common's package default if zsh got
        # installed after we wrote our fragment. Post-install, we append cleanly
        # on top of whatever the package shipped. The mirror is idempotent on
        # reinit (strip-and-rewrite via begin/end markers).
        _write_agentworks_identity_profile(
            files,
            vm_stable_identity_env(identity_ctx),
            logger,
        )

        # /etc/skel seeds. MUST run AFTER apt for the same reason as the
        # identity profile above: `/etc/skel/.bashrc` is a Debian conffile
        # shipped by the `bash` package. Running before apt's
        # `--force-confnew` would let a bash upgrade silently replace the
        # seed with Debian's stock skel (saving ours as .dpkg-old). Future
        # `useradd -m` would then inherit Debian's skel instead.
        _write_skel_seeds(files, logger)

        # Non-fatal: snap packages
        if vm_template.snap:
            logger.step("Snap packages")
            output.info(f"Installing {output.count(len(vm_template.snap), 'snap package')}...")
            for pkg in vm_template.snap:
                try:
                    files.access.run(Command(("snap", "install", pkg), elevated=True, deadline=120), check=True)
                except STEP_FAILURES as error:
                    warn_step(logger, f"snap install '{pkg}' failed", error)

        # admin_shell is a pure config read, hoisted above the system install
        # commands below (which run in it) so they stay in the VM section; the
        # login-shell usermod is a separate admin step further down.
        admin_shell = admin.shell

        # Non-fatal: system install commands (VM-level, system-wide). Kept in
        # the VM section: they run via ``{admin_shell} -lc`` explicitly, so
        # they do not depend on the login-shell usermod, and they install
        # system-wide tools rather than touching the admin's rc.
        failed_system = _run_install_commands(
            files,
            vm_template.system_install_commands,
            system_install_commands,
            admin_shell,
            home,
            logger,
            label="System install command",
            context=setup_context,
        )

        # Non-fatal: agent tmux socket directory infrastructure (VM-level,
        # root-made system state), then the retirement of the group earlier
        # releases used to share agents' servers with the admin, which
        # converts an existing VM on reinit. No dependency on the admin steps
        # below, so they close out the VM phase.
        _converge_agent_sockets(
            files,
            [agent.linux_user for agent in db.list_agents(vm_name=vm_name)],
            logger,
            warn_if_missing=operation is not VMInitializationOperation.VM_CREATE,
        )

    with output.section("Admin Initialization"):
        # Non-fatal: set default shell (before the USER install commands so
        # those installers write to the correct rc file). The zsh
        # ``zsh-newuser-install`` first-run wizard is pre-empted by the skel seed.
        _set_login_shell(files, shell=admin_shell, admin_username=admin_username, log=logger)

        # Non-fatal: tighten the admin's home to 0750 (mirrors the agent-home
        # hardening in agents/initializer.py). Runs on both initial provision
        # and reinit (both reach _phase_b_setup), so a pre-existing
        # world-readable admin home is repaired on the next reinit.
        _harden_admin_home(files, home=home, admin_username=admin_username, log=logger)

        # Non-fatal: the shared workspaces parent directory and its canonical
        # ACL (recursive over all workspaces). The ACL apply and the
        # parent-traversal re-grant are order-dependent, so they live in one
        # helper that documents and enforces the order (see #254).
        _setup_workspaces_directory(files, config, logger)

        # Non-fatal: the profile and rc fragments, written early as the agent's
        # are, so every later login shell (the dotfiles installer, mise, the user
        # install commands) reads them. The profile's entries are declarations:
        # enabled mise and npm paths, with user install commands' paths taking
        # precedence over them. A system install command that failed above
        # contributes none; a user install command that fails is dropped after
        # the batch, below.
        def profile_paths(failed_user: list[str]) -> list[str]:
            return (
                install_command_paths(
                    [name for name in vm_template.system_install_commands if name not in failed_system],
                    system_install_commands,
                    context=setup_context,
                )
                + (_mise_shims_path(home) if vm_template.mise_enabled else [])
                + (["~/.local/bin"] if admin.npm_enabled and admin.npm_packages else [])
                + install_command_paths(
                    [name for name in admin.user_install_commands if name not in failed_user],
                    user_install_commands,
                    context=setup_context,
                )
            )

        _write_agentworks_profile(files, profile_paths([]), logger, home=home, shell=admin_shell)
        rc_snippets = (
            [MISE_ACTIVATE_LINES]
            if vm_template.mise_enabled and admin.mise_activate
            else ["# mise activation disabled"]
        )
        _write_agentworks_rc(files, rc_snippets, logger, home=home, shell=admin_shell)

        # Non-fatal: mise config (written before dotfiles so dotfiles can override)
        if vm_template.mise_enabled and admin.mise_packages:
            _write_mise_config(files, admin.mise_packages, admin.mise_install_before, home, logger)

        # Non-fatal: git safe.directory wildcard (disables ownership checks for the
        # multi-user workspace model where agents access repos owned by admin)
        if admin.git_force_safe_directory:
            try:
                ensure_safe_directory_wildcard(files)
                output.info("Git safe.directory wildcard configured")
            except STEP_FAILURES as error:
                warn_step(logger, "git safe.directory setup failed", error)

        # Non-fatal: git credentials (before dotfiles and mise lockfile for private repos)
        configure_user_git_credentials(
            files.access,
            credential_requests,
            config,
            logger,
            target_role="admin",
        )

        # Non-fatal: dotfiles (can override mise config, can provide lockfile).
        if admin.dotfiles_source:
            assert admin_dotfiles_destination is not None
            sync_dotfiles(
                files,
                source=admin.dotfiles_source,
                destination=admin_dotfiles_destination,
                install_cmd=render_scalar_field(
                    type(admin),
                    "dotfiles_install_cmd",
                    admin.dotfiles_install_cmd,
                    setup_context,
                    location=f"admin/{admin_username}.dotfiles_install_cmd",
                ),
                shell=admin_shell,
                home=home,
                log=logger,
            )

        # Non-fatal: the mise lockfile and install (after git creds and dotfiles;
        # an explicit lockfile overrides the dotfiles').
        if vm_template.mise_enabled:
            install_mise(
                files,
                packages=admin.mise_packages,
                lockfile=admin.mise_lockfile,
                allow_unlocked=admin.mise_allow_unlocked,
                prune=admin.mise_prune_on_reinit,
                shell=admin_shell,
                home=home,
                log=logger,
            )

        # A dotfiles installer can replace an rc file, so the fragments' source
        # lines are ensured again before the install commands' login shells.
        _ensure_agentworks_files_sourced(files, logger, home=home, shell=admin_shell)

        if admin.npm_enabled:
            run_npm_install(
                files.access,
                admin.npm_packages,
                admin_shell,
                home,
                admin.npm_min_release_age_days,
                logger,
            )

        # Non-fatal: user install commands for admin user (may depend on mise and npm tools)
        failed_user = _run_install_commands(
            files,
            admin.user_install_commands,
            user_install_commands,
            admin_shell,
            home,
            logger,
            label="User install command",
            context=setup_context,
        )
        if failed_user:
            # A failed install command keeps no PATH entry in the profile.
            _write_agentworks_profile(files, profile_paths(failed_user), logger, home=home, shell=admin_shell)

        # Non-fatal, reinit only (a new VM has none): runs after dotfiles and the
        # install commands so nothing installed above can restore a link.
        if operation is VMInitializationOperation.VM_REINIT:
            _retire_workspace_tmuxinator_projects(db, vm_name, files, logger)

        # An install command can replace an rc file too.
        _ensure_agentworks_files_sourced(files, logger, home=home, shell=admin_shell)
    return vm_files.reserved | admin_files.reserved
