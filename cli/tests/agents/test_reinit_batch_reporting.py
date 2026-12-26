"""A joined reporter's late failure cannot hide drained, frozen target evidence."""

from __future__ import annotations

from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import replace
from threading import Barrier, Thread
from typing import TYPE_CHECKING

import pytest

from agentworks import instance_specs, output
from agentworks.agents import initializer, manager
from agentworks.agents.locks import agent_reinit_request
from agentworks.agents.manager import _reinit_batch
from agentworks.agents.manager._reinit_batch_models import AgentBatchResult, render
from agentworks.agents.manager._reinit_worker import execute_agent
from agentworks.db import Database
from agentworks.errors import StateError, UserAbort
from agentworks.native_locks import native_locks, probe_locks
from agentworks.orchestration import progress, readiness
from agentworks.orchestration.batch import CoordinatorError
from agentworks.orchestration.batch import dispatch as real_dispatch
from agentworks.secrets.resolver import Resolver
from tests.agents.test_reinit_batch import REFUSE
from tests.agents.test_reinit_batch import config as config
from tests.agents.test_reinit_batch import fleet as fleet
from tests.agents.test_reinit_batch import outcomes as outcomes
from tests.conftest import ManifestDoc, write_manifests
from tests.declared_files._apply_support import applying_no_files

pytestmark = pytest.mark.windows

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Literal

    from agentworks.orchestration.batch import BatchResult


class _ExitPayload:
    def __str__(self) -> str:
        return "object git-canary provider-canary"


def _fault(case: str) -> BaseException:
    if case == "interrupt":
        return KeyboardInterrupt("join git-canary provider-canary")
    if case == "abort":
        return UserAbort("join git-canary provider-canary")
    if case.startswith("exit-int"):
        return SystemExit(17)
    if case.startswith("exit-none"):
        return SystemExit(None)
    if case.startswith("exit-zero"):
        return SystemExit(0)
    if case == "exit-text":
        return SystemExit("text git-canary provider-canary")
    if case == "exit-object":
        return SystemExit(_ExitPayload())
    return RuntimeError("join git-canary provider-canary")


