"""`agentworks session` -- manage sessions (persistent tmux workloads)."""

from __future__ import annotations

from typing import Annotated, Literal

import typer

from agentworks.cli._app import CommandPathGroup, app
from agentworks.cli._helpers import get_db, ordinary_tty_interaction_policy, parse_csv_filter, parse_csv_sort
from agentworks.db import DesiredRuntimeState  # noqa: TC001 (Typer resolves annotations at runtime)
from agentworks.machine_output import OutputFormat

session_app = typer.Typer(
    cls=CommandPathGroup,
    name="session",
    help="Manage sessions.",
    no_args_is_help=True,
)
app.add_typer(session_app)


@session_app.command("create")
def session_create(
    name: Annotated[str, typer.Argument(help="Session name")],
    workspace: Annotated[str | None, typer.Option("--workspace", help="Existing workspace")] = None,
    template: Annotated[str | None, typer.Option("--template", help="Session template")] = None,
    spec: Annotated[
        str | None,
        typer.Option("--spec", help="Inline JSON instance spec applied after the selected template"),
    ] = None,
    admin: Annotated[bool, typer.Option("--admin", help="Run as the VM admin user")] = False,
    agent: Annotated[str | None, typer.Option("--agent", help="Agent name (agent mode)")] = None,
    new_workspace: Annotated[bool, typer.Option("--new-workspace", help="Create a new workspace")] = False,
    workspace_name: Annotated[str | None, typer.Option("--workspace-name", help="Name for new workspace")] = None,
    workspace_template: Annotated[
        str | None, typer.Option("--workspace-template", help="Template for new workspace")
    ] = None,
    workspace_spec: Annotated[
        str | None,
        typer.Option(
            "--workspace-spec",
            help="Inline JSON workspace instance spec applied after its selected template",
        ),
    ] = None,
    vm: Annotated[
        str | None,
        typer.Option(
            "--vm",
            help=(
                "VM anchor. Optional. When omitted: pinned by the workspace or "
                "agent if either resolves to one; otherwise auto-selected from "
                "the single usable VM, or prompted from the list. Required only "
                "in non-interactive mode when nothing else pins the VM and more "
                "than one usable VM exists. When passed alongside other anchors, "
                "must agree with them."
            ),
        ),
    ] = None,
    new_agent: Annotated[bool, typer.Option("--new-agent", help="Create a new agent for this session")] = False,
    agent_name: Annotated[str | None, typer.Option("--agent-name", help="Name for new agent")] = None,
    agent_template: Annotated[str | None, typer.Option("--agent-template", help="Template for new agent")] = None,
    agent_spec: Annotated[
        str | None,
        typer.Option(
            "--agent-spec",
            help="Inline JSON agent instance spec applied after its selected template",
        ),
    ] = None,
) -> None:
    """Create and start a session in a workspace."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.sessions.manager import create_session

    create_session(
        get_db(),
        load_config(),
        name=name,
        template_name=template,
        spec=spec,
        workspace=workspace,
        new_workspace=new_workspace,
        workspace_name=workspace_name,
        workspace_template=workspace_template,
        workspace_spec=workspace_spec,
        agent=agent,
        new_agent=new_agent,
        agent_name=agent_name,
        agent_template=agent_template,
        agent_spec=agent_spec,
        admin=admin,
        vm_name=vm,
        interaction=interaction,
    )


@session_app.command("describe")
def session_describe(
    name: Annotated[str, typer.Argument(help="Session name")],
    output_format: Annotated[
        OutputFormat,
        typer.Option("--output", help="Output format: human or json. Default: human."),
    ] = OutputFormat.HUMAN,
) -> None:
    """Show session details."""
    from agentworks.config import load_config
    from agentworks.sessions.manager import describe_session, session_description

    config = load_config(warn_issues=output_format is OutputFormat.HUMAN)
    if output_format is OutputFormat.JSON:
        from agentworks import output
        from agentworks.cli._machine_output import write_json_stdout
        from agentworks.machine_output import MachineOutputCommand
        from agentworks.sessions.manager._queries import session_description_data

        with output.suppress_presentation():
            description = session_description(get_db(), config, name=name)
        write_json_stdout(
            MachineOutputCommand.SESSION_DESCRIBE,
            session_description_data(description),
        )
        return
    describe_session(get_db(), config, name=name)


@session_app.command("list")
def session_list(
    workspace: Annotated[str | None, typer.Option("--workspace", help="Filter by workspace")] = None,
    vm: Annotated[str | None, typer.Option("--vm", help="Filter by VM")] = None,
    agent: Annotated[
        str | None,
        typer.Option("--agent", help="Filter by agent (agent-mode sessions only)"),
    ] = None,
    harness_integration: Annotated[
        str | None,
        typer.Option("--harness-integration", help="Filter by harness integration"),
    ] = None,
    admin: Annotated[bool, typer.Option("--admin", help="Only admin-mode sessions (no agent)")] = False,
    status: Annotated[bool, typer.Option("--status", help="Include live runtime status")] = False,
    sort: Annotated[
        str | None,
        typer.Option(
            "--sort",
            help="Sort by comma-separated keys: alpha, creation, vm, agent, workspace. Default: alpha.",
        ),
    ] = None,
    names_only: Annotated[
        bool,
        typer.Option(
            "--names-only",
            help="Emit one session name per line (no header, no formatting). "
            "Used by shell completion; the order matches the table's row order.",
        ),
    ] = False,
    output_format: Annotated[
        OutputFormat,
        typer.Option("--output", help="Output format: human or json. Default: human."),
    ] = OutputFormat.HUMAN,
) -> None:
    """List sessions. Filters compose with AND; name filters accept comma-separated values for OR-within-filter."""
    if names_only and output_format is OutputFormat.JSON:
        raise typer.BadParameter("cannot be used with --output json", param_hint="--names-only")
    if status and names_only:
        raise typer.BadParameter("cannot be used with --names-only", param_hint="--status")

    from agentworks.config import load_config
    from agentworks.sessions.manager import list_sessions, session_listing

    # Validate against the parsed filter, not the raw flag value, so inputs
    # that normalize to "no filter" (whitespace, lone commas) don't falsely
    # trip the mutex.
    parsed_agent = parse_csv_filter(agent)
    if admin and parsed_agent is not None:
        raise typer.BadParameter("--admin and --agent are mutually exclusive")

    db = get_db()
    config = load_config(warn_issues=output_format is OutputFormat.HUMAN)
    if output_format is OutputFormat.JSON:
        from agentworks import output
        from agentworks.cli._machine_output import write_json_stdout
        from agentworks.machine_output import MachineOutputCommand
        from agentworks.sessions.manager._queries import session_listing_data

        with output.suppress_presentation():
            listing = session_listing(
                db,
                config,
                workspace_name=parse_csv_filter(workspace),
                vm_name=parse_csv_filter(vm),
                agent_name=parsed_agent,
                harness_integration_name=parse_csv_filter(harness_integration),
                admin_only=admin,
                include_status=status,
                require_vm_names=True,
                sort_keys=parse_csv_sort(sort),
            )
        write_json_stdout(
            MachineOutputCommand.SESSION_LIST,
            session_listing_data(listing),
        )
        return
    list_sessions(
        db,
        config,
        workspace_name=parse_csv_filter(workspace),
        vm_name=parse_csv_filter(vm),
        agent_name=parsed_agent,
        harness_integration_name=parse_csv_filter(harness_integration),
        admin_only=admin,
        include_status=status,
        names_only=names_only,
        sort_keys=parse_csv_sort(sort),
    )


@session_app.command("stop")
def session_stop(
    name: Annotated[str | None, typer.Argument(help="Session name")] = None,
    all_sessions: Annotated[bool, typer.Option("--all", help="Stop all running sessions")] = False,
    vm: Annotated[str | None, typer.Option("--vm", help="Filter by VM (with --all)")] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", help="Filter by workspace (with --all)")] = None,
    agent: Annotated[str | None, typer.Option("--agent", help="Filter by agent (with --all)")] = None,
    harness_integration: Annotated[
        str | None,
        typer.Option("--harness-integration", help="Filter by harness integration (with --all)"),
    ] = None,
    console: Annotated[str | None, typer.Option("--console", help="Filter by console (with --all)")] = None,
    admin: Annotated[
        bool,
        typer.Option("--admin", help="Only admin-mode sessions (with --all)"),
    ] = False,
    force: Annotated[bool, typer.Option("--force", help="Recover broken session state before stopping")] = False,
) -> None:
    """Stop a running session, or all running sessions with --all."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.sessions.manager import stop_all_sessions, stop_session

    parsed_vm = parse_csv_filter(vm)
    parsed_workspace = parse_csv_filter(workspace)
    parsed_agent = parse_csv_filter(agent)
    parsed_harness_integration = parse_csv_filter(harness_integration)
    parsed_console = parse_csv_filter(console)

    if name and all_sessions:
        raise typer.BadParameter("provide a session name or --all, not both")
    if admin and parsed_agent is not None:
        raise typer.BadParameter("--admin and --agent are mutually exclusive")
    if (
        parsed_vm or parsed_workspace or parsed_agent or parsed_harness_integration or parsed_console or admin
    ) and not all_sessions:
        raise typer.BadParameter(
            "--vm, --workspace, --agent, --harness-integration, --console, and --admin require --all"
        )
    if all_sessions:
        stop_all_sessions(
            get_db(),
            load_config(),
            vm_name=parsed_vm,
            workspace_name=parsed_workspace,
            agent_name=parsed_agent,
            harness_integration_name=parsed_harness_integration,
            console_name=parsed_console,
            admin_only=admin,
            force=force,
            interaction=interaction,
        )
    elif name:
        stop_session(
            get_db(),
            load_config(),
            name=name,
            force=force,
            interaction=interaction,
        )
    else:
        raise typer.BadParameter("provide a session name or use --all")


