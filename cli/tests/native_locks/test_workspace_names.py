"""Database-scoped workspace creation names share the native OS lock lifecycle."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks.errors import StateError
from agentworks.native_locks import LockMode, LockRequest, _sets, native_locks, probe_locks, prompt_notice, vm_entity

from ._lock_support import acquire_after_kill, holder_process

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.windows


def _request(vm: str, *names: str) -> LockRequest:
    return LockRequest(exclusive=(vm_entity(vm),), workspace_names=names)


@pytest.mark.parametrize(("holder_vm", "asked_vm"), [("one", "two"), ("two", "one")])
def test_same_name_on_different_vms_conflicts_across_processes(database: Path, holder_vm: str, asked_vm: str) -> None:
    with holder_process(database, mode=LockMode.EXCLUSIVE, vm=holder_vm, workspace_names=("new",)):
        for probe in (True, False):
            with pytest.raises(StateError) as caught:
                if probe:
                    probe_locks(database, _request(asked_vm, "new"))
                else:
                    with native_locks(database, _request(asked_vm, "new")):
                        pytest.fail("competing creator was admitted")
            assert (caught.value.entity_kind, caught.value.entity_name) == ("workspace", "new")
        with native_locks(database, _request(asked_vm, "other")):
            pass
        with native_locks(database.with_name("other.db"), _request(asked_vm, "new")):
            pass


def test_probe_does_not_reserve_name_and_later_competitor_refuses_final_acquisition(database: Path) -> None:
    request = _request("one", "new")
    probe_locks(database, request)
    with native_locks(database, _request("two", "new")), pytest.raises(StateError), native_locks(database, request):
        pytest.fail("the early probe was treated as a reservation")
    with native_locks(database, request):
        pass


def test_vm_exclusive_does_not_cover_database_name(database: Path) -> None:
    request = _request("one", "new")
    with native_locks(database, _request("one")) as held, pytest.raises(StateError):
        held.require(request, database_path=database)
    with native_locks(database, request) as held:
        held.require(request, database_path=database)
        with pytest.raises(StateError):
            held.require(_request("one", "other"), database_path=database)
        with pytest.raises(StateError):
            prompt_notice()
    with pytest.raises(StateError):
        held.require(request, database_path=database)


@pytest.mark.parametrize("failure", [RuntimeError, KeyboardInterrupt])
def test_exception_and_cancel_release_name(database: Path, failure: type[BaseException]) -> None:
    with pytest.raises(failure), native_locks(database, _request("one", "new")):
        raise failure()
    with native_locks(database, _request("two", "new")):
        pass


def test_partial_claim_and_entity_refusals_release_earlier_names(database: Path) -> None:
    with native_locks(database, _request("one", "z")):
        with pytest.raises(StateError), native_locks(database, _request("two", "a", "z")):
            pass
        with native_locks(database, _request("two", "a")):
            pass
    with native_locks(database, _request("one")):
        with pytest.raises(StateError), native_locks(database, _request("one", "new")):
            pass
        with native_locks(database, _request("two", "new")):
            pass


def test_record_failure_releases_claim(database: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("record failed")

    with monkeypatch.context() as patch:
        patch.setattr(_sets, "write_record", fail)
        with pytest.raises(OSError), native_locks(database, _request("one", "new")):
            pass
    with native_locks(database, _request("two", "new")):
        pass


def test_process_exit_releases_name_without_record_cleanup(database: Path) -> None:
    with holder_process(database, mode=LockMode.EXCLUSIVE, vm="one", workspace_names=("new",)) as process:
        process.kill()
        process.wait(timeout=15)
        acquire_after_kill(database, _request("two", "new"))
