"""Shared low-level helpers for the ``vms.manager`` package.

Leaf module: everything here is self-contained (no imports from sibling
``manager`` submodules), so it carries zero risk of import cycles and is
safe for every other submodule to depend on.
"""

from __future__ import annotations

import contextlib
import re
from typing import TYPE_CHECKING, NamedTuple

from agentworks import output
from agentworks.db import SYSTEM_SLUG_KEY
from agentworks.env.merge import EmittedEnv
from agentworks.errors import NotFoundError, ValidationError
from agentworks.path_rendering import format_host_path

if TYPE_CHECKING:
    from collections.abc import Iterator
    from contextlib import AbstractContextManager
    from pathlib import Path

    from agentworks.capabilities.base import OperationScope
    from agentworks.config import Config
    from agentworks.db import Database, VMRow, VMStatus, WorkspaceRow
    from agentworks.env import EnvEntry
    from agentworks.resources import Registry
    from agentworks.secrets import SecretTarget
    from agentworks.vms.initializer.steps import InitLog


class _VmAdminEnvScopes(NamedTuple):
    """Per-scope env dicts for vm-level commands (shell, exec).

    The ``workspace`` field is ``None`` for vm-level commands without a
    workspace pin (``vm shell`` / ``vm exec`` without ``--workspace``).
    When set, workspace-template env enters the scope precedence ladder
    between vm and admin. ``emitted`` is what features emitted at these
    scopes, read once for both consumers.
    """

    vm: dict[str, EnvEntry]
    workspace: dict[str, EnvEntry] | None
    admin: dict[str, EnvEntry]
    emitted: EmittedEnv = EmittedEnv()


def _resolve_vm_admin_env_scopes(
    db: Database,
    registry: Registry,
    vm: VMRow,
    *,
    ws: WorkspaceRow | None = None,
) -> _VmAdminEnvScopes:
    """Resolve per-scope env dicts for vm-level commands (shell / exec).

    The vm-scope env comes from the VM's actual template (the
    ``vm.template`` DB row), NOT the config-time default, which may not
    match.

    When ``ws`` is supplied (``vm shell --workspace`` / ``vm exec
    --workspace``), the workspace template's env enters the chain.

    As a composition root it also warns once per request for each
    composed scope whose declared files differ from its record.
    """
    from agentworks.vms.templates import resolve_live_template as _resolve_vm_template

    vm_template = _resolve_vm_template(db, registry, vm.name, vm.template)

    ws_env: dict[str, EnvEntry] | None = None
    if ws is not None:
        # A stored instance layer can keep contributing after its selected
        # base disappears. A workspace without either still contributes an
        # empty scope, preserving copied-workspace compatibility.
        from agentworks.errors import ConfigError, NotFoundError
        from agentworks.instance_specs import ExplicitReplacementRequired, UnsupportedStoredOverlayError
        from agentworks.workspaces.templates import resolve_live_template, resolve_ws_template_env_or_empty

        try:
            ws_env = resolve_live_template(db, registry, ws.name, ws.template).env
        except ExplicitReplacementRequired as error:
            output.warn(
                f"{error}; using its base template for this environment operation."
                + (f"\n{error.hint}" if error.hint else "")
            )
            ws_env = resolve_ws_template_env_or_empty(registry, ws.template)
        except UnsupportedStoredOverlayError:
            output.warn(
                f"Stored workspace instance spec for {ws.name!r} requires a compatible or newer "
                "Agentworks release; using its base template for this environment operation."
            )
            ws_env = resolve_ws_template_env_or_empty(registry, ws.template)
        except (ValueError, ConfigError, NotFoundError):
            ws_env = {}

    from agentworks.env.scopes import emitted_env
    from agentworks.vms.admin_templates import resolve_live_template as resolve_admin_template

    admin_template = resolve_admin_template(db, registry, vm.name, vm.admin_template)
    scopes = _VmAdminEnvScopes(
        vm=vm_template.env,
        workspace=ws_env,
        admin=admin_template.env,
        emitted=emitted_env(db, vm=vm.name, workspace=ws.name if ws else None, agent=None),
    )
    from agentworks.interpolation import context_values

    _vm_secret_target(scopes, label=f"vm={vm.name}").validate_context(
        context_values(
            vm_name=vm.name,
            user=vm.admin_username,
            agent_name=None,
            workspace_name=ws.name if ws else None,
            workspace_dir=ws.workspace_path if ws else None,
        ),
    )
    from agentworks.declared_files.inspection import warn_if_pending, warn_if_workspace_pending

    warn_if_pending(db, registry, "vm", vm.name, {"vm": vm_template, "admin": admin_template})
    if ws is not None:
        warn_if_workspace_pending(db, registry, ws)
    return scopes