def _launch_sessions(
    name: str | None,
    *,
    all_sessions: bool,
    vm: str | None,
    workspace: str | None,
    agent: str | None,
    harness_integration: str | None,
    console: str | None,
    admin: bool,
    force: bool,
    force_new: bool,
    resume_only: bool,
    replace_running: bool,
    yes: bool = False,
    spec: str | None = None,
) -> None:
    """Validate and execute one canonical session launch operation."""
    from agentworks.config import load_config
    from agentworks.sessions.manager import (
        restart_all_sessions,
        restart_session,
        start_all_sessions,
        start_session,
    )

    if all_sessions and spec is not None:
        raise typer.BadParameter("--spec requires one named session and cannot be used with --all")

    parsed_vm = parse_csv_filter(vm)
    parsed_workspace = parse_csv_filter(workspace)
    parsed_agent = parse_csv_filter(agent)
    parsed_harness_integration = parse_csv_filter(harness_integration)
    parsed_console = parse_csv_filter(console)
    interaction = ordinary_tty_interaction_policy()

    if force_new and resume_only:
        raise typer.BadParameter("--resume-only and --force-new are mutually exclusive")
    if name and all_sessions:
        raise typer.BadParameter("provide a session name or --all, not both")
    if admin and parsed_agent is not None:
        raise typer.BadParameter("--admin and --agent are mutually exclusive")
    if (
        parsed_vm or parsed_workspace or parsed_agent or parsed_harness_integration or parsed_console or admin
    ) and not all_sessions:
        raise typer.BadParameter(
            "--vm, --workspace, --agent, --harness-integration, --console, and --admin require --all"
        )
    if all_sessions:
        if replace_running:
            restart_all_sessions(
                get_db(),
                load_config(),
                vm_name=parsed_vm,
                workspace_name=parsed_workspace,
                agent_name=parsed_agent,
                harness_integration_name=parsed_harness_integration,
                console_name=parsed_console,
                admin_only=admin,
                force=force,
                force_new=force_new,
                resume_only=resume_only,
                yes=yes,
                interaction=interaction,
            )
        else:
            start_all_sessions(
                get_db(),
                load_config(),
                vm_name=parsed_vm,
                workspace_name=parsed_workspace,
                agent_name=parsed_agent,
                harness_integration_name=parsed_harness_integration,
                console_name=parsed_console,
                admin_only=admin,
                force=force,
                force_new=force_new,
                resume_only=resume_only,
                interaction=interaction,
            )
    elif name:
        if replace_running:
            restart_session(
                get_db(),
                load_config(),
                name=name,
                spec=spec,
                force=force,
                force_new=force_new,
                resume_only=resume_only,
                yes=yes,
                interaction=interaction,
            )
        else:
            start_session(
                get_db(),
                load_config(),
                name=name,
                spec=spec,
                force=force,
                force_new=force_new,
                resume_only=resume_only,
                interaction=interaction,
            )
    else:
        raise typer.BadParameter("provide a session name or use --all")


