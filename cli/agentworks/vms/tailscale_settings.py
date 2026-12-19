"""Per-operation Tailscale naming and subnet-route preferences."""

from __future__ import annotations

import ipaddress
import json
import re
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.errors import ExternalError, ValidationError
from agentworks.execution.requests import Command
from agentworks.naming import DNS_LABEL_MAX_LENGTH

if TYPE_CHECKING:
    from agentworks.execution.access import VMAccess
    from agentworks.vms.initializer.phase_a import OperationLog

_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\Z")


def node_name(vm_name: str, hostname_prefix: str) -> str:
    """Validate the operator's hostname prefix and composed Tailscale DNS label."""
    if hostname_prefix and _DNS_LABEL.fullmatch(hostname_prefix) is None:
        raise ValidationError(
            "hostname prefix must contain lowercase letters, digits or hyphens and start/end alphanumeric"
        )
    name = f"{hostname_prefix}-{vm_name}" if hostname_prefix else vm_name
    if len(name) > DNS_LABEL_MAX_LENGTH or _DNS_LABEL.fullmatch(name) is None:
        raise ValidationError(f"Tailscale hostname must be a DNS label of at most {DNS_LABEL_MAX_LENGTH} characters")
    return name


def configure_tailscale(
    access: VMAccess,
    *,
    accept_routes: bool,
    requested_hostname: str | None = None,
    log: OperationLog,
    deadline: float = 60,
) -> None:
    """Set route acceptance without rejoining, then report the VM's current view.

    The status schema is Tailscale's ``ipnstate.PeerStatus``: ``AllowedIPs``
    contains routes allowed through each peer, including its own
    ``TailscaleIPs``. Those host addresses and exit-node default routes are
    excluded. This observation does not prove traffic or router availability.
    See https://github.com/tailscale/tailscale/blob/main/ipn/ipnstate/ipnstate.go.
    """
    log.step("Tailscale preferences")
    flag = "--accept-routes=true" if accept_routes else "--accept-routes=false"
    access.run(Command(("tailscale", "set", flag), elevated=True, deadline=deadline), check=True)
    if accept_routes:
        _warn(log, "Accepting Tailscale subnet routes, including future approved routes.")
    if not accept_routes and requested_hostname is None:
        return

    result = access.run(Command(("tailscale", "status", "--json"), deadline=deadline), check=True)
    try:
        status = json.loads(result.stdout)
        if not isinstance(status, dict):
            raise ValueError
        if accept_routes:
            routes = _subnet_routes(status)
            message = "Current Tailscale subnet routes: " + (", ".join(routes) if routes else "none reported")
            output.info(message)
            log.output(message)
        if requested_hostname is not None:
            own = status["Self"]
            if not isinstance(own, dict) or not isinstance(own.get("DNSName"), str) or not own["DNSName"]:
                raise ValueError
            actual = own["DNSName"].split(".", 1)[0]
            if _DNS_LABEL.fullmatch(actual.casefold()) is None:
                raise ValueError
            if actual.casefold() != requested_hostname:
                _warn(log, f"Tailscale assigned node name '{actual}' instead of '{requested_hostname}'.")
    except (ValueError, TypeError, KeyError, UnicodeDecodeError) as error:
        raise ExternalError(
            "Tailscale preferences were applied, but its current routes or assigned name could not be read",
            hint="Inspect 'tailscale status --json' on the VM; no logout or rejoin is needed.",
        ) from error


def _warn(log: OperationLog, message: str) -> None:
    # Expected notices are not failed initialization steps.
    output.warn(message)
    log.output(message)


def _subnet_routes(status: dict[str, object]) -> tuple[str, ...]:
    """Read the external status boundary, excluding only peer IPs and defaults."""
    peers = status["Peer"]
    if peers is None:
        return ()
    if not isinstance(peers, dict):
        raise ValueError
    routes: set[ipaddress.IPv4Network | ipaddress.IPv6Network] = set()
    for peer in peers.values():
        if not isinstance(peer, dict):
            raise ValueError
        addresses = peer.get("TailscaleIPs", [])
        prefixes = peer.get("AllowedIPs", [])
        if addresses is None:
            addresses = []
        if prefixes is None:
            prefixes = []
        if not isinstance(addresses, list) or not isinstance(prefixes, list):
            raise ValueError
        if any(not isinstance(value, str) for value in (*addresses, *prefixes)):
            raise ValueError
        own_ips = {ipaddress.ip_address(value) for value in addresses}
        for value in prefixes:
            route = ipaddress.ip_network(value)
            if route.prefixlen == 0 or (route.num_addresses == 1 and route.network_address in own_ips):
                continue
            routes.add(route)
    return tuple(
        str(route)
        for route in sorted(routes, key=lambda route: (route.version, int(route.network_address), route.prefixlen))
    )
