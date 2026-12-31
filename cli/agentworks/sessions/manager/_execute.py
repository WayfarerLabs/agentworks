"""Execute prepared session launches using invocation-owned secret values."""

from __future__ import annotations

from typing import TYPE_CHECKING

import agentworks.sessions.manager as _mgr
from agentworks import output
from agentworks.capabilities.base import RunContext
from agentworks.capabilities.harness_integration import require_implemented_start
from agentworks.db import PID_STOPPED, SessionMode, SessionStatus
from agentworks.env.record import write_env
from agentworks.errors import ExternalError, StateError
from agentworks.orchestration.secrets import ScopedSecrets
from agentworks.owner_setup.outcomes import redacted_errors
from agentworks.sessions.manager._lifecycle import (
    _mark_runtime_unknown,
)
from agentworks.sessions.manager._tmux_server import resolve_session_tmux_server
from agentworks.sessions.tmux import access_run_command
from agentworks.vms.manager import operation_log

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.sessions.manager._runtime import PreparedSessionLaunch
    from agentworks.vms.initializer.steps import InitLog


def execute_session_start(
    prepared: PreparedSessionLaunch,
    *,
    secret_values: Mapping[str, str],
    graph_secret_values: Mapping[str, str],
    logger: InitLog | None = None,
) -> bool:
    """Launch or recover after the complete workload boundary has succeeded.

    Every request, from the first observation on, runs on accesses that log to
    the operation's own log, with the operation's secrets redacted.
    """
    definition = prepared.definition
    redactions = tuple(dict.fromkeys((*graph_secret_values.values(), *secret_values.values())))
    operation = "restart" if definition.replace_running else "start"
    if logger is not None:
        with redacted_errors(redactions, entity_kind="session"):
            return _execute_session_start(
                prepared,
                secret_values=secret_values,
                graph_secret_values=graph_secret_values,
                logger=logger,
                operation=operation,
            )
    with (
        redacted_errors(redactions, entity_kind="session"),
        operation_log(definition.vm.name, f"session-{operation}", redactions=redactions) as logger,
    ):
        return _execute_session_start(
            prepared,
            secret_values=secret_values,
            graph_secret_values=graph_secret_values,
            logger=logger,
            operation=operation,
        )


