"""Retirement refuses new declarations and removes only the inert persisted key."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from typing import TYPE_CHECKING

import pytest

from agentworks.db import Database
from agentworks.errors import ConfigError, MigrationBlockedError, ValidationError
from agentworks.instance_specs import parse_instance_spec
from agentworks.workspaces.template import WorkspaceTemplate
from tests.database_support import build_schema
from tests.manifests._specs import decode

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize("value", [True, False, None])
def test_retired_field_is_refused_in_manifest_and_instance_spec(value: bool | None) -> None:
    with pytest.raises(ConfigError, match="tmuxinator"):
        decode("workspace-template", "old", {"tmuxinator": value})
    with pytest.raises(ValidationError, match="tmuxinator"):
        parse_instance_spec("workspace", json.dumps({"tmuxinator": value}))
    assert "tmuxinator" not in WorkspaceTemplate.model_json_schema()["properties"]


def _put(connection: sqlite3.Connection, name: str, value: str, *, kind: str = "workspace") -> None:
    connection.execute(
        "INSERT INTO instance_records VALUES (?, ?, 'desired-overlay', 'spec', 1, ?, 'original', NULL)",
        (kind, name, value),
    )


@pytest.mark.windows
def test_migration_preserves_other_settings_metadata_and_nonworkspace_records(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    build_schema(path, 42)
    with sqlite3.connect(path) as connection:
        for name, value in (("yes", True), ("no", False), ("null", None)):
            _put(connection, name, json.dumps({"tmuxinator": value, "env": {"tmuxinator": "keep"}}))
        _put(connection, "modern", '{ "repo" : "keep formatting" }')
        _put(connection, "other", '{"tmuxinator": true}', kind="agent")
        _put(connection, "only", '{"tmuxinator":true}')
    with closing(Database(path)) as database:
        records = database._conn.execute(
            "SELECT instance_kind, instance_name, value_json, recorded_at, payload_version, operation "
            "FROM instance_records ORDER BY instance_name"
        ).fetchall()
        actual = {row[1]: json.loads(row[2]) for row in records}
        assert actual == {
            "yes": {"env": {"tmuxinator": "keep"}},
            "no": {"env": {"tmuxinator": "keep"}},
            "null": {"env": {"tmuxinator": "keep"}},
            "only": {},
            "modern": {"repo": "keep formatting"},
            "other": {"tmuxinator": True},
        }
        assert all(tuple(row[3:]) == ("original", 1, None) for row in records)
        assert next(row[2] for row in records if row[1] == "modern") == '{ "repo" : "keep formatting" }'
    with closing(Database(path)) as database:
        assert [
            tuple(row)
            for row in database._conn.execute("SELECT value_json FROM instance_records ORDER BY instance_name")
        ] == [(row[2],) for row in records]


@pytest.mark.windows
def test_failed_migration_rolls_back_prior_updates_and_version(tmp_path: Path) -> None:
    path = tmp_path / "bad.db"
    build_schema(path, 42)
    with sqlite3.connect(path) as connection:
        _put(connection, "first", '{"tmuxinator":true}')
        _put(connection, "last", "{broken")
    with pytest.raises(MigrationBlockedError):
        Database(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone() == (42,)
        assert connection.execute(
            "SELECT value_json FROM instance_records WHERE instance_name = 'first'"
        ).fetchone() == ('{"tmuxinator":true}',)
