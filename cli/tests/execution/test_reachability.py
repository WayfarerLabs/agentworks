"""``reachability.wait``: what it polls, what it raises at once, and how it confirms an answer."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks import network_latency
from agentworks.execution import reachability
from agentworks.execution.errors import CommandFailed, ExecutionIncomplete, TrustMismatch, TrustMissing, VMNotReady
from agentworks.execution.results import (
    Completed,
    NotDelivered,
    NotDeliveredReason,
    Result,
    Unknown,
    UnknownReason,
)
from tests.vm_access_support import Admin, RecordingVMAccess

if TYPE_CHECKING:
    from tests.vm_access_support import Call

CONNECTION = Result(Unknown(UnknownReason.CONNECTION))
ANSWER = Result(Completed(0))


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr("agentworks.execution.reachability.time.sleep", slept.append)
    return slept


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """A monotonic clock that pauses advance; ``timed_out`` advances it by each probe's deadline."""
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    monkeypatch.setattr("agentworks.deadline.time.monotonic", lambda: now[0])
    monkeypatch.setattr("agentworks.execution.reachability.time.sleep", sleep)
    return now


def timed_out(clock: list[float]) -> RecordingVMAccess:
    """Every probe runs to its deadline, plus the allowance ``VMAccess.run`` adds, and does not answer."""
    recording = access()
    recording.default_outcome = Result(Unknown(UnknownReason.DEADLINE))

    def advance(call: Call) -> None:
        clock[0] += network_latency.with_allowance(call.request.deadline)

    recording.answer = advance
    return recording


def deadlines(recording: RecordingVMAccess) -> list[float | None]:
    return [call.request.deadline for call in recording.calls]


def access(*outcomes: Result | BaseException) -> RecordingVMAccess:
    calls: list[Call] = []
    recording = RecordingVMAccess(calls, Admin())
    recording.run_outcomes = list(outcomes)
    return recording


def probes(recording: RecordingVMAccess) -> int:
    return len(recording.calls)


def test_an_answer_on_the_first_attempt_returns_at_once(sleeps: list[float]) -> None:
    recording = access(ANSWER)

    assert reachability.wait(recording, wording=reachability.Wording.VERIFY) is True
    assert probes(recording) == 1
    assert sleeps == []
    assert recording.calls[0].request == reachability.PROBE


def test_an_answer_after_a_failure_is_confirmed_by_a_second_probe(sleeps: list[float]) -> None:
    recording = access(CONNECTION, ANSWER, ANSWER)

    assert reachability.wait(recording, wording=reachability.Wording.RECONNECT) is True
    assert probes(recording) == 3
    assert sleeps == [reachability.PAUSE_SECONDS, reachability.CONFIRM_PAUSE_SECONDS]


def test_a_failed_confirmation_keeps_polling(sleeps: list[float]) -> None:
    recording = access(CONNECTION, ANSWER, CONNECTION, ANSWER, ANSWER)

    assert reachability.wait(recording, wording=reachability.Wording.RECONNECT) is True
    assert probes(recording) == 5


@pytest.mark.parametrize("reason", [UnknownReason.CONNECTION, UnknownReason.TRUNCATED, UnknownReason.DEADLINE])
def test_exhaustion_returns_false_after_every_attempt_and_no_trailing_pause(
    reason: UnknownReason, sleeps: list[float]
) -> None:
    recording = access(*[Result(Unknown(reason))] * reachability.ATTEMPTS)

    assert reachability.wait(recording, wording=reachability.Wording.VERIFY) is False
    assert probes(recording) == reachability.ATTEMPTS
    assert sleeps == [reachability.PAUSE_SECONDS] * (reachability.ATTEMPTS - 1)


