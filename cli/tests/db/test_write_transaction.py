"""Writable database transaction and snapshot contract across connections."""

from __future__ import annotations

import sqlite3
import threading
import time
from typing import TYPE_CHECKING

import pytest

from agentworks.db import Database
from agentworks.errors import BusyStateError, NotFoundError, StateError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.windows


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "state.db"
    Database(path).close()
    return path


@pytest.fixture
def first(path: Path) -> Iterator[Database]:
    database = Database(path)
    yield database
    database.close()


@pytest.fixture
def second(path: Path) -> Iterator[Database]:
    database = Database(path)
    # Fail at once instead of waiting out the write-lock wait.
    database._conn.execute("PRAGMA busy_timeout = 0")
    yield database
    database.close()


def _vm_names(database: Database) -> list[str]:
    return [vm.name for vm in database.list_vms()]


def test_transaction_holds_the_write_lock_from_its_first_read(first: Database, second: Database) -> None:
    with first.transaction():
        assert _vm_names(first) == []
        # Another writer cannot commit between this read and the write below,
        # so the write cannot fail on a stale snapshot.
        with pytest.raises(BusyStateError), second.transaction():
            second.insert_vm("second-vm", site="local", hostname="second-vm")
        first.insert_vm("first-vm", site="local", hostname="first-vm")

    assert _vm_names(second) == ["first-vm"]
    with second.transaction():
        second.insert_vm("second-vm", site="local", hostname="second-vm")
    assert _vm_names(first) == ["first-vm", "second-vm"]


def test_concurrent_writer_waits_for_the_open_transaction(path: Path, first: Database) -> None:
    attempting = threading.Event()
    failures: list[BaseException] = []

    def write_from_another_connection() -> None:
        waiter = Database(path)
        try:
            attempting.set()
            with waiter.transaction():
                waiter.insert_vm("waiter-vm", site="local", hostname="waiter-vm")
        except BaseException as error:
            failures.append(error)
        finally:
            waiter.close()

    thread = threading.Thread(target=write_from_another_connection)
    with first.transaction():
        assert _vm_names(first) == []
        thread.start()
        assert attempting.wait(timeout=5)
        # Widens the window for the waiter to reach its BEGIN while the lock is
        # held; the outcome asserted below holds either way.
        time.sleep(0.05)
        first.insert_vm("first-vm", site="local", hostname="first-vm")
    thread.join(timeout=10)

    assert not thread.is_alive()
    assert failures == []
    assert _vm_names(first) == ["first-vm", "waiter-vm"]


def test_writable_snapshot_neither_waits_for_nor_blocks_writers(first: Database, second: Database) -> None:
    with first.transaction():
        first.insert_vm("uncommitted", site="local", hostname="uncommitted")
        with second.snapshot():
            assert _vm_names(second) == []

    with second.snapshot():
        assert _vm_names(second) == ["uncommitted"]
        with first.transaction():
            first.insert_vm("later", site="local", hostname="later")
        assert _vm_names(second) == ["uncommitted"]
    assert _vm_names(second) == ["later", "uncommitted"]


def test_writable_snapshot_nests_and_refuses_write_transactions(first: Database) -> None:
    with first.snapshot():
        with first.snapshot():
            assert _vm_names(first) == []
        with pytest.raises(StateError) as refused, first.transaction():
            pass
        assert refused.value.entity_kind == "database"
        with pytest.raises(sqlite3.OperationalError) as read_only:
            first.insert_vm("forbidden", site="local", hostname="forbidden")
        assert read_only.value.sqlite_errorcode & 0xFF == sqlite3.SQLITE_READONLY

    first.insert_vm("allowed", site="local", hostname="allowed")
    assert _vm_names(first) == ["allowed"]


def test_exception_leaving_a_snapshot_leaves_the_connection_writable(first: Database, second: Database) -> None:
    with pytest.raises(NotFoundError), first.snapshot():
        assert _vm_names(first) == []
        raise NotFoundError("vm 'absent' not found", entity_kind="vm", entity_name="absent")

    assert first._conn.execute("PRAGMA query_only").fetchone()[0] == 0
    assert not first._conn.in_transaction
    with first.transaction():
        first.insert_vm("after", site="local", hostname="after")
    assert _vm_names(second) == ["after"]


def test_snapshot_inside_a_transaction_is_read_only_until_it_ends(first: Database) -> None:
    with first.transaction():
        first.insert_vm("before", site="local", hostname="before")
        with first.snapshot():
            assert _vm_names(first) == ["before"]
            with pytest.raises(sqlite3.OperationalError):
                first.insert_vm("forbidden", site="local", hostname="forbidden")
        first.insert_vm("after", site="local", hostname="after")

    assert _vm_names(first) == ["after", "before"]


def _fail_standalone_write(database: Database) -> None:
    """Leave the driver's implicit transaction open, as a refused standalone write does."""
    with pytest.raises(sqlite3.OperationalError):
        database.insert_vm("refused", site="local", hostname="refused")
    assert database._conn.in_transaction


def test_snapshot_after_a_failed_standalone_write_ends_its_view(first: Database, second: Database) -> None:
    writer = first.transaction()
    writer.__enter__()
    first.insert_vm("committed", site="local", hostname="committed")
    _fail_standalone_write(second)

    with second.snapshot():
        assert _vm_names(second) == []
        writer.__exit__(None, None, None)
        assert _vm_names(second) == []

    assert not second._conn.in_transaction
    assert _vm_names(second) == ["committed"]


def test_transaction_after_a_failed_standalone_write_takes_the_write_lock(first: Database, second: Database) -> None:
    with first.transaction():
        first.insert_vm("committed", site="local", hostname="committed")
        _fail_standalone_write(second)

    first._conn.execute("PRAGMA busy_timeout = 0")
    with second.transaction():
        assert _vm_names(second) == ["committed"]
        with pytest.raises(BusyStateError), first.transaction():
            pass
        second.insert_vm("second-vm", site="local", hostname="second-vm")
    assert _vm_names(first) == ["committed", "second-vm"]
