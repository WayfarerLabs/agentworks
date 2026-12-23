"""Retirement refuses new declarations and removes only the inert persisted key."""

from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from typing import TYPE_CHECKING

import pytest

from agentworks.db import Database
from agentworks.errors import ConfigError, StateError, ValidationError
from agentworks.instance_specs import get_instance_overlay, parse_instance_spec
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


def _put(connection: sqlite3.Connection, name: str, value: str, *, kind: str = "workspace", version: int = 1) -> None:
    connection.execute(
        "INSERT INTO instance_records VALUES (?, ?, 'desired-overlay', 'spec', ?, ?, '2026-12-23T00:00:00Z', NULL)",
        (kind, name, version, value),
    )


@pytest.mark.windows
def test_migration_preserves_other_settings_metadata_and_nonworkspace_records(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    build_schema(path, 42)
    with sqlite3.connect(path) as connection:
        for name, value in (("yes", True), ("no", False), ("null", None)):
            _put(
                connection,
                name,
                json.dumps({"tmuxinator": value, "env": {"tmuxinator": "keep"}}, sort_keys=True, separators=(",", ":")),
            )
        _put(connection, "modern", '{ "repo" : "keep formatting" }')
        _put(connection, "yes", '{"tmuxinator":true}', kind="agent")
        _put(connection, "only", '{"tmuxinator":true}')
        _put(connection, "healthy-agent", '{"env":{"OTHER":"kept"}}', kind="agent")
    with closing(Database(path)) as database:
        records = database._conn.execute(
            "SELECT instance_kind, instance_name, value_json, recorded_at, payload_version, operation "
            "FROM instance_records ORDER BY instance_name"
        ).fetchall()
        actual = {(row[0], row[1]): json.loads(row[2]) for row in records}
        assert actual == {
            ("workspace", "yes"): {"env": {"tmuxinator": "keep"}},
            ("workspace", "no"): {"env": {"tmuxinator": "keep"}},
            ("workspace", "null"): {"env": {"tmuxinator": "keep"}},
            ("workspace", "only"): {},
            ("workspace", "modern"): {"repo": "keep formatting"},
            ("agent", "yes"): {"tmuxinator": True},
            ("agent", "healthy-agent"): {"env": {"OTHER": "kept"}},
        }
        healthy = get_instance_overlay(database, "agent", "healthy-agent")
        assert healthy is not None and healthy.payload.value == {"env": {"OTHER": {"value": "kept"}}}
        assert all(tuple(row[3:]) == ("2026-12-23T00:00:00Z", 1, None) for row in records)
        assert next(row[2] for row in records if row[1] == "modern") == '{ "repo" : "keep formatting" }'
    with closing(Database(path)) as database:
        assert [
            tuple(row)
            for row in database._conn.execute("SELECT value_json FROM instance_records ORDER BY instance_name")
        ] == [(row[2],) for row in records]


@pytest.mark.windows
def test_migrated_unicode_layer_is_readable_by_the_domain_codec(tmp_path: Path) -> None:
    path = tmp_path / "unicode.db"
    build_schema(path, 42)
    with sqlite3.connect(path) as connection:
        _put(connection, "unicode", '{"git_user_name":"José","tmuxinator":true}')
    for _ in range(2):
        with closing(Database(path)) as database:
            overlay = get_instance_overlay(database, "workspace", "unicode")
            assert overlay is not None
            assert overlay.payload.value == {"git_user_name": "José"}
            assert database._conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 43


@pytest.mark.windows
@pytest.mark.parametrize(
    ("encoded", "version"),
    [
        ("{broken", 1),
        ("[]", 1),
        ('{"tmuxinator":true}', 2),
        ('{"env":{"BAD":NaN},"tmuxinator":true}', 1),
        ('{"env":{"BAD":1e999},"tmuxinator":true}', 1),
        ('{ "tmuxinator" : true }', 1),
    ],
    ids=["malformed", "nonobject", "future-version", "nan", "infinity", "noncanonical"],
)
def test_unreadable_rows_keep_their_bytes_without_blocking_valid_migration(
    tmp_path: Path, encoded: str, version: int
) -> None:
    path = tmp_path / "mixed.db"
    build_schema(path, 42)
    with sqlite3.connect(path) as connection:
        _put(connection, "first", '{"git_user_name":"José","tmuxinator":true}')
        _put(connection, "last", encoded, version=version)
    with closing(Database(path)) as database:
        overlay = get_instance_overlay(database, "workspace", "first")
        assert overlay is not None and overlay.payload.value == {"git_user_name": "José"}
        row = database._conn.execute(
            "SELECT value_json,payload_version,recorded_at FROM instance_records WHERE instance_name='last'"
        ).fetchone()
        assert tuple(row) == (encoded, version, "2026-12-23T00:00:00Z")
        with pytest.raises(StateError):
            get_instance_overlay(database, "workspace", "last")
        assert database._conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 43


@pytest.mark.windows
def test_version_checkpoint_failure_rolls_back_the_rewritten_payload(tmp_path: Path) -> None:
    path = tmp_path / "rollback.db"
    build_schema(path, 42)
    original = '{"git_user_name":"José","tmuxinator":true}'
    with sqlite3.connect(path) as connection:
        _put(connection, "unicode", original)
        connection.execute(
            "CREATE TRIGGER refuse_checkpoint BEFORE INSERT ON schema_version "
            "WHEN NEW.version = 43 BEGIN SELECT RAISE(ABORT, 'fixture checkpoint failure'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        Database(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone() == (42,)
        assert connection.execute("SELECT value_json FROM instance_records").fetchone() == (original,)


@pytest.mark.windows
def test_oversized_json_integer_stays_per_row_while_healthy_layer_migrates(tmp_path: Path) -> None:
    limit = sys.get_int_max_str_digits()
    if limit == 0:
        pytest.skip("requires the interpreter's integer conversion limit")
    path = tmp_path / "oversized.db"
    build_schema(path, 42)
    oversized = '{"tmuxinator":true,"value":' + "1" * (limit + 1) + "}"
    with sqlite3.connect(path) as connection:
        _put(connection, "first", '{"git_user_name":"José","tmuxinator":true}')
        _put(connection, "last", oversized)
    for _ in range(2):
        with closing(Database(path)) as database:
            overlay = get_instance_overlay(database, "workspace", "first")
            assert overlay is not None and overlay.payload.value == {"git_user_name": "José"}
            row = database._conn.execute(
                "SELECT value_json,payload_version,recorded_at FROM instance_records WHERE instance_name='last'"
            ).fetchone()
            assert tuple(row) == (oversized, 1, "2026-12-23T00:00:00Z")
            with pytest.raises(ValueError):
                get_instance_overlay(database, "workspace", "last")
            assert database._conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 43