def _vm_secret_target(
    scopes: _VmAdminEnvScopes,
    *,
    label: str,
) -> SecretTarget:
    """Build the SecretTarget for VM-level commands from pre-resolved scopes.

    Callers resolve scopes via ``_resolve_vm_admin_env_scopes`` once and
    feed the result to BOTH this builder (for eager-resolve) and
    ``compose_env`` (for render) so the two consumers can't drift.
    """
    from agentworks.secrets import SecretTarget

    return SecretTarget(
        vm=scopes.vm,
        workspace=scopes.workspace,
        admin=scopes.admin,
        emitted=scopes.emitted,
        label=label,
    )


def _resolve_workspace_for_vm(
    db: Database,
    vm: VMRow,
    workspace_name: str | None,
) -> WorkspaceRow | None:
    """Resolve a ``--workspace`` flag against a target VM.

    Returns ``None`` when ``workspace_name`` is ``None``. Otherwise loads
    the workspace and validates that it belongs to ``vm``; cross-VM
    mismatch raises ``ValidationError`` upfront so the caller fails
    before any SSH work. Shared by ``shell_vm`` and ``exec_vm``; the
    agent variants do their own (authz-bearing) resolution in
    ``agents.manager``.
    """
    if workspace_name is None:
        return None
    ws = db.get_workspace(workspace_name)
    if ws is None:
        raise NotFoundError(
            f"workspace '{workspace_name}' not found",
            entity_kind="workspace",
            entity_name=workspace_name,
        )
    if ws.vm_name != vm.name:
        raise ValidationError(
            f"workspace '{workspace_name}' belongs to VM '{ws.vm_name}', not '{vm.name}'",
            entity_kind="workspace",
            entity_name=workspace_name,
        )
    return ws


# -- System slug --------------------------------------------------------

_SLUG_PROMPT = (
    "A system slug uniquely identifies this agentworks installation. It "
    "is used to namespace VMs and other resources so this install does "
    "not collide with others that share the same cloud account, Proxmox "
    "cluster, or Windows/Mac user. Leave blank if this install is the "
    "only one using its sites' backends. [system slug]"
)


def validate_slug(slug: str) -> None:
    """Slug format: 3-20 chars, lowercase alphanumeric plus dash, no
    leading/trailing dash. Passes Azure's naming rules (the strictest
    we target), therefore passes all of them.
    """
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,18}[a-z0-9]", slug):
        raise ValidationError(
            f"invalid system slug '{slug}'. Slugs are 3-20 characters, "
            "lowercase alphanumeric plus dash, with no leading or "
            "trailing dash."
        )


def _resolve_system_slug(db: Database) -> str | None:
    """The install's slug, prompting once at first interactive
    ``vm create``.

    The settings row distinguishes never-asked (absent) from declined
    (present, empty): a BLANK answer is a perfectly valid one ("no
    slug") and records the declined row, so the prompt fires once
    regardless of the answer and never again: no nudges, no
    reminders (an earlier shared-backend nudge that re-asked decliners
    was removed by maintainer ruling: the blank answer is final).
    Non-interactive runs never prompt and never write, so a later
    interactive create still asks.
    """
    stored = db.get_setting(SYSTEM_SLUG_KEY)
    if stored is not None:
        return stored or None
    if not output.is_interactive():
        return None
    answer = output.prompt(_SLUG_PROMPT, default="").strip()
    if not answer:
        db.set_setting(SYSTEM_SLUG_KEY, "")
        return None
    # Invalid input aborts the create before any state mutation; the
    # settings row stays absent, so the next create asks again.
    validate_slug(answer)
    db.set_setting(SYSTEM_SLUG_KEY, answer)
    return answer


def _init_log_hint(vm_name: str) -> str:
    """Return a log hint suffix like ' See log: <path>' or empty string."""
    from agentworks.execution import oplog

    logs = oplog.vm_logs(vm_name)
    return f" See log: {format_host_path(logs[0])}" if logs else ""


