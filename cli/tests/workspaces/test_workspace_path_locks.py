"""Workspace trees locked by their normalized paths: which tree operations refuse each other."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.errors import StateError
from agentworks.native_locks import LockMode, LockRequest, NativeLockBusyError, native_locks
from agentworks.workspaces.locks import (
    workspace_copy_requests,
    workspace_create_request,
    workspace_delete_request,
    workspace_rehome_request,
)

if TYPE_CHECKING:
    from agentworks.db import Database, WorkspaceRow

pytestmark = pytest.mark.windows

VM = "dev"
CONFIG: Any = SimpleNamespace(paths=SimpleNamespace(vm_workspaces="/data"))


def _workspace(db: Database, name: str, path: str, vm: str = VM) -> WorkspaceRow:
    if db.get_vm(vm) is None:
        db.insert_vm(vm, site="stub", hostname=vm)
    db.insert_workspace(name, path, vm, f"ws-{name}")
    row = db.get_workspace(name)
    assert row is not None
    return row


def _refuse_each_other(db: Database, first: LockRequest, second: LockRequest) -> None:
    for held, asked in ((first, second), (second, first)):
        with native_locks(db.path, held), pytest.raises(NativeLockBusyError), native_locks(db.path, asked):
            pass


def _run_together(db: Database, first: LockRequest, second: LockRequest) -> None:
    with native_locks(db.path, first), native_locks(db.path, second):
        pass


def _paths(request: LockRequest) -> dict[str, LockMode]:
    return {entity.key: mode for entity, mode in request.modes().items() if entity.key.startswith("path/")}


def test_a_rehome_into_a_tree_and_a_rehome_of_that_tree_refuse_each_other(db: Database) -> None:
    into = workspace_rehome_request(_workspace(db, "a", "/srv/a"), "/data/b/new")
    of = workspace_rehome_request(_workspace(db, "b", "/data/b"), "/srv/b")
    _refuse_each_other(db, into, of)


def test_a_rehome_of_a_tree_and_a_rehome_inside_it_refuse_each_other(db: Database) -> None:
    outer = workspace_rehome_request(_workspace(db, "t", "/tree"), "/copy")
    inner = workspace_rehome_request(_workspace(db, "c", "/tree/before"), "/tree/after")
    _refuse_each_other(db, outer, inner)


def test_a_delete_and_a_copy_from_inside_its_tree_refuse_each_other(db: Database) -> None:
    outer = _workspace(db, "outer", "/data/outer")
    inner = _workspace(db, "inner", "/data/outer/inner")
    delete = workspace_delete_request(db, outer, "/data/outer")
    (copy,) = workspace_copy_requests(CONFIG, inner, db.get_vm(VM), "copied").values()  # type: ignore[arg-type]
    _refuse_each_other(db, delete, copy)


def test_a_copy_across_vms_locks_its_source_tree_on_the_source_and_its_target_on_the_destination(
    db: Database,
) -> None:
    source = _workspace(db, "src", "/data/src", vm="one")
    db.insert_vm("two", site="stub", hostname="two")
    requests = workspace_copy_requests(CONFIG, source, db.get_vm("two"), "dest")  # type: ignore[arg-type]
    assert _paths(requests["one"]) == {"path/data": LockMode.SHARED, "path/data/src": LockMode.EXCLUSIVE}
    assert _paths(requests["two"])["path/data/dest"] is LockMode.EXCLUSIVE
    rehome_of_source_parent = workspace_rehome_request(_workspace(db, "data", "/data", vm="one"), "/srv/data")
    _refuse_each_other(db, requests["one"], rehome_of_source_parent)


def test_operations_on_disjoint_trees_run_together(db: Database) -> None:
    vm = db.get_vm(VM) or db.insert_vm(VM, site="stub", hostname=VM)
    _run_together(db, workspace_create_request(CONFIG, vm, "a"), workspace_create_request(CONFIG, vm, "b"))
    sibling = _workspace(db, "sibling", "/data/sibling")
    _run_together(db, workspace_create_request(CONFIG, vm, "c"), workspace_delete_request(db, sibling, "/data/sibling"))


def test_a_stored_spelling_is_locked_by_its_normalized_path(db: Database) -> None:
    legacy = _workspace(db, "legacy", "/home/admin/../srv//ws1/")
    request = workspace_rehome_request(legacy, "/data/ws1")
    assert _paths(request) == {
        "path/home": LockMode.SHARED,
        "path/home/admin": LockMode.SHARED,
        "path/home/srv": LockMode.SHARED,
        "path/home/srv/ws1": LockMode.EXCLUSIVE,
        "path/data": LockMode.SHARED,
        "path/data/ws1": LockMode.EXCLUSIVE,
    }
    _refuse_each_other(db, request, workspace_rehome_request(_workspace(db, "srv", "/home/srv"), "/srv"))


def test_a_directory_a_stored_path_climbs_out_of_is_held_against_its_removal(db: Database) -> None:
    """The guest reaches ``/a/b/../ws`` through ``/a/b``: removing or moving ``/a/b`` meanwhile is refused."""
    legacy = _workspace(db, "legacy", "/a/b/../c/../ws")
    vm = db.get_vm(VM)
    climbed = {"path/a/b": LockMode.SHARED, "path/a/c": LockMode.SHARED}
    delete = workspace_delete_request(db, legacy, "/a/b/../c/../ws")
    rehome = workspace_rehome_request(legacy, "/data/ws")
    (copy,) = workspace_copy_requests(CONFIG, legacy, vm, "copied").values()  # type: ignore[arg-type]
    for request in (delete, rehome, copy):
        assert climbed.items() <= _paths(request).items()
        assert _paths(request)["path/a/ws"] is LockMode.EXCLUSIVE
    for directory in ("/a/b", "/a/c"):
        holder = _workspace(db, "at" + directory.replace("/", "-"), directory)
        _refuse_each_other(db, delete, workspace_delete_request(db, holder, directory))
        _refuse_each_other(db, rehome, workspace_rehome_request(holder, f"/srv{directory}"))
    _run_together(db, delete, workspace_delete_request(db, _workspace(db, "inside", "/a/b/x"), "/a/b/x"))


def test_a_path_climbing_out_of_the_root_holds_nothing_for_it(db: Database) -> None:
    legacy = _workspace(db, "legacy", "/../srv/ws")
    assert _paths(workspace_rehome_request(legacy, "/data/ws")) == {
        "path/srv": LockMode.SHARED,
        "path/srv/ws": LockMode.EXCLUSIVE,
        "path/data": LockMode.SHARED,
        "path/data/ws": LockMode.EXCLUSIVE,
    }


def test_a_path_that_names_the_root_is_refused(db: Database) -> None:
    with pytest.raises(StateError):
        workspace_rehome_request(_workspace(db, "top", "/data/.."), "/srv/top")


def test_a_delete_takes_no_tree_when_its_path_names_none(db: Database) -> None:
    workspace = _workspace(db, "w", "/data/w")
    assert _paths(workspace_delete_request(db, workspace, "/data/w")) == {
        "path/data": LockMode.SHARED,
        "path/data/w": LockMode.EXCLUSIVE,
    }
    assert _paths(workspace_delete_request(db, workspace, None)) == {}
