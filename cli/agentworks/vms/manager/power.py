"""VM power-state, deletion, and rekey commands."""

from __future__ import annotations

import contextlib
import sqlite3
from functools import partial
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.db import DesiredRuntimeState, VMStatus
from agentworks.errors import (
    AgentworksError,
    ConnectivityError,
    StateConflictError,
    StateError,
    UserAbort,
    ValidationError,
)
from agentworks.execution import trust
from agentworks.naming import MAX_SECRET_NAME_LENGTH, NAME_RE, validate_name
from agentworks.secrets.policy import require_exact_tty_interaction_policy

from ._helpers import _guard_incomplete_vm, _require_known_power_state, _require_vm, operation_log
from .boundary import _auth_key_boundary, _live_vm_boundary, _warn_legacy_release
from .tailscale import (
    VMNotAnswering,
    rekeyed_recorded_hint,
    rekeyed_unknown_outcome_hint,
    rekeyed_unread_address_hint,
    rekeyed_unwritten_address_hint,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from agentworks.db import Database, VMRow
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.vms.nodes import LiveVMNode

    from .runtime import VMRuntimeContext


def set_vm_desired_runtime_state(db: Database, *, name: str, state: str | DesiredRuntimeState) -> None:
    """Record VM intent without registry, credentials, or runtime work."""
    from agentworks.errors import ValidationError
    from agentworks.native_locks import native_locks
    from agentworks.native_locks.rows import vm_exclusive

    try:
        target = DesiredRuntimeState(state)
    except (ValueError, TypeError):
        raise ValidationError("invalid VM desired runtime state", entity_kind="vm", entity_name=name) from None
    selected = _require_vm(db, name)
    with native_locks(db.path, vm_exclusive(name)):
        db.set_vm_desired_runtime_state(name, target, expected_vm_uuid=selected.vm_uuid)


def start_vm(
    db: Database,
    config: Config,
    name: str,
    *,
    interaction: TtyInteractionPolicy,
) -> None:
    """Accept running intent, then start the retained VM and wait for it to answer.

    The intent is recorded first, whatever the observed state, so a crashed
    start does not leave the gate refusing to auto-resume a VM the operator
    asked to run. A VM with no host-key record is refused before that, since
    the wait could only fail; the refusal names ``agw vm recover``, which
    starts a stopped VM and reads its keys through the platform. A VM that
    does not answer fails with :class:`VMNotAnswering`, whose hint has the
    operator check the path with ``tailscale ping`` before allowing more
    time or running recover.
    """
    import agentworks.execution as execution
    import agentworks.vms.manager as _mgr

    from .runtime import start_vm_runtime

    require_exact_tty_interaction_policy(interaction)
    selected = _require_vm(db, name)
    # The wait reaches the VM at its tailnet address through
    # agentworks.execution, so a workstation off Tailscale or an unsupported
    # client refuses before anything is resolved or started.
    _mgr.verify_tailscale_available()
    execution.resolve_ssh()

    def accept() -> None:
        trust.require_record(name)
        db.set_vm_desired_runtime_state(name, DesiredRuntimeState.RUNNING, expected_vm_uuid=selected.vm_uuid)

    _run_power_change(
        db, config, selected, DesiredRuntimeState.RUNNING, accept, start_vm_runtime, interaction=interaction
    )


def stop_vm(
    db: Database,
    config: Config,
    name: str,
    *,
    interaction: TtyInteractionPolicy,
) -> None:
    """Accept stopped intent before provider work, preserving it on failure."""
    from .runtime import stop_vm_runtime

    require_exact_tty_interaction_policy(interaction)
    selected = _require_vm(db, name)

    def accept() -> None:
        db.set_vm_desired_runtime_state(name, DesiredRuntimeState.STOPPED, expected_vm_uuid=selected.vm_uuid)

    changed = _run_power_change(
        db, config, selected, DesiredRuntimeState.STOPPED, accept, stop_vm_runtime, interaction=interaction
    )
    if changed:
        output.result(f"VM '{name}' stopped")
    else:
        output.info(f"VM '{name}' is already stopped")


def _run_power_change(
    db: Database,
    config: Config,
    selected: VMRow,
    target: DesiredRuntimeState,
    accept: Callable[[], None],
    apply: Callable[[VMRuntimeContext], bool],
    *,
    interaction: TtyInteractionPolicy,
) -> bool:
    """Run a power change: record its ``target`` intent briefly, prepare unlocked, then apply under the vm exclusive.

    The intent is recorded under a brief vm exclusive of its own before any
    secret resolves, so it survives a failure in the preparation, as it did
    when the whole command ran under one lock. The gate secrets resolve and
    the provider is observed with nothing locked (step 5); the change itself
    runs under the vm exclusive, after the row the preparation last read is
    compared with the database. A refusal of that final set, busy or
    changed, says how to restore the intent the brief write replaced, while
    the VM stored under its name is still the one it recorded, with that
    intent.
    """
    from contextlib import ExitStack

    from agentworks.bootstrap import load_request_registry
    from agentworks.intent_restore import refused_after_intent, replaced_intent, while_recorded
    from agentworks.native_locks import NativeLockBusyError, native_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.recheck import require_vm_unchanged
    from agentworks.secrets.resolver import Resolver
    from agentworks.vms.nodes import live_vm_node

    from .runtime import prepare_vm_runtime

    request = vm_exclusive(selected.name)
    registry = load_request_registry(config, live_database=db)
    vm_node = live_vm_node(db, config, registry, selected)
    with native_locks(db.path, request):
        # Before the intent write; prepared runtime's own check comes after it.
        current = vm_node.reload_row()
        _guard_incomplete_vm(current)
        accept()
        # The VM as the write left it, under the same set: the one this command recorded its intent on.
        vm = _require_vm(db, selected.name)
    restore = replaced_intent("vm", selected.name, current.desired_runtime_state, target)
    resolver = Resolver(config, registry, interaction=interaction)
    context = None
    try:
        context = prepare_vm_runtime(db, config, registry, vm, resolve_secret=resolver.resolve_gate, vm_node=vm_node)
        with ExitStack() as final:
            try:
                final.enter_context(vm_node.locked(request))
                require_vm_unchanged(db, vm_node.row)
            except (NativeLockBusyError, StateConflictError) as refused:
                refused_after_intent(refused, while_recorded(restore, recorded=vm, stored=db.get_vm(selected.name)))
                raise
            return apply(context)
    finally:
        if context is not None:
            context.clear_values()
        resolver.close()


def delete_vm(
    db: Database,
    config: Config,
    name: str,
    *,
    force: bool = False,
    yes: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    """Delete the backend VM before removing its managed local resources.

    Child-count and confirmation checks run before binding or secret
    resolution, so a refused or declined delete prompts for and resolves
    nothing; ``interaction`` is checked before binding, whose failures are
    handled below and must not swallow a malformed argument. The binding
    resolves its secrets before the VM is locked; under
    the lock the VM row and the child counts the confirmation showed are
    read again, and a change refuses. Once the binding
    holds, the node is logged out of the tailnet through the platform's root
    channel, best effort, and the provider delete follows: whoever deletes a
    VM wants it gone, and ``vm rekey`` rejoins one whose delete then fails.
    Deletion never tears down individual workloads, which the provider delete
    ends, and starts the guest only as a side effect of the logout's hold: a
    WSL2 hold boots a stopped distro, unless the VM's intent is stopped, which
    admits no hold.

    Without ``force``, a row is removed only once its backend VM is deleted,
    because a removed row would leave a surviving backend VM with nothing to
    target it (#329): a binding failure (a broken backend, a removed site or
    plugin, an unresolvable secret) and a bound delete that raises (the
    ``VMPlatform.delete`` contract) both keep the row and the host-key
    record, with a hint naming the backend identifiers the row holds. With
    ``force`` the children go too, and the row and record go whatever kept
    the backend delete from completing, with a warning naming those
    identifiers. ``UserAbort`` always propagates and keeps the row.
    """
    import agentworks.vms.manager as _mgr
    from agentworks.native_locks import probe_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.vms.nodes import lock_through

    require_exact_tty_interaction_policy(interaction)
    vm = _require_vm(db, name)
    request = vm_exclusive(name)
    # A conflict refuses before the confirmation.
    probe_locks(db.path, request)

    # Check for workspaces (which contain agents and sessions)
    ws_count = db.count_workspaces_on_vm(name)
    ag_count = db.count_agents_on_vm(name)
    ts_count = db.count_sessions_on_vm(name)
    has_children = ws_count > 0 or ag_count > 0 or ts_count > 0

    if has_children and not force:
        parts = [f"{ws_count} workspace(s)"]
        if ag_count > 0:
            parts.append(f"{ag_count} agent(s)")
        if ts_count > 0:
            parts.append(f"{ts_count} session(s)")
        raise StateError(
            f"VM '{name}' has {', '.join(parts)}.",
            entity_kind="vm",
            entity_name=name,
            hint="Delete them first, or pass --force to also delete the children.",
        )

    if not yes:
        msg = f"Delete VM '{name}'?"
        if has_children:
            parts = [f"{ws_count} workspace(s)"]
            if ag_count > 0:
                parts.append(f"{ag_count} agent(s)")
            if ts_count > 0:
                parts.append(f"{ts_count} session(s)")
            msg += f" ({', '.join(parts)} will also be deleted)"
        if not output.confirm(msg):
            raise UserAbort("delete cancelled")

    from agentworks.recheck import require_unchanged, require_vm_unchanged

    # The binding resolves the site's secrets, so it runs before the lock.
    vm_node: LiveVMNode | None = None
    try:
        vm_node, ops_ctx = _live_vm_boundary(db, config, vm, interaction=interaction)
    except UserAbort:
        raise
    except Exception as e:
        # Preflight or build failure (unreachable API, missing tool,
        # stranded site, unset or unresolvable secret): nothing can reach
        # the backend, which may still run.
        if not force:
            refusal = StateError(
                f"VM '{name}' was not deleted: vm-site '{vm.site}' cannot be bound: {e}",
                entity_kind="vm",
                entity_name=name,
                hint=getattr(e, "hint", None),
            )
            refusal.add_hint(_finish_delete_hint(vm, fix="Fix the site", logged_out=False))
            raise refusal from e
        bind_failure: Exception | None = e
    else:
        bind_failure = None

    # A VM whose site could not be bound (``--force``) has no node to lock through.
    with lock_through(vm_node, db.path, request):
        # What the confirmation showed: the VM and the children it counted.
        require_vm_unchanged(db, vm)
        require_unchanged(
            "vm",
            name,
            (ws_count, ag_count, ts_count),
            (db.count_workspaces_on_vm(name), db.count_agents_on_vm(name), db.count_sessions_on_vm(name)),
        )
        vm = _require_vm(db, name)
        backend_left = False
        # Why a row with a tailnet address was not logged out, reported once the
        # row goes; None while nothing kept it from that. A row without one is
        # never logged out.
        not_logged_out: str | None = None
        if vm_node is None:
            not_logged_out = f"vm-site '{vm.site}' cannot be bound"
            _warn_backend_left(vm, f"vm-site '{vm.site}' cannot be bound: {bind_failure}")
            backend_left = True
        else:
            platform = vm_node.site.platform
            # The logout, best effort and inside a hold-only span: it wants the
            # VM up if it happens to be (the WSL2 hold boots a stopped distro),
            # but never gates, since a VM with stopped intent would refuse; such
            # a VM is not held either, since the hold could boot it. A platform
            # that cannot confirm the guest is this VM's is asked nothing (the
            # helper reads its status first), and its delete below refuses or
            # finds the guest gone.
            if vm.tailscale_host:
                logout_ran = False
                try:
                    with vm_node.hold_active():
                        not_logged_out = _mgr._tailscale_logout(vm, platform, ops_ctx)
                        logout_ran = True
                except UserAbort:
                    raise
                except Exception as e:
                    # A hold that fails only as it is released, after the logout
                    # ran, leaves the logout's own result standing: the delete
                    # below ends the VM the hold was keeping up.
                    if not logout_ran:
                        not_logged_out = f"the VM could not be held for its logout ({e})"
            # NOT best-effort: a platform delete that cannot remove the backend
            # VM raises (VMPlatform.delete), which keeps the row unless forced.
            try:
                platform.delete(vm, ops_ctx)
            except UserAbort:
                raise
            except Exception as failure:
                if not force:
                    if isinstance(failure, AgentworksError):
                        failure.add_hint(
                            _finish_delete_hint(
                                vm,
                                fix="Fix what the provider refused",
                                logged_out=bool(vm.tailscale_host) and not_logged_out is None,
                            )
                        )
                    raise
                _warn_backend_left(vm, str(failure))
                backend_left = True
        if vm.tailscale_host and not_logged_out is not None:
            _warn_not_logged_out(vm, not_logged_out)

        # Clean up logs
        from agentworks.execution import oplog

        vm_logs = oplog.vm_logs(name)
        for log in vm_logs:
            log.unlink(missing_ok=True)
        if vm_logs:
            output.info(f"Cleaned up {len(vm_logs)} log(s)")

        for workspace in db.list_workspaces(vm_name=name):
            # Check the character grammar directly. validate_name's creation-time
            # double-hyphen rule would strand safe legacy artifacts.
            if NAME_RE.fullmatch(workspace.name) is None:
                output.warn("skipping VS Code workspace artifact for an invalid persisted workspace name")
                continue
            vscode_path = config.paths.vscode_workspaces / f"{workspace.name}.code-workspace"
            vscode_path.unlink(missing_ok=True)

        # Remove from DB (cascades workspaces and agents), then rebuild SSH config
        db.delete_vm(name)

        from agentworks.ssh_config import sync_ssh_config_or_warn

        # The store file goes whenever the VM's row goes, and the SSH config is
        # rebuilt even if that removal raises; a failed rebuild only warns, as
        # the delete is done. Reaching here means the platform delete succeeded
        # (it raises, keeping the row and the record, when it cannot remove the
        # backend VM) or --force removed a row whose backend was not deleted.
        try:
            trust.remove(name)
        finally:
            sync_ssh_config_or_warn(config, db)
        output.result(f"VM '{name}' removed; its backend was not deleted" if backend_left else f"VM '{name}' deleted")


def _finish_delete_hint(vm: VMRow, *, fix: str, logged_out: bool) -> str:
    """How to finish a delete whose backend was not deleted, then, after a logout, how to undo it instead."""
    hint = (
        f"{fix} and run 'agw vm delete {vm.name}' again, or remove its backend yourself "
        f"{_backend_named(vm)} and run 'agw vm delete {vm.name} --force'."
    )
    if logged_out:
        hint += (
            f" The VM was logged out of Tailscale before its delete failed; to put it back on Tailscale "
            f"instead, run 'agw vm rekey {vm.name}'."
        )
    return hint


def _warn_not_logged_out(vm: VMRow, reason: str) -> None:
    """The warning for a deleted VM whose Tailscale node was not logged out, so may still be listed."""
    context = f"VM '{vm.name}'"
    if vm.tailscale_host:
        context += f" at recorded tailnet address '{vm.tailscale_host}'"
    output.warn(
        f"Tailscale logout for {context} was not confirmed: {reason}. Its assigned node name is not recorded; "
        "identify and confirm this VM's device in the Tailscale admin console before removing it."
    )


def _warn_backend_left(vm: VMRow, reason: str) -> None:
    """The warning ``--force`` gives for a row it removes whose backend was not deleted."""
    output.warn(
        f"The backend of VM '{vm.name}' was not deleted ({reason}). It may still run "
        f"{_backend_named(vm)}; remove it there."
    )


def _backend_named(vm: VMRow) -> str:
    """Where to find a VM's backend by hand: its site, the hostname platforms name or tag it with, and its metadata."""
    identifiers = [f"hostname '{vm.hostname}'"]
    identifiers += [f"{key} '{value}'" for key, value in sorted(vm.platform_metadata.items())]
    return f"on vm-site '{vm.site}' ({', '.join(identifiers)})"


def _give_rekey_guidance(error: AgentworksError, guidance: str) -> None:
    """Mark ``error`` unsafe to rerun and give it the rekey's ``guidance``.

    The guidance replaces a request's retry guidance, which is about that one
    request and would contradict it, and follows any other hint (a refused
    key's repair, say).
    """
    from agentworks.execution.errors import ExecutionIncomplete

    error.rerun_safe = False
    if isinstance(error, ExecutionIncomplete) and error.hint_is_retry_guidance:
        error.hint = guidance
    else:
        error.add_hint(guidance)


def rekey_vm(
    db: Database,
    config: Config,
    name: str,
    *,
    wait_for_share: bool = False,
    secret: str | None = None,
    prompt: bool = False,
    accept_routes: bool = True,
    hostname_prefix: str = "",
    interaction: TtyInteractionPolicy,
) -> None:
    """Assign a new Tailscale auth key to a VM (logout + rejoin).

    Useful for rotating keys or switching tailnets. The rekey script runs
    through the platform's root channel, which works without the VM's
    Tailscale, since its connectivity drops during the operation; then the
    new address is settled, recorded, and waited on over SSH.

    Orchestrated: the walk roots the VM-TEMPLATE node beside the live VM node
    (:func:`_auth_key_boundary`), because the new auth key IS this command's
    planned op, and it joins the ONE boundary resolve. The running check stays
    past the boundary (a backend status read; on proxmox it needs the token),
    and the activation gate opens AFTER it: a not-running VM errors before any
    gate, so rekey never auto-starts one outside the race of a VM stopping in
    between.

    ``secret`` selects a declared replacement key for this operation only;
    ``prompt`` forces terminal entry of the template's key instead. Both are
    checked here, before anything is touched, and applied in the boundary,
    which resolves before the VM is locked. Only
    ``--wait-for-share``'s pause asks anything under the lock: it is about
    the rekey in progress.
    """
    import agentworks.execution as execution
    import agentworks.vms.manager as _mgr
    from agentworks.capabilities.vm_platform.tailscale_join import settle_tailnet_address
    from agentworks.execution import reachability
    from agentworks.execution.access import Admin
    from agentworks.execution.root_script import ChannelUnreachable
    from agentworks.orchestration.activation import activation_gate
    from agentworks.ssh_config import sync_ssh_config_or_warn
    from agentworks.vms import recovery

    require_exact_tty_interaction_policy(interaction)
    from agentworks.vms.tailscale_settings import configure_tailscale, node_name

    tailscale_hostname = node_name(name, hostname_prefix)
    if secret is not None and prompt:
        raise ValidationError("--secret and --prompt are mutually exclusive")
    if secret is not None:
        validate_name(secret, max_length=MAX_SECRET_NAME_LENGTH)

    from agentworks.native_locks import probe_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.recheck import require_vm_unchanged

    vm = _require_vm(db, name)
    probe_locks(db.path, vm_exclusive(name))
    _guard_incomplete_vm(vm)
    _warn_legacy_release(vm)
    # Before the auth key resolves: a rekey with no host-key record would spend
    # the new key and record the new address before its reconnect check raised.
    trust.require_record(name)
    # The settle reads the new address from the VM, but the final wait reaches
    # it over the tailnet, so a workstation off Tailscale is refused before the
    # key is spent, as recover refuses it.
    _mgr.verify_tailscale_available()
    # The final wait runs through agentworks.execution: an unsupported client
    # refuses before a secret or the platform is touched.
    execution.resolve_ssh()

    with contextlib.ExitStack() as cleanup:
        # The auth key and the site's secrets resolve, with ``--prompt``'s entry,
        # before the VM is locked; under the lock the VM row is read again.
        vm_node, resolver, ops_ctx, auth_key = _auth_key_boundary(
            db, config, vm, secret=secret, prompt=prompt, interaction=interaction
        )
        cleanup.callback(resolver.close)
        # Sanctioned to prompt: --wait-for-share pauses about the rekey in progress.
        cleanup.enter_context(vm_node.locked(vm_exclusive(name), prompts=True))
        require_vm_unchanged(db, vm)
        vm = _require_vm(db, name)
        _guard_incomplete_vm(vm)
        platform = vm_node.site.platform
        status = platform.status(vm, ops_ctx)
        _require_known_power_state(status, name)
        if status != VMStatus.RUNNING:
            raise StateError(
                f"VM '{name}' is not running (status: {status.value})",
                entity_kind="vm",
                entity_name=name,
            )

        # The log has the key in its redaction set before its first write. The
        # activation gate converges power state (a race from the running check
        # above), then holds the VM for the rekey's duration (WSL2 anchors the
        # distro against vmIdleTimeout through the script's pauses). A VM whose
        # intent is stopped admits no hold, since a hold could boot it, so a
        # running one is rekeyed without a hold: on WSL2 it can idle out between calls.
        # Boundary-then-gate means the gate callback SERVES the boundary's cached
        # values, never resolves or seeds: the union covers the gate secrets, and
        # ``Resolver.get`` refuses anything outside it.
        rekeyed = False
        try:
            with (
                operation_log(name, "rekey", redactions=(auth_key,)) as logger,
                output.section(f"Rekeying '{name}'"),
                activation_gate(vm_node, resolver.get),
            ):
                output.info("Logging out and joining the tailnet with the new key (about a minute)...")
                logger.step("Rekey")
                try:
                    result = recovery.rekey(
                        platform, vm, ops_ctx, auth_key=auth_key, hostname=tailscale_hostname, log=logger.record
                    )
                except ChannelUnreachable as error:
                    # The script never ran, so the node is as it was: once the channel's own hint gets the VM
                    # answering, the rekey itself is what is left to do.
                    # Not a rebuilt command line: one that dropped any option, a global one included, would
                    # change the key, the pause or the interaction policy of the retry.
                    error.add_hint(
                        f"Once it answers, run the same 'agw vm rekey {name}' command again, "
                        "with every option you gave it."
                    )
                    raise
                except AgentworksError as error:
                    # ChannelUnreachable is the one failure taken to prove the script never ran. Others
                    # can too (a refused key or a changed host key over a public address), but any of
                    # them is treated as having possibly spent the key, which is the conservative side.
                    _give_rekey_guidance(error, rekeyed_unknown_outcome_hint(platform, name))
                    raise
                except OSError as error:
                    # Recording the script's result in the operation log, say: the script may have run all the same.
                    failure = StateError(
                        f"the rekey script on VM '{name}' may have run, but the rekey failed locally: {error}",
                        entity_kind="vm",
                        entity_name=name,
                        hint=rekeyed_unknown_outcome_hint(platform, name),
                    )
                    failure.rerun_safe = False
                    raise failure from error
                # The script has run, so the auth key is spent: every agentworks error from here is marked
                # unsafe to rerun, and so is a local failure (the state database, the operation log), raised
                # typed for that. Recovery rejoins with the template's key, so the way forward from an unread
                # address depends on which key this was.
                key_option = f"--secret {secret}" if secret is not None else "--prompt" if prompt else None
                unread_hint = rekeyed_unread_address_hint(
                    platform, name, accept_routes=accept_routes, key_option=key_option, wait_for_share=wait_for_share
                )
                new_ip: str | None = None
                recorded_ip: str | None = None
                try:
                    # A failed or unknown result says nothing certain about the node, so its hint is to look first.
                    recovery.require_success(
                        result,
                        script="rekey",
                        vm_name=name,
                        hint=(
                            f"The requested Tailscale node name was '{tailscale_hostname}'; "
                            "its assigned name may differ. "
                            f"{rekeyed_unknown_outcome_hint(platform, name)}"
                        ),
                    )
                    try:
                        new_ip = settle_tailnet_address(
                            partial(platform.run_as_root, vm, ops_ctx),
                            node=tailscale_hostname,
                            rerun_hint=unread_hint,
                            log=logger.record,
                        )
                    except ConnectivityError:
                        raise  # settle gives every one of these the unread guidance
                    except AgentworksError as error:
                        # A provider's own failure (an API error, a refused token) passes through settle untouched.
                        error.add_hint(unread_hint)
                        raise

                    # Update DB and SSH config with the new IP (correct regardless of
                    # reachability: the old IP is definitely dead after logout)
                    db.update_vm_tailscale(name, new_ip)
                    recorded_ip = new_ip
                    sync_ssh_config_or_warn(config, db)
                    db.insert_vm_event(name, "rekey", f"new_ip={new_ip}")

                    # If the operator needs to share the VM back, pause before connectivity check
                    if wait_for_share:
                        output.pause("Share the VM back to your tailnet, then press Enter to verify connectivity...")

                    output.info(f"Verifying SSH to {new_ip}...")
                    access = execution.vm_access(_require_vm(db, name), config, Admin(), log=logger.record)
                    # The new address is recorded either way: the old one died with the logout.
                    if not reachability.wait(access, wording=reachability.Wording.RECONNECT):
                        raise VMNotAnswering(
                            name, new_ip, hint=rekeyed_recorded_hint(name, new_ip, accept_routes=accept_routes)
                        )
                    configure_tailscale(
                        access, accept_routes=accept_routes, requested_hostname=tailscale_hostname, log=logger
                    )
                except AgentworksError as error:
                    # Once the new address is recorded, every error gets the rekey's way forward; the wait's own
                    # VMNotAnswering already carries it. Before the record, the script's result and the address
                    # read raise with the rekey's own hints.
                    if recorded_ip is not None and not isinstance(error, VMNotAnswering):
                        _give_rekey_guidance(
                            error, rekeyed_recorded_hint(name, recorded_ip, accept_routes=accept_routes)
                        )
                    error.rerun_safe = False
                    raise
                except (sqlite3.Error, OSError) as error:
                    # The driver's reason is in the message: a locked database and a full disk call for
                    # different fixes. How far the rekey got picks the guidance.
                    if recorded_ip is not None:
                        message = f"VM '{name}' rejoined the tailnet at {recorded_ip}, which is recorded, but then"
                        hint = rekeyed_recorded_hint(name, recorded_ip, accept_routes=accept_routes)
                    elif new_ip is not None:
                        message = f"VM '{name}' rejoined the tailnet at {new_ip}, but before it was recorded"
                        hint = rekeyed_unwritten_address_hint(
                            name, new_ip, accept_routes=accept_routes, wait_for_share=wait_for_share
                        )
                    else:
                        message = f"the rekey script on VM '{name}' succeeded, but before its new address was read"
                        hint = unread_hint
                    failure = StateError(
                        f"{message} the rekey failed locally: {error}", entity_kind="vm", entity_name=name, hint=hint
                    )
                    failure.rerun_safe = False
                    raise failure from error
                rekeyed = True
                output.result(f"VM '{name}' rekeyed successfully. Tailscale IP: {new_ip}")
        except OSError as error:
            # Closing the operation log after the rekey completed, say. A failure while an error unwinds
            # keeps that error (``operation_log``), so only the completed rekey's tail reaches here.
            if not rekeyed:
                raise
            failure = StateError(
                f"VM '{name}' was rekeyed, but finishing the command failed: {error}",
                entity_kind="vm",
                entity_name=name,
            )
            failure.rerun_safe = False
            raise failure from error
