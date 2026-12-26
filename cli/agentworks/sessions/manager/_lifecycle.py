"""Session start, stop, and restart operations."""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

import agentworks.sessions.manager as _mgr
from agentworks import output
from agentworks.capabilities.harness_integration import HarnessLaunchIntent
from agentworks.db import PID_STOPPED, SessionRuntimeSnapshot, SessionStatus
from agentworks.errors import (
    AgentworksError,
    ExternalError,
    StateError,
    UserAbort,
    ValidationError,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from agentworks.config import Config
    from agentworks.db import Database, SessionRow
    from agentworks.execution.access import VMAccess
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.vms.initializer.steps import InitLog


@contextmanager
def _redacted_launch_errors(redactions: Iterable[str], *, log: InitLog | None = None) -> Iterator[None]:
    """Sanitize operation failures before the CLI renders or logs them.

    An exception that is not an ``AgentworksError``, such as an integration's own
    bug, leaves as a :class:`StateError` naming its type: its message, attributes
    and causes may hold a secret, and only its message can be sanitized in
    general. The traceback keeps the original frames, so the operation log still
    shows where it was raised; with ``log``, the error's hint names that log.
    """
    from agentworks.harness_setup.outcomes import sanitize_setup_error

    values = tuple(redactions)
    try:
        try:
            yield
        except AgentworksError:
            raise
        except Exception as error:
            replacement = StateError(
                f"{type(error).__name__}: {error}",
                entity_kind="session",
                hint=None if log is None else f"Operation log: {log.display_path}",
            )
            raise replacement.with_traceback(error.__traceback__) from None
    except AgentworksError as error:
        # This also drops the original exception, which is still the context.
        sanitize_setup_error(error, redactions=values)
        raise


def _requested_launch_intent(*, force_new: bool, resume_only: bool) -> HarnessLaunchIntent:
    """Translate the service flags into one mutually exclusive launch policy."""
    if force_new and resume_only:
        raise ValidationError("--resume-only and --force-new are mutually exclusive")
    if force_new:
        return HarnessLaunchIntent.FORCE_NEW
    if resume_only:
        return HarnessLaunchIntent.RESUME_ONLY
    return HarnessLaunchIntent.RESUME_OR_NEW


def _confirm_running_restart(
    names: list[str],
    *,
    yes: bool,
    interaction: TtyInteractionPolicy,
) -> None:
    """Require consent before replacing live session runtimes."""
    from agentworks.secrets.policy import TtyInteractionPolicy, require_exact_tty_interaction_policy

    require_exact_tty_interaction_policy(interaction)
    if not names or yes:
        return

    if interaction is TtyInteractionPolicy.REFUSE:
        raise StateError(
            "restarting running sessions requires confirmation",
            hint="Pass --yes to skip confirmation.",
        )

    if not output.confirm(f"Session '{names[0]}' is running. Restart it?"):
        raise UserAbort("restart cancelled")


def probe_restart_target(db: Database, session: SessionRow) -> None:
    """Probe the session's lock set before a restart consent asks about it, refusing one that is held."""
    from agentworks.native_locks import probe_locks

    from ._intent import session_request

    probe_locks(db.path, session_request(db, session))


def _require_selected_session(db: Database, name: str, session_uuid: str) -> SessionRow:
    """Re-fetch one selected session and refuse a same-name replacement."""
    session = _mgr._require_session(db, name)
    if session.session_uuid != session_uuid:
        raise StateError(
            f"session '{name}' was replaced while the operation was preparing",
            entity_kind="session",
            entity_name=name,
            hint="Retry the operation against the current session.",
        )
    return session


def _mark_runtime_unknown(db: Database, session: SessionRow, *, socket_path: str, boot_id: str) -> None:
    """Persist an addressable runtime whose process identity is not yet known."""
    db.update_session_runtime(
        session.name,
        socket_path=socket_path,
        pid=None,
        boot_id=boot_id,
        tmux_server_start_ticks=None,
    )


def _teardown_legacy_session(
    session: SessionRow,
    *,
    access: VMAccess,
    db: Database,
    running_authorized: bool,
) -> None:
    """Destroy one exact session on a reachable legacy shared tmux server, the admin's own, on ``access``, the admin's.

    A legacy row is always an admin session (see ``observe_session_runtime``).
    """
    expected = SessionRuntimeSnapshot.from_session(session)
    execute_legacy_teardown(session.name, access=access, running_authorized=running_authorized)
    db.compare_and_set_session_stopped(expected)


def execute_legacy_teardown(name: str, *, access: VMAccess, running_authorized: bool) -> None:
    """Destroy and prove absence of one exact legacy session, without database access."""
    from agentworks.sessions.tmux import (
        ProbeStatus,
        access_run_command,
        kill_session,
        probe_tmux_session,
        probe_tmux_session_after_teardown,
    )

    run_runtime = access_run_command(access, deadline=None, elevated=False)

    presence = probe_tmux_session(name, run_command=run_runtime, socket_path=None)
    if presence is ProbeStatus.UNKNOWN:
        raise ExternalError(
            f"could not determine legacy runtime state for session '{name}'",
            entity_kind="session",
            entity_name=name,
        )
    if presence is ProbeStatus.PRESENT:
        if not running_authorized:
            raise StateError(
                f"session '{name}' was not observed running before lifecycle preparation",
                entity_kind="session",
                entity_name=name,
                hint="Retry the restart to confirm its current running state.",
            )
        kill_session(name, run_command=run_runtime, socket_path=None)
        presence = probe_tmux_session_after_teardown(name, run_command=run_runtime, socket_path=None)
    if presence is not ProbeStatus.ABSENT:
        raise ExternalError(
            f"failed to verify legacy session '{name}' stopped",
            entity_kind="session",
            entity_name=name,
        )


def _teardown_session(
    session: SessionRow,
    *,
    access: VMAccess,
    target_owns_session: bool,
    db: Database,
    force: bool,
    legacy_running_authorized: bool,
) -> None:
    """Destroy one managed session runtime and verify its absence.

    ``access`` is the session owner's, or the admin's with
    ``target_owns_session=False``, whose requests then elevate only to switch
    to the owner: root is never a client of the session's tmux server.
    """
    if session.socket_path is None:
        if session.pid == PID_STOPPED:
            return
        _teardown_legacy_session(
            session,
            access=access,
            db=db,
            running_authorized=legacy_running_authorized,
        )
        return
    from agentworks.sessions.manager._teardown import teardown_dedicated_session

    teardown_dedicated_session(
        session,
        access=access,
        target_owns_session=target_owns_session,
        db=db,
        force=force,
    )


def stop_session(
    db: Database,
    config: Config,
    *,
    name: str,
    force: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    """Accept stopped intent and stop through non-activating preparation."""
    from agentworks.runtime_state import run_session_batch

    run_session_batch(
        db,
        config,
        [_mgr._require_session(db, name)],
        operation="stop",
        force=force,
        intent=HarnessLaunchIntent.RESUME_OR_NEW,
        running_restart_authorized=frozenset(),
        interaction=interaction,
    )


def stop_all_sessions(
    db: Database,
    config: Config,
    *,
    vm_name: str | list[str] | None = None,
    workspace_name: str | list[str] | None = None,
    agent_name: str | list[str] | None = None,
    harness_integration_name: str | list[str] | None = None,
    console_name: str | list[str] | None = None,
    admin_only: bool = False,
    force: bool = False,
    yes: bool = False,
    jobs: int | None = None,
    interaction: TtyInteractionPolicy,
) -> None:
    """Stop filtered inventory through the public batch service."""
    _mgr.stop_sessions(
        db,
        config,
        all_sessions=True,
        vm_name=vm_name,
        workspace_name=workspace_name,
        agent_name=agent_name,
        harness_integration_name=harness_integration_name,
        console_name=console_name,
        admin_only=admin_only,
        force=force,
        yes=yes,
        jobs=jobs,
        interaction=interaction,
    )


def start_session(
    db: Database,
    config: Config,
    *,
    name: str,
    force: bool = False,
    force_new: bool = False,
    resume_only: bool = False,
    spec: str | None = None,
    interaction: TtyInteractionPolicy,
) -> None:
    intent = _requested_launch_intent(force_new=force_new, resume_only=resume_only)
    if spec is not None:
        from ._spec import launch_with_spec

        launch_with_spec(
            db,
            config,
            name=name,
            spec=spec,
            operation="start",
            force=force,
            intent=intent,
            yes=False,
            interaction=interaction,
        )
        return
    from agentworks.runtime_state import run_session_batch

    run_session_batch(
        db,
        config,
        [_mgr._require_session(db, name)],
        operation="start",
        force=force,
        intent=intent,
        running_restart_authorized=frozenset(),
        interaction=interaction,
    )


def restart_session(
    db: Database,
    config: Config,
    *,
    name: str,
    force: bool = False,
    force_new: bool = False,
    resume_only: bool = False,
    spec: str | None = None,
    yes: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    """Restart a session, confirming first when its runtime is live."""
    intent = _requested_launch_intent(force_new=force_new, resume_only=resume_only)
    if spec is not None:
        from ._spec import launch_with_spec

        launch_with_spec(
            db,
            config,
            name=name,
            spec=spec,
            operation="restart",
            force=force,
            intent=intent,
            yes=yes,
            interaction=interaction,
        )
        return
    session = _mgr._require_session(db, name)
    probe_restart_target(db, session)
    consent_status = _mgr.observe_session_statuses(
        [session],
        db=db,
        config=config,
        include_legacy=True,
    ).get(name, SessionStatus.UNKNOWN)
    running_restart_authorized = consent_status is SessionStatus.RUNNING
    _confirm_running_restart(
        [name] if running_restart_authorized else [],
        yes=yes,
        interaction=interaction,
    )
    from agentworks.runtime_state import run_session_batch

    run_session_batch(
        db,
        config,
        [session],
        operation="restart",
        force=force,
        intent=intent,
        running_restart_authorized=frozenset({name}) if running_restart_authorized else frozenset(),
        interaction=interaction,
    )


def start_all_sessions(
    db: Database,
    config: Config,
    *,
    vm_name: str | list[str] | None = None,
    workspace_name: str | list[str] | None = None,
    agent_name: str | list[str] | None = None,
    harness_integration_name: str | list[str] | None = None,
    console_name: str | list[str] | None = None,
    admin_only: bool = False,
    force: bool = False,
    force_new: bool = False,
    resume_only: bool = False,
    yes: bool = False,
    jobs: int | None = None,
    interaction: TtyInteractionPolicy,
) -> None:
    """Start filtered inventory through the public batch service."""
    _mgr.start_sessions(
        db,
        config,
        all_sessions=True,
        vm_name=vm_name,
        workspace_name=workspace_name,
        agent_name=agent_name,
        harness_integration_name=harness_integration_name,
        console_name=console_name,
        admin_only=admin_only,
        force=force,
        force_new=force_new,
        resume_only=resume_only,
        yes=yes,
        jobs=jobs,
        interaction=interaction,
    )


def restart_all_sessions(
    db: Database,
    config: Config,
    *,
    vm_name: str | list[str] | None = None,
    workspace_name: str | list[str] | None = None,
    agent_name: str | list[str] | None = None,
    harness_integration_name: str | list[str] | None = None,
    console_name: str | list[str] | None = None,
    admin_only: bool = False,
    force: bool = False,
    force_new: bool = False,
    resume_only: bool = False,
    yes: bool = False,
    jobs: int | None = None,
    interaction: TtyInteractionPolicy,
) -> None:
    """Restart filtered inventory through the public batch service."""
    _mgr.restart_sessions(
        db,
        config,
        all_sessions=True,
        vm_name=vm_name,
        workspace_name=workspace_name,
        agent_name=agent_name,
        harness_integration_name=harness_integration_name,
        console_name=console_name,
        admin_only=admin_only,
        force=force,
        force_new=force_new,
        resume_only=resume_only,
        yes=yes,
        jobs=jobs,
        interaction=interaction,
    )