def _execute_session_start(
    prepared: PreparedSessionLaunch,
    *,
    secret_values: Mapping[str, str],
    graph_secret_values: Mapping[str, str],
    logger: InitLog,
    operation: str,
) -> bool:
    """The start itself, ``operation`` (``start`` or ``restart``), inside its log and its redaction of launch errors."""
    from agentworks.sessions.tmux import create_session as create_tmux_session
    from agentworks.sessions.tmux import deploy_restricted_config

    definition = prepared.definition
    db, config, registry = definition.db, definition.config, definition.registry
    from agentworks.sessions.manager._runtime import require_session_launch_identity

    session = require_session_launch_identity(definition)
    server = resolve_session_tmux_server(db, session)
    ws, vm = definition.workspace, definition.vm
    name, template, session_node, scope = session.name, definition.template, definition.session_node, definition.scope
    replace_running, force, intent = definition.replace_running, definition.force, definition.intent
    running_restart_authorized = definition.running_restart_authorized
    is_admin, is_legacy = session.mode == SessionMode.ADMIN.value, prepared.legacy
    # The prepared owner's access already proved direct SSH as an agent; these log to the operation.
    session_access = _mgr._session_access(session, vm=vm, config=config, db=db, logger=logger)
    admin_access = session_access if is_admin else _mgr._identity_access(vm, config, None, logger=logger)
    from agentworks.sessions.manager._runtime import observe_session_runtime
    from agentworks.sessions.manager._runtime_observation import checkpoint_session_identity

    if prepared.checkpoint_only:
        checkpoint_session_identity(db, session, vm=vm, admin=admin_access, server=server)
    observed_now = observe_session_runtime(session, admin=admin_access, server=server)
    if observed_now is SessionStatus.UNKNOWN:
        raise StateError("session runtime became unknown before execution", entity_kind="session", entity_name=name)
    if observed_now is SessionStatus.RUNNING and prepared.observed_status is not SessionStatus.RUNNING:
        raise StateError("session became running after preparation", entity_kind="session", entity_name=name)
    if prepared.recovered_startup and not prepared.requires_launch and observed_now is not SessionStatus.RUNNING:
        raise StateError(
            "session startup recovery observation changed; retry preparation", entity_kind="session", entity_name=name
        )
    _mgr.validate_session_observed_policy(
        session,
        observed_now,
        replace_running=replace_running,
        force=force,
        intent=intent,
        running_restart_authorized=running_restart_authorized,
    )
    if prepared.noop and observed_now is not SessionStatus.RUNNING:
        raise StateError("session stopped after no-op preparation", entity_kind="session", entity_name=name)
    if prepared.noop:
        output.result(f"Session '{name}' is already running")
        return False
    # Evidence repair is deferred until every eligible workload has valid values.
    if not is_legacy or session.pid in {None, PID_STOPPED}:
        session = _mgr._ensure_pid(session, admin=admin_access, db=db)
        # Repair can give an old admin row its dedicated socket.
        server = resolve_session_tmux_server(db, session)
        is_legacy = server is None
    status = _mgr.check_session_status(session, admin=admin_access, server=server) if not is_legacy else observed_now
    if status is SessionStatus.UNKNOWN:
        raise StateError("session runtime became unknown before execution", entity_kind="session", entity_name=name)
    if status is SessionStatus.RUNNING and prepared.observed_status is not SessionStatus.RUNNING:
        raise StateError("session became running after preparation", entity_kind="session", entity_name=name)
    if prepared.recovered_startup and not prepared.requires_launch and status is not SessionStatus.RUNNING:
        raise StateError(
            "session startup recovery observation changed after evidence repair",
            entity_kind="session",
            entity_name=name,
        )
    _mgr.validate_session_observed_policy(
        session,
        status,
        replace_running=replace_running,
        force=force,
        intent=intent,
        running_restart_authorized=running_restart_authorized,
    )
    recovered_startup = prepared.recovered_startup
    session_run_command = access_run_command(session_access, deadline=None, elevated=False)
    if recovered_startup and status is SessionStatus.RUNNING and not replace_running:
        from agentworks.sessions.tmux import (
            ProbeStatus,
            capture_tmux_server_fingerprint,
            finalize_session_start,
            require_socket_path,
        )

        if server is None:
            raise StateError(
                f"session '{name}' has no dedicated tmux socket for startup recovery",
                entity_kind="session",
                entity_name=name,
            )
        socket_path = server.socket_path
        require_socket_path(socket_path, run_command=session_run_command)
        probe = capture_tmux_server_fingerprint(run_command=session_run_command, socket_path=socket_path)
        observed = probe.fingerprint
        if (
            probe.status is not ProbeStatus.PRESENT
            or observed is None
            or (observed.pid, observed.boot_id, observed.start_ticks)
            != (session.pid, session.boot_id, session.tmux_server_start_ticks)
        ):
            raise StateError(
                f"session '{name}' runtime identity changed before startup recovery",
                entity_kind="session",
                entity_name=name,
                hint="Inspect the current runtime; no startup settings were changed.",
            )

        finalize_session_start(
            name,
            run_command=session_run_command,
            socket_path=socket_path,
            redactions=logger.redactions,
        )
        output.result(f"Session '{name}' startup recovered")
        return True

    from agentworks.artifacts.session import (
        commit_session_artifacts,
        prepare_session_artifacts,
        stage_session_artifacts,
        validate_session_application,
    )
    from agentworks.artifacts.state import capture_owner

    linux_user = _mgr._resolve_session_linux_user(db, session, vm)
    session_env = _mgr._compose_session_env(
        registry,
        definition.env_scopes,
        values=secret_values,
        vm=vm,
        ws=ws,
        session_name=name,
        mode=SessionMode(session.mode),
        agent_name=session.agent_name,
        linux_user=linux_user,
    )
    declared_artifacts = capture_owner(registry, "session", name, "session", template.artifacts)
    # Before the new launch has anything and before the old runtime is touched: a feature that
    # refuses the launch leaves a running session as it was.
    launch = _mgr._run_session_features(
        registry,
        session_node.features,
        session_env=session_env,
        values=secret_values,
        vm=vm,
        ws=ws,
        session_name=name,
        session_template=template,
        mode=SessionMode(session.mode),
        agent_name=session.agent_name,
        linux_user=linux_user,
        access=session_access,
        admin_access=admin_access,
        redactions=logger.redactions,
    )
    session_env = launch.environment

    prepared_artifacts = prepare_session_artifacts(
        db,
        registry,
        name=name,
        template=template,
        vm=vm,
        workspace=ws,
        agent_name=session.agent_name,
        access=session_access,
        environment=session_env,
        declared=declared_artifacts,
        emitted_hints=launch.hints,
        # The start stages sanitize probe diagnostics with everything the operation log redacts.
        redactions=logger.redactions,
        session_uuid=session.session_uuid,
        linux_user=linux_user,
        secret_target=definition.env_target,
    )
    session_node.harness_integration.prepare_artifacts(prepared_artifacts.context)
    # Ask the harness for its launch decision before any teardown. A
    # strict resume failure or an unsupported intent therefore leaves an
    # existing runtime intact. Stateful integrations decide from their
    # durable target state, not from whether the old tmux process is live.
    # Once decided, an integration may put a per-user launch prerequisite
    # in place (codex's conversation recorder, claude-code's first-run
    # and trust answers), which touches no runtime.
    start_ctx = RunContext(
        config=config,
        operation_scope=scope,
        admin_access=admin_access,
        agent_access=None if is_admin else session_access,
        # The harness integration's own secrets: a session feature's never reach it.
        secrets=ScopedSecrets(
            graph_secret_values, tuple(ref.name for ref in session_node.harness_integration.config_secret_refs())
        ),
    )
    template_values = _mgr._session_context_values(db, vm, ws, name, SessionMode(session.mode), session.agent_name)
    session_node.harness_integration.prepare_context(template_values, intent=intent)
    harness_start = require_implemented_start(
        session_node.harness_integration.start(start_ctx, intent=intent),
        intent=intent,
        harness_integration_name=template.harness_integration,
        session_name=name,
    )
    artifact_application = validate_session_application(
        harness_start.artifacts, prepared_artifacts.context, integration=template.harness_integration
    )
    session_env.update(harness_start.environment)
    if artifact_application.artifacts_dir is not None:
        session_env["AGENTWORKS_ARTIFACTS_DIR"] = artifact_application.artifacts_dir
    require_session_launch_identity(definition)
    stage_session_artifacts(
        db, name, template.harness_integration, session_access, prepared_artifacts, artifact_application
    )
    command = harness_start.command

    with output.section("Starting Session"):
        output.info(f"{operation.title()}ing session '{name}'...")

        session = require_session_launch_identity(definition)
        observed_now = observe_session_runtime(
            session, admin=admin_access, server=resolve_session_tmux_server(db, session)
        )
        if observed_now is SessionStatus.UNKNOWN or (
            observed_now is SessionStatus.RUNNING and prepared.observed_status is not SessionStatus.RUNNING
        ):
            raise StateError("session runtime changed before teardown", entity_kind="session", entity_name=name)
        if is_legacy or status in {SessionStatus.RUNNING, SessionStatus.RESIDUAL, SessionStatus.BROKEN}:
            _mgr._teardown_session(
                session,
                access=session_access,
                target_owns_session=True,
                db=db,
                force=force,
                legacy_running_authorized=(not replace_running or running_restart_authorized),
            )

        commit_session_artifacts(
            db, name, template.harness_integration, session_access, prepared_artifacts, artifact_application
        )
        deploy_restricted_config(admin_access.files(), history_limit=config.session.history_limit)

        if harness_start.note is not None:
            output.detail(harness_start.note)
        # Persist the node's FULL namespaced harness_integration_state blob after the
        # op (mirrors the create-path insert): the harness_integration mutated its own
        # namespace in place, and persisting the full blob keeps foreign
        # harness integrations' namespaces intact across a template's
        # harness_integration switch.
        # Usually a no-op (the value was stored on create), but a session
        # predating the harness_integration_state column (backfilled to {}) mints its
        # id on this first launch. Persisting BEFORE create_tmux_session
        # is intentional: a stable id that survives a tmux-recreate retry
        # beats re-minting a new one each attempt (the id is the
        # session's, whether or not the pane came up).
        db.update_session_harness_integration_state(name, session_node.harness_integration_state)

        launch_boot = _mgr._get_boot_id(session_run_command)
        if launch_boot is None:
            raise ExternalError(
                f"could not read the VM boot identity before launching session '{name}'",
                entity_kind="session",
                entity_name=name,
            )
        from agentworks.sessions.tmux import admin_socket_path, agent_socket_path

        expected_socket = admin_socket_path(linux_user, name) if is_admin else agent_socket_path(linux_user, name)

        def before_spawn() -> None:
            # Together, so whatever server startup recovery finds on the socket has the env this record names.
            with db.transaction():
                _mark_runtime_unknown(db, session, socket_path=expected_socket, boot_id=launch_boot)
                write_env(
                    db,
                    "session",
                    name,
                    definition.env_scopes.launch_record(launch.names),
                    operation=f"session-{operation}",
                )

        try:
            new_sock, pid = create_tmux_session(
                name,
                ws.workspace_path,
                command,
                linux_user,
                run_command=session_run_command,
                admin_files=admin_access.files(),
                admin_username=vm.admin_username,
                is_admin=is_admin,
                env=session_env,
                before_spawn=before_spawn,
                session_uuid=prepared_artifacts.context.session_uuid,
                run_id=prepared_artifacts.context.run_id,
            )
        except RuntimeError as exc:
            if "already has an active tmux server" in str(exc):
                raise StateError(
                    f"session '{name}' has an active tmux server that was not detected by the status check.",
                    entity_kind="session",
                    entity_name=name,
                    hint="Inspect the conflicting server manually; its runtime was preserved.",
                ) from exc
            raise
        from agentworks.sessions.tmux import (
            ProbeStatus,
            capture_tmux_server_fingerprint,
            finalize_session_start,
        )

        db.record_session_started(name)

        fingerprint_probe = capture_tmux_server_fingerprint(run_command=session_run_command, socket_path=new_sock)
        fingerprint = fingerprint_probe.fingerprint
        if (
            fingerprint_probe.status is not ProbeStatus.PRESENT
            or fingerprint is None
            or (pid is not None and fingerprint.pid != pid)
        ):
            raise ExternalError(
                f"could not capture a stable tmux server fingerprint for session '{name}'",
                entity_kind="session",
                entity_name=name,
                hint=(
                    f"The session row and socket {new_sock} were retained because runtime absence could not be proved."
                ),
            )
        db.update_session_runtime(
            name,
            socket_path=new_sock,
            pid=fingerprint.pid,
            boot_id=fingerprint.boot_id,
            tmux_server_start_ticks=fingerprint.start_ticks,
        )
        finalize_session_start(
            name,
            run_command=session_run_command,
            socket_path=new_sock,
            redactions=logger.redactions,
        )

    from agentworks.harness_setup.state import read_native_setup
    from agentworks.owner_setup.outcomes import AppliedSetup, setup_completion_suffix

    suffix = setup_completion_suffix(AppliedSetup(harness=read_native_setup(db, "session", name)))
    output.result(f"Session '{name}' {operation}ed{suffix}")
    return True
