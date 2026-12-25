"""Late owned cleanup failures never rewrite an already-frozen target outcome."""

from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager

import pytest

from agentworks.agents import initializer, manager
from agentworks.agents.locks import agent_reinit_request
from agentworks.agents.manager import _reinit_worker
from agentworks.agents.manager._reinit_batch_models import AgentBatchResult, render
from agentworks.db import Database
from agentworks.errors import StateError
from agentworks.native_locks import probe_locks
from agentworks.output import Role
from agentworks.vms.nodes import LiveVMNode
from tests.agents.test_reinit_batch import REFUSE
from tests.agents.test_reinit_batch import config as config
from tests.agents.test_reinit_batch import fleet as fleet
from tests.agents.test_reinit_batch import outcomes as outcomes
from tests.declared_files._apply_support import applying_no_files

pytestmark = pytest.mark.windows


@pytest.mark.parametrize("phase", ["native", "database", "both"])
@pytest.mark.parametrize("primary_failure", [False, True])
def test_after_real_release_and_close_failures_preserve_primary_metadata_and_attempt_peers(
    db, config, fleet, monkeypatch, outcomes, captured_output, phase, primary_failure
):
    requests = {name: agent_reinit_request(db, db.get_agent(name)) for name in ("first", "second")}
    locked, close, execute = LiveVMNode.locked, Database.close, _reinit_worker._execute_locked
    frozen: dict[str, AgentBatchResult] = {}
    owners: dict[int, str] = {}
    opened: list[Database] = []
    released, closed, attempted = [], [], []

    def execute_locked(work, **kwargs):
        owned = kwargs["db"]
        assert owned is not db
        owners[id(owned)] = work.target.name
        opened.append(owned)
        result = execute(work, **kwargs)
        frozen[work.target.name] = result
        return result

    @contextmanager
    def release(node, request, **kwargs):
        with locked(node, request, **kwargs) as held:
            yield held
        # The injected error is after actual native cleanup, not a mock that
        # merely claims release. A new acquisition proves that boundary.
        name = next((name for name, expected in requests.items() if request == expected), None)
        if name is not None:
            probe_locks(db.path, request)
            released.append(name)
            if name == "first" and phase in {"native", "both"}:
                raise OSError("native cleanup git-canary")

    def close_database(database):
        close(database)
        name = owners.get(id(database))
        if name is not None:
            with pytest.raises(sqlite3.ProgrammingError):
                database.list_agents()
            closed.append(name)
            if name == "first" and phase in {"database", "both"}:
                raise OSError("database cleanup git-canary")

    def apply(*args, **kwargs):
        name = kwargs["agent_name"]
        attempted.append(name)
        if name == "first" and primary_failure:
            raise StateError("primary setup git-canary")

    monkeypatch.setattr(_reinit_worker, "_execute_locked", execute_locked)
    monkeypatch.setattr(LiveVMNode, "locked", release)
    monkeypatch.setattr(Database, "close", close_database)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first", "second"], jobs=1, yes=True, interaction=REFUSE)
    assert attempted == released == closed == ["first", "second"]
    assert len(opened) == 2 and set(frozen) == {"first", "second"}
    assert [result.status for result in outcomes] == ["failed" if primary_failure else "success", "success"]
    for result in outcomes:
        primary = frozen[result.name]
        assert (result.status, result.reason, result.log_path) == (primary.status, primary.reason, primary.log_path)
        assert result.log_path is not None
        assert all(type(error) is str and "git-canary" not in error for error in result.cleanup_errors)
        probe_locks(db.path, requests[result.name])
    assert len(outcomes[0].cleanup_errors) == (2 if phase == "both" else 1)
    assert not outcomes[1].cleanup_errors
    # Close failures cannot skip the remaining facade cleanup, and fresh
    # independent access remains usable after these controlled fault points.
    with closing(Database(db.path)) as independent:
        assert [row.name for row in independent.list_agents()] == ["first", "second"]
    render(tuple(outcomes))
    warnings = [message for role, _, message in captured_output.lines if role is Role.WARNING]
    # A success whose cleanup failed is itself reported as a warning.
    assert len(warnings) == len(outcomes[0].cleanup_errors) + (not primary_failure)
    assert all("git-canary" not in message for _, _, message in captured_output.lines)
