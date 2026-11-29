"""The Database class: typed interface to the Agentworks state database."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import TYPE_CHECKING
from uuid import uuid4

import agentworks.db as _db
from agentworks.db.converters import (
    _eq_or_in,
    _to_agent,
    _to_agent_grant,
    _to_console,
    _to_console_session,
    _to_session,
    _to_vm,
    _to_vm_event,
    _to_workspace,
)
from agentworks.db.migrations import LATEST_VERSION, MIGRATIONS, MigrationContext
from agentworks.db.models import (
    DesiredRuntimeState,
    _canonical_session_identity,
    _canonical_vm_identity,
    _runtime_state,
    _validate_session_runtime_fields,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from agentworks.db.instance_state import (
        AppliedStateSlice,
        DesiredOverlayRecord,
        InstanceStateRepository,
    )
    from agentworks.db.models import (
        AgentGrantRow,
        AgentRow,
        ConsoleRow,
        ConsoleSessionRow,
        InitStatus,
        ProvisioningStatus,
        SessionMode,
        SessionRow,
        SessionRuntimeSnapshot,
        ShellEntry,
        VMEventRow,
        VMRow,
        WorkspaceRow,
    )
    from agentworks.debian import DebianRelease


DatabaseDriverError = sqlite3.DatabaseError
"""Driver failure type exposed so read-only consumers need no SQLite import."""

_WRITE_LOCK_WAIT_SECONDS = 5.0
"""How long a writable connection waits for another writer's lock before failing busy."""


def _is_read_only_error(error: BaseException) -> bool:
    """Classify SQLite's primary read-only result without leaking the driver."""
    code = getattr(error, "sqlite_errorcode", None)
    return isinstance(code, int) and code & 0xFF == sqlite3.SQLITE_READONLY


