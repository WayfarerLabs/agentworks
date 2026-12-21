"""Per-call rekey selection across the real orchestration/secret boundary."""

from __future__ import annotations

import sys
from uuid import uuid4

import pytest

from agentworks import output
from agentworks.db import VMStatus
from agentworks.errors import (
    AgentworksError,
    ConfigError,
    ConnectivityError,
    ExternalError,
    NotFoundError,
    ValidationError,
)
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.vms import manager
from agentworks.vms.manager.tailscale import rekeyed_unknown_outcome_hint, rekeyed_unread_address_hint
from tests.conftest import ManifestDoc
from tests.vms.test_remaining_commands_orchestrated import (
    _fake_rekey_channel,
    _fake_status,
    _proxmox,
    _reachable,
    _seed_vm,
)
from tests.vms.test_remaining_commands_orchestrated import (
    _on_tailscale as _on_tailscale,
)
from tests.vms.test_remaining_commands_orchestrated import (
    _stub_ssh_identity as _stub_ssh_identity,
)

pytestmark = pytest.mark.usefixtures("_stub_ssh_identity", "_on_tailscale")


def test_replacement_secret_reaches_the_rekey_script_without_persisting(
    db, make_config, resolve_counter, monkeypatch, captured_output
) -> None:
    config = make_config(
        '[secret_config]\nsources = ["env-var"]\n',
        manifests=[ManifestDoc("secret", "replacement-key", description="replacement")],
    )
    monkeypatch.setenv("AW_SECRET_REPLACEMENT_KEY", "replacement-value")
    monkeypatch.delenv("AW_SECRET_TAILSCALE_AUTH_KEY", raising=False)
    _seed_vm(db)
    original_template = db.get_vm("box").template
    _reachable(monkeypatch, True)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    guest = _fake_rekey_channel(monkeypatch)
    pauses = []
    monkeypatch.setattr(output, "pause", lambda message: pauses.append(message))

    manager.rekey_vm(
        db,
        config,
        "box",
        secret="replacement-key",
        wait_for_share=True,
        interaction=TtyInteractionPolicy.REFUSE,
    )

    assert resolve_counter == [["replacement-key", "proxmox-token"]]
    assert events == ["status"]
    assert [b"replacement-value" in script for script in guest.scripts] == [True, False]
    assert len(pauses) == 1
    assert db.get_vm("box").template == original_template
    from agentworks.bootstrap import build_registry
    from agentworks.vms.templates import resolve_template

    assert resolve_template(build_registry(config), original_template).tailscale_auth_key == "tailscale-auth-key"


@pytest.mark.parametrize("secret", ["", "bad name", "-invalid", "unknown-key"])
def test_explicit_secret_is_validated_before_operations(db, make_config, resolve_counter, monkeypatch, secret) -> None:
    config = make_config()
    _seed_vm(db)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    expected = NotFoundError if secret == "unknown-key" else ValidationError
    with pytest.raises(expected):
        manager.rekey_vm(db, config, "box", secret=secret, interaction=TtyInteractionPolicy.REFUSE)
    assert resolve_counter == []
    assert events == []
    assert db.get_vm("box").tailscale_host == "100.64.0.9"


def test_secret_and_prompt_are_mutually_exclusive(db, make_config, resolve_counter, monkeypatch) -> None:
    config = make_config(
        '[secret_config]\nsources = ["env-var"]\n',
        manifests=[ManifestDoc("secret", "replacement-key", description="replacement")],
    )
    _seed_vm(db)
    before = db.get_vm("box")
    monkeypatch.setenv("AW_SECRET_REPLACEMENT_KEY", "replacement-value")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    prompts = []
    monkeypatch.setattr(output, "prompt_secret", lambda label, **kwargs: prompts.append(label) or "fresh-key")
    _reachable(monkeypatch, True)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    guest = _fake_rekey_channel(monkeypatch)

    with pytest.raises(ValidationError):
        manager.rekey_vm(
            db, config, "box", secret="replacement-key", prompt=True, interaction=TtyInteractionPolicy.ALLOW
        )
    assert resolve_counter == []
    assert prompts == []
    assert events == []
    assert guest.scripts == []
    assert db.get_vm("box") == before


