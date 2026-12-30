"""Claude sessions that start with nobody attached, through create, start, restart and a batch.

Real config, registry, resolver and backend loop (env-var backend), and the
real programs editing a scratch home; the platform, tmux and the transport are
the fakes. This is the shipped path of an integration's own config secret.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.db import Database, InitStatus, SessionMode, SessionStatus
from agentworks.errors import AgentworksError, ConfigError, ExternalError, StateError
from agentworks.execution.requests import Script
from agentworks.plugins.claude.conversation_probe import conversation_request
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.sessions import manager as session_manager
from agentworks.sessions import tmux as tmux_module
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc, requires_posix_shell, stub_vm_ssh_identity
from tests.orchestrated_fixtures import proxmox_site, write_operator_config
from tests.plugins.claude_guest import answer_as_guest
from tests.sessions.test_create_start_restart_orchestrated import (
    BOOT_ID,
    _patch_session_ops,
    _route_guests,
    _seed_stopped_proxmox_vm,
    _Target,
)
from tests.vm_access_support import guest_result

if TYPE_CHECKING:
    from pathlib import Path

    from tests.conftest import CapturedOutput

pytestmark = requires_posix_shell

_TOKEN = "oauth-token-private-value"
_SID = "939b1597-7c61-5ace-80f4-14617b7b4257"
_UNATTENDED = {"skip_onboarding": True, "trust_workspaces": True, "auth": {"oauth_token": "claude-token"}}


class _Launch:
    """One reachable VM, its workspace and its users' scratch homes."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path.resolve()
        self.homes = {name: self.root / f"home-{name}" for name in ("admin", "agent")}
        self.workspace = self.root / "ws1"
        for path in (*self.homes.values(), self.workspace):
            path.mkdir()
        # A repository's root, so no ``.git`` above the test's directory matters.
        (self.workspace / ".git").mkdir()
        self.events: list[str] = []
        self.pane_env: dict[str, str] = {}
        self.commands: list[str] = []

    def config(self, harness: dict[str, Any], *, env: dict[str, Any] | None = None, extra: Any = ()) -> Any:
        template = {"harness_integration": {"name": "claude-code", **harness}, "env": env or {}}
        return write_operator_config(
            self.root,
            '\n[plugins]\nsystem = ["proxmox", "claude"]\n',
            manifests=[
                proxmox_site(),
                ManifestDoc("session-template", "default", template),
                ManifestDoc("secret", "claude-token", description="fixture"),
                *extra,
            ],
        )

    def user_file(self, user: str = "admin") -> dict[str, Any] | None:
        path = self.homes[user] / ".claude.json"
        return json.loads(path.read_text()) if path.exists() else None

    def answers(self) -> dict[str, Any]:
        return {
            "hasCompletedOnboarding": True,
            "projects": {str(self.workspace): {"hasTrustDialogAccepted": True}},
        }


@pytest.fixture
def launch(db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Launch:
    from agentworks.db import VMStatus
    from agentworks.plugins.proxmox.platform import ProxmoxPlatform

    monkeypatch.setenv("AW_SECRET_PROXMOX_TOKEN", "pve-token")
    monkeypatch.setenv("AW_SECRET_CLAUDE_TOKEN", _TOKEN)
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda *a: VMStatus.RUNNING)
    monkeypatch.setattr(vm_manager, "_await_tailnet", lambda *a, **k: None)
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    stub_vm_ssh_identity(monkeypatch)
    result = _Launch(tmp_path)
    _seed_stopped_proxmox_vm(db)
    db.update_vm_init_status("box", InitStatus.COMPLETE)
    db._conn.execute("UPDATE workspaces SET workspace_path = ? WHERE name = 'ws1'", (str(result.workspace),))
    db._conn.commit()
    db.insert_agent("a1", "box", "agt-a1")
    _patch_session_ops(monkeypatch, result.events, result.pane_env)
    create = tmux_module.create_session
    launched: set[str] = set()

    def recording_create(name: str, path: str, command: str, *args: Any, **kwargs: Any) -> Any:
        result.commands.append(command)
        created = create(name, path, command, *args, **kwargs)
        launched.add(name)
        monkeypatch.setattr(
            session_manager,
            "check_session_status",
            lambda session, **k: SessionStatus.RUNNING if session.name in launched else SessionStatus.STOPPED,
        )
        return created

    monkeypatch.setattr(tmux_module, "create_session", recording_create)

    class Guest(_Target):
        def __init__(self, home: Path) -> None:
            super().__init__(result.events)
            self._home = home

        def answer(self, call: Any) -> Any:
            if isinstance(call.request, Script) and replace(call.request, env={}) == conversation_request(_SID):
                return guest_result(1, stdout="AGW_CLAUDE_TRANSCRIPT=0\n")
            args: tuple[str, ...] = getattr(call.request, "args", ())
            # The socket roots are the admin's own files; the double records them.
            if args[:1] == ("write",) and "/run/" in args[1]:
                return super().answer(call)
            answer = super().answer(call) if not args else None
            return answer if answer is not None else answer_as_guest(call, self._home)

    _route_guests(monkeypatch, Guest(result.homes["admin"]), Guest(result.homes["agent"]))
    return result