@pytest.mark.parametrize(
    ("outcome", "error"),
    [
        (Result(Unknown(UnknownReason.HOST_KEY)), TrustMismatch),
        (Result(Unknown(UnknownReason.AUTH_FAILED)), ExecutionIncomplete),
        (Result(Unknown(UnknownReason.OUTPUT_LIMIT)), ExecutionIncomplete),
        (Result(NotDelivered(NotDeliveredReason.LAUNCHER_FAILED)), ExecutionIncomplete),
        (Result(NotDelivered(NotDeliveredReason.PYTHON_MISSING)), VMNotReady),
        (CommandFailed("box", 1, Result(Completed(1)), streams_logged=True), CommandFailed),
        (TrustMissing("box"), TrustMissing),
    ],
    ids=["host-key", "auth-failed", "output-limit", "launcher-failed", "python-missing", "true-failed", "no-record"],
)
def test_a_failure_waiting_cannot_fix_raises_on_the_first_attempt(
    outcome: Result | BaseException, error: type[BaseException], sleeps: list[float]
) -> None:
    recording = access(outcome, *[ANSWER] * reachability.ATTEMPTS)

    with pytest.raises(error):
        reachability.wait(recording, wording=reachability.Wording.VERIFY)
    assert probes(recording) == 1
    assert sleeps == []


def test_with_no_allowance_a_vm_that_never_answers_gets_every_attempt_in_the_window(clock: list[float]) -> None:
    recording = timed_out(clock)

    assert reachability.wait(recording, wording=reachability.Wording.RECONNECT) is False
    assert deadlines(recording) == [reachability.PROBE_DEADLINE] * reachability.ATTEMPTS
    # The count ends it, as it always has, inside the window's margin for real overruns.
    assert (
        clock[0]
        == reachability.ATTEMPTS * reachability.PROBE_DEADLINE
        + (reachability.ATTEMPTS - 1) * reachability.PAUSE_SECONDS
    )


@pytest.mark.parametrize("allowance", [50, network_latency.MAX_SECONDS])
def test_a_long_allowance_gets_fewer_longer_probes_within_one_allowance_more(
    clock: list[float], allowance: float
) -> None:
    """Each probe takes the allowance, and the window takes it once, so the last full-length probe fits."""
    network_latency.set_allowance(allowance)
    recording = timed_out(clock)

    assert reachability.wait(recording, wording=reachability.Wording.RECONNECT) is False
    assert 1 <= len(recording.calls) < reachability.ATTEMPTS
    assert clock[0] <= reachability.WAIT_SECONDS + allowance
    assert recording.calls[0].request == reachability.PROBE


def test_the_last_probe_is_cut_to_what_the_window_has_left(clock: list[float]) -> None:
    """At 4 seconds' allowance the 14th probe has less than a full deadline left before the window ends."""
    network_latency.set_allowance(4)
    recording = timed_out(clock)

    assert reachability.wait(recording, wording=reachability.Wording.RECONNECT) is False
    assert len(recording.calls) < reachability.ATTEMPTS
    assert deadlines(recording)[:-1] == [reachability.PROBE_DEADLINE] * (len(recording.calls) - 1)
    assert reachability.PROBE_MIN_SECONDS <= (deadlines(recording)[-1] or 0) < reachability.PROBE_DEADLINE
    assert clock[0] == reachability.WAIT_SECONDS + 4


def test_a_late_answer_is_confirmed_at_full_length_past_the_window(clock: list[float]) -> None:
    """Cutting the confirmation to what the window has left would fail a VM that answered on the last attempt."""
    recording = access(*[Result(Unknown(UnknownReason.DEADLINE))] * (reachability.ATTEMPTS - 1), ANSWER, ANSWER)
    # Each failed probe overruns its deadline by the margin, and an answer takes 9 seconds to connect.
    durations = [reachability.PROBE_DEADLINE + reachability.PROBE_OVERRUN_SECONDS] * (reachability.ATTEMPTS - 1)
    durations += [9, 9]

    def advance(call: Call) -> None:
        clock[0] += durations.pop(0)

    recording.answer = advance

    assert reachability.wait(recording, wording=reachability.Wording.RECONNECT) is True
    assert len(recording.calls) == reachability.ATTEMPTS + 1
    # The window had run out when the confirmation went, and it still went at full length.
    assert clock[0] - 9 >= reachability.WAIT_SECONDS
    assert recording.calls[-1].request == reachability.PROBE