def test_prompt_ignores_stale_key_but_resolves_site_normally(
    db, make_config, resolve_counter, monkeypatch, captured_output
) -> None:
    from agentworks.capabilities.secret_backend import env_var

    config = make_config('[secret_config]\nsources = ["env-var"]\n')
    _seed_vm(db)
    monkeypatch.setenv("AW_SECRET_TAILSCALE_AUTH_KEY", "stale-key")
    # As the entry point leaves it: the stale carrier is withheld from the environment.
    env_var.withhold_carriers()
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    prompted = []
    monkeypatch.setattr(output, "prompt_secret", lambda label, **kwargs: prompted.append(label) or "fresh-key")
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    guest = _fake_rekey_channel(monkeypatch)

    manager.rekey_vm(db, config, "box", prompt=True, interaction=TtyInteractionPolicy.ALLOW)

    assert len(resolve_counter) == 1
    assert sorted(resolve_counter[0]) == ["proxmox-token", "tailscale-auth-key"]
    assert len(prompted) == 1 and "tailscale-auth-key" in prompted[0]
    assert [b"fresh-key" in script for script in guest.scripts] == [True, False]
    assert all(b"stale-key" not in script for script in guest.scripts)


@pytest.mark.parametrize(
    "interaction,usable", [(TtyInteractionPolicy.REFUSE, True), (TtyInteractionPolicy.ALLOW, False)]
)
def test_prompt_refuses_without_terminal_authority(
    db, make_config, resolve_counter, monkeypatch, interaction, usable
) -> None:
    config = make_config()
    _seed_vm(db)
    monkeypatch.setenv("AW_SECRET_TAILSCALE_AUTH_KEY", "stale-key")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: usable)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    with pytest.raises(ConfigError):
        manager.rekey_vm(db, config, "box", prompt=True, interaction=interaction)
    assert resolve_counter == []
    assert events == []


@pytest.mark.parametrize("value", ["key\nsecond", "key\rsecond", "key\0second"])
def test_prompted_key_is_line_safe_before_operations(db, make_config, monkeypatch, value) -> None:
    config = make_config()
    _seed_vm(db)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(output, "prompt_secret", lambda label, **kwargs: value)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    with pytest.raises(ExternalError if "\0" in value else ValidationError) as caught:
        manager.rekey_vm(db, config, "box", prompt=True, interaction=TtyInteractionPolicy.ALLOW)
    assert value not in repr((caught.value.args, vars(caught.value)))
    assert events == []


@pytest.mark.parametrize("options", [["--secret", "replacement-key"], ["--secret", ""], ["--prompt"]])
def test_cli_forwards_key_selection(db, make_config, monkeypatch, options) -> None:
    from typer.testing import CliRunner

    from agentworks.cli.commands.vm import vm_app

    config = make_config()
    monkeypatch.setattr("agentworks.config.load_config", lambda: config)
    monkeypatch.setattr("agentworks.cli.commands.vm.get_db", lambda: db)
    calls = []
    monkeypatch.setattr(manager, "rekey_vm", lambda *args, **kwargs: calls.append(kwargs))
    result = CliRunner().invoke(vm_app, ["rekey", "box", *options])
    assert result.exit_code == 0, result.exception
    assert calls[0]["prompt"] == (options == ["--prompt"])
    assert calls[0]["secret"] == (None if options == ["--prompt"] else options[1])


def test_cli_rejects_removed_ignore_env_option() -> None:
    from typer.testing import CliRunner

    from agentworks.cli.commands.vm import vm_app

    assert CliRunner().invoke(vm_app, ["rekey", "box", "--ignore-env"]).exit_code == 2


@pytest.mark.parametrize("target", ["running", "on-demand"])
def test_forced_prompt_rekey_prompts_unlocked_and_reuses_its_cache_for_racing_activation(
    db, make_config, resolve_counter, monkeypatch, target
) -> None:
    from agentworks.db import DesiredRuntimeState
    from agentworks.errors import StateError
    from agentworks.native_locks import NativeLockBusyError, native_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.plugins.proxmox.platform import ProxmoxPlatform
    from agentworks.secrets.resolver import Resolver

    config = make_config('[secret_config]\nsources = ["env-var"]\n')
    _seed_vm(db)
    before = db.get_vm("box")
    db.set_vm_desired_runtime_state("box", DesiredRuntimeState(target), expected_vm_uuid=before.vm_uuid)
    monkeypatch.setenv("AW_SECRET_TAILSCALE_AUTH_KEY", "stale-key")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    prompts = []

    def prompt(label, **kwargs):
        # The key is entered before the rekey takes its lock set.
        with native_locks(db.path, vm_exclusive("box")):
            prompts.append(label)
        return "fresh-key"

    monkeypatch.setattr(output, "prompt_secret", prompt)
    _reachable(monkeypatch, False)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    statuses = iter((VMStatus.RUNNING, VMStatus.STOPPED, VMStatus.STOPPED))
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *args: next(statuses))

    def await_tailnet(*args, **kwargs):
        with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive("box")):
            pytest.fail("another mutation entered during the activation's wait")
        events.append("wait")

    monkeypatch.setattr(manager, "_await_tailnet", await_tailnet)
    monkeypatch.setattr(Resolver, "resolve_gate", lambda *args: pytest.fail("late source resolution"))
    closed = []
    original_close = Resolver.close

    def close(resolver):
        original_close(resolver)
        closed.append(resolver)

    monkeypatch.setattr(Resolver, "close", close)
    guest = _fake_rekey_channel(monkeypatch)

    manager.rekey_vm(db, config, "box", prompt=True, interaction=TtyInteractionPolicy.ALLOW)

    assert len(prompts) == 1
    assert resolve_counter == [["tailscale-auth-key", "proxmox-token"]]
    assert events == ["start", "wait"]
    assert [b"fresh-key" in script for script in guest.scripts] == [True, False]
    after = db.get_vm("box")
    assert (after.vm_uuid, after.desired_runtime_state, after.template) == (
        before.vm_uuid,
        DesiredRuntimeState(target),
        before.template,
    )
    assert len(closed) == 1
    with pytest.raises(StateError):
        closed[0].get("tailscale-auth-key")
    with native_locks(db.path, vm_exclusive("box")):
        pass