@pytest.mark.parametrize(
    "case",
    [
        "error",
        "primary-failure",
        "blocked",
        "interrupt",
        "abort",
        "exit-int",
        "exit-none",
        "exit-text",
        "exit-object",
        "exit-zero",
        "exit-none-failed",
        "exit-zero-blocked",
        "exit-none-cleanup",
        "exit-zero-complete",
        "exit-none-release",
        "exit-int-failed",
    ],
)
def test_late_reporter_exit_preserves_real_drained_results_before_invocation_failure(
    db, config, fleet, outcomes, monkeypatch, captured_output, case
):
    reporters: list[Thread] = []
    returned: list[BatchResult[AgentBatchResult]] = []
    frozen: list[AgentBatchResult] = []
    projections: list[dict[str, str]] = []
    closed: list[bool] = []
    paths: dict[str, tuple[Path, str]] = {}
    attempted: list[str] = []
    requested: list[str] = []
    blocked = case == "blocked" or case.endswith("-blocked")
    primary_failure = case == "primary-failure" or case.endswith("-failed")
    cleanup = case.endswith("-cleanup")
    coordinator_phase: Literal["complete", "release"] | None = (
        "complete" if case.endswith("-complete") else "release" if case.endswith("-release") else None
    )
    both = Barrier(1 if blocked else 2)
    close = Resolver.close
    close_database = Database.close
    get = Resolver.get
    owner: ContextVar[str | None] = ContextVar("reporting-test-target", default=None)
    if blocked:
        db.update_agent_template("first", "scoped-first")

    phase_progress = output.phase_progress
    phases = []
    handler = output.get_handler()
    fragment = handler.phase_fragment
    injected = False

    def track_phase(label):
        phase = phase_progress(label)
        phases.append(phase)
        return phase

    def finish_fragment(text):
        nonlocal injected
        if returned and text == "\n" and not injected:
            injected = True
            assert len(frozen) == 2 and all(not thread.is_alive() for thread in reporters)
            assert all(not values for values in projections)
            raise _fault(case)
        fragment(text)

    def reporter(*, target, name):
        thread = Thread(target=target, name=name)
        reporters.append(thread)
        return thread

    def dispatch(*args, **kwargs):
        result = real_dispatch(*args, **kwargs)
        if coordinator_phase is not None:
            result = replace(
                result,
                coordinator_errors=(
                    CoordinatorError(0, coordinator_phase, OSError("callback-sentinel git-canary provider-canary")),
                ),
            )
        returned.append(result)
        # Make a final dot run pending at disposal without waiting for a tick.
        assert phases[-1].tick()
        return result

    def execute(work, **kwargs):
        projections.append(work.values)
        token = owner.set(work.target.name)
        try:
            result = execute_agent(work, **kwargs)
        finally:
            owner.reset(token)
        frozen.append(result)
        return result

    def dispose_database(database):
        close_database(database)
        if cleanup and owner.get() == "first":
            # The real held outcome and database close have completed; only
            # the separately reported owned-cleanup diagnostic is injected.
            raise OSError("cleanup git-canary provider-canary")

    def apply(*args, **kwargs):
        name, log = kwargs["agent_name"], kwargs["logger"]
        attempted.append(name)
        paths[name] = (log.path, log.display_path)
        both.wait(timeout=10)
        if primary_failure and name == "first":
            raise StateError("primary target failure")

    def dispose(resolver):
        assert all(not thread.is_alive() for thread in reporters)
        assert len(frozen) == 2 and all(not values for values in projections)
        close(resolver)
        closed.append(True)

    def cached(resolver, name):
        requested.append(name)
        return get(resolver, name)

    monkeypatch.setattr(progress, "Thread", reporter)
    monkeypatch.setattr(output, "phase_progress", track_phase)
    monkeypatch.setattr(handler, "phase_fragment", finish_fragment)
    monkeypatch.setattr(_reinit_batch, "dispatch", dispatch)
    monkeypatch.setattr(_reinit_batch, "execute_agent", execute)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    monkeypatch.setattr(Resolver, "close", dispose)
    monkeypatch.setattr(Resolver, "get", cached)
    monkeypatch.setattr(Database, "close", dispose_database)
    expected = (
        KeyboardInterrupt
        if case == "interrupt"
        else UserAbort
        if case == "abort"
        else SystemExit
        if case.startswith("exit-")
        else StateError
    )
    hold = native_locks(db.path, agent_reinit_request(db, db.get_agent("first"))) if blocked else nullcontext()
    with hold, pytest.raises(expected) as caught:
        manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert injected and len(returned) == 1 and sorted(attempted) == (["second"] if blocked else ["first", "second"])
    assert len(outcomes) == 2 and all(
        rendered is original.value for rendered, original in zip(outcomes, returned[0].outcomes, strict=True)
    )
    first_status = "failed" if primary_failure else "blocked" if blocked else "success"
    assert [item.status for item in outcomes] == [first_status, "success"]
    for result in outcomes:
        if result.status == "blocked":
            assert result.log_path is None
        else:
            assert result.log_path == paths[result.name][1] and paths[result.name][0].is_file()
        probe_locks(db.path, agent_reinit_request(db, db.get_agent(result.name)))
    if blocked:
        assert not {"git-token-private-first", "setup-first"}.intersection(requested)
    assert bool(outcomes[0].cleanup_errors) is cleanup
    assert bool(returned[0].coordinator_errors) is (coordinator_phase is not None)
    assert closed == [True] and all(not values for values in projections)
    assert "git-canary" not in str(caught.value) and "provider-canary" not in str(caught.value)
    assert all(
        "git-canary" not in message and "provider-canary" not in message for _, _, message in captured_output.lines
    )
    diagnostics = [line for line in captured_output.emissions if "callback-sentinel" in line.message]
    if coordinator_phase is not None:
        [diagnostic] = diagnostics
        assert diagnostic.target == output.Target(1, 2, "agent:first") and diagnostic.batch
    else:
        assert not diagnostics
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    if case.startswith("exit-"):
        assert isinstance(caught.value, SystemExit)
        if case.startswith("exit-int"):
            assert caught.value.code == 17
        elif primary_failure or blocked or cleanup or coordinator_phase is not None:
            assert caught.value.code not in (None, 0)
        elif case == "exit-none":
            assert caught.value.code is None
        elif case == "exit-zero":
            assert caught.value.code == 0
        else:
            assert isinstance(caught.value.code, str)