@contextlib.contextmanager
def operation_log(
    vm_name: str, command_stem: str, *, redactions: tuple[str, ...] = (), path: Path | None = None
) -> Iterator[InitLog]:
    """An operation log for ``command_stem``, closed on exit, with ``redactions`` registered before its first write.

    The log is written under the log directory, or to ``path`` when given
    (backup keeps its log beside the archive). Each write holds the log's
    lock, so threads of one command may share one log. Typed by the ``InitLog``
    protocol, which test doubles implement too.

    A close that fails while an error unwinds leaves that error in flight
    (:func:`keeping_primary_error`); one that fails after the operation
    completed raises as any write failure does.
    """
    from agentworks.execution.oplog import OperationLogFile

    log = OperationLogFile(vm_name, command_stem, redactions=redactions, path=path)
    with keeping_primary_error(contextlib.closing(log), label=f"the operation log {log.display_path}"):
        yield log


@contextlib.contextmanager
def keeping_primary_error[T](manager: AbstractContextManager[T], *, label: str) -> Iterator[T]:
    """``manager``, whose exit failing with ``OSError`` while an error unwinds leaves that error in flight.

    The exit's failure is noted on the error instead, naming ``label``, what
    ``manager`` is: the operation's own error, and the guidance it carries,
    are what the operator needs. An exit that fails after the body completed
    raises as it would without this.
    """
    entered = manager.__enter__()
    try:
        yield entered
    except BaseException as error:
        try:
            suppressed = manager.__exit__(type(error), error, error.__traceback__)
        except OSError as cleanup_error:
            error.add_note(f"Finishing {label} failed too: {cleanup_error}")
            suppressed = False
        if not suppressed:
            raise
    else:
        manager.__exit__(None, None, None)


def _require_known_power_state(status: VMStatus, name: str) -> None:
    """Refuse a VM whose power state the platform could not report (its API or placement host is unreachable)."""
    from agentworks.db import VMStatus
    from agentworks.errors import StateError

    if status is VMStatus.UNKNOWN:
        raise StateError(
            f"the platform could not report the power state of VM '{name}'",
            entity_kind="vm",
            entity_name=name,
            hint=f"Check the VM in its provider, or run 'agw vm describe {name}'.",
        )


def _guard_incomplete_vm(vm: VMRow, *, allow_failed_init: bool = False) -> None:
    """Block operations on a VM whose provisioning never completed, or whose initialization failed.

    Provisioning is complete only once create's Phase A passed the VM
    contract, so any other status (failed, or a pending or in-progress row a
    killed create left behind) is a VM that was never attested; only
    ``vm delete`` is supported there, and that is never softened.

    When ``allow_failed_init`` is True, an init-status failure becomes
    a non-fatal warning instead of a hard block. Used by operations
    that exist precisely so the operator can reach into the VM to
    diagnose or fix the cause of the init failure (e.g. ``vm shell``
    opening a session on a partially-initialized VM to apply a manual
    heal before re-running ``vm reinit``; ``vm exec`` running a one-shot
    diagnostic command).
    """
    from agentworks.db import InitStatus, ProvisioningStatus
    from agentworks.errors import StateError

    if vm.provisioning_status == ProvisioningStatus.FAILED.value:
        raise StateError(
            f"VM '{vm.name}' has failed provisioning.{_init_log_hint(vm.name)}",
            entity_kind="vm",
            entity_name=vm.name,
            hint="Only 'vm delete' is supported on a failed-provisioning VM.",
        )
    if vm.provisioning_status != ProvisioningStatus.COMPLETE.value:
        raise StateError(
            f"VM '{vm.name}' has not completed provisioning.{_init_log_hint(vm.name)}",
            entity_kind="vm",
            entity_name=vm.name,
            hint="Only 'vm delete' is supported on a VM whose provisioning did not complete.",
        )
    if vm.init_status == InitStatus.FAILED.value:
        if allow_failed_init:
            output.warn(
                f"VM '{vm.name}' has failed initialization.{_init_log_hint(vm.name)} "
                f"Continuing. Use 'vm reinit' to retry once the cause is resolved.",
            )
            return
        raise StateError(
            f"VM '{vm.name}' has failed initialization.{_init_log_hint(vm.name)}",
            entity_kind="vm",
            entity_name=vm.name,
            hint="Use 'vm reinit' to retry or 'vm delete' to remove.",
        )


_LIVE_RESOURCES_DEADLINE = 30
"""How long ``vm describe`` waits for the VM's live resources, in seconds; one dispatch."""