def test_forced_prompt_cancellation_preserves_intent_and_holds_no_lock(db, make_config, monkeypatch) -> None:
    from agentworks.db import DesiredRuntimeState
    from agentworks.errors import StateError, UserAbort
    from agentworks.native_locks import native_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.secrets.resolver import Resolver

    config = make_config('[secret_config]\nsources = ["env-var"]\n')
    _seed_vm(db)
    before = db.get_vm("box")
    db.set_vm_desired_runtime_state("box", DesiredRuntimeState.ON_DEMAND, expected_vm_uuid=before.vm_uuid)
    before = db.get_vm("box")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    def prompt(label, **kwargs):
        with native_locks(db.path, vm_exclusive("box")):
            pass
        raise UserAbort("cancelled")

    monkeypatch.setattr(output, "prompt_secret", prompt)
    events = _fake_status(monkeypatch, VMStatus.RUNNING)
    closed = []
    original_close = Resolver.close

    def close(resolver):
        original_close(resolver)
        closed.append(resolver)

    monkeypatch.setattr(Resolver, "close", close)
    with pytest.raises(UserAbort):
        manager.rekey_vm(db, config, "box", prompt=True, interaction=TtyInteractionPolicy.ALLOW)

    assert db.get_vm("box") == before
    assert events == []
    assert len(closed) == 1
    with pytest.raises(StateError):
        closed[0].get("tailscale-auth-key")
    with native_locks(db.path, vm_exclusive("box")):
        pass


@pytest.mark.parametrize("accept_routes", [True, False])
def test_rekey_selects_node_name_and_applies_routes_after_join(db, make_config, monkeypatch, accept_routes):
    import agentworks.execution as execution
    from agentworks.execution.access import Admin
    from agentworks.execution.requests import Command
    from tests.vm_access_support import RecordingVMAccess

    config = make_config()
    _seed_vm(db)
    monkeypatch.setenv("AW_SECRET_TAILSCALE_AUTH_KEY", "fresh-key")
    _fake_status(monkeypatch, VMStatus.RUNNING)
    guest = _fake_rekey_channel(monkeypatch)
    access = execution.vm_access(db.get_vm("box"), config, Admin())
    assert isinstance(access, RecordingVMAccess)

    manager.rekey_vm(
        db, config, "box", hostname_prefix="work", accept_routes=accept_routes, interaction=TtyInteractionPolicy.REFUSE
    )

    assert "--hostname=work-box" in guest.payloads[0]
    assert access.requests()[0] == Command(
        ("tailscale", "set", f"--accept-routes={str(accept_routes).lower()}"), elevated=True, deadline=60
    )
    assert db.get_vm("box").hostname == "box"


@pytest.mark.parametrize("failure", ["join-failed", "join-unknown", "settle-failed"])
def test_rekey_failure_retains_requested_tailnet_identity(db, make_config, monkeypatch, failure):
    from agentworks.capabilities.vm_platform.tailscale_join import LOGOUT_SCRIPT
    from agentworks.errors import AgentworksError
    from tests._root_channel_fakes import Answer

    config = make_config()
    _seed_vm(db)
    monkeypatch.setenv("AW_SECRET_TAILSCALE_AUTH_KEY", "fresh-key")
    _fake_status(monkeypatch, VMStatus.RUNNING)
    prefix = "requested-" + uuid4().hex[:8]
    guest = _fake_rekey_channel(
        monkeypatch,
        rekey=Answer(status=None if failure == "join-unknown" else 1 if failure == "join-failed" else 0),
        read=Answer(status=1),
    )
    respond = guest.respond
    assert respond is not None
    guest.respond = lambda payload, seen: Answer(status=1) if payload == LOGOUT_SCRIPT else respond(payload, seen)

    with pytest.raises(AgentworksError) as caught:
        manager.rekey_vm(db, config, "box", hostname_prefix=prefix, interaction=TtyInteractionPolicy.REFUSE)

    assert f"{prefix}-box" in str(caught.value) + (caught.value.hint or "")
    assert sum(b"fresh-key" in script for script in guest.scripts) == 1