class Database:
    """Typed interface to the Agentworks state database."""

    def __init__(
        self,
        path: Path | None = None,
        *,
        read_only: bool = False,
        timeout: float | None = None,
    ) -> None:
        """Open the state database, or a read-only view of it.

        ``timeout`` only affects the read-only path: it bounds how long
        SQLite retries against a locked database before raising, in seconds.
        Omitted (the default), the read-only open keeps the driver's own
        multi-second default wait, unchanged for existing read-only
        consumers (``doctor_state``, the guide service). Completion's
        read-only open passes an explicit, tight bound instead, since it
        backs a TAB press and must fail fast rather than block the shell.
        """
        assert timeout is None or read_only, "timeout only applies to the read-only path"
        self._read_only = read_only
        self._read_tx_active = False
        self._tx_depth = 0
        self._snapshot_active = False
        self._use_lock: sqlite3.Connection | None = None
        db_path = (path or _db.DB_PATH).resolve()
        self.path = db_path
        if read_only:
            from agentworks.db.backup import _connect_ro, _is_busy
            from agentworks.errors import BusyStateError, StateError

            connection: sqlite3.Connection | None = None
            ro_uri = f"{db_path.as_uri()}?mode=ro"
            try:
                connection = _connect_ro(ro_uri, timeout=timeout)
                row = connection.execute("SELECT MAX(version) FROM schema_version").fetchone()
            except sqlite3.DatabaseError as error:
                if connection is not None:
                    connection.close()
                if _is_busy(error):
                    raise BusyStateError() from error
                raise StateError(
                    "state database is unavailable or malformed",
                    entity_kind="database",
                    hint="Run a normal Agentworks command to initialize or repair the state database.",
                ) from error
            current = row[0]
            if current is None:
                current = 0
            elif type(current) is not int or current < 0:
                connection.close()
                raise StateError("state database schema version is invalid", entity_kind="database")
            if current > LATEST_VERSION:
                connection.close()
                raise StateError(
                    f"state database schema is newer than this release ({current}/{LATEST_VERSION})",
                    entity_kind="database",
                    hint="Use a release that understands this database schema.",
                )
            if current != LATEST_VERSION:
                connection.close()
                raise StateError(
                    f"state database schema is outdated ({current}/{LATEST_VERSION})",
                    entity_kind="database",
                    hint="Run a normal Agentworks command to initialize or migrate the state database.",
                )
            self._conn = connection
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            return
        db_path.parent.mkdir(parents=True, exist_ok=True)
        from agentworks.db.backup import (
            BACKUP_DEADLINE_SECONDS,
            _acquire_database_use_lock,
            _release_sqlite_lock,
        )
        from agentworks.errors import BusyStateError

        self._use_lock = _acquire_database_use_lock(
            db_path,
            exclusive=False,
            timeout=BACKUP_DEADLINE_SECONDS,
        )
        if self._use_lock is None:
            raise BusyStateError()
        writable_connection: sqlite3.Connection | None = None
        try:
            writable_connection = sqlite3.connect(str(db_path), timeout=_WRITE_LOCK_WAIT_SECONDS)
            self._conn = writable_connection
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._reject_future_schema()
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._migrate()
        except BaseException:
            if writable_connection is not None:
                writable_connection.close()
            use_lock = self._use_lock
            self._use_lock = None
            _release_sqlite_lock(use_lock)
            raise

    def close(self) -> None:
        try:
            self._conn.close()
        finally:
            use_lock = self._use_lock
            self._use_lock = None
            if use_lock is not None:
                from agentworks.db.backup import _release_sqlite_lock

                _release_sqlite_lock(use_lock)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Compose transaction-aware operations, committing or rolling back together.

        The outermost block begins with ``BEGIN IMMEDIATE``, taking the
        database write lock before the caller's first read, so gather-then-write
        operations keep one snapshot that no other writer can change underneath
        them. A block waits up to ``_WRITE_LOCK_WAIT_SECONDS`` for the lock and
        raises ``BusyStateError`` when that expires. The lock is held until the
        block ends, so keep remote calls, prompts, and other slow work outside
        it: every other writer waits on it.

        Nested blocks join the outer transaction. Database write methods defer
        their standalone commits to the outer transaction. A write transaction
        cannot open inside ``snapshot()``.
        """
        from agentworks.errors import StateError

        if self._read_only:
            raise StateError("a write transaction requires a writable database", entity_kind="database")
        if self._snapshot_active:
            raise StateError("a write transaction cannot open inside a read snapshot", entity_kind="database")
        if self._tx_depth > 0:
            self._tx_depth += 1
            try:
                yield
            finally:
                self._tx_depth -= 1
            return
        from agentworks.db.backup import _is_busy
        from agentworks.errors import BusyStateError

        self._discard_failed_write()
        self._tx_depth = 1
        try:
            with self._conn:
                # A connection context controls commit and rollback but does
                # not start a transaction. Only this statement waits for the
                # lock: in WAL mode the commit needs no further lock.
                try:
                    self._conn.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as error:
                    if _is_busy(error):
                        raise BusyStateError() from error
                    raise
                yield
        finally:
            self._tx_depth = 0

    @contextmanager
    def read_transaction(self) -> Iterator[None]:
        """Hold one snapshot across reads on a read-only database."""
        from agentworks.errors import StateError

        if not self._read_only:
            raise StateError(
                "a read transaction requires a read-only database",
                entity_kind="database",
            )
        if self._read_tx_active:
            raise StateError("a read transaction cannot be nested", entity_kind="database")

        self._read_tx_active = True
        try:
            self._conn.execute("BEGIN")
            try:
                yield
            finally:
                self._conn.rollback()
        finally:
            self._read_tx_active = False

    @contextmanager
    def snapshot(self) -> Iterator[None]:
        """Hold one read-only snapshot on either writable or read-only facades.

        Read-only facades use the strict read transaction. A writable facade
        begins a deferred transaction, fixed at its first read, so a snapshot
        neither waits for nor blocks writers, and sets SQLite's ``query_only``
        for the block, so any write inside it fails. Nested snapshots join the
        outer one, and a snapshot inside ``transaction()`` reads that
        transaction's view, still read-only. Callers need not inspect private
        connection mode.
        """
        if self._read_only:
            with self.read_transaction():
                yield
            return
        if self._snapshot_active:
            yield
            return
        owns_transaction = self._tx_depth == 0
        if owns_transaction:
            self._discard_failed_write()
        self._snapshot_active = True
        try:
            self._conn.execute("PRAGMA query_only = ON")
            if owns_transaction:
                self._conn.execute("BEGIN")
            try:
                yield
            finally:
                if owns_transaction:
                    self._conn.rollback()
        finally:
            self._snapshot_active = False
            self._conn.execute("PRAGMA query_only = OFF")

    def _discard_failed_write(self) -> None:
        """Roll back what a standalone write that raised left uncommitted.

        Outside ``transaction()`` and ``snapshot()`` every write method commits
        before it returns, so the driver's implicit transaction is open there
        only when a write raised first. Its changes never committed, and a
        write that failed after taking the database lock still holds it.
        Adopting it would make the next block skip ``BEGIN IMMEDIATE`` or, for a
        snapshot, never end its read view.
        """
        if self._conn.in_transaction:
            self._conn.rollback()

    def _commit_unless_in_tx(self) -> None:
        """Commit pending changes unless inside an explicit transaction()."""
        if self._tx_depth == 0:
            self._conn.commit()

    @property
    def instance_state(self) -> InstanceStateRepository:
        """Return the typed instance-state repository on this connection."""
        from agentworks.db.instance_state import InstanceStateRepository

        return InstanceStateRepository(self)

    @staticmethod
    def check_schema(path: Path | None = None) -> tuple[bool, int, int]:
        """Check DB schema version without migrating.

        Returns (exists, current_version, latest_version). Raises for BUSY
        and MALFORMED: neither has a coherent version to report, unlike
        FUTURE, which still returns its (current, latest) pair for the
        caller (`agw doctor`) to display.
        """
        db_path = path or _db.DB_PATH
        from agentworks.db.backup import SchemaState, _raise_if_busy, inspect_schema
        from agentworks.errors import StateError

        inspection = inspect_schema(db_path)
        _raise_if_busy(inspection)
        if inspection.state is SchemaState.MALFORMED:
            raise StateError(inspection.error_message or "state database schema is unavailable or malformed")
        return (
            inspection.state is not SchemaState.ABSENT,
            inspection.current_version,
            inspection.latest_version,
        )

    def _reject_future_schema(self) -> None:
        """Refuse a schema newer than this facade understands."""
        from agentworks.errors import StateError

        entry = self._conn.execute("SELECT type FROM sqlite_master WHERE name = 'schema_version'").fetchone()
        if entry is None:
            return
        if entry[0] != "table":
            raise StateError("state database schema is unavailable or malformed")
        row = self._conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current = row[0]
        if current is None:
            return
        if type(current) is not int or current < 0:
            raise StateError("state database schema version is invalid")
        if current > LATEST_VERSION:
            raise StateError(
                f"state database schema is newer than this release ({current}/{LATEST_VERSION})",
                hint="Use `agw database backup` to preserve it, then use a compatible release.",
            )

    def _migrate(self) -> None:
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_version ("
            "    version    INTEGER NOT NULL,"
            "    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
            ")"
        )
        row = self._conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current = row[0] or 0
        if type(current) is not int or current < 0:
            from agentworks.errors import StateError

            raise StateError("state database schema version is invalid")

        if current >= LATEST_VERSION:
            return

        # Disable FK enforcement for the duration of the migration run.
        # Table-rebuild migrations (CREATE _new, INSERT, DROP, RENAME) can
        # momentarily invalidate FK references that hold by name -- the
        # SQLite-recommended pattern is to disable FKs around the rebuild
        # and run a foreign_key_check at the end to confirm consistency.
        #
        # Each version commits a durable checkpoint with its schema_version row.
        # Historical SQL steps may execute DDL before an implicit transaction
        # starts. Python steps that require an atomic rebuild begin an explicit
        # transaction, which also includes the runner's foreign-key check and
        # version insert. Failure rolls that transaction back before restoring
        # foreign-key enforcement; retry resumes from the last committed version.
        self._conn.commit()
        self._conn.execute("PRAGMA foreign_keys = OFF")
        try:
            context: MigrationContext | None = None
            for version in range(current + 1, LATEST_VERSION + 1):
                step = MIGRATIONS[version]
                if callable(step):
                    # Python steps get the migration context (built once,
                    # lazily; string-only runs never read the config).
                    if context is None:
                        context = MigrationContext(legacy=_db._load_legacy_toml())
                    step(self._conn, context)
                else:
                    for stmt in step.split(";"):
                        stmt = stmt.strip()
                        if stmt:
                            self._conn.execute(stmt)
                has_violation = self._conn.execute("PRAGMA foreign_key_check").fetchone() is not None
                if has_violation:
                    from agentworks.errors import StateError

                    raise StateError(
                        f"state database has foreign key violations after migration {version}",
                        entity_kind="database",
                        hint="Restore a backup or repair the inconsistent relationships before retrying.",
                    )
                self._conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
                self._conn.commit()
        except BaseException:
            self._conn.rollback()
            raise
        finally:
            self._conn.execute("PRAGMA foreign_keys = ON")

    # -- VMs ---------------------------------------------------------------

    def insert_vm(
        self,
        name: str,
        site: str,
        hostname: str,
        template: str | None = None,
        admin_template: str | None = None,
        cpus: int | None = None,
        memory_gib: int | None = None,
        disk_gib: int | None = None,
        swap_gib: int | None = None,
        admin_username: str = "agentworks",
        *,
        vm_uuid: str | None = None,
        desired_runtime_state: DesiredRuntimeState = DesiredRuntimeState.RUNNING,
    ) -> VMRow:
        vm_uuid = str(uuid4()) if vm_uuid is None else _canonical_vm_identity(vm_uuid)
        target = _runtime_state(desired_runtime_state, "vm")
        self._conn.execute(
            "INSERT INTO vms "
            "(name, site, hostname, template, admin_template, cpus, "
            "memory_gib, disk_gib, swap_gib, admin_username, vm_uuid, desired_runtime_state) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                site,
                hostname,
                template,
                admin_template,
                cpus,
                memory_gib,
                disk_gib,
                swap_gib,
                admin_username,
                vm_uuid,
                target,
            ),
        )
        self._commit_unless_in_tx()
        result = self.get_vm(name)
        assert result is not None
        return result

    def get_vm(self, name: str) -> VMRow | None:
        row = self._conn.execute("SELECT * FROM vms WHERE name = ?", (name,)).fetchone()
        return _to_vm(row) if row else None

    def list_vms(self) -> list[VMRow]:
        rows = self._conn.execute("SELECT * FROM vms ORDER BY name").fetchall()
        return [_to_vm(r) for r in rows]

    def update_vm_provisioning_status(self, name: str, status: ProvisioningStatus) -> None:
        self._conn.execute("UPDATE vms SET provisioning_status = ? WHERE name = ?", (status.value, name))
        self._commit_unless_in_tx()

    def update_vm_init_status(self, name: str, status: InitStatus) -> None:
        self._conn.execute("UPDATE vms SET init_status = ? WHERE name = ?", (status.value, name))
        self._commit_unless_in_tx()

    def update_vm_admin_template(self, name: str, admin_template: str) -> None:
        """Re-point the VM's stored admin template (``--admin-template`` on ``vm reinit``)."""
        self._conn.execute("UPDATE vms SET admin_template = ? WHERE name = ?", (admin_template, name))
        self._commit_unless_in_tx()

    def update_vm_tailscale(self, name: str, tailscale_host: str) -> None:
        self._conn.execute("UPDATE vms SET tailscale_host = ? WHERE name = ?", (tailscale_host, name))
        self._commit_unless_in_tx()

    def update_vm_debian_release(
        self,
        name: str,
        release: DebianRelease,
    ) -> None:
        """Atomically replace one VM's proved Debian release observation."""
        self._conn.execute(
            "UPDATE vms SET debian_release = ?, "
            "debian_release_observed_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
            "WHERE name = ?",
            (release.value, name),
        )
        self._commit_unless_in_tx()

    def clear_vm_tailscale(self, name: str) -> None:
        self._conn.execute("UPDATE vms SET tailscale_host = NULL WHERE name = ?", (name,))
        self._commit_unless_in_tx()

    def update_vm_platform_metadata(self, name: str, metadata: dict[str, str]) -> None:
        """Replace the VM's platform_metadata wholesale (the owning
        platform returns the complete dict from ``create()``)."""
        self._conn.execute(
            "UPDATE vms SET platform_metadata = ? WHERE name = ?",
            (json.dumps(metadata), name),
        )
        self._commit_unless_in_tx()

    def set_vm_desired_runtime_state(self, name: str, state: DesiredRuntimeState, *, expected_vm_uuid: str) -> None:
        """Write intent only for the retained VM identity."""
        target = _runtime_state(state, "vm")
        identity = _canonical_vm_identity(expected_vm_uuid)
        result = self._conn.execute(
            "UPDATE vms SET desired_runtime_state = ? WHERE name = ? AND vm_uuid = ?",
            (target, name, identity),
        )
        self._require_target_match(result, "vm", name)

    def set_session_desired_runtime_state(
        self, name: str, state: DesiredRuntimeState, *, expected_session_uuid: str
    ) -> None:
        """Write intent only for the retained session, preserving runtime evidence."""
        target = _runtime_state(state, "session")
        try:
            identity = _canonical_session_identity(expected_session_uuid)
        except ValueError:
            from agentworks.errors import StateError

            raise StateError("session identity is malformed", entity_kind="session") from None
        result = self._conn.execute(
            "UPDATE sessions SET updated_at = CASE WHEN desired_runtime_state IS ? THEN updated_at "
            "ELSE strftime('%Y-%m-%dT%H:%M:%SZ', 'now') END, desired_runtime_state = ? "
            "WHERE name = ? AND session_uuid = ?",
            (target, target, name, identity),
        )
        self._require_target_match(result, "session", name)

    def set_console_desired_runtime_state(self, name: str, state: DesiredRuntimeState) -> None:
        """Write a console selected by the manager under the console's lock."""
        target = _runtime_state(state, "console")
        result = self._conn.execute(
            "UPDATE consoles SET updated_at = CASE WHEN desired_runtime_state IS ? THEN updated_at "
            "ELSE strftime('%Y-%m-%dT%H:%M:%SZ', 'now') END, desired_runtime_state = ? WHERE name = ?",
            (target, target, name),
        )
        self._require_target_match(result, "console", name)

    def _require_target_match(self, result: sqlite3.Cursor, kind: str, name: str) -> None:
        if result.rowcount != 1:
            if self._tx_depth == 0:
                self._conn.rollback()
            from agentworks.errors import StateError

            raise StateError("selected resource no longer exists or was replaced", entity_kind=kind, entity_name=name)
        self._commit_unless_in_tx()

    def update_vm_last_seen(self, name: str) -> None:
        self._conn.execute(
            "UPDATE vms SET last_seen_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE name = ?",
            (name,),
        )
        self._commit_unless_in_tx()

    def record_vm_started(self, name: str) -> None:
        """Record a successful provider create or start."""
        result = self._conn.execute(
            "UPDATE vms SET last_started_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE name = ?",
            (name,),
        )
        if result.rowcount != 1:
            if self._tx_depth == 0:
                self._conn.rollback()
            from agentworks.errors import StateError

            raise StateError(f"VM '{name}' no longer exists", entity_kind="vm", entity_name=name)
        self._commit_unless_in_tx()

    def clear_vm_start_observation(self, name: str) -> None:
        """Forget a VM start time after an inconclusive pre-start observation."""
        result = self._conn.execute(
            "UPDATE vms SET last_started_at = NULL WHERE name = ?",
            (name,),
        )
        if result.rowcount != 1:
            if self._tx_depth == 0:
                self._conn.rollback()
            from agentworks.errors import StateError

            raise StateError(f"VM '{name}' no longer exists", entity_kind="vm", entity_name=name)
        self._commit_unless_in_tx()

    def delete_vm(self, name: str) -> None:
        with self.transaction():
            workspace_names = tuple(
                row[0]
                for row in self._conn.execute("SELECT name FROM workspaces WHERE vm_name = ?", (name,)).fetchall()
            )
            session_names = tuple(
                row[0]
                for row in self._conn.execute(
                    "SELECT name FROM sessions WHERE workspace_name IN (SELECT name FROM workspaces WHERE vm_name = ?)",
                    (name,),
                ).fetchall()
            )
            agent_names = tuple(
                row[0] for row in self._conn.execute("SELECT name FROM agents WHERE vm_name = ?", (name,)).fetchall()
            )
            self.instance_state._delete_instance_records_for_names("session", session_names)
            self.instance_state._delete_instance_records_for_names("agent", agent_names)
            self.instance_state._delete_instance_records_for_names("workspace", workspace_names)
            self.instance_state._delete_instance_records_for_names("vm", (name,))
            # console_sessions cascade via FK when consoles are deleted
            self._conn.execute("DELETE FROM consoles WHERE vm_name = ?", (name,))
            self._conn.execute(
                "DELETE FROM sessions WHERE workspace_name IN (SELECT name FROM workspaces WHERE vm_name = ?)",
                (name,),
            )
            # Agents are VM-scoped; grants cascade via FK
            self._conn.execute("DELETE FROM agents WHERE vm_name = ?", (name,))
            self._conn.execute(
                "DELETE FROM agent_workspace_grants WHERE workspace_name IN "
                "(SELECT name FROM workspaces WHERE vm_name = ?)",
                (name,),
            )
            self._conn.execute("DELETE FROM workspaces WHERE vm_name = ?", (name,))
            self._conn.execute("DELETE FROM vm_events WHERE vm_name = ?", (name,))
            self._conn.execute("DELETE FROM vms WHERE name = ?", (name,))

    # -- Settings ------------------------------------------------------------

    def get_setting(self, key: str) -> str | None:
        """Install-level state (per ADR 0016 config-side state, not a
        resource). ``None`` means the key was never written; an empty
        string is a written-but-empty value (e.g. the declined system
        slug), so callers can distinguish never-asked from declined.
        """
        row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_setting(self, key: str, value: str) -> None:
        """Write (or overwrite) one install-level settings row."""
        self._conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self._commit_unless_in_tx()

    # -- Workspaces --------------------------------------------------------

    def insert_workspace(
        self,
        name: str,
        workspace_path: str,
        vm_name: str,
        linux_group: str,
        template: str | None = None,
    ) -> WorkspaceRow:
        self._conn.execute(
            "INSERT INTO workspaces (name, vm_name, template, workspace_path, linux_group) VALUES (?, ?, ?, ?, ?)",
            (name, vm_name, template, workspace_path, linux_group),
        )
        self._commit_unless_in_tx()
        result = self.get_workspace(name)
        assert result is not None
        return result

    def get_workspace(self, name: str) -> WorkspaceRow | None:
        row = self._conn.execute("SELECT * FROM workspaces WHERE name = ?", (name,)).fetchone()
        return _to_workspace(row) if row else None

    def list_workspaces(self, *, vm_name: str | list[str] | None = None) -> list[WorkspaceRow]:
        """List workspaces, optionally filtered by VM. `vm_name` accepts a
        single string or a list of strings; list values are OR-ed together."""
        clause, params = _eq_or_in("vm_name", vm_name)
        sql = "SELECT * FROM workspaces"
        if clause:
            sql += " WHERE " + clause
        sql += " ORDER BY name"
        rows = self._conn.execute(sql, params).fetchall()
        return [_to_workspace(r) for r in rows]

    def update_workspace_path(self, name: str, workspace_path: str) -> None:
        self._conn.execute(
            "UPDATE workspaces SET workspace_path = ? WHERE name = ?",
            (workspace_path, name),
        )
        self._commit_unless_in_tx()

    def delete_workspace(self, name: str) -> None:
        with self.transaction():
            session_names = tuple(
                row[0]
                for row in self._conn.execute("SELECT name FROM sessions WHERE workspace_name = ?", (name,)).fetchall()
            )
            self.instance_state._delete_instance_records_for_names("session", session_names)
            self.instance_state._delete_instance_records_for_names("workspace", (name,))
            self._conn.execute("DELETE FROM sessions WHERE workspace_name = ?", (name,))
            # Grants cascade via FK; agents are VM-scoped so not deleted with workspaces
            self._conn.execute("DELETE FROM agent_workspace_grants WHERE workspace_name = ?", (name,))
            self._conn.execute("DELETE FROM workspaces WHERE name = ?", (name,))

    def count_workspaces_on_vm(self, vm_name: str) -> int:
        row = self._conn.execute("SELECT COUNT(*) FROM workspaces WHERE vm_name = ?", (vm_name,)).fetchone()
        return int(row[0])

    def count_agents_on_vm(self, vm_name: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM agents WHERE vm_name = ?",
            (vm_name,),
        ).fetchone()
        return int(row[0])

    def count_sessions_on_vm(self, vm_name: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE workspace_name IN (SELECT name FROM workspaces WHERE vm_name = ?)",
            (vm_name,),
        ).fetchone()
        return int(row[0])

    # -- Agents ------------------------------------------------------------

    def insert_agent(
        self,
        name: str,
        vm_name: str,
        linux_user: str,
        template: str | None = None,
        grant_all: bool = False,
    ) -> AgentRow:
        self._conn.execute(
            "INSERT INTO agents (name, vm_name, linux_user, template, grant_all) VALUES (?, ?, ?, ?, ?)",
            (name, vm_name, linux_user, template, int(grant_all)),
        )
        self._commit_unless_in_tx()
        result = self.get_agent(name)
        assert result is not None
        return result

    def get_agent(self, name: str) -> AgentRow | None:
        row = self._conn.execute(
            "SELECT * FROM agents WHERE name = ?",
            (name,),
        ).fetchone()
        return _to_agent(row) if row else None

    def list_agents(self, *, vm_name: str | list[str] | None = None) -> list[AgentRow]:
        """List agents, optionally filtered by VM. `vm_name` accepts a
        single string or a list of strings; list values are OR-ed together."""
        clause, params = _eq_or_in("vm_name", vm_name)
        sql = "SELECT * FROM agents"
        if clause:
            sql += " WHERE " + clause
        sql += " ORDER BY vm_name, name"
        rows = self._conn.execute(sql, params).fetchall()
        return [_to_agent(r) for r in rows]

    def delete_agent(self, name: str) -> None:
        with self.transaction():
            self.instance_state._delete_instance_records_for_names("agent", (name,))
            # Grants cascade via FK
            self._conn.execute("DELETE FROM agents WHERE name = ?", (name,))

    def update_agent_template(self, name: str, template: str) -> None:
        """Re-point the agent's stored template (used by
        ``--update-template`` on ``agent reinit``). The caller fetches the
        row first, so the WHERE match is guaranteed."""
        self._conn.execute(
            "UPDATE agents SET template = ? WHERE name = ?",
            (template, name),
        )
        self._commit_unless_in_tx()

    def list_agents_on_vm_with_grant_all(self, vm_name: str) -> list[AgentRow]:
        """List agents on a VM that have grant_all enabled."""
        rows = self._conn.execute(
            "SELECT * FROM agents WHERE vm_name = ? AND grant_all = 1 ORDER BY name",
            (vm_name,),
        ).fetchall()
        return [_to_agent(r) for r in rows]

    # -- Agent workspace grants ------------------------------------------------

    def insert_agent_grant(
        self,
        agent_name: str,
        workspace_name: str,
        grant_type: str,
        session_name: str | None = None,
    ) -> int | None:
        """Insert one grant row, returning its row id, or ``None`` when ``INSERT OR IGNORE`` ignored it.

        The table has no uniqueness constraint yet (#1000), so today nothing
        is ignored and a relationship another command already recorded gains
        a second row; a caller that undoes its own explicit insert deletes it
        by this id (:meth:`delete_explicit_agent_grant_row`), never by the
        relationship alone, which would take the other row too.
        """
        cursor = self._conn.execute(
            "INSERT OR IGNORE INTO agent_workspace_grants "
            "(agent_name, workspace_name, grant_type, session_name) "
            "VALUES (?, ?, ?, ?)",
            (agent_name, workspace_name, grant_type, session_name),
        )
        self._commit_unless_in_tx()
        return cursor.lastrowid if cursor.rowcount == 1 else None

    def delete_explicit_agent_grant_row(self, row_id: int, agent_name: str, workspace_name: str) -> None:
        """Delete row ``row_id`` only while it is still ``agent_name``'s explicit grant on ``workspace_name``.

        SQLite reuses the row id of a deleted row (the table has no
        ``AUTOINCREMENT`` key), so once the inserted row has gone, by an agent
        or workspace delete's cascade, its id can name another grant; the
        relationship check keeps that one.
        """
        self._conn.execute(
            "DELETE FROM agent_workspace_grants WHERE rowid = ? AND agent_name = ? AND workspace_name = ? "
            "AND grant_type = 'explicit' AND session_name IS NULL",
            (row_id, agent_name, workspace_name),
        )
        self._commit_unless_in_tx()

    def delete_agent_grant(
        self,
        agent_name: str,
        workspace_name: str,
        grant_type: str,
        session_name: str | None = None,
    ) -> None:
        if session_name is not None:
            self._conn.execute(
                "DELETE FROM agent_workspace_grants "
                "WHERE agent_name = ? AND workspace_name = ? AND grant_type = ? AND session_name = ?",
                (agent_name, workspace_name, grant_type, session_name),
            )
        else:
            self._conn.execute(
                "DELETE FROM agent_workspace_grants "
                "WHERE agent_name = ? AND workspace_name = ? AND grant_type = ? AND session_name IS NULL",
                (agent_name, workspace_name, grant_type),
            )
        self._commit_unless_in_tx()

    def has_any_grant(self, agent_name: str, workspace_name: str) -> bool:
        """Check if an agent has any grant (explicit or implicit) for a workspace."""
        row = self._conn.execute(
            "SELECT COUNT(*) FROM agent_workspace_grants WHERE agent_name = ? AND workspace_name = ?",
            (agent_name, workspace_name),
        ).fetchone()
        return int(row[0]) > 0

    def list_agent_grants(self, agent_name: str) -> list[AgentGrantRow]:
        rows = self._conn.execute(
            "SELECT * FROM agent_workspace_grants WHERE agent_name = ? ORDER BY workspace_name",
            (agent_name,),
        ).fetchall()
        return [_to_agent_grant(r) for r in rows]

    def list_granted_workspaces(self, agent_name: str) -> list[str]:
        """List distinct workspace names the agent has access to."""
        rows = self._conn.execute(
            "SELECT DISTINCT workspace_name FROM agent_workspace_grants WHERE agent_name = ? ORDER BY workspace_name",
            (agent_name,),
        ).fetchall()
        return [row[0] for row in rows]

    def list_granted_workspaces_with_types(self, agent_name: str) -> list[tuple[str, bool, bool]]:
        """List workspaces with grant type info: (name, has_explicit, has_implicit)."""
        rows = self._conn.execute(
            "SELECT workspace_name, grant_type FROM agent_workspace_grants "
            "WHERE agent_name = ? ORDER BY workspace_name",
            (agent_name,),
        ).fetchall()
        # Aggregate by workspace
        ws_map: dict[str, tuple[bool, bool]] = {}
        for row in rows:
            ws = row[0]
            gt = row[1]
            has_explicit, has_implicit = ws_map.get(ws, (False, False))
            if gt == "explicit":
                has_explicit = True
            else:
                has_implicit = True
            ws_map[ws] = (has_explicit, has_implicit)
        return [(ws, e, i) for ws, (e, i) in sorted(ws_map.items())]

    def list_workspace_explicit_granters(self, workspace_name: str) -> list[str]:
        """Agent names holding an explicit grant on this workspace, excluding
        grant-all agents, sorted.

        Grant-all agents are excluded BY THEIR FLAG, not per row: enabling
        grant_all materializes an explicit grant row for every workspace
        (see agents/grants.py), so those rows are blanket policy rather than
        per-workspace operator intent and are indistinguishable from a
        deliberate single-workspace grant at the row level. Filtering on the
        agent's grant_all flag is the only faithful way to tell the two apart.
        Implicit (session-tied) rows never appear here.

        Backs :func:`workspaces.manager.workspace_external_explicit_granters`,
        the guard the session-delete cleanup (issue #266) and the #268 prune
        command use to avoid silently revoking a standing grant via the
        workspace FK cascade.
        """
        rows = self._conn.execute(
            "SELECT DISTINCT g.agent_name FROM agent_workspace_grants g "
            "JOIN agents a ON a.name = g.agent_name "
            "WHERE g.workspace_name = ? AND g.grant_type = 'explicit' AND a.grant_all = 0 "
            "ORDER BY g.agent_name",
            (workspace_name,),
        ).fetchall()
        return [row[0] for row in rows]

    def count_agent_grants(self, agent_name: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(DISTINCT workspace_name) FROM agent_workspace_grants WHERE agent_name = ?",
            (agent_name,),
        ).fetchone()
        return int(row[0])

    def update_agent_grant_all(self, name: str, grant_all: bool) -> None:
        self._conn.execute(
            "UPDATE agents SET grant_all = ? WHERE name = ?",
            (int(grant_all), name),
        )
        self._commit_unless_in_tx()

    # -- Sessions ----------------------------------------------------------

    def insert_session(
        self,
        name: str,
        workspace_name: str,
        template: str,
        mode: SessionMode,
        agent_name: str | None = None,
        created_workspace: bool = False,
        created_agent: bool = False,
        socket_path: str | None = None,
        harness_integration_state: dict[str, object] | None = None,
        *,
        session_uuid: str | None = None,
        run_id: str | None = None,
        desired_runtime_state: DesiredRuntimeState = DesiredRuntimeState.RUNNING,
    ) -> SessionRow:
        target = _runtime_state(desired_runtime_state, "session")
        session_uuid = str(uuid4()) if session_uuid is None else _canonical_session_identity(session_uuid)
        run_id = None if run_id is None else _canonical_session_identity(run_id)
        self._conn.execute(
            "INSERT INTO sessions "
            "(name, workspace_name, template, mode, agent_name, created_workspace, "
            "created_agent, socket_path, harness_integration_state, session_uuid, run_id, desired_runtime_state)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                workspace_name,
                template,
                mode.value,
                agent_name,
                int(created_workspace),
                int(created_agent),
                socket_path,
                json.dumps(harness_integration_state or {}),
                session_uuid,
                run_id,
                target,
            ),
        )
        self._commit_unless_in_tx()
        result = self.get_session(name)
        assert result is not None
        return result

    def set_session_run_id(self, name: str, run_id: str) -> None:
        """Record a prospective managed launch without asserting runtime success."""
        run_id = _canonical_session_identity(run_id)
        result = self._conn.execute("UPDATE sessions SET run_id = ? WHERE name = ?", (run_id, name))
        if result.rowcount != 1:
            if self._tx_depth == 0:
                self._conn.rollback()
            from agentworks.errors import StateError

            raise StateError(f"session '{name}' no longer exists", entity_kind="session", entity_name=name)
        self._commit_unless_in_tx()

    def get_session(self, name: str) -> SessionRow | None:
        row = self._conn.execute(
            "SELECT * FROM sessions WHERE name = ?",
            (name,),
        ).fetchone()
        return _to_session(row) if row else None

    def count_sessions(self) -> int:
        """Count stored sessions without decoding their opaque state."""
        row = self._conn.execute("SELECT COUNT(*) FROM sessions").fetchone()
        return int(row[0])

    def list_sessions(
        self,
        *,
        workspace_name: str | list[str] | None = None,
        vm_name: str | list[str] | None = None,
        agent_name: str | list[str] | None = None,
        console_name: str | list[str] | None = None,
        admin_only: bool = False,
    ) -> list[SessionRow]:
        """List sessions, optionally filtered by workspace, VM, agent, console, or mode.

        Each name filter accepts a single string or a list of strings; list
        values are OR-ed together within a filter, and filters AND together
        across the call. `vm_name` filters via the session's workspace
        (sessions on workspaces that live on the given VM). `agent_name`
        matches the session's `agent_name` column directly; admin-mode
        sessions (NULL agent_name) are excluded when this filter is set.
        `console_name` matches sessions through their named-console membership.
        `admin_only` restricts to admin-mode sessions (agent_name IS NULL);
        it is the inverse of `agent_name` and the two should not be passed
        together (the CLI layer enforces the mutex; this layer accepts the
        combination but will simply return no rows since the predicates are
        contradictory).
        """
        clauses: list[str] = []
        params: list[object] = []
        ws_clause, ws_params = _eq_or_in("s.workspace_name", workspace_name)
        if ws_clause:
            clauses.append(ws_clause)
            params.extend(ws_params)
        vm_inner_clause, vm_params = _eq_or_in("vm_name", vm_name)
        if vm_inner_clause:
            clauses.append(f"s.workspace_name IN (SELECT name FROM workspaces WHERE {vm_inner_clause})")
            params.extend(vm_params)
        ag_clause, ag_params = _eq_or_in("s.agent_name", agent_name)
        if ag_clause:
            clauses.append(ag_clause)
            params.extend(ag_params)
        console_clause, console_params = _eq_or_in("cs.console_name", console_name)
        if console_clause:
            # Correlated EXISTS keeps one result row when a session belongs to
            # multiple selected consoles, avoiding duplicate batch operands.
            clauses.append(
                f"EXISTS (SELECT 1 FROM console_sessions cs WHERE cs.session_name = s.name AND {console_clause})"
            )
            params.extend(console_params)
        if admin_only:
            clauses.append("s.agent_name IS NULL")

        sql = "SELECT s.* FROM sessions s"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY s.workspace_name, s.name"
        rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [_to_session(r) for r in rows]

    def update_session_runtime(
        self,
        name: str,
        *,
        socket_path: str | None,
        pid: int | None,
        boot_id: str | None,
        tmux_server_start_ticks: int | None,
    ) -> None:
        """Persist a runtime fingerprint or the boot of an uncertain launch."""
        _validate_session_runtime_fields(pid=pid, boot_id=boot_id, tmux_server_start_ticks=tmux_server_start_ticks)
        self._conn.execute(
            "UPDATE sessions SET socket_path = ?, pid = ?, boot_id = ?, "
            "tmux_server_start_ticks = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
            "WHERE name = ?",
            (socket_path, pid, boot_id, tmux_server_start_ticks, name),
        )
        self._commit_unless_in_tx()

    def _update_session_runtime_if_unchanged(
        self,
        expected: SessionRuntimeSnapshot,
        *,
        socket_path: str | None,
        pid: int | None,
        boot_id: str | None,
        tmux_server_start_ticks: int | None,
    ) -> bool:
        """Replace runtime fields only while all original persisted identity fields match."""
        result = self._conn.execute(
            "UPDATE sessions SET socket_path = ?, pid = ?, boot_id = ?, tmux_server_start_ticks = ?, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
            "WHERE name = ? AND session_uuid = ? AND run_id IS ? AND socket_path IS ? "
            "AND pid IS ? AND boot_id IS ? AND tmux_server_start_ticks IS ?",
            (
                socket_path,
                pid,
                boot_id,
                tmux_server_start_ticks,
                expected.name,
                expected.session_uuid,
                expected.run_id,
                expected.socket_path,
                expected.pid,
                expected.boot_id,
                expected.tmux_server_start_ticks,
            ),
        )
        self._commit_unless_in_tx()
        return result.rowcount == 1

    def compare_and_set_session_runtime_repair(
        self,
        expected: SessionRuntimeSnapshot,
        *,
        socket_path: str | None,
        pid: int | None,
        boot_id: str | None,
        tmux_server_start_ticks: int | None,
    ) -> None:
        """Record a validated repair only while its original persisted snapshot matches."""
        _validate_session_runtime_fields(pid=pid, boot_id=boot_id, tmux_server_start_ticks=tmux_server_start_ticks)
        if not self._update_session_runtime_if_unchanged(
            expected,
            socket_path=socket_path,
            pid=pid,
            boot_id=boot_id,
            tmux_server_start_ticks=tmux_server_start_ticks,
        ):
            from agentworks.errors import StateConflictError

            raise StateConflictError(
                f"session '{expected.name}' identity changed before its runtime could be repaired",
                entity_kind="session",
                entity_name=expected.name,
                hint="Inspect the current session runtime before retrying.",
            )

    def complete_session_runtime_identity(
        self,
        expected: SessionRuntimeSnapshot,
        *,
        boot_id: str,
        tmux_server_start_ticks: int,
    ) -> None:
        """Persist observed identity only while its original runtime snapshot still holds."""
        if not self._update_session_runtime_if_unchanged(
            expected,
            socket_path=expected.socket_path,
            pid=expected.pid,
            boot_id=boot_id,
            tmux_server_start_ticks=tmux_server_start_ticks,
        ):
            from agentworks.errors import StateError

            raise StateError(
                f"session '{expected.name}' identity changed before its runtime could be completed",
                entity_kind="session",
                entity_name=expected.name,
                hint="Inspect the current session runtime before retrying.",
            )

    def compare_and_set_session_stopped(
        self,
        expected: SessionRuntimeSnapshot,
    ) -> None:
        """Clear one runtime only when its original persisted identity matches.

        Durable session, managed-run, and runtime identities are a
        cross-process boundary. A zero-row update is accepted only when an
        interrupted prior attempt already committed the exact desired stopped
        state for all three; every other mismatch stays untouched and fails
        closed.
        """
        if self._update_session_runtime_if_unchanged(
            expected,
            socket_path=expected.socket_path,
            pid=_db.PID_STOPPED,
            boot_id=None,
            tmux_server_start_ticks=None,
        ):
            return

        session = self.get_session(expected.name)
        if (
            session is not None
            and session.session_uuid == expected.session_uuid
            and session.run_id == expected.run_id
            and session.socket_path == expected.socket_path
            and session.pid == _db.PID_STOPPED
            and session.boot_id is None
            and session.tmux_server_start_ticks is None
        ):
            return

        from agentworks.errors import StateError

        raise StateError(
            f"session '{expected.name}' runtime identity changed before stopped state could be persisted",
            entity_kind="session",
            entity_name=expected.name,
            hint="Inspect the current session runtime before retrying.",
        )

    def record_session_started(self, name: str) -> None:
        """Record a successful managed tmux creation."""
        result = self._conn.execute(
            "UPDATE sessions SET last_started_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE name = ?",
            (name,),
        )
        if result.rowcount != 1:
            if self._tx_depth == 0:
                self._conn.rollback()
            from agentworks.errors import StateError

            raise StateError(f"session '{name}' no longer exists", entity_kind="session", entity_name=name)
        self._commit_unless_in_tx()

    def update_session_harness_integration_state(self, name: str, harness_integration_state: dict[str, object]) -> None:
        """Persist the harness integration's per-session state blob.

        The blob is owned by the harness integration and opaque to the core.
        Persistence happens after the harness integration op. Usually this is
        a no-op on restart (the value was minted and stored on create), but a
        session predating the ``harness_integration_state`` column (backfilled to
        ``{}``) mints and stores here on its first restart."""
        self._conn.execute(
            "UPDATE sessions SET harness_integration_state = ?, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE name = ?",
            (json.dumps(harness_integration_state), name),
        )
        self._commit_unless_in_tx()

    def delete_session(self, name: str) -> None:
        with self.transaction():
            self.instance_state._delete_instance_records_for_names("session", (name,))
            self._conn.execute(
                "DELETE FROM sessions WHERE name = ?",
                (name,),
            )

    def delete_sessions_for_workspace(self, workspace_name: str) -> list[SessionRow]:
        """Delete all sessions for a workspace, returning the deleted sessions."""
        with self.transaction():
            sessions = self.list_sessions(workspace_name=workspace_name)
            self.instance_state._delete_instance_records_for_names(
                "session",
                tuple(session.name for session in sessions),
            )
            self._conn.execute(
                "DELETE FROM sessions WHERE workspace_name = ?",
                (workspace_name,),
            )
        return sessions

    # -- Consoles ----------------------------------------------------------

    def insert_console(
        self,
        name: str,
        vm_name: str,
        admin_shell: bool = False,
        *,
        desired_runtime_state: DesiredRuntimeState = DesiredRuntimeState.RUNNING,
    ) -> ConsoleRow:
        target = _runtime_state(desired_runtime_state, "console")
        self._conn.execute(
            "INSERT INTO consoles (name, vm_name, admin_shell, desired_runtime_state) VALUES (?, ?, ?, ?)",
            (name, vm_name, int(admin_shell), target),
        )
        self._commit_unless_in_tx()
        result = self.get_console(name)
        assert result is not None
        return result

    def get_console(self, name: str) -> ConsoleRow | None:
        row = self._conn.execute("SELECT * FROM consoles WHERE name = ?", (name,)).fetchone()
        return _to_console(row) if row else None

    def list_consoles(self, *, vm_name: str | list[str] | None = None) -> list[ConsoleRow]:
        """List consoles, optionally filtered by VM. `vm_name` accepts a
        single string or a list of strings; list values are OR-ed together."""
        clause, params = _eq_or_in("vm_name", vm_name)
        sql = "SELECT * FROM consoles"
        if clause:
            sql += " WHERE " + clause
        sql += " ORDER BY name"
        rows = self._conn.execute(sql, params).fetchall()
        return [_to_console(r) for r in rows]

    def list_consoles_with_counts(
        self,
        *,
        vm_name: str | list[str] | None = None,
        workspace_name: str | list[str] | None = None,
        agent_name: str | list[str] | None = None,
    ) -> list[tuple[ConsoleRow, int]]:
        """Return consoles paired with session counts, one query, ORDER BY name.

        Each filter accepts a single string or a list; list values OR within
        a filter and filters AND across the call. `workspace_name` and
        `agent_name` filter on the console's session membership: a console
        is returned if it has at least one member session that matches every
        session-level filter that was supplied. When both filters are passed
        together, BOTH predicates must hold on the SAME session (not on
        different sessions in the same console) -- this matches how
        `list_sessions` composes filters and avoids surprising results where
        a console matches because one session is in workspace X and a
        completely unrelated session is run by agent Y.

        The session count returned is the console's TOTAL membership, not the
        count of matching sessions, so the displayed count always reflects the
        full console.
        """
        sql = (
            "SELECT c.*, COUNT(cs.session_name) AS session_count "
            "FROM consoles c "
            "LEFT JOIN console_sessions cs ON cs.console_name = c.name "
        )
        clauses: list[str] = []
        params: list[object] = []
        vm_clause, vm_params = _eq_or_in("c.vm_name", vm_name)
        if vm_clause:
            clauses.append(vm_clause)
            params.extend(vm_params)
        # Session-level filters share a single correlated EXISTS so a console
        # only matches when one of its sessions satisfies all of them at once.
        session_predicates: list[str] = []
        ws_clause, ws_params = _eq_or_in("s.workspace_name", workspace_name)
        if ws_clause:
            session_predicates.append(ws_clause)
            params.extend(ws_params)
        ag_clause, ag_params = _eq_or_in("s.agent_name", agent_name)
        if ag_clause:
            session_predicates.append(ag_clause)
            params.extend(ag_params)
        if session_predicates:
            clauses.append(
                "EXISTS (SELECT 1 FROM console_sessions cs2 "
                "JOIN sessions s ON s.name = cs2.session_name "
                "WHERE cs2.console_name = c.name AND " + " AND ".join(session_predicates) + ")"
            )
        if clauses:
            sql += "WHERE " + " AND ".join(clauses) + " "
        sql += "GROUP BY c.name ORDER BY c.name"
        rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [(_to_console(r), int(r["session_count"])) for r in rows]

    def delete_console(self, name: str) -> None:
        # console_sessions cascade via FK
        self._conn.execute("DELETE FROM consoles WHERE name = ?", (name,))
        self._commit_unless_in_tx()

    def add_console_session(
        self,
        console_name: str,
        session_name: str,
        shells: list[ShellEntry],
    ) -> ConsoleSessionRow:
        """Add a session to a console at position max(existing) + 1.

        Position assignment is atomic (single statement). Raises
        sqlite3.IntegrityError if (console_name, session_name) already exists
        or two concurrent inserts collide on position.
        """
        self._conn.execute(
            "INSERT INTO console_sessions (console_name, session_name, position, shells) "
            "VALUES (?, ?, "
            "COALESCE((SELECT MAX(position) FROM console_sessions WHERE console_name = ?), -1) + 1, "
            "?)",
            (console_name, session_name, console_name, json.dumps(shells)),
        )
        self._touch_console(console_name)
        self._commit_unless_in_tx()
        result = self.get_console_session(console_name, session_name)
        assert result is not None
        return result

    def remove_console_session(self, console_name: str, session_name: str) -> None:
        self._conn.execute(
            "DELETE FROM console_sessions WHERE console_name = ? AND session_name = ?",
            (console_name, session_name),
        )
        self._touch_console(console_name)
        self._commit_unless_in_tx()

    def get_console_session(self, console_name: str, session_name: str) -> ConsoleSessionRow | None:
        row = self._conn.execute(
            "SELECT * FROM console_sessions WHERE console_name = ? AND session_name = ?",
            (console_name, session_name),
        ).fetchone()
        return _to_console_session(row) if row else None

    def list_console_sessions(self, console_name: str) -> list[ConsoleSessionRow]:
        """Return console members ordered by position ascending."""
        rows = self._conn.execute(
            "SELECT * FROM console_sessions WHERE console_name = ? ORDER BY position",
            (console_name,),
        ).fetchall()
        return [_to_console_session(r) for r in rows]

    def reorder_console_sessions(self, console_name: str, ordered_session_names: list[str]) -> None:
        """Rewrite ``console_sessions.position`` to match *ordered_session_names*.

        The list must contain every current member exactly once -- this is a
        full reordering primitive, not a partial-bump helper. The manager
        layer is responsible for computing the desired full ordering before
        calling this (so the same primitive can serve future operations like
        "move to back" or "swap two").

        Implemented in two passes inside a transaction: first all positions
        get bumped to negative offsets to escape the UNIQUE(console_name,
        position) constraint during the rewrite, then each member's final
        positive position is written. The transaction guarantees the table
        never settles in a state that violates the unique constraint visible
        outside the transaction.
        """
        with self.transaction():
            current = self.list_console_sessions(console_name)
            current_names = {m.session_name for m in current}
            desired_names = set(ordered_session_names)
            if current_names != desired_names or len(ordered_session_names) != len(current):
                # Caller bug: positions can't be assigned if the membership set
                # doesn't match. Manager layer must guarantee this contract.
                raise ValueError(
                    f"reorder_console_sessions for '{console_name}' requires the "
                    f"full member list: given {sorted(desired_names)} does not "
                    f"match current members {sorted(current_names)}"
                )
            # Phase 1: park every row at -(old_position + 1) so no UNIQUE
            # collision can fire when phase 2 writes the new positions.
            self._conn.execute(
                "UPDATE console_sessions SET position = -(position + 1) WHERE console_name = ?",
                (console_name,),
            )
            # Phase 2: assign final positions in the desired order.
            for new_pos, name in enumerate(ordered_session_names):
                self._conn.execute(
                    "UPDATE console_sessions SET position = ? WHERE console_name = ? AND session_name = ?",
                    (new_pos, console_name, name),
                )
            self._touch_console(console_name)

    def list_consoles_for_session(self, session_name: str) -> list[ConsoleRow]:
        """Return consoles that currently list *session_name* as a member.

        Must be called before deleting the session row; the FK cascade on
        console_sessions makes this query return nothing after the fact.
        """
        rows = self._conn.execute(
            "SELECT c.* FROM consoles c "
            "JOIN console_sessions cs ON cs.console_name = c.name "
            "WHERE cs.session_name = ? "
            "ORDER BY c.name",
            (session_name,),
        ).fetchall()
        return [_to_console(r) for r in rows]

    def list_console_memberships_for_session(self, session_name: str) -> list[tuple[str, int]]:
        """Return a session's console memberships ordered by console name."""
        rows = self._conn.execute(
            "SELECT console_name, position FROM console_sessions WHERE session_name = ? ORDER BY console_name",
            (session_name,),
        ).fetchall()
        return [(str(row["console_name"]), int(row["position"])) for row in rows]

    def update_console_shells(
        self,
        console_name: str,
        session_name: str,
        shells: list[ShellEntry],
    ) -> None:
        self._conn.execute(
            "UPDATE console_sessions SET shells = ? WHERE console_name = ? AND session_name = ?",
            (json.dumps(shells), console_name, session_name),
        )
        self._touch_console(console_name)
        self._commit_unless_in_tx()

    def _touch_console(self, name: str) -> None:
        self._conn.execute(
            "UPDATE consoles SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE name = ?",
            (name,),
        )

    def record_console_started(self, name: str) -> None:
        """Record a successful canonical console publication."""
        result = self._conn.execute(
            "UPDATE consoles SET last_started_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE name = ?",
            (name,),
        )
        if result.rowcount != 1:
            if self._tx_depth == 0:
                self._conn.rollback()
            from agentworks.errors import StateError

            raise StateError(f"console '{name}' no longer exists", entity_kind="console", entity_name=name)
        self._commit_unless_in_tx()

    # -- VM Events ---------------------------------------------------------

    def insert_vm_event(self, vm_name: str, event: str, detail: str | None = None) -> None:
        self._conn.execute(
            "INSERT INTO vm_events (vm_name, event, detail) VALUES (?, ?, ?)",
            (vm_name, event, detail),
        )
        self._commit_unless_in_tx()

    def list_vm_events(self, vm_name: str) -> list[VMEventRow]:
        rows = self._conn.execute(
            "SELECT * FROM vm_events WHERE vm_name = ? ORDER BY id",
            (vm_name,),
        ).fetchall()
        return [_to_vm_event(r) for r in rows]

    def snapshot_vm_backup_data(
        self,
        vm_name: str,
    ) -> tuple[
        VMRow | None,
        list[AgentRow],
        list[WorkspaceRow],
        list[SessionRow],
        list[VMEventRow],
        dict[str, list[AgentGrantRow]],
        tuple[DesiredOverlayRecord, ...],
        tuple[AppliedStateSlice, ...],
    ]:
        """Read the currently exported VM backup rows in one snapshot.

        Returns (vm, agents, workspaces, sessions, events,
        grants_by_agent, desired_overlays, applied_slices).
        """
        with self.snapshot():
            vm = self.get_vm(vm_name)
            agents = self.list_agents(vm_name=vm_name)
            workspaces = self.list_workspaces(vm_name=vm_name)
            sessions = self.list_sessions(vm_name=vm_name)
            events = self.list_vm_events(vm_name)
            grants_by_agent: dict[str, list[AgentGrantRow]] = {}
            for agent in agents:
                grants_by_agent[agent.name] = self.list_agent_grants(agent.name)
            desired_overlays = self.instance_state.list_vm_owner_tree_desired_overlays(vm_name)
            applied_slices = (
                *self.instance_state.get_applied_slices("vm", vm_name),
                *(record for agent in agents for record in self.instance_state.get_applied_slices("agent", agent.name)),
                *(
                    record
                    for workspace in workspaces
                    for record in self.instance_state.get_applied_slices("workspace", workspace.name)
                ),
                *(
                    record
                    for session in sessions
                    for record in self.instance_state.get_applied_slices("session", session.name)
                ),
            )
        return (
            vm,
            agents,
            workspaces,
            sessions,
            events,
            grants_by_agent,
            desired_overlays,
            applied_slices,
        )
