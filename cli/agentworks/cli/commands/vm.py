"""`agentworks vm` -- manage virtual machines across declared vm-sites."""

from __future__ import annotations

from pathlib import Path  # noqa: TC003  # Typer resolves the runtime annotation.
from typing import Annotated

import typer

from agentworks.cli._app import CommandPathGroup, app
from agentworks.cli._helpers import get_db, ordinary_tty_interaction_policy, parse_csv_sort
from agentworks.db import DesiredRuntimeState  # noqa: TC001 (Typer resolves annotations at runtime)
from agentworks.machine_output import OutputFormat

vm_app = typer.Typer(
    cls=CommandPathGroup,
    name="vm",
    help="Manage virtual machines.",
    no_args_is_help=True,
)
app.add_typer(vm_app)


@vm_app.command("create")
def vm_create(
    name: Annotated[str, typer.Argument(help="VM name")],
    template: Annotated[str | None, typer.Option("--template", help="VM template")] = None,
    spec: Annotated[
        str | None,
        typer.Option("--spec", help="Inline JSON VM spec applied after the selected VM template"),
    ] = None,
    admin_template: Annotated[
        str | None,
        typer.Option(
            "--admin-template",
            help=(
                "admin-template to provision the VM's admin user from (a "
                "declared admin-template resource; default: the 'default' "
                "admin-template)"
            ),
        ),
    ] = None,
    admin_spec: Annotated[
        str | None,
        typer.Option(
            "--admin-spec",
            help="Inline JSON admin spec applied after the selected admin template",
        ),
    ] = None,
    site: Annotated[
        str | None,
        typer.Option(
            "--site",
            help=(
                "vm-site to create the VM at (a declared vm-site resource; "
                "falls back to defaults.site, else the single ready "
                "site is inferred; when several are ready, prompts for "
                "a choice)"
            ),
        ),
    ] = None,
    accept_routes: Annotated[
        bool,
        typer.Option(
            "--accept-routes/--no-accept-routes",
            help="Accept Tailscale subnet routes (including future approved routes)",
        ),
    ] = True,
    hostname_prefix: Annotated[
        str, typer.Option("--hostname-prefix", help="Prefix the Tailscale node name; default: bare VM name")
    ] = "",
) -> None:
    """Create a new VM (provision + initialize).

    Hardware starts with the selected vm-template and the admin user starts
    with the selected admin-template. The two inline spec options apply the
    final VM-specific layers after those respective templates.
    """
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import create_vm

    config = load_config()
    create_vm(
        get_db(),
        config,
        name=name,
        template=template,
        spec=spec,
        admin_template=admin_template,
        admin_spec=admin_spec,
        site=site,
        interaction=interaction,
        accept_routes=accept_routes,
        hostname_prefix=hostname_prefix,
    )


@vm_app.command("list")
def vm_list(
    status: Annotated[bool, typer.Option("--status", help="Include live runtime status")] = False,
    sort: Annotated[
        str | None,
        typer.Option("--sort", help="Sort by comma-separated keys: alpha, creation. Default: alpha."),
    ] = None,
    names_only: Annotated[
        bool,
        typer.Option(
            "--names-only",
            help="Emit one VM name per line (no header, no formatting). "
            "Used by shell completion; the order matches the table's row order.",
        ),
    ] = False,
    output_format: Annotated[
        OutputFormat,
        typer.Option("--output", help="Output format: human or json. Default: human."),
    ] = OutputFormat.HUMAN,
) -> None:
    """List VMs."""
    if names_only and output_format is OutputFormat.JSON:
        raise typer.BadParameter("cannot be used with --output json", param_hint="--names-only")
    if status and names_only:
        raise typer.BadParameter("cannot be used with --names-only", param_hint="--status")

    from agentworks.vms.manager import list_vms, render_vm_listing, vm_listing

    if names_only:
        list_vms(get_db(), names_only=True, sort_keys=parse_csv_sort(sort))
        return

    config = None
    interaction = None
    if status:
        from agentworks.config import load_config

        config = load_config(warn_issues=output_format is OutputFormat.HUMAN)
        interaction = ordinary_tty_interaction_policy()
    if output_format is OutputFormat.JSON:
        from agentworks import output
        from agentworks.cli._machine_output import write_json_stdout
        from agentworks.machine_output import MachineOutputCommand
        from agentworks.vms.manager.inspect import vm_listing_data

        with output.suppress_presentation():
            listing = vm_listing(
                get_db(),
                config,
                include_status=status,
                interaction=interaction,
                sort_keys=parse_csv_sort(sort),
            )
        write_json_stdout(
            MachineOutputCommand.VM_LIST,
            vm_listing_data(listing),
        )
        return
    listing = vm_listing(
        get_db(),
        config,
        include_status=status,
        interaction=interaction,
        sort_keys=parse_csv_sort(sort),
    )
    render_vm_listing(listing, names_only=names_only, include_status=status)


