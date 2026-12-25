"""`agentworks secret` commands for value-free source inspection and proof."""

from __future__ import annotations

from typing import Annotated

import typer

from agentworks import output
from agentworks.capabilities.secret_backend import OperatorImpact
from agentworks.cli._app import CommandPathGroup, app
from agentworks.cli._helpers import (
    get_db,
    load_completion_registry,
    ordinary_tty_interaction_access,
    parse_csv_sort,
)
from agentworks.machine_output import OutputFormat

secret_app = typer.Typer(
    cls=CommandPathGroup,
    name="secret",
    help="Inspect declared secrets and their source mappings.",
    no_args_is_help=True,
)
app.add_typer(secret_app)


@secret_app.command("list")
def secret_list(
    sort: str | None = typer.Option(
        None,
        "--sort",
        help="Sort by comma-separated keys: alpha, source, backend. Default: alpha.",
    ),
    names_only: bool = typer.Option(
        False,
        "--names-only",
        help="Emit one secret name per line (no header, no formatting). "
        "Used by shell completion; the order matches the table's row order.",
    ),
    output_format: Annotated[
        OutputFormat,
        typer.Option(
            "--output",
            help="Output format: human or json. Default: human.",
        ),
    ] = OutputFormat.HUMAN,
) -> None:
    """Show declared secrets and each active source's static lookup mapping.

    Rows are declared secrets; columns are the active sources in
    ``[secret_config].sources`` precedence order. Each cell says what that
    source declares for the secret: its lookup identifier (env var name,
    op:// URI, etc.), ``candidate`` (no static key, e.g. prompt),
    ``not ready: <reason>`` (its host tool is missing), or ``won't attempt``
    (a ``false`` opt-out, or a mapping-required backend with no mapping).
    Values are never resolved.
    """
    if names_only and output_format is OutputFormat.JSON:
        raise typer.BadParameter("cannot be used with --output json", param_hint="--names-only")

    from agentworks.bootstrap import load_request_registry
    from agentworks.config import load_config
    from agentworks.secrets.inspect import build_secret_table, render_secret_table, secret_table_data

    config = load_config(warn_issues=output_format is OutputFormat.HUMAN, workload_gated_issues_fatal=False)
    if names_only:
        registry = load_completion_registry(config)
    else:
        db = get_db()
        registry = load_request_registry(
            config,
            warn=output_format is OutputFormat.HUMAN,
            live_database=db,
        )
    table = build_secret_table(config, registry, sort_keys=parse_csv_sort(sort))
    if names_only:
        for row in table.rows:
            output.info(row.name)
        return
    if output_format is OutputFormat.JSON:
        from agentworks.cli._machine_output import write_json_stdout
        from agentworks.machine_output import MachineOutputCommand

        write_json_stdout(MachineOutputCommand.SECRET_LIST, secret_table_data(table))
        return
    render_secret_table(table)


@secret_app.command("describe")
def secret_describe(
    name: str = typer.Argument(..., help="Secret name to describe."),
    allow_interaction: bool = typer.Option(
        False,
        "--allow-interaction",
        help="Allow preview work that may prompt or require provider authentication.",
    ),
    output_format: Annotated[
        OutputFormat,
        typer.Option(
            "--output",
            help="Output format: human or json. Default: human.",
        ),
    ] = OutputFormat.HUMAN,
) -> None:
    """Show the full per-secret detail view.

    Five sections: header (name,
    kind, origin, description, hint, encoding); ``Referenced by:`` (one row per
    matching config reference); ``Used by (per current config):`` (one
    row per session whose current declarations reach this secret; a launch
    uses the applied env, which ``agw env show`` lists); ``Backend mappings:`` (per-active-source
    disposition with selected backend and provenance); ``Resolution preview:``
    (provider-aware, value-free availability). The default may perform
    non-disruptive provider work. ``--allow-interaction`` may prompt or
    authenticate and guarantees a definitive preview disposition.

    The secret must be in the Resource Registry: either operator-declared
    as a ``secret`` manifest or auto-declared via a reference's miss policy.
    The framework auto-declares missing names that something references;
    ``agw secret list`` shows every such name.
    """
    from agentworks.bootstrap import load_request_registry
    from agentworks.config import load_config
    from agentworks.secrets.inspect import describe_secret, render_secret_description, secret_description_data

    config = load_config(warn_issues=output_format is OutputFormat.HUMAN, workload_gated_issues_fatal=False)
    db = get_db()
    registry = load_request_registry(
        config,
        warn=output_format is OutputFormat.HUMAN,
        live_database=db,
    )
    impact = OperatorImpact.ALLOW if allow_interaction else OperatorImpact.NONE
    tty_access = ordinary_tty_interaction_access()
    desc = describe_secret(config, registry, name, impact=impact, tty_access=tty_access)
    if output_format is OutputFormat.JSON:
        from agentworks.cli._machine_output import write_json_stdout
        from agentworks.machine_output import MachineOutputCommand

        write_json_stdout(
            MachineOutputCommand.SECRET_DESCRIBE,
            secret_description_data(desc),
        )
        return
    render_secret_description(desc)


@secret_app.command("verify")
def secret_verify(
    names: Annotated[list[str], typer.Argument(help="Secret names to verify.")],
    allow_interaction: bool = typer.Option(
        False,
        "--allow-interaction",
        help="Allow sources that may prompt, authenticate, or require operator presence.",
    ),
) -> None:
    """Prove that declared secrets resolve without displaying their values."""
    from agentworks.bootstrap import load_request_registry
    from agentworks.config import load_config
    from agentworks.secrets.preview import PreviewStatus
    from agentworks.secrets.verification import render_verification, verify_secrets

    config = load_config()
    db = get_db()
    registry = load_request_registry(config, live_database=db)
    impact = OperatorImpact.ALLOW if allow_interaction else OperatorImpact.NONE
    tty_access = ordinary_tty_interaction_access()
    outcomes = verify_secrets(config, registry, names, impact=impact, tty_access=tty_access)
    render_verification(outcomes)
    if any(outcome.status is not PreviewStatus.AVAILABLE for outcome in outcomes):
        raise typer.Exit(1)
