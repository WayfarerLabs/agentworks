"""Owned cleanup diagnostics cannot replace a session's held terminal result."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace

import pytest

from agentworks.db import Database
from agentworks.errors import StateError
from agentworks.native_locks import probe_locks
from agentworks.runtime_state import _session_batch as batch
from agentworks.runtime_state import _session_batch_start as start
from agentworks.sessions import manager
from agentworks.sessions.manager._intent import session_request
from agentworks.vms.nodes import LiveVMNode
from tests.runtime_state.runtime_support import REFUSE, seed_session, seed_vm
from tests.runtime_state.runtime_support import runtime as runtime


@pytest.mark.parametrize("phase", ["native", "database", "both"])
@pytest.mark.parametrize("failure", [False, True])
def test_after_actual_release_and_close_preserve_held_result_and_attempt_peers(
    db, make_config, runtime, monkeypatch, captured_output, phase, failure
):
    seed_vm(db, "box")
    for name in ("one", "two"):
        seed_session(db, name, "box")
    owner: ContextVar[str | None] = ContextVar("session-cleanup-owner", default=None)
    held_results, rendered, attempted, released, closed, facades = {}, [], [], [], [], []
    locked, close = LiveVMNode.locked, Database.close
    original_start, original_locked = start.execute_start, start._execute_locked
    original_execute = manager.execute_session_start

    def execute(target, **kwargs):
        token = owner.set(target.name)
        try:
            return original_start(target, **kwargs)
        finally:
            owner.reset(token)

    def freeze(target, **kwargs):
        result = original_locked(target, **kwargs)
        held_results[target.name] = result
        facades.append(kwargs["db"])
        return result

    @contextmanager
    def release(node, request, **kwargs):
        with locked(node, request, **kwargs) as held:
            yield held
        if owner.get() is not None:
            probe_locks(db.path, request)
            released.append(owner.get())
            if phase in {"native", "both"} and owner.get() == "one":
                raise OSError("native cleanup pve-token")

    def dispose(database):
        close(database)
        if owner.get() is not None:
            with pytest.raises(sqlite3.ProgrammingError):
                database.get_setting("closed")
            closed.append(owner.get())
            if phase in {"database", "both"} and owner.get() == "one":
                raise OSError("database cleanup pve-token")

    def apply(prepared, **kwargs):
        name = prepared.definition.session.name
        attempted.append(name)
        if failure and name == "one":
            raise StateError("primary pve-token")
        return original_execute(prepared, **kwargs)

    monkeypatch.setattr(start, "execute_start", execute)
    monkeypatch.setattr(start, "_execute_locked", freeze)
    monkeypatch.setattr(LiveVMNode, "locked", release)
    monkeypatch.setattr(Database, "close", dispose)
    monkeypatch.setattr(manager, "execute_session_start", apply)
    monkeypatch.setattr(batch, "render", lambda results: rendered.extend(results))
    with pytest.raises(StateError):
        manager.start_sessions(db, make_config(), names=["one", "two"], jobs=1, yes=True, interaction=REFUSE)
    assert attempted == released == closed == ["one", "two"]
    assert [result.status for result in rendered] == (["failed", "success"] if failure else ["success", "success"])
    assert len(rendered[0].cleanup_errors) == (2 if phase == "both" else 1)
    assert not rendered[1].cleanup_errors
    for result in rendered:
        assert replace(result, cleanup_errors=()) == held_results[result.name]
        assert result.log_path and result.missing_log is None
        probe_locks(db.path, session_request(db, db.get_session(result.name)))
    for facade in facades:
        with pytest.raises(sqlite3.ProgrammingError):
            facade.get_setting("closed")
    assert "pve-token" not in repr(rendered)
    assert all("pve-token" not in message for _, _, message in captured_output.lines)