_LIVE_RESOURCES_SCRIPT = (
    "nproc && "
    "uptime | grep -oP 'load average: \\K[^,]+' && "
    "free -b | awk '/^Mem:/{print $2,$3} /^Swap:/{print $2,$3}' && "
    "df -h / | awk 'NR==2{print $2,$3,$5}'"
)


def _query_live_resources(db: Database, vm: VMRow, config: Config) -> dict[str, str] | None:
    """Query live resource usage from a VM: one request as the admin, bounded at 30 seconds.

    Describe leaves live resources out rather than failing: any outcome but
    ``Completed(0)`` with every line present is ``None``. A missing host-key
    record or an unsupported ssh client also says why.
    """
    import agentworks.execution as execution
    from agentworks import output
    from agentworks.errors import AgentworksError
    from agentworks.execution.access import Admin
    from agentworks.execution.errors import ClientUnsupported, TrustMissing
    from agentworks.execution.requests import Script, Shell
    from agentworks.execution.results import Completed
    from agentworks.terminal import sanitize_fact_line
    from agentworks.vms.manager.boundary import require_vm_ssh_boundary

    try:
        require_vm_ssh_boundary(db, config, vm)
        access = execution.vm_access(vm, config, Admin())
        result = access.run(Script(_LIVE_RESOURCES_SCRIPT, Shell.SH, deadline=_LIVE_RESOURCES_DEADLINE))
    except (TrustMissing, ClientUnsupported) as exc:
        output.warn(f"{exc}. {exc.hint}" if exc.hint else str(exc))
        return None
    except AgentworksError:
        return None
    if result.completion != Completed(0):
        return None

    # Guest output reaches the operator's terminal and JSON as is, so no control character survives.
    text = result.stdout.decode("utf-8", errors="replace").strip()
    lines = [sanitize_fact_line(line) for line in text.splitlines()]
    if len(lines) < 5:
        return None

    try:
        cpus = lines[0].strip()
        load_avg = lines[1].strip()
        mem_parts = lines[2].split()
        swap_parts = lines[3].split()
        disk_parts = lines[4].split()

        mem_total_b = int(mem_parts[0])
        mem_used_b = int(mem_parts[1])
        swap_total_b = int(swap_parts[0])
        swap_used_b = int(swap_parts[1])

        mem_pct = f"{mem_used_b * 100 // mem_total_b}%" if mem_total_b > 0 else "0%"
        swap_pct = f"{swap_used_b * 100 // swap_total_b}%" if swap_total_b > 0 else "0%"

        return {
            "cpus": cpus,
            "load_avg": load_avg,
            "mem_total": _human_bytes(mem_total_b),
            "mem_used": _human_bytes(mem_used_b),
            "mem_pct": mem_pct,
            "swap_total": _human_bytes(swap_total_b),
            "swap_used": _human_bytes(swap_used_b),
            "swap_pct": swap_pct,
            "disk_total": disk_parts[0],
            "disk_used": disk_parts[1],
            "disk_pct": disk_parts[2],
        }
    except (IndexError, ValueError):
        return None


def _human_bytes(b: int) -> str:
    """Format bytes as a human-readable string (e.g. 494M, 8.0G)."""
    if b < 1024:
        return f"{b}B"
    for unit in ("K", "M", "G", "T"):
        b_f = b / 1024
        if b_f < 1024 or unit == "T":
            return f"{b_f:.1f}{unit}" if b_f >= 10 else f"{b_f:.2f}{unit}"
        b = int(b_f)
    return f"{b}T"


def _require_vm(db: Database, name: str) -> VMRow:
    vm = db.get_vm(name)
    if vm is None:
        raise NotFoundError(
            f"VM '{name}' not found",
            entity_kind="vm",
            entity_name=name,
        )
    return vm


def _vm_scope(db: Database, vm_name: str) -> OperationScope:
    """The VM commands' shared VM-level operation scope: the operation
    is about the VM itself (the ``_workspace_scope`` /
    ``_session_scope`` siblings' shape at this level). The VM level's
    field rules (required vm; forbidden workspace, agent, session) are
    enforced by the scope's own constructor."""
    from agentworks.capabilities.base import OperationScope, ScopeLevel

    return OperationScope(
        level=ScopeLevel.VM,
        system_slug=db.get_setting(SYSTEM_SLUG_KEY) or None,
        vm=vm_name,
    )