@session_app.command("set-desired-state")
def session_set_desired_state(
    name: Annotated[str, typer.Argument(help="Session name")],
    state: Annotated[
        Literal[DesiredRuntimeState.RUNNING, DesiredRuntimeState.STOPPED],
        typer.Argument(help="Desired runtime state"),
    ],
) -> None:
    """Set the stored runtime target without changing the running state."""
    from agentworks.sessions.manager import set_session_desired_runtime_state

    set_session_desired_runtime_state(get_db(), name=name, state=state)


@session_app.command("reconcile")
def session_reconcile(
    name: Annotated[str | None, typer.Argument(help="Session name")] = None,
    all_sessions: Annotated[bool, typer.Option("--all", help="Reconcile all matching sessions")] = False,
    vm: Annotated[str | None, typer.Option("--vm", help="Filter by VM (with --all)")] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", help="Filter by workspace (with --all)")] = None,
    agent: Annotated[str | None, typer.Option("--agent", help="Filter by agent (with --all)")] = None,
    harness_integration: Annotated[
        str | None,
        typer.Option("--harness-integration", help="Filter by harness integration (with --all)"),
    ] = None,
    console: Annotated[str | None, typer.Option("--console", help="Filter by console (with --all)")] = None,
    admin: Annotated[bool, typer.Option("--admin", help="Only admin-mode sessions (with --all)")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Observe and report without changing runtime")] = False,
) -> None:
    """Apply the stored runtime target for one session or every match with --all."""
    from agentworks.config import load_config
    from agentworks.errors import ValidationError
    from agentworks.runtime_state import (
        SessionReconcileFilters,
        reconcile_session,
        validate_session_reconcile_selectors,
    )

    filters = SessionReconcileFilters(
        vm_name=parse_csv_filter(vm),
        workspace_name=parse_csv_filter(workspace),
        agent_name=parse_csv_filter(agent),
        harness_integration_name=parse_csv_filter(harness_integration),
        console_name=parse_csv_filter(console),
    )
    try:
        validate_session_reconcile_selectors(name, all_sessions=all_sessions, admin_only=admin, **filters)
    except ValidationError as error:
        raise typer.BadParameter(str(error)) from None

    reconcile_session(
        get_db(),
        load_config(),
        name=name,
        all_sessions=all_sessions,
        admin_only=admin,
        dry_run=dry_run,
        interaction=ordinary_tty_interaction_policy(),
        **filters,
    )


@session_app.command("start")
def session_start(
    name: Annotated[str | None, typer.Argument(help="Session name")] = None,
    spec: Annotated[
        str | None,
        typer.Option(
            "--spec", help="Replace the complete instance spec with inline JSON; '{}' clears it (one session only)"
        ),
    ] = None,
    all_sessions: Annotated[
        bool,
        typer.Option("--all", help="Start matching stopped sessions by default"),
    ] = False,
    vm: Annotated[str | None, typer.Option("--vm", help="Filter by VM (with --all)")] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", help="Filter by workspace (with --all)")] = None,
    agent: Annotated[str | None, typer.Option("--agent", help="Filter by agent (with --all)")] = None,
    harness_integration: Annotated[
        str | None,
        typer.Option("--harness-integration", help="Filter by harness integration (with --all)"),
    ] = None,
    console: Annotated[str | None, typer.Option("--console", help="Filter by console (with --all)")] = None,
    admin: Annotated[bool, typer.Option("--admin", help="Only admin-mode sessions (with --all)")] = False,
    force: Annotated[bool, typer.Option("--force", help="Recover broken session state")] = False,
    force_new: Annotated[bool, typer.Option("--force-new", help="Launch a fresh harness conversation")] = False,
    resume_only: Annotated[
        bool,
        typer.Option("--resume-only", help="Fail unless the existing harness conversation can be resumed"),
    ] = False,
) -> None:
    """Start one session; --all starts matching stopped sessions by default."""
    _launch_sessions(
        name,
        spec=spec,
        all_sessions=all_sessions,
        vm=vm,
        workspace=workspace,
        agent=agent,
        harness_integration=harness_integration,
        console=console,
        admin=admin,
        force=force,
        force_new=force_new,
        resume_only=resume_only,
        replace_running=False,
    )


@session_app.command("restart")
def session_restart(
    name: Annotated[str | None, typer.Argument(help="Session name")] = None,
    spec: Annotated[
        str | None,
        typer.Option(
            "--spec", help="Replace the complete instance spec with inline JSON; '{}' clears it (one session only)"
        ),
    ] = None,
    all_sessions: Annotated[bool, typer.Option("--all", help="Restart all sessions")] = False,
    vm: Annotated[str | None, typer.Option("--vm", help="Filter by VM (with --all)")] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", help="Filter by workspace (with --all)")] = None,
    agent: Annotated[str | None, typer.Option("--agent", help="Filter by agent (with --all)")] = None,
    harness_integration: Annotated[
        str | None,
        typer.Option("--harness-integration", help="Filter by harness integration (with --all)"),
    ] = None,
    console: Annotated[str | None, typer.Option("--console", help="Filter by console (with --all)")] = None,
    admin: Annotated[bool, typer.Option("--admin", help="Only admin-mode sessions (with --all)")] = False,
    force: Annotated[bool, typer.Option("--force", help="Recover broken session state")] = False,
    force_new: Annotated[bool, typer.Option("--force-new", help="Launch a fresh harness conversation")] = False,
    resume_only: Annotated[
        bool,
        typer.Option("--resume-only", help="Fail unless the existing harness conversation can be resumed"),
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip confirmation for running sessions")] = False,
) -> None:
    """Restart a session, or all sessions with --all."""
    _launch_sessions(
        name,
        spec=spec,
        all_sessions=all_sessions,
        vm=vm,
        workspace=workspace,
        agent=agent,
        harness_integration=harness_integration,
        console=console,
        admin=admin,
        force=force,
        force_new=force_new,
        resume_only=resume_only,
        replace_running=True,
        yes=yes,
    )


@session_app.command("attach")
def session_attach(
    name: Annotated[str, typer.Argument(help="Session name")],
) -> None:
    """Attach to a session."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.sessions.manager import attach_session

    raise typer.Exit(
        attach_session(
            get_db(),
            load_config(),
            name=name,
            interaction=interaction,
        )
    )


@session_app.command("delete")
def session_delete(
    name: Annotated[str, typer.Argument(help="Session name")],
    force: Annotated[bool, typer.Option("--force", help="Force-kill broken sessions via PID")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip confirmation")] = False,
) -> None:
    """Delete a session."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.sessions.manager import delete_session

    delete_session(
        get_db(),
        load_config(),
        name=name,
        force=force,
        yes=yes,
        interaction=interaction,
    )


@session_app.command("logs")
def session_logs(
    name: Annotated[str, typer.Argument(help="Session name")],
    lines: Annotated[int | None, typer.Option("--lines", "-n", help="Number of lines", parser=int)] = None,
) -> None:
    """Dump the scrollback buffer for a session."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.sessions.manager import session_logs as _session_logs

    _session_logs(
        get_db(),
        load_config(),
        name=name,
        lines=lines,
        interaction=interaction,
    )
