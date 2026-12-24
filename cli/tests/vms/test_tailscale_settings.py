"""Route preference and observed naming through a recording guest access."""

from __future__ import annotations

import json

import pytest

from agentworks.errors import ExternalError, ValidationError
from agentworks.execution.requests import Command
from agentworks.execution.results import Completed, Result
from agentworks.vms.tailscale_settings import configure_tailscale, node_name
from tests.phase_b_support import StepGuest

STATUS = Command(("tailscale", "status", "--json"), deadline=60)
ENABLE = Command(("tailscale", "set", "--accept-routes=true"), elevated=True, deadline=60)
DISABLE = Command(("tailscale", "set", "--accept-routes=false"), elevated=True, deadline=60)


@pytest.fixture
def guest() -> StepGuest:
    return StepGuest(local_files=False)


@pytest.mark.parametrize(
    "prefix,expected", [("", "box"), ("work", "work-box"), ("a1", "a1-box"), ("work-", "work--box")]
)
def test_tailscale_name_is_independent_of_system_slug(prefix: str, expected: str) -> None:
    assert node_name("box", prefix) == expected


@pytest.mark.parametrize("prefix", ["-bad", "bad_name", "Bad", "bad name", "bad\nname", "a" * 60])
def test_invalid_composed_name_is_refused(prefix: str) -> None:
    with pytest.raises(ValidationError):
        node_name("box", prefix)


def test_dns_label_length_boundary() -> None:
    assert len(node_name("box", "a" * 59)) == 63
    with pytest.raises(ValidationError):
        node_name("box", "a" * 60)


def test_enabling_lists_subnets_but_not_peer_addresses_or_exit_routes(guest, captured_output) -> None:
    status = {
        "Self": {"DNSName": "work-box.tailnet.ts.net."},
        "Peer": {
            "router": {
                "TailscaleIPs": ["100.64.0.2", "fd7a:115c:a1e0::2"],
                "AllowedIPs": [
                    "100.64.0.2/32",
                    "fd7a:115c:a1e0::2/128",
                    "0.0.0.0/0",
                    "::/0",
                    "10.192.0.0/11",
                    "2001:db8::/64",
                    "192.0.2.7/32",
                    "2001:db8:1::7/128",
                ],
            },
            "other-router": {"AllowedIPs": ["10.192.0.0/11"]},
        },
    }
    guest.respond(STATUS, Result(Completed(0), json.dumps(status).encode()))

    configure_tailscale(guest.access, accept_routes=True, requested_hostname="work-box", log=guest.log)

    assert guest.commands() == [ENABLE, STATUS]
    assert len(captured_output.warnings) == 1
    assert guest.log.warned == []
    [listing] = captured_output.info
    for value in ("10.192.0.0/11", "2001:db8::/64", "192.0.2.7/32", "2001:db8:1::7/128"):
        assert listing.count(value) == 1
    for value in ("100.64.0.2", "fd7a:115c:a1e0::2", "0.0.0.0/0", "::/0"):
        assert value not in listing


@pytest.mark.parametrize(
    "peers", [None, {}, {"host": {"TailscaleIPs": ["100.64.0.2"], "AllowedIPs": ["100.64.0.2/32"]}}]
)
def test_empty_route_set_still_enables_acceptance_and_reports_observation(guest, captured_output, peers) -> None:
    guest.respond(STATUS, Result(Completed(0), json.dumps({"Peer": peers}).encode()))

    configure_tailscale(guest.access, accept_routes=True, log=guest.log)

    assert guest.commands() == [ENABLE, STATUS]
    assert len(captured_output.warnings) == 1
    assert len(captured_output.info) == 1
    assert guest.log.warned == []


def test_opt_out_actually_disables_prior_acceptance_without_rejoining(guest, captured_output) -> None:
    configure_tailscale(guest.access, accept_routes=False, log=guest.log)

    assert guest.commands() == [DISABLE]
    assert captured_output.warnings == []


