"""Session lifecycle orchestration.

This package was split from a single ``sessions/manager.py`` module (once the
largest module in the repo). The public import path
``agentworks.sessions.manager`` is preserved: the service-layer functions and
the handful of privates the test suite imports are re-exported here.

Internal submodules reach cross-module helpers through this package object
(``import agentworks.sessions.manager as _mgr`` then ``_mgr.NAME(...)``) rather
than binding them with ``from ... import NAME``. The reads are deferred to call
time, so the tests' monkeypatches on this namespace (for example
``agentworks.sessions.manager._require_workspace``) intercept the internal call
paths, and the partially-initialized package during import is never a problem.
"""

from __future__ import annotations

from ._batch import restart_sessions as restart_sessions
from ._batch import start_sessions as start_sessions
from ._batch import stop_sessions as stop_sessions
from ._create import (
    create_session as create_session,
)
from ._delete import (
    delete_session as delete_session,
)
from ._env import (
    _display_harness_integration as _display_harness_integration,
)
from ._env import (
    _display_live_harness_integration as _display_live_harness_integration,
)
from ._env import (
    _display_registry as _display_registry,
)
from ._env import (
    _resolve_session_env as _resolve_session_env,
)
from ._env import (
    _resolve_session_env_scopes as _resolve_session_env_scopes,
)
from ._env import (
    _resolve_template as _resolve_template,
)
from ._env import (
    _run_session_features as _run_session_features,
)
from ._env import (
    _session_context_values as _session_context_values,
)
from ._env import (
    _session_secret_target as _session_secret_target,
)
from ._env import (
    _session_secret_target_pre_create as _session_secret_target_pre_create,
)
from ._intent import (
    accept_session_runtime_state as accept_session_runtime_state,
)
from ._intent import (
    set_session_desired_runtime_state as set_session_desired_runtime_state,
)
from ._lifecycle import (
    _teardown_session as _teardown_session,
)
from ._lifecycle import (
    restart_all_sessions as restart_all_sessions,
)
from ._lifecycle import (
    restart_session as restart_session,
)
from ._lifecycle import (
    start_all_sessions as start_all_sessions,
)
from ._lifecycle import (
    start_session as start_session,
)
from ._lifecycle import (
    stop_all_sessions as stop_all_sessions,
)
from ._lifecycle import (
    stop_session as stop_session,
)
from ._logs import (
    session_logs as session_logs,
)
from ._pids import (
    _ensure_pid as _ensure_pid,
)
from ._pids import (
    _identity_access as _identity_access,
)
from ._pids import (
    _needs_repair as _needs_repair,
)
from ._pids import (
    _prove_stored_runtime_absent as _prove_stored_runtime_absent,
)
from ._pids import (
    _repair_session_pid as _repair_session_pid,
)
from ._pids import (
    _resolve_session_linux_user as _resolve_session_linux_user,
)
from ._pids import (
    _session_access as _session_access,
)
from ._pids import (
    _validated_observed_boot_id as _validated_observed_boot_id,
)
from ._pids import (
    _validated_stored_boot_id as _validated_stored_boot_id,
)
from ._pids import (
    _validated_stored_start_ticks as _validated_stored_start_ticks,
)
from ._pids import (
    _verified_session_access as _verified_session_access,
)
from ._pids import (
    ensure_pids_batch as ensure_pids_batch,
)
from ._prompts import (
    _prompt_mode_choice as _prompt_mode_choice,
)
from ._prompts import (
    _prompt_vm as _prompt_vm,
)
from ._prompts import (
    _prompt_workspace_choice as _prompt_workspace_choice,
)
from ._queries import (
    attach_session as attach_session,
)
from ._queries import (
    describe_session as describe_session,
)
from ._queries import (
    list_sessions as list_sessions,
)
from ._queries import (
    render_session_description as render_session_description,
)
from ._queries import (
    render_session_listing as render_session_listing,
)
from ._queries import (
    session_description as session_description,
)
from ._queries import (
    session_listing as session_listing,
)
from ._scope import (
    _filter_sessions_with_registry as _filter_sessions_with_registry,
)
from ._scope import (
    _prepare_vm as _prepare_vm,
)
from ._scope import (
    _require_session as _require_session,
)
from ._scope import (
    _require_vm_for_workspace as _require_vm_for_workspace,
)
from ._scope import (
    _require_workspace as _require_workspace,
)
from ._scope import (
    _session_scope as _session_scope,
)
from ._scope import (
    filter_sessions as filter_sessions,
)
from ._status import (
    _check_dedicated_session as _check_dedicated_session,
)
from ._status import (
    _get_boot_id as _get_boot_id,
)
from ._status import (
    _legacy_session_status as _legacy_session_status,
)
from ._status import (
    _legacy_session_status_error as _legacy_session_status_error,
)
from ._status import (
    _pid_presence as _pid_presence,
)
from ._status import (
    batch_check_status as batch_check_status,
)
from ._status import (
    check_session_status as check_session_status,
)
from ._status import (
    observe_session_statuses as observe_session_statuses,
)
from ._status import (
    owner_run_command as owner_run_command,
)
from ._tmux_server import (
    SessionTmuxServer as SessionTmuxServer,
)
from ._tmux_server import (
    require_session_tmux_server as require_session_tmux_server,
)
from ._tmux_server import (
    resolve_session_tmux_server as resolve_session_tmux_server,
)

__all__ = [
    "start_sessions",
    "restart_sessions",
    "stop_sessions",
    "create_session",
    "set_session_desired_runtime_state",
    "describe_session",
    "list_sessions",
    "stop_session",
    "stop_all_sessions",
    "start_session",
    "start_all_sessions",
    "restart_session",
    "restart_all_sessions",
    "delete_session",
    "attach_session",
    "session_logs",
    "session_description",
    "session_listing",
    "render_session_description",
    "check_session_status",
    "batch_check_status",
    "observe_session_statuses",
    "SessionTmuxServer",
    "resolve_session_tmux_server",
    "require_session_tmux_server",
    "ensure_pids_batch",
    "filter_sessions",
    "_ensure_pid",
    "_resolve_template",
    "_session_secret_target",
    "_session_secret_target_pre_create",
    "_require_workspace",
]

from ._execute import execute_session_start as execute_session_start
from ._runtime import (
    PreparedSessionLaunch as PreparedSessionLaunch,
)
from ._runtime import (
    PreparedSessionStop as PreparedSessionStop,
)
from ._runtime import (
    SessionLaunchDefinition as SessionLaunchDefinition,
)
from ._runtime import (
    execute_session_stop as execute_session_stop,
)
from ._runtime import (
    observe_session_runtime as observe_session_runtime,
)
from ._runtime import (
    prepare_session_definition as prepare_session_definition,
)
from ._runtime import (
    prepare_session_launch as prepare_session_launch,
)
from ._runtime import (
    prepare_session_stop as prepare_session_stop,
)
from ._runtime import (
    require_launch_inputs_unchanged as require_launch_inputs_unchanged,
)
from ._runtime import (
    validate_session_observed_policy as validate_session_observed_policy,
)
from ._runtime import (
    validate_session_values as validate_session_values,
)
