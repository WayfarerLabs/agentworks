"""Workspace grant uniqueness on fresh and upgraded databases."""

from __future__ import annotations

import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from agentworks.db import Database, open_database_safely, prepare_database_open
from tests.database_support import build_schema


def test_repeated_grants_across_connections_keep_one_row_per_grant(db: Database) -> None:
    db.insert_vm("box", "lima-local", "box")
    db.insert_workspace("work", "/srv/work", "box", "ws--work")
    db.insert_agent("bot", "box", "agt--bot")

    grants = [("explicit", None), ("implicit", "first"), ("implicit", "second")]
    with closing(Database(db.path)) as other:
        for grant_type, session_name in grants:
            db.insert_agent_grant("bot", "work", grant_type, session_name)
            other.insert_agent_grant("bot", "work", grant_type, session_name)

    assert Counter((row.grant_type, row.session_name) for row in db.list_agent_grants("bot")) == Counter(grants)

    db.delete_agent_grant("bot", "work", "explicit")
    db.delete_agent_grant("bot", "work", "implicit", "first")
    assert [(row.grant_type, row.session_name) for row in db.list_agent_grants("bot")] == [("implicit", "second")]
    db.delete_agent("bot")
    assert db.list_agent_grants("bot") == []


def test_migration_deduplicates_legacy_grants_and_preserves_retained_timestamps(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    build_schema(path, 41)
    grants = [
        ("explicit", None, "2026-01-01T00:00:00Z"),
        ("implicit", "first", "2026-01-02T00:00:00Z"),
        ("implicit", "second", "2026-01-03T00:00:00Z"),
        ("implicit", None, "2026-01-04T00:00:00Z"),
        ("implicit", "", "2026-01-05T00:00:00Z"),
    ]
    duplicates = [(grant_type, session_name, "2026-01-06T00:00:00Z") for grant_type, session_name, _ in grants[:2]]
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "INSERT INTO vms (name, site, hostname, vm_uuid, desired_runtime_state) VALUES (?,?,?,?,?)",
            ("box", "lima-local", "box", str(uuid4()), "on-demand"),
        )
        conn.execute(
            "INSERT INTO workspaces (name, vm_name, workspace_path, linux_group) VALUES (?,?,?,?)",
            ("work", "box", "/srv/work", "ws--work"),
        )
        conn.execute(
            "INSERT INTO agents (name, vm_name, linux_user, agent_uuid) VALUES (?,?,?,?)",
            ("bot", "box", "agt--bot", str(uuid4())),
        )
        conn.executemany(
            "INSERT INTO agent_workspace_grants (agent_name, workspace_name, grant_type, session_name, created_at) "
            "VALUES ('bot', 'work', ?, ?, ?)",
            grants + duplicates,
        )

    opened = open_database_safely(path, prepare_database_open(path), create_backup=False)
    with closing(opened.database) as db:
        for grant_type, session_name, _ in grants:
            db.insert_agent_grant("bot", "work", grant_type, session_name)
        actual = Counter((row.grant_type, row.session_name, row.created_at) for row in db.list_agent_grants("bot"))
        assert actual == Counter(grants)
