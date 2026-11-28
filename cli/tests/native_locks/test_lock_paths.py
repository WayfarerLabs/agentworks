"""How long the paths the lock layout creates are, and what a lock path that cannot be created reports."""

from __future__ import annotations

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

from ._lock_support import VM, records, workspace

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.windows

LAYOUT_BUDGET = 80
"""The most characters any lock path may add to the database path.

Windows refuses paths of 260 characters or more unless long paths are
enabled. The longest lock path is the vm file, whose name (a full SHA-256
digest beside ``.<database name>.native-locks``) every release since v0.19.0
shares and so cannot shrink: it adds 79. Holding everything else at or under
that budget leaves about 180 characters for the database path, several times
the default's length under a typical Windows profile.
"""


def _every_kind(vm: str) -> LockRequest:
    """A request naming an entity of every kind, each with a long name."""
    long_name = "n" * 64
    workspace = workspace_entity(vm, long_name)
    account = account_entity(vm, "a" * 32)
    session = session_entity(long_name, workspace=workspace, account=account)
    return LockRequest(
        exclusive=(
            grant_entity(workspace, account),
            console_entity(vm, long_name, members=(session,)),
            grant_all_entity(vm),
            path_entity(vm, "/" + "/".join(["d" * 60] * 4)),
        )
    )


def test_every_lock_path_stays_within_the_layout_budget(tmp_path: Path) -> None:
    database = (tmp_path / "agentworks.db").resolve()
    vm = "v" * 63
    lock_directory = database.parent / f".{database.name}.native-locks"
    with native_locks(database, _every_kind(vm)):
        created = list(lock_directory.rglob("*"))
        assert records(database, vm)
    added = {path: len(str(path)) - len(str(database)) for path in created}
    over = {path.name: length for path, length in added.items() if length > LAYOUT_BUDGET}
    assert not over


def test_an_entity_lock_file_that_cannot_be_created_names_its_path(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"")
    database = blocker / "state.db"
    with pytest.raises(StateError) as caught, native_locks(database, LockRequest(exclusive=(workspace(),))):
        pass
    assert not isinstance(caught.value, NativeLockBusyError)
    assert isinstance(caught.value.__cause__, OSError)
    assert str(blocker) in str(caught.value)


def test_a_holder_record_that_cannot_be_created_names_its_path_and_releases_the_set(database: Path) -> None:
    request = LockRequest(exclusive=(workspace(),))
    holders = holders_directory(database.resolve(), VM)
    holders.parent.mkdir(parents=True)
    holders.write_bytes(b"")
    with pytest.raises(StateError) as caught, native_locks(database, request):
        pass
    assert not isinstance(caught.value, NativeLockBusyError)
    assert isinstance(caught.value.__cause__, OSError)
    assert str(holders) in str(caught.value)
    holders.unlink()
    with native_locks(database, request):
        pass