def _existing_session(
    db: Database, monkeypatch: pytest.MonkeyPatch, launch: _Launch, status: SessionStatus, *names: str
) -> None:
    for name in names or ("s1",):
        socket = f"/run/agentworks/admin-tmux-sockets/agentworks/{name}.sock"
        db.insert_session(
            name,
            "ws1",
            "default",
            SessionMode.ADMIN,
            socket_path=socket,
            harness_integration_state={"claude-code": {"session_id": _SID}},
        )
        db.update_session_runtime(name, socket_path=socket, pid=4242, boot_id=BOOT_ID, tmux_server_start_ticks=77)
    monkeypatch.setattr(session_manager, "_ensure_pid", lambda session, **kwargs: session)
    monkeypatch.setattr(session_manager, "check_session_status", lambda *a, **k: status)
    monkeypatch.setattr(
        session_manager, "observe_session_statuses", lambda sessions, **k: {row.name: status for row in sessions}
    )
    monkeypatch.setattr("agentworks.sessions.manager._teardown_session", lambda *a, **k: launch.events.append("kill"))


def _create(db: Database, config: Any, **options: Any) -> None:
    options = options or {"admin": True}
    session_manager.create_session(
        db, config, name="s1", workspace="ws1", interaction=TtyInteractionPolicy.REFUSE, **options
    )


@pytest.mark.parametrize("user", ["admin", "agent"])
def test_create_answers_the_prompts_as_the_launching_user_and_delivers_the_token_to_the_process_alone(
    db: Database,
    launch: _Launch,
    resolve_counter: list[list[str]],
    captured_output: CapturedOutput,
    tmp_path_factory: pytest.TempPathFactory,
    user: str,
) -> None:
    logs = tmp_path_factory.getbasetemp() / "operation-logs"
    earlier = set(logs.rglob("*.log"))
    config = launch.config(_UNATTENDED, env={"CLAUDE_CODE_OAUTH_TOKEN": "from-the-scope"})

    _create(db, config, **({"admin": True} if user == "admin" else {"agent": "a1"}))

    assert launch.pane_env["CLAUDE_CODE_OAUTH_TOKEN"] == _TOKEN
    assert launch.user_file(user) == launch.answers()
    assert launch.user_file("agent" if user == "admin" else "admin") is None
    assert [name for batch in resolve_counter for name in batch].count("claude-token") == 1
    # The token is in no command, row, applied record, log or console line.
    session = db.get_session("s1")
    slices = db.instance_state.get_applied_slices("session", "s1")
    written = [path.read_text() for path in set(logs.rglob("*.log")) - earlier]
    assert written
    for text in (*launch.commands, repr(session), repr(slices), repr(captured_output), *written):
        assert _TOKEN not in text