@pytest.mark.parametrize("assigned,warnings", [("box.tailnet.ts.net.", 0), ("box-1.tailnet.ts.net.", 1)])
def test_node_name_collision_is_reported_even_with_routes_disabled(guest, captured_output, assigned, warnings) -> None:
    guest.respond(STATUS, Result(Completed(0), json.dumps({"Self": {"DNSName": assigned}}).encode()))

    configure_tailscale(guest.access, accept_routes=False, requested_hostname="box", log=guest.log)

    assert guest.commands() == [DISABLE, STATUS]
    assert len(captured_output.warnings) == warnings
    if warnings:
        assert "box-1" in captured_output.warnings[0]
    assert guest.log.warned == []


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"null",
        b"[]",
        b"{}",
        b'{"Peer":[]}',
        b'{"Peer":{"router":{"AllowedIPs":["invalid"]}}}',
        b'{"Peer":{"router":{"AllowedIPs":[12]}}}',
    ],
)
def test_unreadable_route_observation_is_not_reported_as_empty(guest, captured_output, payload) -> None:
    guest.respond(STATUS, Result(Completed(0), payload))

    with pytest.raises(ExternalError):
        configure_tailscale(guest.access, accept_routes=True, log=guest.log)

    assert guest.commands() == [ENABLE, STATUS]
    assert len(captured_output.warnings) == 1
    assert captured_output.info == []


def test_failed_setting_never_claims_acceptance(guest, captured_output) -> None:
    from agentworks.execution.errors import CommandFailed

    guest.access.answer = lambda call: Result(Completed(1)) if call.request == ENABLE else None
    with pytest.raises(CommandFailed):
        configure_tailscale(guest.access, accept_routes=True, log=guest.log)

    assert guest.commands() == [ENABLE]
    assert captured_output.warnings == []


@pytest.mark.parametrize("command", ["create", "reinit", "rekey"])
@pytest.mark.parametrize("opt_out", [False, True])
def test_cli_forwards_route_preference(monkeypatch, command, opt_out) -> None:
    from tests.test_vm_cli_surface import _invoke

    captured: dict[str, object] = {}
    argv = ["vm", command, "box"] + (["--no-accept-routes"] if opt_out else [])
    result = _invoke(monkeypatch, argv, f"agentworks.vms.manager.{command}_vm", captured)

    assert result.exit_code == 0, result.output
    assert captured["accept_routes"] is not opt_out


@pytest.mark.parametrize("command", ["create", "rekey"])
def test_cli_forwards_tailscale_hostname_prefix(monkeypatch, command) -> None:
    from tests.test_vm_cli_surface import _invoke

    captured: dict[str, object] = {}
    result = _invoke(
        monkeypatch,
        ["vm", command, "box", "--hostname-prefix", "work"],
        f"agentworks.vms.manager.{command}_vm",
        captured,
    )

    assert result.exit_code == 0, result.output
    assert captured["hostname_prefix"] == "work"


@pytest.mark.parametrize("command", ["create", "rekey"])
@pytest.mark.parametrize("prefix", ["bad_name", "a" * 64])
def test_service_refuses_invalid_node_name_before_secrets_or_vm_mutation(
    db, make_config, resolve_counter, command, prefix
):
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.vms import manager

    operation = getattr(manager, f"{command}_vm")
    with pytest.raises(ValidationError):
        if command == "create":
            operation(db, make_config(), name="box", hostname_prefix=prefix, interaction=TtyInteractionPolicy.REFUSE)
        else:
            operation(db, make_config(), "box", hostname_prefix=prefix, interaction=TtyInteractionPolicy.REFUSE)

    assert resolve_counter == []
    assert db.list_vms() == []


def test_route_and_hostname_options_reach_completion_tree():
    from agentworks.cli import app
    from agentworks.completions.spec import build_spec

    vm = build_spec(app).subcommands["vm"]
    for command in ("create", "reinit", "rekey"):
        options = {option for parameter in vm.subcommands[command].params for option in parameter.opts}
        assert {"--accept-routes", "--no-accept-routes"} <= options
        assert ("--hostname-prefix" in options) is (command != "reinit")


@pytest.mark.parametrize("own", [None, {}, {"DNSName": ""}, {"DNSName": 7}, {"DNSName": "bad\nlabel.tailnet.ts.net."}])
def test_unreadable_assigned_name_is_not_silently_accepted(guest, own):
    guest.respond(STATUS, Result(Completed(0), json.dumps({"Self": own}).encode()))

    with pytest.raises(ExternalError):
        configure_tailscale(guest.access, accept_routes=False, requested_hostname="box", log=guest.log)

    assert guest.commands() == [DISABLE, STATUS]