@vm_app.command("backup")
def vm_backup(
    name: Annotated[str, typer.Argument(help="VM name")],
) -> None:
    """Create a full backup of a VM: metadata, agents, workspaces, and files."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.backup import backup_vm

    backup_vm(get_db(), load_config(), name, interaction=interaction)


@vm_app.command("confirm-release")
def vm_confirm_release(
    name: Annotated[str, typer.Argument(help="VM name")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip confirmation")] = False,
) -> None:
    """Observe and explicitly record a VM's live Debian release."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import confirm_vm_release

    confirm_vm_release(get_db(), load_config(), name, yes=yes, interaction=interaction)


@vm_app.command("describe")
def vm_describe(
    name: Annotated[str, typer.Argument(help="VM name")],
    output_format: Annotated[
        OutputFormat,
        typer.Option("--output", help="Output format: human or json. Default: human."),
    ] = OutputFormat.HUMAN,
) -> None:
    """Show detailed information about a VM."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import describe_vm, vm_description

    config = load_config(warn_issues=output_format is OutputFormat.HUMAN)
    if output_format is OutputFormat.JSON:
        from agentworks import output
        from agentworks.cli._machine_output import write_json_stdout
        from agentworks.machine_output import MachineOutputCommand
        from agentworks.vms.manager.inspect import vm_description_data

        with output.suppress_presentation():
            description = vm_description(get_db(), config, name, interaction=interaction)
        write_json_stdout(
            MachineOutputCommand.VM_DESCRIBE,
            vm_description_data(description),
        )
        return
    describe_vm(get_db(), config, name, interaction=interaction)


@vm_app.command("verify-connection")
def vm_verify_connection(
    name: Annotated[str, typer.Argument(help="VM name")],
) -> None:
    """Verify the canonical admin connection without activating the VM."""
    from agentworks import output
    from agentworks.bootstrap import load_request_registry
    from agentworks.config import load_config
    from agentworks.vms.manager import verify_vm_connection

    config = load_config()
    db = get_db()
    registry = load_request_registry(config, live_database=db)
    result = verify_vm_connection(db, config, registry, name)
    output.result(f"VM '{result.name}' connection verified via {result.transport}.")


@vm_app.command("set-desired-state")
def vm_set_desired_state(
    name: Annotated[str, typer.Argument(help="VM name")],
    state: Annotated[
        DesiredRuntimeState,
        typer.Argument(help="Desired runtime state"),
    ],
) -> None:
    """Set the stored runtime target without changing the running state."""
    from agentworks.vms.manager import set_vm_desired_runtime_state

    set_vm_desired_runtime_state(get_db(), name=name, state=state)


@vm_app.command("reconcile")
def vm_reconcile(
    name: Annotated[str | None, typer.Argument(help="VM name")] = None,
    all_vms: Annotated[bool, typer.Option("--all", help="Reconcile all VMs and their stored children")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Observe and report without changing runtime")] = False,
) -> None:
    """Converge selected VMs and their children to stored runtime targets."""
    from agentworks.config import load_config
    from agentworks.runtime_state import reconcile_vm

    reconcile_vm(
        get_db(),
        load_config(),
        name=name,
        all_vms=all_vms,
        dry_run=dry_run,
        interaction=ordinary_tty_interaction_policy(),
    )


@vm_app.command("import-host-keys")
def vm_import_host_keys(
    names: Annotated[
        list[str] | None,
        typer.Argument(help="VMs to import host keys for (or use --all)", show_default=False),
    ] = None,
    all_vms: Annotated[bool, typer.Option("--all", help="Import for every VM")] = False,
    known_hosts: Annotated[
        Path | None,
        typer.Option("--known-hosts", help="Read this known_hosts file instead of ~/.ssh/known_hosts."),
    ] = None,
) -> None:
    """Import VM host keys from a known_hosts file into the host-key store.

    Matches each VM's tailnet address with OpenSSH's own ssh-keygen, so the
    result is what ssh would have trusted. A VM that already has a record is
    never changed. Every run rewrites the managed SSH config entries. Exits
    non-zero while any selected VM has no record. For a VM with no matching
    entry, verify its host key fingerprints against its console or provider,
    gather the keys with ssh-keyscan into a file, and pass it with --known-hosts.
    """
    if all_vms == bool(names):
        raise typer.BadParameter("provide VM names or --all, not both")
    from agentworks.config import load_config
    from agentworks.vms.manager.host_keys import import_host_keys, render_import

    outcomes = import_host_keys(get_db(), load_config(), names or [], all_vms=all_vms, known_hosts=known_hosts)
    raise typer.Exit(0 if render_import(outcomes) else 1)


@vm_app.command("start")
def vm_start(
    name: Annotated[str, typer.Argument(help="VM name")],
) -> None:
    """Start a stopped VM."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import start_vm

    start_vm(get_db(), load_config(), name, interaction=interaction)