def test_unreturned_dispatch_failure_is_not_replaced_with_invented_results(db, config, fleet, outcomes, monkeypatch):
    attempted, returned = [], []
    fault = RuntimeError("failure before result publication")

    def dispatch(*args, **kwargs):
        returned.append(real_dispatch(*args, **kwargs))
        raise fault

    monkeypatch.setattr(_reinit_batch, "dispatch", dispatch)
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: attempted.append(kw["agent_name"]))
    )
    with pytest.raises(RuntimeError) as caught:
        manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert caught.value is fault and len(returned) == 1
    assert sorted(attempted) == ["first", "second"] and not outcomes


def test_agent_preflight_result_and_deferred_overlay_use_the_selected_target(
    db, config, fleet, monkeypatch, captured_output
):
    write_manifests(
        config.source_path.parent,
        ManifestDoc("vm-template", "advisory-probe", {"env": {"AGENTWORKS_VM": "synthetic"}}),
        filename="advisory.yaml",
    )
    preflight, render = readiness.preflight_all, instance_specs.render_overlay_outcome
    paths = []

    def checked(*args, **kwargs):
        output.info("check-sentinel")
        return preflight(*args, **kwargs)

    def overlay(outcome):
        output.info("overlay-sentinel")
        render(outcome)

    def apply(*args, **kwargs):
        log = kwargs["logger"]
        paths.append(log.path)
        log.step("oplog-sentinel")
        output.info("worker-sentinel")

    monkeypatch.setattr(readiness, "preflight_all", checked)
    monkeypatch.setattr(instance_specs, "render_overlay_outcome", overlay)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, spec='{"shell":"zsh"}', interaction=REFUSE)

    emissions = captured_output.emissions
    ambient = [line for line in emissions if line.role is output.Role.WARNING and "AGENTWORKS_VM" in line.message]
    assert len(ambient) == 2 and all(line.target is None and line.batch for line in ambient)
    [check] = [line for line in emissions if line.message == "check-sentinel"]
    [worker] = [line for line in emissions if line.message == "worker-sentinel"]
    results = [line for line in emissions if line.role is output.Role.RESULT]
    [deferred] = [line for line in emissions if line.message == "overlay-sentinel"]
    assert results
    ordered = [check, worker, *results, deferred]
    assert all(line.target == output.Target(1, 1, "agent:first") and line.batch for line in ordered)
    positions = [emissions.index(line) for line in ordered]
    assert positions == sorted(positions)
    [path] = paths
    raw_log = path.read_text()
    assert "oplog-sentinel" in raw_log and "[1/1 agent:first]" not in raw_log and "\x1b" not in raw_log


@pytest.mark.parametrize(
    ("result", "role"),
    [
        (AgentBatchResult("a", "success"), output.Role.RESULT),
        (AgentBatchResult("a", "failed", "why"), output.Role.ERROR),
        (AgentBatchResult("a", "blocked", "why"), output.Role.ERROR),
        (AgentBatchResult("a", "skipped", "why"), output.Role.WARNING),
        (AgentBatchResult("a", "canceled", "why"), output.Role.WARNING),
    ],
)
def test_a_summary_line_has_the_role_of_its_outcome(result, role, captured_output):
    render((result,))

    assert [line.role for line in captured_output.emissions] == [role]


@pytest.mark.parametrize("stage", ["preflight", "worker"])
def test_only_the_target_that_warned_is_summarized_as_a_warning(db, config, fleet, monkeypatch, captured_output, stage):
    preflight = readiness.preflight_all
    checked = []

    def check(*args, **kwargs):
        checked.append(args)
        if stage == "preflight" and len(checked) == 1:
            output.warn("credential not verified")
        return preflight(*args, **kwargs)

    def apply(*args, **kwargs):
        if stage == "worker" and kwargs["agent_name"] == "first":
            output.warn("startup file failed")
        with output.target(None):
            output.warn("about the whole request")

    monkeypatch.setattr(readiness, "preflight_all", check)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)

    last = {line.target.label: line.role for line in captured_output.emissions if line.target is not None}
    assert last == {"agent:first": output.Role.WARNING, "agent:second": output.Role.RESULT}