@pytest.mark.parametrize("operation", ["start", "restart", "batch"])
def test_every_later_launch_answers_the_prompts_and_delivers_the_token(
    db: Database, launch: _Launch, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    config = launch.config(_UNATTENDED)
    options: dict[str, Any] = {"interaction": TtyInteractionPolicy.REFUSE}
    if operation == "start":
        _existing_session(db, monkeypatch, launch, SessionStatus.STOPPED)
        session_manager.start_session(db, config, name="s1", **options)
    elif operation == "restart":
        _existing_session(db, monkeypatch, launch, SessionStatus.RUNNING)
        session_manager.restart_session(db, config, name="s1", yes=True, **options)
    else:
        _existing_session(db, monkeypatch, launch, SessionStatus.STOPPED, "s1", "s2")
        session_manager.start_sessions(db, config, names=["s1", "s2"], yes=True, **options)

    assert launch.pane_env["CLAUDE_CODE_OAUTH_TOKEN"] == _TOKEN
    assert launch.user_file() == launch.answers()
    assert len(launch.commands) == (2 if operation == "batch" else 1)


@pytest.mark.parametrize("change", ["refused-resume", "malformed-file"])
def test_a_refused_restart_leaves_the_file_and_the_running_session_alone(
    db: Database, launch: _Launch, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    config = launch.config(_UNATTENDED)
    _existing_session(db, monkeypatch, launch, SessionStatus.RUNNING)
    path = launch.homes["admin"] / ".claude.json"
    content = "{}" if change == "refused-resume" else "{broken"
    path.write_text(content)

    with pytest.raises(StateError):
        session_manager.restart_session(
            db,
            config,
            name="s1",
            yes=True,
            resume_only=change == "refused-resume",
            interaction=TtyInteractionPolicy.REFUSE,
        )

    assert path.read_text() == content
    assert "kill" not in launch.events and launch.commands == []


def test_an_unresolvable_token_is_refused_before_anything_changes(
    db: Database, launch: _Launch, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = launch.config(_UNATTENDED)
    monkeypatch.delenv("AW_SECRET_CLAUDE_TOKEN")

    with pytest.raises(AgentworksError):
        _create(db, config)

    assert db.get_session("s1") is None and launch.user_file() is None


def test_a_failed_launch_quotes_no_token(
    db: Database, launch: _Launch, monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput
) -> None:
    def failing(*args: Any, env: dict[str, str], **kwargs: Any) -> Any:
        raise ExternalError(f"the pane died holding {env['CLAUDE_CODE_OAUTH_TOKEN']}")

    monkeypatch.setattr(tmux_module, "create_session", failing)

    with pytest.raises(ExternalError) as failed:
        _create(db, launch.config(_UNATTENDED))

    assert _TOKEN not in str(failed.value) and _TOKEN not in repr(captured_output)


# -- the template chain at config load -----------------------------------------


def _load(launch: _Launch, parent: dict[str, Any], child: dict[str, Any]) -> Any:
    from agentworks.bootstrap import build_registry

    templates = [
        ManifestDoc("session-template", "parent", {"harness_integration": {"name": "claude-code", **parent}}),
        ManifestDoc(
            "session-template",
            "child",
            {"inherits": ["parent"], "harness_integration": {"name": "claude-code", **child}},
        ),
    ]
    return build_registry(launch.config({}, extra=templates))


@pytest.mark.parametrize("refused", [{"remote_control": True}, {"extra_args": ["--bare"]}])
def test_a_child_that_adds_what_its_parents_token_cannot_be_used_with_does_not_load(
    launch: _Launch, refused: dict[str, Any]
) -> None:
    with pytest.raises(ConfigError) as error:
        _load(launch, {"auth": _UNATTENDED["auth"]}, refused)
    assert error.value.entity_name == "child"


def test_a_chain_that_completes_or_clears_the_token_loads_without_a_warning(
    launch: _Launch, captured_output: CapturedOutput
) -> None:
    _load(launch, {"auth": _UNATTENDED["auth"]}, {"skip_onboarding": True, "trust_workspaces": True})
    _load(launch, {"auth": _UNATTENDED["auth"]}, {"auth": None, "remote_control": True, "extra_args": ["--bare"]})
    assert captured_output.warnings == []


def test_a_childs_token_replaces_its_parents(launch: _Launch) -> None:
    from agentworks.sessions.templates import resolve_template

    registry = _load(launch, _UNATTENDED, {"auth": {"oauth_token": "other-token"}})

    config = resolve_template(registry, "child").harness_integration_config
    assert config == {**_UNATTENDED, "auth": {"oauth_token": "other-token"}}


def test_a_session_without_the_settings_edits_nothing_and_gets_no_token(db: Database, launch: _Launch) -> None:
    _create(db, launch.config({}))

    assert "CLAUDE_CODE_OAUTH_TOKEN" not in launch.pane_env
    assert launch.user_file() is None


def test_an_interpolated_bare_argument_refuses_the_launch_before_the_file_is_edited(
    db: Database, launch: _Launch
) -> None:
    db._conn.execute("UPDATE workspaces SET name = 'bare' WHERE name = 'ws1'")
    db._conn.commit()
    config = launch.config({**_UNATTENDED, "extra_args": ["--${agw:workspace_name}"]})

    with pytest.raises(StateError):
        session_manager.create_session(
            db, config, name="s1", workspace="bare", admin=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert launch.user_file() is None and launch.commands == []


@pytest.mark.parametrize(
    ("harness", "env", "named"),
    [
        (_UNATTENDED, {}, set()),
        (_UNATTENDED, {"ANTHROPIC_API_KEY": "sk-x"}, {"ANTHROPIC_API_KEY"}),
        ({**_UNATTENDED, "trust_workspaces": False}, {}, {"trust_workspaces"}),
        ({"auth": _UNATTENDED["auth"]}, {}, {"skip_onboarding", "trust_workspaces"}),
        ({"trust_workspaces": True}, {"ANTHROPIC_API_KEY": "sk-x"}, set()),
    ],
)
def test_a_launch_warns_naming_what_keeps_the_token_from_being_enough(
    db: Database,
    launch: _Launch,
    captured_output: CapturedOutput,
    harness: dict[str, Any],
    env: dict[str, Any],
    named: set[str],
) -> None:
    _create(db, launch.config(harness, env=env))

    names = {"ANTHROPIC_API_KEY", "skip_onboarding", "trust_workspaces"}
    assert {name for name in names for warning in captured_output.warnings if name in warning} == named
