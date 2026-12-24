"""Agent reinit parses batch grammar once and delegates selection to its service."""

from __future__ import annotations

from typing import Any

import pytest
from typer.testing import CliRunner

from agentworks.agents import manager
from agentworks.cli import app


@pytest.fixture
def reinit_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr("agentworks.cli.commands.agent.get_db", lambda: object())
    monkeypatch.setattr("agentworks.config.load_config", lambda: object())
    monkeypatch.setattr(manager, "reinit_agents", lambda *args, **kwargs: calls.append(kwargs))
    return calls


@pytest.mark.parametrize("consent", [[], ["--yes"], ["-y"]])
def test_one_name_preserves_ordinary_mode(consent: list[str], reinit_calls: list[dict[str, Any]]) -> None:
    result = CliRunner().invoke(app, ["agent", "reinit", "worker", *consent])

    assert result.exit_code == 0, result.output
    [call] = reinit_calls
    assert call["names"] == ["worker"]
    assert call["jobs"] is None
    assert call["all_agents"] is False
    assert call["yes"] is bool(consent)


@pytest.mark.parametrize(
    ("operands", "names", "jobs"),
    [
        (["review", "build"], ["review", "build"], None),
        (["review", "--jobs", "2", "build"], ["review", "build"], 2),
        (["--jobs", "1", "review"], ["review"], 1),
        (["--all", "--jobs", "3"], None, 3),
    ],
)
def test_named_and_bulk_batches_delegate_once(
    operands: list[str], names: list[str] | None, jobs: int | None, reinit_calls: list[dict[str, Any]]
) -> None:
    result = CliRunner().invoke(app, ["agent", "reinit", *operands, "--yes"])

    assert result.exit_code == 0, result.output
    [call] = reinit_calls
    assert call["names"] == names
    assert call["jobs"] == jobs
    assert call["all_agents"] is (names is None)
    assert call["yes"] is True


def test_csv_filter_categories_are_forwarded_independently(reinit_calls: list[dict[str, Any]]) -> None:
    result = CliRunner().invoke(
        app,
        [
            "agent",
            "reinit",
            "--all",
            "--vm",
            "vm-one,vm-two",
            "--template",
            "dev,review",
            "--inherits-from-template",
            "base,tools",
            "--jobs",
            "2",
            "-y",
        ],
    )

    assert result.exit_code == 0, result.output
    [call] = reinit_calls
    assert call["vm_name"] == ["vm-one", "vm-two"]
    assert call["template_name"] == ["dev", "review"]
    assert call["inherits_from_template"] == ["base", "tools"]
    assert call["update_template"] is None


@pytest.mark.parametrize("jobs", [[], ["--jobs", "1"]])
@pytest.mark.parametrize("spec", [None, "", "{}", '{"shell":"zsh"}'])
@pytest.mark.parametrize("template", [None, "dev"])
def test_one_named_agent_preserves_declaration_modifiers(
    jobs: list[str], spec: str | None, template: str | None, reinit_calls: list[dict[str, Any]]
) -> None:
    arguments = ["agent", "reinit", "worker", *jobs]
    if spec is not None:
        arguments += ["--spec", spec]
    if template is not None:
        arguments += ["--update-template", template]

    result = CliRunner().invoke(app, arguments)

    assert result.exit_code == 0, result.output
    [call] = reinit_calls
    assert call["spec"] == spec
    assert call["update_template"] == template
    assert call["template_name"] is None
    assert call["jobs"] == (1 if jobs else None)


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--yes"],
        ["worker", "--all"],
        ["one", "two", "--all"],
        ["worker", "--jobs", "0"],
        ["worker", "--jobs", "-1"],
        ["worker", "--jobs", "invalid"],
        ["worker", "--vm", "box"],
        ["--vm", "box"],
        ["worker", "--template", "dev"],
        ["one", "two", "--inherits-from-template", "base"],
        ["--all", "--spec", "{}"],
        ["--all", "--update-template", "dev"],
        ["one", "two", "--spec", ""],
        ["one", "two", "--update-template", "dev"],
        ["--all", "--jobs", "1", "--spec", "{}"],
        ["worker", "--stop-on-error"],
    ],
)
def test_invalid_grammar_refuses_before_state_or_interaction(
    arguments: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("invalid grammar reached state or interaction")

    monkeypatch.setattr("agentworks.cli.commands.agent.get_db", unexpected)
    monkeypatch.setattr("agentworks.config.load_config", unexpected)
    monkeypatch.setattr("agentworks.cli.commands.agent.ordinary_tty_interaction_policy", unexpected)

    result = CliRunner().invoke(app, ["agent", "reinit", *arguments])

    assert result.exit_code == 2