@vm_app.command("stop")
def vm_stop(
    name: Annotated[str, typer.Argument(help="VM name")],
) -> None:
    """Stop a running VM."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import stop_vm

    stop_vm(get_db(), load_config(), name, interaction=interaction)


@vm_app.command("delete")
def vm_delete(
    name: Annotated[str, typer.Argument(help="VM name")],
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help=(
                "Also delete dependent workspaces, agents and sessions, and remove the VM's row even when "
                "its backend could not be deleted"
            ),
        ),
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip confirmation")] = False,
) -> None:
    """Delete a VM and clean up all resources."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import delete_vm

    delete_vm(
        get_db(),
        load_config(),
        name,
        force=force,
        yes=yes,
        interaction=interaction,
    )


@vm_app.command("rekey")
def vm_rekey(
    name: Annotated[str, typer.Argument(help="VM name")],
    wait_for_share: Annotated[
        bool, typer.Option("--wait-for-share", help="Wait for operator to share VM back to their tailnet")
    ] = False,
    secret: Annotated[
        str | None,
        typer.Option("--secret", help="Resolve the replacement auth key from this declared secret."),
    ] = None,
    prompt: Annotated[
        bool,
        typer.Option(
            "--prompt",
            help="Prompt for the replacement auth key instead of using a configured secret source.",
        ),
    ] = False,
    accept_routes: Annotated[
        bool,
        typer.Option(
            "--accept-routes/--no-accept-routes",
            help="Accept Tailscale subnet routes (including future approved routes)",
        ),
    ] = True,
    hostname_prefix: Annotated[
        str, typer.Option("--hostname-prefix", help="Prefix the Tailscale node name; default: bare VM name")
    ] = "",
) -> None:
    """Assign a new Tailscale auth key to a VM (logout + rejoin)."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import rekey_vm

    rekey_vm(
        get_db(),
        load_config(),
        name,
        wait_for_share=wait_for_share,
        secret=secret,
        prompt=prompt,
        interaction=interaction,
        accept_routes=accept_routes,
        hostname_prefix=hostname_prefix,
    )


@vm_app.command("recover")
def vm_recover(
    name: Annotated[str, typer.Argument(help="VM name")],
) -> None:
    """Repair a VM's SSH access, python3 and Tailscale node.

    Starts the VM first if it is stopped. Then, through the platform's own
    channel, without the VM's Tailscale: records a missing host key once you
    confirm its fingerprints, restores your SSH key, restarts a broken SSH
    server, installs python3,
    starts tailscaled if it is not running, and rejoins Tailscale only when
    the node needs a login. Then it waits for the VM to answer over SSH, and
    records your configured SSH identity as the VM's.
    """
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import recover_vm

    recover_vm(get_db(), load_config(), name, interaction=interaction)


@vm_app.command("reinit")
def vm_reinit(
    name: Annotated[str, typer.Argument(help="VM name")],
    admin_template: Annotated[
        str | None,
        typer.Option(
            "--admin-template",
            help="Re-point the VM's admin user to a different declared admin-template, then reinit to apply it",
        ),
    ] = None,
    admin_spec: Annotated[
        str | None,
        typer.Option(
            "--admin-spec",
            help=(
                "Inline JSON admin spec applied after the selected admin template, replacing the stored one; "
                "'{}' or an exact empty string clears it (whitespace is invalid)"
            ),
        ),
    ] = None,
    accept_routes: Annotated[
        bool,
        typer.Option(
            "--accept-routes/--no-accept-routes",
            help="Accept Tailscale subnet routes (including future approved routes)",
        ),
    ] = True,
) -> None:
    """Re-run initialization on a provisioned VM using its stored templates and final specs."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import reinit_vm

    reinit_vm(
        get_db(),
        load_config(),
        name,
        admin_template=admin_template,
        admin_spec=admin_spec,
        interaction=interaction,
        accept_routes=accept_routes,
    )


