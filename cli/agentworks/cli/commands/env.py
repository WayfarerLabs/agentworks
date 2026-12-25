"""`agentworks env` -- inspect effective env across resource scopes."""

from __future__ import annotations

from typing import Annotated

import typer

from agentworks.cli._app import CommandPathGroup, app
from agentworks.cli._helpers import get_db, ordinary_tty_interaction_policy

env_app = typer.Typer(
    cls=CommandPathGroup,
    name="env",
    help="Inspect agentworks-managed env across resource scopes.",
    no_args_is_help=True,
)
app.add_typer(env_app)


@env_app.command("show")
def env_show(
    vm: Annotated[
        str | None,
        typer.Option("--vm", help="Anchor the chain at this VM."),
    ] = None,
    workspace: Annotated[
        str | None,
        typer.Option(
            "--workspace",
            help="Anchor the chain at this workspace (its VM is auto-resolved).",
        ),
    ] = None,
    agent: Annotated[
        str | None,
        typer.Option(
            "--agent",
            help="Anchor the chain at this agent (its VM is auto-resolved).",
        ),
    ] = None,
    session: Annotated[
        str | None,
        typer.Option(
            "--session",
            help=("Anchor the chain at this session (its workspace, agent, and VM are auto-resolved)."),
        ),
    ] = None,
    declared: Annotated[
        bool,
        typer.Option(
            "--declared",
            help="Show the env each scope now declares, applied or not (default: what each last applied).",
        ),
    ] = False,
    resolve: Annotated[
        bool,
        typer.Option(
            "--resolve",
            help=(
                "Resolve secret-backed entries through the configured "
                "source chain and print their values (default: redacted)."
            ),
        ),
    ] = False,
) -> None:
    """Show the env a shell or session would get, and any changes not applied yet.

    At least one of --vm / --workspace / --agent / --session is required.
    With --session, shows what that session's next launch would get.

    Values come from what each scope last applied. A change to a template or
    instance spec shows as pending until its scope is applied; the list
    below the table gives the command. Secret-backed entries are redacted
    unless --resolve is given.
    """
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.env.show import show_env

    show_env(
        get_db(),
        load_config(),
        vm_name=vm,
        workspace_name=workspace,
        agent_name=agent,
        session_name=session,
        declared=declared,
        reveal_secrets=resolve,
        interaction=interaction,
    )
