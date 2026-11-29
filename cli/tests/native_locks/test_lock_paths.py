"""How long the paths the lock layout creates are, and what a lock path that cannot be created reports."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

import pytest

from agentworks.errors import StateError
from agentworks.native_locks import (
    LockRequest,
    NativeLockBusyError,
    account_entity,
    console_entity,
    grant_all_entity,
    grant_entity,
    native_locks,
    path_entity,
    session_entity,
    workspace_entity,
)
from agentworks.native_locks._files import holders_directory
from agentworks.path_rendering import format_host_path

from ._lock_support import VM, records, workspace

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.windows


def _every_kind() -> LockRequest:
    """A request naming an entity of every kind; names are hashed, so their length does not matter."""
    workspace = workspace_entity(VM, "w")
    account = account_entity(VM, "a")
    session = session_entity("s", workspace=workspace, account=account)
    return LockRequest(
        exclusive=(
            grant_entity(workspace, account),
            console_entity(VM, "c", members=(session,)),
            grant_all_entity(VM),
            path_entity(VM, "/p/q"),
        )
    )


def test_no_lock_path_is_longer_than_the_vm_file(database: Path) -> None:
    """The vm file's path is fixed by compatibility with v0.19.0, so it bounds the whole layout.

    It adds 79 characters to an ``agentworks.db`` path, which leaves about
    180 for the database under Windows' default 260-character limit.
    """
    database = database.resolve()
    lock_directory = database.parent / f".{database.name}.native-locks"
    vm_file = lock_directory / hashlib.sha256(VM.encode()).hexdigest()
    with native_locks(database, _every_kind()):
        created = list(lock_directory.rglob("*"))
        assert records(database)
    assert vm_file in created
    longer = [path.name for path in created if len(str(path)) > len(str(vm_file))]
    assert not longer


def test_an_entity_lock_file_that_cannot_be_created_names_its_path(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"")
    database = blocker / "state.db"
    with pytest.raises(StateError) as caught, native_locks(database, LockRequest(exclusive=(workspace(),))):
        pass
    assert not isinstance(caught.value, NativeLockBusyError)
    assert isinstance(caught.value.__cause__, OSError)
    assert format_host_path(blocker) in str(caught.value)


def test_a_holder_record_that_cannot_be_created_releases_the_set(database: Path) -> None:
    request = LockRequest(exclusive=(workspace(),))
    holders = holders_directory(database.resolve(), VM)
    holders.parent.mkdir(parents=True)
    holders.write_bytes(b"")
    # The binding keeps the traceback, and with it the lock files, alive: without
    # it CPython closes leaked handles at once and a missing release passes.
    with pytest.raises(OSError) as caught, native_locks(database, request):
        pass
    assert caught.value.filename == str(holders)
    holders.unlink()
    with native_locks(database, request):
        pass
