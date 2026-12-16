"""VM lifecycle management: create, list, start, stop, delete.

This package preserves the flat ``agentworks.vms.manager`` import surface
that predates the split into submodules (``_helpers``, ``boundary``,
``tailscale``, ``port_forward``, ``lifecycle``, ``reinit``, ``recover``,
``inspect``, ``power``, ``exec``): every name below is re-exported here
so ``from agentworks.vms.manager import create_vm`` (and the many
``agentworks.vms.manager.<name>`` attribute / monkeypatch references
across the codebase and test suite) keep working unchanged.

The four names imported from ``agentworks.vms.initializer`` are the
canonical entry point into that package from ``manager``: submodules that
call them (``lifecycle.py``'s ``create_vm``, ``reinit.py``'s ``reinit_vm``,
``recover.py``'s ``recover_vm``) do so via
``import agentworks.vms.manager as _mgr`` at call time rather than
importing these names directly, so that tests which monkeypatch e.g.
``agentworks.vms.manager.verify_tailscale_available`` affect every
internal caller, not just whichever submodule happened to hold its own
copy of the import.
"""

from __future__ import annotations

from agentworks.vms.initializer import (
    VMInitializationOperation,
    bootstrap_vm,
    run_initialization,
    verify_tailscale_available,
)

from ._helpers import (
    _SLUG_PROMPT,
    _guard_incomplete_vm,
    _human_bytes,
    _init_log_hint,
    _query_live_resources,
    _require_vm,
    _resolve_system_slug,
    _resolve_vm_admin_env_scopes,
    _resolve_workspace_for_vm,
    _vm_scope,
    _vm_secret_target,
    _VmAdminEnvScopes,
    operation_log,
    validate_slug,
)
from .boundary import (
    _live_vm_boundary,
    gated_vm_boundary,
    gated_vm_platform_channel_boundary,
    require_vm_ssh_boundary,
)
from .exec import exec_vm, shell_vm
from .inspect import (
    describe_vm,
    list_vms,
    render_vm_listing,
    vm_description,
    vm_listing,
)
from .lifecycle import create_vm
from .port_forward import port_forward_vm
from .power import delete_vm, rekey_vm, set_vm_desired_runtime_state, start_vm, stop_vm
from .recover import recover_vm
from .reinit import reinit_vm
from .release import confirm_vm_release, reconcile_release
from .runtime import (
    VMRuntimeContext,
    activate_vm_runtime,
    execute_vm_stop,
    observe_vm_runtime,
    prepare_vm_runtime,
)
from .scp import scp_vm
from .tailscale import (
    _await_tailnet,
    _is_tailscale_reachable,
    _tailscale_logout,
    _warned_tailscale_missing,
)
from .verification import VMConnectionVerification, verify_vm_connection

__all__ = [
    "_SLUG_PROMPT",
    "_VmAdminEnvScopes",
    "_await_tailnet",
    "_guard_incomplete_vm",
    "_human_bytes",
    "_init_log_hint",
    "_is_tailscale_reachable",
    "_live_vm_boundary",
    "_query_live_resources",
    "_require_vm",
    "_resolve_system_slug",
    "_resolve_vm_admin_env_scopes",
    "_resolve_workspace_for_vm",
    "_tailscale_logout",
    "_vm_scope",
    "_vm_secret_target",
    "_warned_tailscale_missing",
    "activate_vm_runtime",
    "execute_vm_stop",
    "observe_vm_runtime",
    "prepare_vm_runtime",
    "VMRuntimeContext",
    "bootstrap_vm",
    "confirm_vm_release",
    "create_vm",
    "delete_vm",
    "describe_vm",
    "exec_vm",
    "gated_vm_boundary",
    "gated_vm_platform_channel_boundary",
    "list_vms",
    "operation_log",
    "port_forward_vm",
    "recover_vm",
    "reinit_vm",
    "reconcile_release",
    "rekey_vm",
    "render_vm_listing",
    "require_vm_ssh_boundary",
    "run_initialization",
    "scp_vm",
    "shell_vm",
    "start_vm",
    "set_vm_desired_runtime_state",
    "stop_vm",
    "validate_slug",
    "verify_vm_connection",
    "verify_tailscale_available",
    "VMConnectionVerification",
    "VMInitializationOperation",
    "vm_description",
    "vm_listing",
]
