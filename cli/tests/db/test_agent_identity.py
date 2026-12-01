"""Durable agent incarnations, guarded schema backfill and archive preservation."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from agentworks.db import (
    FOREIGN_KEY_SENTINELS,
    LATEST_VERSION,
    SCHEMA_SENTINELS,
    Database,
    SchemaState,
    create_manual_backup,
    inspect_schema,
    open_database_safely,
    prepare_database_open,
    restore_backup,
)
from agentworks.errors import StateError
from tests.database_support import build_schema

pytestmark = pytest.mark.windows


def _legacy(path: Path) -> dict[str, list[tuple[object, ...]]]:
    build_schema(path, 40)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "INSERT INTO vms (name,site,hostname,vm_uuid,desired_runtime_state) VALUES (?,?,?,?,?)",
            ("box", "lima-local", "box", str(uuid4()), "on-demand"),
        )
        connection.execute(
            "INSERT INTO workspaces (name,vm_name,workspace_path,linux_group) VALUES (?,?,?,?)",
            ("work", "box", "/srv/work", "ws-work"),
        )
        for name, template, grant_all in (("first", "default", 1), ("second", None, 0)):
            connection.execute(
                "INSERT INTO agents (name,vm_name,linux_user,template,grant_all,created_at) VALUES (?,?,?,?,?,?)",
                (name, "box", f"agt-{name}", template, grant_all, "2020-01-01T00:00:00Z"),
            )
            connection.execute(
                "INSERT INTO sessions (name,workspace_name,template,mode,agent_name,socket_path,session_uuid) "
                "VALUES (?,?,?,?,?,?,?)",
                (f"run-{name}", "work", "default", "agent", name, f"/tmp/{name}.sock", str(uuid4())),
            )
            connection.execute(
                "INSERT INTO agent_workspace_grants (agent_name,workspace_name,grant_type,session_name) "
                "VALUES (?,?,?,?)",
                (name, "work", "implicit", f"run-{name}"),
            )
        return {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in ("vms", "workspaces", "agents", "sessions", "agent_workspace_grants")
        }


def test_insert_mints_unique_canonical_identity_and_updates_preserve_it(db: Database):
    db.insert_vm("box", "lima-local", "box")
    db.insert_vm("other", "lima-local", "other")
    first = db.insert_agent("first", "box", "agt-first")
    second = db.insert_agent("second", "box", "agt-second")
    assert first.agent_uuid != second.agent_uuid
    for row in (first, second):
        parsed = UUID(row.agent_uuid)
        assert parsed.version == 4 and str(parsed) == row.agent_uuid
    db.update_agent_template("first", "changed")
    db.update_agent_grant_all("first", True)
    db._conn.execute("UPDATE agents SET vm_name = 'other' WHERE name = 'first'")
    db._conn.commit()
    updated = db.get_agent("first")
    assert updated is not None and updated.agent_uuid == first.agent_uuid
    assert [agent.agent_uuid for agent in db.list_agents_on_vm_with_grant_all("other")] == [first.agent_uuid]
    with closing(Database(db.path)) as reopened:
        persisted = reopened.get_agent("first")
        assert persisted is not None and persisted.agent_uuid == first.agent_uuid
    db.delete_agent("first")
    replacement = db.insert_agent("first", "other", "agt-first", "changed", True)
    assert replacement.agent_uuid != first.agent_uuid


@pytest.mark.parametrize(
    "column,value",
    [
        ("agent_uuid", None),
        ("agent_uuid", "duplicate"),
        ("linux_user", "agt-existing"),
        ("name", "existing"),
    ],
)
def test_agent_rebuild_preserves_required_and_unique_constraints(db: Database, column: str, value: object):
    db.insert_vm("box", "lima-local", "box")
    existing = db.insert_agent("existing", "box", "agt-existing")
    values: dict[str, object] = {"name": "new", "vm_name": "box", "linux_user": "agt-new", "agent_uuid": str(uuid4())}
    values[column] = existing.agent_uuid if value == "duplicate" else value
    with pytest.raises(sqlite3.IntegrityError):
        db._conn.execute(
            "INSERT INTO agents (name,vm_name,linux_user,agent_uuid) VALUES (:name,:vm_name,:linux_user,:agent_uuid)",
            values,
        )
    db._conn.rollback()
    assert db.list_agents() == [existing]


@pytest.mark.parametrize("stored", ["", "invalid-identity-canary", "ABCDABCD-1111-4444-8888-AAAAAAAAAAAA", 7, b"uuid"])
@pytest.mark.parametrize("query", ["get", "list", "grant-all"])
def test_malformed_stored_incarnation_refuses_reads_without_repair(db: Database, stored: object, query: str):
    db.insert_vm("box", "lima-local", "box")
    db.insert_agent("bad", "box", "agt-bad", grant_all=True)
    db._conn.execute("UPDATE agents SET agent_uuid = ? WHERE name = 'bad'", (stored,))
    db._conn.commit()
    with pytest.raises(StateError) as caught:
        if query == "get":
            db.get_agent("bad")
        elif query == "list":
            db.list_agents()
        else:
            db.list_agents_on_vm_with_grant_all("box")
    assert (caught.value.entity_kind, caught.value.entity_name) == ("agent", "bad")
    assert "invalid-identity-canary" not in str(caught.value)
    persisted = db._conn.execute("SELECT agent_uuid FROM agents WHERE name = 'bad'").fetchone()[0]
    assert persisted == (str(stored) if isinstance(stored, int) else stored)


def test_guarded_migration_backfills_once_and_retains_relationships(tmp_path: Path):
    path = tmp_path / "legacy.db"
    before = _legacy(path)
    result = open_database_safely(path, prepare_database_open(path), create_backup=True)
    with closing(result.database) as database:
        agents = database.list_agents()
        assert len({agent.agent_uuid for agent in agents}) == 2
        assert all(UUID(agent.agent_uuid).version == 4 for agent in agents)
        columns = "name,vm_name,linux_user,template,grant_all,created_at"
        assert [tuple(row) for row in database._conn.execute(f"SELECT {columns} FROM agents ORDER BY rowid")] == before[
            "agents"
        ]
        for table in ("vms", "workspaces", "sessions", "agent_workspace_grants"):
            assert [tuple(row) for row in database._conn.execute(f"SELECT * FROM {table} ORDER BY rowid")] == before[
                table
            ]
        assert not database._conn.execute("PRAGMA foreign_key_check").fetchall()
        for table, expected in SCHEMA_SENTINELS[41].items():
            assert {row[1] for row in database._conn.execute(f"PRAGMA table_info({table})")} == expected
            foreign_keys = {
                tuple(row[index] for index in (2, 3, 4, 5, 6))
                for row in database._conn.execute(f"PRAGMA foreign_key_list({table})")
            }
            assert foreign_keys == FOREIGN_KEY_SENTINELS[41].get(table, frozenset())
    with closing(Database(path)) as reopened:
        assert reopened.list_agents() == agents
    assert result.backup is not None
    with closing(sqlite3.connect(result.backup.path)) as archived:
        assert archived.execute("SELECT MAX(version) FROM schema_version").fetchone() == (40,)
        assert "agent_uuid" not in {row[1] for row in archived.execute("PRAGMA table_info(agents)")}
        assert archived.execute("SELECT * FROM agents ORDER BY rowid").fetchall() == before["agents"]


@pytest.mark.parametrize("failure", ["interrupted-copy", "foreign-key"])
def test_failed_agent_migration_rolls_back_table_and_checkpoint(tmp_path: Path, monkeypatch, failure: str):
    from agentworks.db import migrations

    path = tmp_path / "legacy.db"
    before = _legacy(path)
    generated = 0
    ran = []
    migrate = migrations.MIGRATIONS[41]
    assert callable(migrate)

    def record_migration(connection, context):
        ran.append(True)
        migrate(connection, context)

    monkeypatch.setitem(migrations.MIGRATIONS, 41, record_migration)
    if failure == "interrupted-copy":

        def interrupt():
            nonlocal generated
            generated += 1
            if generated == 2:
                raise KeyboardInterrupt
            return uuid4()

        monkeypatch.setattr(migrations, "uuid4", interrupt)
    else:
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("UPDATE agents SET vm_name = 'missing' WHERE name = 'second'")
            before["agents"] = connection.execute("SELECT * FROM agents ORDER BY rowid").fetchall()
    expected = KeyboardInterrupt if failure == "interrupted-copy" else StateError
    # The normal runner performs the transactional rebuild and its FK check.
    # A failed open must release its database-use lease as well as roll back DDL.
    with pytest.raises(expected):
        open_database_safely(path, prepare_database_open(path), create_backup=False)
    assert ran == [True]
    assert failure != "interrupted-copy" or generated == 2
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone() == (40,)
        assert connection.execute("SELECT * FROM agents ORDER BY rowid").fetchall() == before["agents"]
        assert "agent_uuid" not in {row[1] for row in connection.execute("PRAGMA table_info(agents)")}
        assert connection.execute("SELECT name FROM sqlite_schema WHERE name = 'agents_new'").fetchall() == []
    if failure == "interrupted-copy":
        monkeypatch.undo()
        with closing(open_database_safely(path, prepare_database_open(path), create_backup=False).database) as database:
            assert len(database.list_agents()) == 2


@pytest.mark.parametrize("archive_version", [40, LATEST_VERSION])
def test_database_restore_preserves_current_ids_or_backfills_legacy_once(tmp_path: Path, archive_version: int):
    source = tmp_path / "source.db"
    _legacy(source)
    expected = None
    if archive_version == LATEST_VERSION:
        with closing(
            open_database_safely(source, prepare_database_open(source), create_backup=False).database
        ) as database:
            expected = [asdict(agent) for agent in database.list_agents()]
    archive = create_manual_backup(source)
    destination = tmp_path / "restored.db"
    restore_backup(archive, destination)
    assert inspect_schema(destination).state is (SchemaState.STALE if archive_version == 40 else SchemaState.CURRENT)
    with closing(
        open_database_safely(destination, prepare_database_open(destination), create_backup=False).database
    ) as database:
        restored = [asdict(agent) for agent in database.list_agents()]
        assert expected is None or restored == expected
    with closing(Database(destination)) as reopened:
        assert [asdict(agent) for agent in reopened.list_agents()] == restored
