"""The network-latency allowance: its validation, where the CLI seeds it, and what it adds to a deadline."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from agentworks import network_latency
from agentworks.cli import app
from agentworks.errors import ValidationError

INVALID = ["-1", "ten", "nan", "inf", "-inf", "10s", "3600.5", "1e9"]


@pytest.mark.parametrize("raw", [None, ""], ids=["unset", "empty"])
def test_no_value_is_no_allowance(raw: str | None) -> None:
    assert network_latency.parse(raw) == 0


@pytest.mark.parametrize(("raw", "seconds"), [("0", 0.0), ("30", 30.0), ("2.5", 2.5), (" 45 ", 45.0), ("3600", 3600.0)])
def test_a_non_negative_number_of_seconds_is_the_allowance(raw: str, seconds: float) -> None:
    assert network_latency.parse(raw) == seconds


@pytest.mark.parametrize("raw", INVALID)
def test_anything_else_is_refused(raw: str) -> None:
    with pytest.raises(ValidationError):
        network_latency.parse(raw)


def test_a_caller_outside_the_cli_gets_no_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(network_latency.VARIABLE, "30")

    assert network_latency.with_allowance(10) == 10


def test_the_allowance_extends_a_bounded_deadline_and_leaves_an_unbounded_one() -> None:
    network_latency.set_allowance(30)

    assert network_latency.with_allowance(10) == 40
    assert network_latency.with_allowance(None) is None


def _version_runs(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    ran: list[bool] = []

    def resolve() -> str:
        ran.append(True)
        return "0.0.0"

    monkeypatch.setattr("agentworks.cli.commands.version.resolve_version", resolve)
    return ran


def test_the_cli_seeds_the_allowance_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _version_runs(monkeypatch)

    result = CliRunner().invoke(app, ["version"], env={network_latency.VARIABLE: "30"})

    assert result.exit_code == 0, result.output
    assert ran == [True]
    assert network_latency.with_allowance(10) == 40


@pytest.mark.parametrize("raw", INVALID)
def test_an_invalid_value_fails_at_entry_before_the_command_runs(raw: str, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _version_runs(monkeypatch)

    result = CliRunner().invoke(app, ["version"], env={network_latency.VARIABLE: raw})

    assert isinstance(result.exception, ValidationError)
    assert ran == []


def test_a_completion_probe_ignores_an_invalid_value(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _version_runs(monkeypatch)

    result = CliRunner().invoke(app, ["--completion-probe", "version"], env={network_latency.VARIABLE: "ten"})

    assert result.exit_code == 0, result.output
    assert ran == [True]
    assert network_latency.with_allowance(10) == 10
