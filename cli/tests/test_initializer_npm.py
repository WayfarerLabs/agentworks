"""Behavior of the shared, native npm installation runner."""

from __future__ import annotations

import shlex

import pytest

from agentworks.execution.errors import CommandFailed, PermissionDenied, TrustMismatch, TrustMissing, VMNotReady
from agentworks.execution.requests import Command, RunRequest
from agentworks.execution.results import Completed, NotDelivered, NotDeliveredReason, Result, Unknown, UnknownReason
from agentworks.vms.initializer.npm import run_npm_install
from tests.phase_b_support import StepGuest


def _guest(version: str = "11.16.0") -> StepGuest:
    guest = StepGuest(local_files=False)
    guest.access.default_outcome = Result(Completed(0), (version + "\n").encode())
    return guest


def _argv(request: RunRequest, shell: str = "bash") -> list[str]:
    assert isinstance(request, Command)
    assert request.argv[:2] == (shell, "-lc")
    assert not request.elevated
    assert request.env == {}
    return shlex.split(request.argv[2])


def _failed(stderr: bytes = b"ETARGET") -> CommandFailed:
    return CommandFailed("box", 1, Result(Completed(1), stderr=stderr), streams_logged=True)


def test_empty_package_selection_does_no_remote_work() -> None:
    guest = _guest()
    run_npm_install(guest.access, [], "bash", "/home/user", 7, guest.log)
    assert guest.commands() == []
    assert guest.log.steps == []
    assert not guest.log.has_warnings


@pytest.mark.parametrize("age", [0, 7])
@pytest.mark.parametrize("version", ["10.9.0", "11.9.9", "11.10.0-rc.1", "unknown", "", "11.10", "11.10.0\ufffd"])
def test_unsupported_or_unknown_npm_never_installs(version: str, age: int) -> None:
    guest = _guest(version)
    run_npm_install(guest.access, ["tool"], "bash", "/home/user", age, guest.log)
    assert guest.commands() == [Command(("bash", "-lc", "npm --version"), deadline=30)]
    assert len(guest.log.warned) == 1


def test_missing_npm_never_installs() -> None:
    guest = _guest()
    guest.access.run_outcomes = [_failed(b"npm: command not found")]
    run_npm_install(guest.access, ["tool"], "bash", "/home/user", 7, guest.log)
    assert len(guest.commands()) == 1
    assert len(guest.log.warned) == 1


@pytest.mark.parametrize("version", ["11.10.0", "11.16.0", "11.17.0", "12.2.2"])
def test_install_uses_user_prefix_age_policy_and_strict_engines(version: str) -> None:
    guest = _guest(version)
    packages = ["@scope/tool@1.2.3", "other@>=1 <2 || ^3"]
    run_npm_install(guest.access, packages, "bash", "/home/a user's home", 14, guest.log)
    assert len(guest.commands()) == 4
    assert len(guest.log.steps) == 1
    assert not guest.log.has_warnings
    for request, package in zip(guest.commands()[1::2], packages, strict=True):
        argv = _argv(request)
        assert argv[:5] == ["npm", "install", "--global", "--prefix", "/home/a user's home/.local"]
        assert "--min-release-age=14" in argv
        assert "--engine-strict" in argv
        assert "--force=false" in argv
        assert argv[-2:] == ["--", package]
        assert request.deadline == 300
        assert ("--min-release-age-exclude=" in argv) == (version in {"11.17.0", "12.2.2"})
    assert all(call.options["check"] is True for call in guest.access.calls)


def test_zero_age_is_passed_explicitly() -> None:
    guest = _guest()
    run_npm_install(guest.access, ["tool"], "bash", "/home/user", 0, guest.log)
    assert "--min-release-age=0" in _argv(guest.commands()[-1])


@pytest.mark.parametrize(
    "failure",
    [
        _failed(),
        Result(Unknown(UnknownReason.CONNECTION)),
        Result(Unknown(UnknownReason.DEADLINE)),
        Result(NotDelivered(NotDeliveredReason.REFUSED, "exec ENOENT")),
    ],
    ids=["command-failed", "connection", "deadline", "refused"],
)
@pytest.mark.parametrize("during_install", [False, True], ids=["probe", "install"])
def test_request_failure_warns_and_preserves_age_policy(failure: Result | BaseException, during_install: bool) -> None:
    guest = _guest("11.17.0")
    guest.access.run_outcomes = [guest.access.default_outcome, failure] if during_install else [failure]

    run_npm_install(guest.access, ["too-new@1.2.3", "other@1.2.3"], "bash", "/home/user", 7, guest.log)

    assert len(guest.commands()) == (4 if during_install else 1)
    assert len(guest.log.warned) == 1
    for request in guest.commands()[1::2]:
        assert "--min-release-age=7" in _argv(request)


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (TrustMissing("box"), TrustMissing),
        (Result(Unknown(UnknownReason.HOST_KEY)), TrustMismatch),
        (Result(NotDelivered(NotDeliveredReason.PYTHON_MISSING)), VMNotReady),
        (Result(NotDelivered(NotDeliveredReason.STDLIB_MISSING)), VMNotReady),
        (PermissionDenied("box", "agent"), PermissionDenied),
    ],
    ids=["trust-missing", "trust-mismatch", "python-missing", "stdlib-missing", "elevation"],
)
@pytest.mark.parametrize("during_install", [False, True], ids=["probe", "install"])
def test_fatal_access_failure_propagates_without_continuing(
    failure: Result | BaseException, error: type[Exception], during_install: bool
) -> None:
    guest = _guest()
    guest.access.run_outcomes = [guest.access.default_outcome, failure] if during_install else [failure]
    with pytest.raises(error):
        run_npm_install(guest.access, ["tool", "other"], "bash", "/home/user", 7, guest.log)

    assert len(guest.commands()) == (2 if during_install else 1)
    assert not guest.log.has_warnings


def test_replacement_npm_is_rechecked_before_installing_another_package() -> None:
    guest = _guest()
    guest.access.run_outcomes = [
        Result(Completed(0), b"11.16.0\n"),
        Result(Completed(0)),
        Result(Completed(0), b"10.9.4\n"),
    ]
    run_npm_install(guest.access, ["npm@10.9.4", "tool"], "bash", "/home/user", 7, guest.log)
    assert len(guest.commands()) == 3
    assert _argv(guest.commands()[1])[-1] == "npm@10.9.4"
    assert _argv(guest.commands()[2]) == ["npm", "--version"]
    assert len(guest.log.warned) == 1


def test_upgraded_npm_gets_its_own_exclusion_policy() -> None:
    guest = _guest()
    guest.access.run_outcomes = [
        Result(Completed(0), b"11.16.0\n"),
        Result(Completed(0)),
        Result(Completed(0), b"12.2.2\n"),
        Result(Completed(0)),
    ]
    run_npm_install(guest.access, ["npm@12.2.2", "tool"], "bash", "/home/user", 7, guest.log)
    installs = [_argv(request) for request in guest.commands()[1::2]]
    assert "--min-release-age-exclude=" not in installs[0]
    assert "--min-release-age-exclude=" in installs[1]


def test_declared_shell_is_used() -> None:
    guest = _guest()
    run_npm_install(guest.access, ["tool"], "zsh", "/home/user", 7, guest.log)
    assert all(_argv(request, "zsh") for request in guest.commands())
