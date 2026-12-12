"""Workers join current state through the canonical writable-open boundary."""

from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from agentworks.bootstrap import build_registry
from agentworks.capabilities.harness_integration import HarnessLaunchIntent
from agentworks.db import LATEST_VERSION, MIGRATION_LOCK_NAME, Database, SchemaState, backup_directory
from agentworks.db import backup as database_open
from agentworks.native_locks import native_locks
from agentworks.resources.declaration_inputs import declaration_inputs
from agentworks.runtime_state import _session_batch_start as start
from agentworks.runtime_state._session_batch_models import SessionBatchResult
from agentworks.runtime_state._session_batch_prepare import snapshot
from tests.database_support import build_schema
from tests.runtime_state.runtime_support import seed_session, seed_vm


@pytest.mark.windows
def test_worker_safe_open_owns_writable_facade_on_its_execution_thread(db, make_config, monkeypatch):
    seed_vm(db, "box")
    seed_session(db, "work", "box")
    config = make_config()
    registry = build_registry(config, live_database=db, probe_host_readiness=False)
    selected = replace(
        snapshot(db, db.get_session("work")), declarations=declaration_inputs(registry, (("session", "work"),))
    )
    database_path = db.path
    caller = threading.get_ident()
    opened: list[Database] = []
    original_construct = database_open._construct_writable_database

    def construct(path: Path) -> Database:
        assert threading.get_ident() != caller
        facade = original_construct(path)
        opened.append(facade)
        return facade

    monkeypatch.setattr(database_open, "_construct_writable_database", construct)
    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", lambda *a, **k: registry)

    class Node:
        def locked(self, request):
            return native_locks(database_path, request)

    monkeypatch.setattr("agentworks.vms.nodes.live_vm_node", lambda *a, **k: Node())

    def execute(target, *, db, **kwargs):
        db.set_setting("worker-owned", target.name)
        return SessionBatchResult(target.name, "success")

    monkeypatch.setattr(start, "_execute_locked", execute)
    with ThreadPoolExecutor(max_workers=1) as workers:
        result = workers.submit(
            start.execute_start,
            selected,
            database_path=db.path,
            config=config,
            values={},
            operation="start",
            force=False,
            intent=HarnessLaunchIntent.RESUME_OR_NEW,
        ).result()
        assert result.status == "success" and len(opened) == 1 and opened[0] is not db
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            workers.submit(opened[0].get_setting, "worker-owned").result()
    assert db.get_setting("worker-owned") == "work"


@pytest.mark.parametrize("state", [SchemaState.ABSENT, SchemaState.STALE, SchemaState.FUTURE, SchemaState.MALFORMED])
@pytest.mark.windows
def test_worker_refuses_noncurrent_state_without_creation_or_migration(db, make_config, tmp_path, monkeypatch, state):
    seed_vm(db, "box")
    seed_session(db, "work", "box")
    selected = snapshot(db, db.get_session("work"))
    path = tmp_path / "worker-state.db"
    if state is SchemaState.STALE:
        build_schema(path, LATEST_VERSION - 1)
    elif state is SchemaState.FUTURE:
        build_schema(path, LATEST_VERSION)
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("INSERT INTO schema_version(version) VALUES (?)", (LATEST_VERSION + 1,))
    elif state is SchemaState.MALFORMED:
        path.write_bytes(b"not a sqlite database")
    initial = path.read_bytes() if path.exists() else None
    monkeypatch.setattr(
        database_open,
        "_construct_writable_database",
        lambda *a: pytest.fail("noncurrent writable construction"),
    )
    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", lambda *a, **k: pytest.fail("noncurrent graph"))
    result = start.execute_start(
        selected,
        database_path=path,
        config=make_config(),
        values={},
        operation="start",
        force=False,
        intent=HarnessLaunchIntent.RESUME_OR_NEW,
    )
    assert result.status == "failed" and result.log_path is None
    assert (path.read_bytes() if path.exists() else None) == initial
    assert not backup_directory(path).exists()
    assert not (path.parent / MIGRATION_LOCK_NAME).exists()
