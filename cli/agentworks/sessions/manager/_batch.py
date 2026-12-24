"""Public SESSION selection and consent, including ordinary one-name calls."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import agentworks.sessions.manager as sessions
from agentworks import output
from agentworks.errors import StateError, UserAbort, ValidationError
from agentworks.orchestration.batch import is_batch_request
from agentworks.secrets.policy import TtyInteractionPolicy, require_exact_tty_interaction_policy

from ._lifecycle import _requested_launch_intent

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentworks.config import Config
    from agentworks.db import Database, SessionRow

type Operation = Literal["start", "restart", "stop"]


def _confirm(names: tuple[str, ...], operation: Operation, *, yes: bool, interaction: TtyInteractionPolicy) -> None:
    output.info(f"Session {operation}: {', '.join(names)}")
    if yes:
        return
    if interaction is TtyInteractionPolicy.REFUSE:
        raise StateError("session batch requires confirmation", hint="Pass --yes to approve the selected set.")
    if not output.confirm(f"{operation.title()} these {len(names)} session(s)?"):
        raise UserAbort("session batch cancelled")


def _selected(
    db: Database,
    config: Config,
    *,
    names: Sequence[str] | None,
    all_sessions: bool,
    jobs: int | None,
    spec: str | None,
    vm_name: str | list[str] | None,
    workspace_name: str | list[str] | None,
    agent_name: str | list[str] | None,
    harness_integration_name: str | list[str] | None,
    console_name: str | list[str] | None,
    admin_only: bool,
) -> tuple[SessionRow, ...]:
    """Validate the complete public service request before interaction or writes."""
    operands = tuple(names or ())
    if isinstance(names, str) or any(not isinstance(name, str) or not name for name in operands):
        raise ValidationError("session names must be a sequence of nonempty names", entity_kind="session")
    if bool(operands) == all_sessions:
        raise ValidationError("select session names or --all", entity_kind="session")
    if len(set(operands)) != len(operands):
        raise ValidationError("duplicate session names", entity_kind="session")
    if jobs is not None and (type(jobs) is not int or jobs <= 0):
        raise ValidationError("--jobs must be a positive integer")
    if agent_name is not None and admin_only:
        raise ValidationError("--agent and --admin are mutually exclusive")
    filters = (vm_name, workspace_name, agent_name, harness_integration_name, console_name)
    if not all_sessions and (any(value is not None for value in filters) or admin_only):
        raise ValidationError("session filters require --all")
    if spec is not None and (all_sessions or len(operands) != 1):
        raise ValidationError("--spec requires exactly one named session")
    if not all_sessions:
        return tuple(sessions._require_session(db, name) for name in operands)
    return tuple(
        sorted(
            sessions.filter_sessions(
                db,
                config=config,
                vm_name=vm_name,
                workspace_name=workspace_name,
                agent_name=agent_name,
                harness_integration_name=harness_integration_name,
                console_name=console_name,
                admin_only=admin_only,
            ),
            key=lambda row: row.name,
        )
    )


def _operate(
    db: Database,
    config: Config,
    *,
    operation: Operation,
    names: Sequence[str] | None,
    all_sessions: bool,
    jobs: int | None,
    yes: bool,
    force: bool,
    force_new: bool,
    resume_only: bool,
    spec: str | None,
    vm_name: str | list[str] | None,
    workspace_name: str | list[str] | None,
    agent_name: str | list[str] | None,
    harness_integration_name: str | list[str] | None,
    console_name: str | list[str] | None,
    admin_only: bool,
    interaction: TtyInteractionPolicy,
) -> None:
    with output.batch_presentation(is_batch_request(names, all_targets=all_sessions, jobs=jobs)):
        require_exact_tty_interaction_policy(interaction)
        intent = _requested_launch_intent(force_new=force_new, resume_only=resume_only)
        selected = _selected(
            db,
            config,
            names=names,
            all_sessions=all_sessions,
            jobs=jobs,
            spec=spec,
            vm_name=vm_name,
            workspace_name=workspace_name,
            agent_name=agent_name,
            harness_integration_name=harness_integration_name,
            console_name=console_name,
            admin_only=admin_only,
        )
        if not selected:
            output.info("No matching sessions.")
            return
        if len(selected) == 1 and not all_sessions and jobs is None:
            if operation == "stop":
                sessions.stop_session(db, config, name=selected[0].name, force=force, interaction=interaction)
            elif operation == "start":
                sessions.start_session(
                    db,
                    config,
                    name=selected[0].name,
                    force=force,
                    force_new=force_new,
                    resume_only=resume_only,
                    spec=spec,
                    interaction=interaction,
                )
            else:
                sessions.restart_session(
                    db,
                    config,
                    name=selected[0].name,
                    force=force,
                    force_new=force_new,
                    resume_only=resume_only,
                    spec=spec,
                    yes=yes,
                    interaction=interaction,
                )
            return
        with output.batch_selection(f"session:{row.name}" for row in selected):
            if spec is not None:
                from ._spec import launch_with_spec

                launch_with_spec(
                    db,
                    config,
                    name=selected[0].name,
                    spec=spec,
                    operation=operation,
                    force=force,
                    intent=intent,
                    yes=yes,
                    interaction=interaction,
                    batch_jobs=jobs,
                )
                return
            from agentworks.runtime_state._session_batch import run_parallel_session_batch

            run_parallel_session_batch(
                db,
                config,
                selected,
                operation="stop-all" if operation == "stop" and all_sessions else operation,
                force=force,
                intent=intent,
                interaction=interaction,
                jobs=jobs or 4,
                confirm=lambda: _confirm(
                    tuple(row.name for row in selected), operation, yes=yes, interaction=interaction
                ),
            )


def start_sessions(
    db: Database,
    config: Config,
    *,
    names: Sequence[str] | None = None,
    all_sessions: bool = False,
    jobs: int | None = None,
    yes: bool = False,
    force: bool = False,
    force_new: bool = False,
    resume_only: bool = False,
    spec: str | None = None,
    vm_name: str | list[str] | None = None,
    workspace_name: str | list[str] | None = None,
    agent_name: str | list[str] | None = None,
    harness_integration_name: str | list[str] | None = None,
    console_name: str | list[str] | None = None,
    admin_only: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    """Start explicit names or filtered inventory with one optional batch boundary."""
    _operate(
        db,
        config,
        operation="start",
        names=names,
        all_sessions=all_sessions,
        jobs=jobs,
        yes=yes,
        force=force,
        force_new=force_new,
        resume_only=resume_only,
        spec=spec,
        vm_name=vm_name,
        workspace_name=workspace_name,
        agent_name=agent_name,
        harness_integration_name=harness_integration_name,
        console_name=console_name,
        admin_only=admin_only,
        interaction=interaction,
    )


def restart_sessions(
    db: Database,
    config: Config,
    *,
    names: Sequence[str] | None = None,
    all_sessions: bool = False,
    jobs: int | None = None,
    yes: bool = False,
    force: bool = False,
    force_new: bool = False,
    resume_only: bool = False,
    spec: str | None = None,
    vm_name: str | list[str] | None = None,
    workspace_name: str | list[str] | None = None,
    agent_name: str | list[str] | None = None,
    harness_integration_name: str | list[str] | None = None,
    console_name: str | list[str] | None = None,
    admin_only: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    """Restart a fixed selected set; batch consent includes live runtime replacement."""
    _operate(
        db,
        config,
        operation="restart",
        names=names,
        all_sessions=all_sessions,
        jobs=jobs,
        yes=yes,
        force=force,
        force_new=force_new,
        resume_only=resume_only,
        spec=spec,
        vm_name=vm_name,
        workspace_name=workspace_name,
        agent_name=agent_name,
        harness_integration_name=harness_integration_name,
        console_name=console_name,
        admin_only=admin_only,
        interaction=interaction,
    )


def stop_sessions(
    db: Database,
    config: Config,
    *,
    names: Sequence[str] | None = None,
    all_sessions: bool = False,
    jobs: int | None = None,
    yes: bool = False,
    force: bool = False,
    vm_name: str | list[str] | None = None,
    workspace_name: str | list[str] | None = None,
    agent_name: str | list[str] | None = None,
    harness_integration_name: str | list[str] | None = None,
    console_name: str | list[str] | None = None,
    admin_only: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    """Stop explicit owner routes, or filtered inventory through the admin route."""
    _operate(
        db,
        config,
        operation="stop",
        names=names,
        all_sessions=all_sessions,
        jobs=jobs,
        yes=yes,
        force=force,
        force_new=False,
        resume_only=False,
        spec=None,
        vm_name=vm_name,
        workspace_name=workspace_name,
        agent_name=agent_name,
        harness_integration_name=harness_integration_name,
        console_name=console_name,
        admin_only=admin_only,
        interaction=interaction,
    )
