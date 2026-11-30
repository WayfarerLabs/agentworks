"""CLI routing for canonical session lifecycle commands."""

from __future__ import annotations

from typing import Any

import pytest
from typer.testing import CliRunner

from agentworks.cli import app
from agentworks.sessions import manager as session_manager


@pytest.fixture
def command_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr("agentworks.cli.commands.session.get_db", lambda: object())
    monkeypatch.setattr("agentworks.config.load_config", lambda: object())
    for name in ("start_sessions", "restart_sessions", "stop_sessions"):
        monkeypatch.setattr(
            session_manager,
            name,
            lambda *args, _name=name, **kwargs: calls.append((_name, kwargs)),
        )
    return calls


@pytest.mark.parametrize(
    ("arguments", "operation", "selected"),
    [
        (["start", "coding", "--force-new"], "start_sessions", {"names": ["coding"], "force_new": True}),
        (["start", "coding", "--resume-only"], "start_sessions", {"names": ["coding"], "resume_only": True}),
        (["restart", "coding", "--force"], "restart_sessions", {"names": ["coding"], "force": True}),
        (["restart", "coding", "--yes"], "restart_sessions", {"names": ["coding"], "yes": True}),
        (["stop", "coding", "--force"], "stop_sessions", {"names": ["coding"], "force": True}),
        (
            ["start", "--all", "--vm", "vm1", "--workspace", "ws1"],
            "start_sessions",
            {"all_sessions": True, "vm_name": "vm1", "workspace_name": "ws1"},
        ),
        (["restart", "--all", "--agent", "agent1"], "restart_sessions", {"agent_name": "agent1"}),
        (["restart", "--all", "--resume-only"], "restart_sessions", {"resume_only": True}),
        (["restart", "--all", "-y"], "restart_sessions", {"yes": True}),
    ],
)
def test_canonical_launch_commands_route_to_matching_service(
    arguments: list[str],
    operation: str,
    selected: dict[str, object],
    command_calls: list[tuple[str, dict[str, Any]]],
) -> None:
    result = CliRunner().invoke(app, ["session", *arguments])
    assert result.exit_code == 0, result.output
    assert len(command_calls) == 1
    actual_operation, kwargs = command_calls[0]
    assert actual_operation == operation
    assert kwargs.items() >= selected.items()


@pytest.mark.parametrize("operation", ["start", "restart"])
def test_resume_only_and_force_new_are_mutually_exclusive(
    operation: str,
    command_calls: list[tuple[str, dict[str, Any]]],
) -> None:
    result = CliRunner().invoke(
        app,
        ["session", operation, "coding", "--resume-only", "--force-new"],
    )

    assert result.exit_code != 0
    assert command_calls == []


@pytest.mark.parametrize("operation", ["start", "restart", "stop"])
@pytest.mark.parametrize("yes", [[], ["--yes"], ["-y"]])
def test_one_name_keeps_ordinary_mode(
    operation: str,
    yes: list[str],
    command_calls: list[tuple[str, dict[str, Any]]],
) -> None:
    result = CliRunner().invoke(app, ["session", operation, "coding", *yes])

    assert result.exit_code == 0, result.output
    assert len(command_calls) == 1
    method, kwargs = command_calls[0]
    assert method == f"{operation}_sessions"
    assert kwargs["names"] == ["coding"]
    assert kwargs["jobs"] is None
    assert kwargs["all_sessions"] is False
    assert kwargs["yes"] is bool(yes)


@pytest.mark.parametrize("operation", ["start", "restart", "stop"])
@pytest.mark.parametrize(
    ("operands", "selected", "jobs"),
    [
        (["build", "review"], ["build", "review"], None),
        (["build", "--jobs", "2", "review"], ["build", "review"], 2),
        (["--jobs", "1", "review"], ["review"], 1),
        (["--all", "--jobs", "3"], None, 3),
    ],
)
def test_batch_operands_and_explicit_job_bound_are_forwarded_once(
    operation: str,
    operands: list[str],
    selected: list[str] | None,
    jobs: int | None,
    command_calls: list[tuple[str, dict[str, Any]]],
) -> None:
    result = CliRunner().invoke(app, ["session", operation, *operands, "--yes"])

    assert result.exit_code == 0, result.output
    assert len(command_calls) == 1
    method, kwargs = command_calls[0]
    assert method == f"{operation}_sessions"
    assert kwargs["names"] == selected
    assert kwargs["jobs"] == jobs
    assert kwargs["all_sessions"] is (selected is None)
    assert kwargs["yes"] is True


@pytest.mark.parametrize("operation", ["start", "restart", "stop"])
@pytest.mark.parametrize(
    "operands",
    [
        [],
        ["coding", "--all"],
        ["build", "review", "--all"],
        ["build", "--jobs", "0"],
        ["build", "--jobs", "-1"],
        ["build", "--jobs", "invalid"],
        ["build", "--vm", "vm1"],
        ["build", "review", "--console", "view"],
        ["--all", "--admin", "--agent", "agent1"],
        ["build", "review", "--stop-on-error"],
    ],
)
def test_invalid_batch_grammar_refuses_before_application_state(
    operation: str,
    operands: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("invalid grammar reached application state or interaction")

    monkeypatch.setattr("agentworks.cli.commands.session.get_db", unexpected)
    monkeypatch.setattr("agentworks.config.load_config", unexpected)
    monkeypatch.setattr("agentworks.cli.commands.session.ordinary_tty_interaction_policy", unexpected)

    result = CliRunner().invoke(app, ["session", operation, *operands])

    assert result.exit_code == 2


@pytest.mark.parametrize(
    "arguments",
    [
        ["session", "resume", "coding"],
        ["session", "list", "--no-status"],
        ["console", "attach", "coding", "--recreate"],
    ],
)
def test_retired_lifecycle_forms_fail_before_state(
    arguments: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_state(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("retired lifecycle form reached application state")

    monkeypatch.setattr("agentworks.cli.commands.session.get_db", unexpected_state)
    monkeypatch.setattr("agentworks.cli.commands.console.get_db", unexpected_state)
    monkeypatch.setattr("agentworks.config.load_config", unexpected_state)

    result = CliRunner().invoke(app, arguments)

    assert result.exit_code == 2
