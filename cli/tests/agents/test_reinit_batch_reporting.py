"""A joined reporter's late failure cannot hide drained, frozen target evidence."""

from __future__ import annotations

from contextlib import nullcontext
from threading import Barrier, Thread
from typing import TYPE_CHECKING

import pytest

from agentworks.agents import initializer, manager
from agentworks.agents.locks import agent_reinit_request
from agentworks.agents.manager import _reinit_batch
from agentworks.agents.manager._reinit_batch_models import AgentBatchResult
from agentworks.agents.manager._reinit_worker import execute_agent
from agentworks.errors import StateError, UserAbort
from agentworks.native_locks import native_locks, probe_locks
from agentworks.orchestration import progress
from agentworks.orchestration.batch import dispatch as real_dispatch
from agentworks.secrets.resolver import Resolver
from tests.agents.test_reinit_batch import REFUSE
from tests.agents.test_reinit_batch import config as config
from tests.agents.test_reinit_batch import fleet as fleet
from tests.agents.test_reinit_batch import outcomes as outcomes

pytestmark = pytest.mark.windows

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.orchestration.batch import BatchResult


class _ExitPayload:
    def __str__(self) -> str:
        return "object git-canary provider-canary"


def _fault(case: str) -> BaseException:
    if case == "interrupt":
        return KeyboardInterrupt("join git-canary provider-canary")
    if case == "abort":
        return UserAbort("join git-canary provider-canary")
    if case == "exit-int":
        return SystemExit(17)
    if case == "exit-none":
        return SystemExit(None)
    if case == "exit-text":
        return SystemExit("text git-canary provider-canary")
    if case == "exit-object":
        return SystemExit(_ExitPayload())
    return RuntimeError("join git-canary provider-canary")


@pytest.mark.parametrize(
    "case",
    ["error", "primary-failure", "blocked", "interrupt", "abort", "exit-int", "exit-none", "exit-text", "exit-object"],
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
    both = Barrier(1 if case == "blocked" else 2)
    close = Resolver.close
    get = Resolver.get
    if case == "blocked":
        db.update_agent_template("first", "scoped-first")

    class Reporter(Thread):
        injected = False

        def join(self, timeout: float | None = None) -> None:
            super().join(timeout)
            if len(reporters) > 1 and self is reporters[1] and not self.injected:
                self.injected = True
                # This is an actual reporter join after actual dispatch has
                # returned and all worker-local consumers have drained.
                assert returned and len(frozen) == 2 and not self.is_alive()
                assert all(not values for values in projections)
                raise _fault(case)

    def reporter(*, target, name):
        thread = Reporter(target=target, name=name)
        reporters.append(thread)
        return thread

    def dispatch(*args, **kwargs):
        result = real_dispatch(*args, **kwargs)
        returned.append(result)
        return result

    def execute(work, **kwargs):
        projections.append(work.values)
        result = execute_agent(work, **kwargs)
        frozen.append(result)
        return result

    def apply(*args, **kwargs):
        name, log = kwargs["agent_name"], kwargs["logger"]
        attempted.append(name)
        paths[name] = (log.path, log.display_path)
        both.wait(timeout=10)
        if case == "primary-failure" and name == "first":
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
    monkeypatch.setattr(_reinit_batch, "dispatch", dispatch)
    monkeypatch.setattr(_reinit_batch, "execute_agent", execute)
    monkeypatch.setattr(initializer, "create_agent_on_vm", apply)
    monkeypatch.setattr(Resolver, "close", dispose)
    monkeypatch.setattr(Resolver, "get", cached)
    expected = (
        KeyboardInterrupt
        if case == "interrupt"
        else UserAbort
        if case == "abort"
        else SystemExit
        if case.startswith("exit-")
        else StateError
    )
    hold = (
        native_locks(db.path, agent_reinit_request(db, db.get_agent("first"))) if case == "blocked" else nullcontext()
    )
    with hold, pytest.raises(expected) as caught:
        manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert len(returned) == 1 and sorted(attempted) == (["second"] if case == "blocked" else ["first", "second"])
    assert len(outcomes) == 2 and all(
        rendered is original.value for rendered, original in zip(outcomes, returned[0].outcomes, strict=True)
    )
    first_status = "failed" if case == "primary-failure" else "blocked" if case == "blocked" else "success"
    assert [item.status for item in outcomes] == [first_status, "success"]
    for result in outcomes:
        if result.status == "blocked":
            assert result.log_path is None
        else:
            assert result.log_path == paths[result.name][1] and paths[result.name][0].is_file()
        probe_locks(db.path, agent_reinit_request(db, db.get_agent(result.name)))
    if case == "blocked":
        assert not {"git-token-private-first", "setup-first"}.intersection(requested)
    assert closed == [True] and all(not values for values in projections)
    assert "git-canary" not in str(caught.value) and "provider-canary" not in str(caught.value)
    assert all(
        "git-canary" not in message and "provider-canary" not in message for _, _, message in captured_output.lines
    )
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    if case.startswith("exit-"):
        assert isinstance(caught.value, SystemExit)
        if case == "exit-int":
            assert caught.value.code == 17
        elif case == "exit-none":
            assert caught.value.code is None
        else:
            assert isinstance(caught.value.code, str)


def test_unreturned_dispatch_failure_is_not_replaced_with_invented_results(db, config, fleet, outcomes, monkeypatch):
    attempted, returned = [], []
    fault = RuntimeError("failure before result publication")

    def dispatch(*args, **kwargs):
        returned.append(real_dispatch(*args, **kwargs))
        raise fault

    monkeypatch.setattr(_reinit_batch, "dispatch", dispatch)
    monkeypatch.setattr(initializer, "create_agent_on_vm", lambda *a, **kw: attempted.append(kw["agent_name"]))
    with pytest.raises(RuntimeError) as caught:
        manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    assert caught.value is fault and len(returned) == 1
    assert sorted(attempted) == ["first", "second"] and not outcomes
