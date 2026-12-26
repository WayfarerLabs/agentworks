"""Console use validation completes before any deferred tmux mutation."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

import pytest

import agentworks.bootstrap as bootstrap
from agentworks.db import SessionMode
from agentworks.env.entry import EnvEntry
from agentworks.env.record import EnvRecord, write_env
from agentworks.errors import ValidationError
from agentworks.secrets import SecretTarget
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions import multi_console as mc
from agentworks.vms.admin import AdminConfig
from tests._consoles_support import _seed_sessions, _seed_vm, _stub_build_registry, _StubConfig  # noqa: F401
from tests._tmux_model import TmuxModel
from tests.console_helpers import create_console_record
from tests.env_support import table

if TYPE_CHECKING:
    from agentworks.db import Database


@pytest.mark.parametrize("admin_shell", [True, False])
def test_a_resolved_secret_and_bad_pane_context_preserve_all_runtimes(
    db: Database,
    console_guest_factory,
    monkeypatch: pytest.MonkeyPatch,
    admin_shell: bool,
):
    _seed_vm(db, with_tailscale=True)
    _seed_sessions(db, ["alpha"])
    create_console_record(
        db,
        name="con",
        vm_name="vm1",
        session_specs=[] if admin_shell else ["alpha+1"],
        add_admin_shell=admin_shell,
    )
    config = _StubConfig()
    admin = AdminConfig.model_validate(
        {
            "env": {"TOKEN": {"secret": "pane-key"}, "LOCATION": "${agw:session_name}"},
        }
    )
    write_env(db, "vm", "vm1", EnvRecord({"vm": {}, "admin": table(admin.env).entries}), operation="vm-create")
    model = TmuxModel()
    model.seed_session("aw-console-con", "old")
    model.seed_session("aw-console-build+con", "partial")
    guest = console_guest_factory(model)
    before = deepcopy(model._sessions)
    values = {"pane-key": "literal${agw:session_name}-secret"}
    secret_target = SecretTarget(vm={"TOKEN": EnvEntry.model_validate({"secret": "pane-key"})})
    monkeypatch.setattr(mc, "_console_build_secret_targets", lambda *a, **kw: [secret_target])
    monkeypatch.setattr("agentworks.secrets.resolver.Resolver.resolve", lambda self: None)
    monkeypatch.setattr("agentworks.secrets.resolver.Resolver.values", property(lambda self: dict(values)))
    monkeypatch.setattr("agentworks.secrets.resolve.active_sources", lambda *a, **kw: pytest.fail("resolved a source"))

    with pytest.raises(ValidationError) as caught:
        mc.restart_console(db, config, name="con", interaction=TtyInteractionPolicy.REFUSE)

    assert model._sessions == before
    assert not any("kill-session" in command or "new-session" in command for command in guest.commands)
    assert values["pane-key"] not in str(caught.value)


@pytest.mark.parametrize("staging", [False, True])
def test_healthy_or_cleanup_only_validation_skips_unused_environments(
    db: Database,
    console_guest_factory,
    monkeypatch: pytest.MonkeyPatch,
    staging: bool,
):
    _seed_vm(db)
    create_console_record(db, name="con", vm_name="vm1", session_specs=[], add_admin_shell=True)
    model = TmuxModel()
    model.seed_session("aw-console-con", "old")
    if staging:
        model.seed_session("aw-console-build+con", "partial")
    guest = console_guest_factory(model)
    registry = bootstrap.load_request_registry(_StubConfig(), live_database=db)
    with mc.locked_console(db, "con") as (console, guard):
        prepared = mc.prepare_console_reconcile(
            db,
            _StubConfig(),  # type: ignore[arg-type]
            registry,
            console=console,
            vm=db.get_vm("vm1"),
            admin=guest.admin(),
            held=guard,
        )
        before = list(guest.commands)
        monkeypatch.setattr(mc, "_resolve_admin_env", lambda *a, **kw: pytest.fail("composed unused admin env"))
        monkeypatch.setattr(mc, "_resolve_pane_env", lambda *a, **kw: pytest.fail("composed unused sidecar env"))
        mc.validate_console_values(prepared, {})
        assert guest.commands == before


def test_pure_build_validation_visits_each_new_shell_with_promoted_user(
    db: Database, console_guest_factory, monkeypatch
):
    _seed_vm(db)
    _seed_sessions(db, ["admin-session", "attach-only"])
    db.insert_agent("bot", "vm1", linux_user="bot-user")
    db.insert_session(
        "agent-session",
        "ws-vm1",
        "default",
        SessionMode.AGENT,
        agent_name="bot",
        socket_path="/run/agentworks/agent-tmux-sockets/bot-user/agent-session.sock",
    )
    create_console_record(
        db,
        name="con",
        vm_name="vm1",
        session_specs=["admin-session+1", "agent-session+2", "attach-only"],
        add_admin_shell=True,
    )
    db.update_console_shells("con", "agent-session", [{"cwd": None, "admin": False}, {"cwd": None, "admin": True}])
    model = TmuxModel()
    guest = console_guest_factory(model)
    registry = bootstrap.load_request_registry(_StubConfig(), live_database=db)
    calls = []
    with mc.locked_console(db, "con") as (console, guard):
        prepared = mc.prepare_console_reconcile(
            db,
            _StubConfig(),  # type: ignore[arg-type]
            registry,
            console=console,
            vm=db.get_vm("vm1"),
            admin=guest.admin(),
            held=guard,
        )
        before = list(guest.commands)
        monkeypatch.setattr(mc, "_resolve_admin_env", lambda *a, **kw: calls.append(("standalone",)) or {})
        monkeypatch.setattr(
            mc,
            "_resolve_pane_env",
            lambda *a, **kw: (
                calls.append(
                    (
                        kw["session"].name,
                        kw["pane_user"],
                        kw["is_admin_pane"],
                    )
                )
                or {}
            ),
        )
        monkeypatch.setattr(
            "agentworks.secrets.resolve.active_sources", lambda *a, **kw: pytest.fail("resolved a source")
        )
        mc.validate_console_values(prepared, {})
        assert guest.commands == before
    assert calls == [
        ("standalone",),
        ("admin-session", "admin", True),
        ("agent-session", "bot-user", False),
        ("agent-session", "admin", True),
    ]