@pytest.mark.parametrize(
    ("key", "key_option"),
    [("template", None), ("secret", "--secret replacement-key"), ("prompt", "--prompt")],
)
@pytest.mark.parametrize(
    "failure", ["script-raised", "script-failed", "script-unknown", "address-read", "address-unreachable"]
)
def test_guidance_before_the_record_follows_what_is_known_of_the_node(
    db, make_config, monkeypatch, captured_output, key, key_option, failure
) -> None:
    """A script that failed or has no known outcome gets look-first guidance whatever the key; a joined node
    whose address could not be read, logged out or not, gets the way forward for the key it used."""
    error = _rekey_failing_before_the_record(db, make_config, monkeypatch, key=key, failure=failure)

    hint = error.hint or ""
    unread = {
        option: rekeyed_unread_address_hint(
            _proxmox(), "box", accept_routes=True, key_option=option, wait_for_share=False
        )
        for option in {None, key_option}
    }
    unknown = rekeyed_unknown_outcome_hint(_proxmox(), "box")
    if failure.startswith("address"):
        # The guidance for the key that was used, and not the template key's when it chose its own.
        assert unread[key_option] in hint
        assert all(text not in hint for option, text in unread.items() if option != key_option)
        assert unknown not in hint
    else:
        assert unknown in hint
        assert all(text not in hint for text in unread.values())
    assert error.rerun_safe is False


@pytest.mark.parametrize(("key", "key_option"), [("template", None), ("secret", "--secret replacement-key")])
def test_an_unread_address_after_wait_for_share_says_to_share_back_once_the_node_has_joined(
    db, make_config, monkeypatch, captured_output, key, key_option
) -> None:
    """The rekey stopped before its pause, and recover waits for the VM over the tailnet."""
    error = _rekey_failing_before_the_record(
        db, make_config, monkeypatch, key=key, failure="address-read", wait_for_share=True
    )

    shared = rekeyed_unread_address_hint(
        _proxmox(), "box", accept_routes=True, key_option=key_option, wait_for_share=True
    )
    assert shared in (error.hint or "")


def _rekey_failing_before_the_record(
    db, make_config, monkeypatch, *, key: str, failure: str, wait_for_share: bool = False
) -> AgentworksError:
    """Run a rekey with ``key`` whose ``failure`` comes before the new address is recorded, and return its error."""
    from agentworks.execution.root_script import ChannelUnreachable
    from tests._root_channel_fakes import Answer

    config = make_config(
        '[secret_config]\nsources = ["env-var"]\n',
        manifests=[ManifestDoc("secret", "replacement-key", description="replacement")],
    )
    monkeypatch.setenv("AW_SECRET_REPLACEMENT_KEY", "replacement-value")
    monkeypatch.setenv("AW_SECRET_TAILSCALE_AUTH_KEY", "template-value")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(output, "prompt_secret", lambda label, **kwargs: "typed-value")
    monkeypatch.setattr("agentworks.capabilities.vm_platform.tailscale_join.time.sleep", lambda seconds: None)
    _seed_vm(db)
    _reachable(monkeypatch, True)
    _fake_status(monkeypatch, VMStatus.RUNNING)
    _fake_rekey_channel(
        monkeypatch,
        rekey_status={"script-failed": 1, "script-unknown": None}.get(failure, 0),
        rekey=Answer(raises=ConnectivityError("lost mid-script")) if failure == "script-raised" else None,
        read={
            "address-read": Answer(status=1),
            "address-unreachable": Answer(raises=ChannelUnreachable("VM 'box' did not answer")),
        }.get(failure),
    )

    with pytest.raises(AgentworksError) as caught:
        manager.rekey_vm(
            db,
            config,
            "box",
            secret="replacement-key" if key == "secret" else None,
            prompt=key == "prompt",
            interaction=TtyInteractionPolicy.ALLOW if key == "prompt" else TtyInteractionPolicy.REFUSE,
            wait_for_share=wait_for_share,
        )
    return caught.value