@vm_app.command("exec", context_settings={"allow_extra_args": True, "allow_interspersed_args": False})
def vm_exec(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="VM name")],
    workspace: Annotated[
        str | None,
        typer.Option("--workspace", help="Run from a workspace"),
    ] = None,
) -> None:
    """Execute a command on a VM as the admin user."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import exec_vm

    if not ctx.args:
        typer.echo("Error: missing command", err=True)
        raise typer.Exit(1)
    raise typer.Exit(
        exec_vm(
            get_db(),
            load_config(),
            name,
            ctx.args,
            workspace_name=workspace,
            interaction=interaction,
        )
    )


@vm_app.command("shell")
def vm_shell(
    name: Annotated[str, typer.Argument(help="VM name")],
    platform: Annotated[
        bool,
        typer.Option(
            "--platform",
            help=(
                "Open the platform's own shell (limactl, wsl.exe, or SSH to a cloud VM's public address), "
                "which works without the VM's Tailscale."
            ),
        ),
    ] = False,
    workspace: Annotated[
        str | None,
        typer.Option("--workspace", help="cd into a workspace (not with --platform)"),
    ] = None,
) -> None:
    """Open a shell on a VM as the admin user (as Lima's own guest user under --platform on Lima)."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import shell_vm

    raise typer.Exit(
        shell_vm(
            get_db(),
            load_config(),
            name,
            native_shell=platform,
            workspace_name=workspace,
            interaction=interaction,
        )
    )


@vm_app.command("port-forward")
def vm_port_forward(
    name: Annotated[str, typer.Argument(help="VM name")],
    ports: Annotated[list[str], typer.Argument(help="Port specs: [LOCAL_PORT:]REMOTE_PORT")],
    address: Annotated[str, typer.Option("--address", help="Local address to bind to")] = "localhost",
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Verbose SSH output")] = False,
) -> None:
    """Forward local port(s) to a VM (like kubectl port-forward)."""
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import port_forward_vm

    raise typer.Exit(
        port_forward_vm(
            get_db(),
            load_config(),
            name,
            ports,
            address=address,
            verbose=verbose,
            interaction=interaction,
        )
    )


@vm_app.command("logs")
def vm_logs(
    name: Annotated[str, typer.Argument(help="VM name")],
    show_all: Annotated[bool, typer.Option("--all", help="Show all logs instead of only the latest")] = False,
) -> None:
    """Show operation logs for a VM."""
    from agentworks import output
    from agentworks.execution import oplog

    logs = oplog.vm_logs(name)

    if not logs:
        output.info(f"No operation logs found for VM '{name}'.")
        return

    # Header names the log file (the handler owns any decoration); the raw
    # log body is emitted flush-left so it stays copy-paste faithful.
    display = logs if show_all else logs[:1]
    for log in display:
        output.info(log.name)
        # The log is written as UTF-8, whatever the workstation's locale.
        output.info(log.read_text(encoding="utf-8", errors="replace").rstrip("\n"))
        output.info("")


@vm_app.command("scp")
def vm_scp(
    source: Annotated[str, typer.Argument(help="Source path (local or NAME:path)")],
    destination: Annotated[str, typer.Argument(help="Destination path (local or NAME:path)")],
    recursive: Annotated[bool, typer.Option("--recursive", "-r", help="Copy directories recursively")] = False,
    workspace: Annotated[
        str | None, typer.Option("--workspace", help="Base remote relative paths in a workspace")
    ] = None,
) -> None:
    """Copy files between this workstation and the VM's admin account.

    Downloads of home contents use NAME:~/.; bare NAME:~ is refused.
    """
    interaction = ordinary_tty_interaction_policy()
    from agentworks.config import load_config
    from agentworks.vms.manager import scp_vm

    raise typer.Exit(
        scp_vm(
            get_db(),
            load_config(),
            source,
            destination,
            recursive=recursive,
            workspace_name=workspace,
            interaction=interaction,
        )
    )
