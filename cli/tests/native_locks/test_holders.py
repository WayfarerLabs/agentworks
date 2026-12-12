"""Holder records and the refusals that name them, crash release, and the older-release interlock."""

from __future__ import annotations

import errno
import json
import os
import time
from typing import TYPE_CHECKING

import pytest

from agentworks.native_locks import (
    LockMode,
    LockRequest,
    NativeLockBusyError,
    native_locks,
    path_entity,
    vm_entity,
)
from agentworks.native_locks import _records as records_module
from agentworks.native_locks import _sets as sets_module

from ._lock_support import (
    VM,
    exited_pid,
    fake_record,
    holder_process,
    labelled,
    old_release_process,
    record_payload,
    records,
    session,
    workspace,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.windows

EXCLUSIVE_W = LockRequest(exclusive=(workspace(),))
SHARED_W = LockRequest(shared=(workspace(),))


def _refusal(database: Path, request: LockRequest) -> NativeLockBusyError:
    with pytest.raises(NativeLockBusyError) as caught, native_locks(database, request):
        pass
    return caught.value


# -- Naming the holder ----------------------------------------------------


def test_the_earliest_conflicting_live_holder_is_named(database: Path) -> None:
    with labelled("workspace", "repair"), native_locks(database, SHARED_W):
        time.sleep(0.05)
        with labelled("session", "start"), native_locks(database, SHARED_W):
            error = _refusal(database, EXCLUSIVE_W)
    assert (error.entity_kind, error.entity_name, error.mode) == ("workspace", "w", LockMode.EXCLUSIVE)
    assert error.holder is not None
    assert (error.holder.command, error.holder.entity, error.holder.mode) == (
        ("agw", "workspace", "repair"),
        "workspace/w",
        LockMode.SHARED,
    )
    assert error.holder.held_for >= 0.05


def test_a_running_holder_is_named_with_its_age(database: Path) -> None:
    payload = record_payload(
        "workspace/w", "exclusive", acquired=time.time() - 192, pid=os.getpid(), command=("agw", "vm", "reinit")
    )
    fake_record(database, payload)
    with native_locks(database, SHARED_W):
        error = _refusal(database, EXCLUSIVE_W)
    assert error.holder is not None
    assert error.holder.command == ("agw", "vm", "reinit")
    assert 190 <= error.holder.held_for < 300


def test_a_record_whose_process_has_exited_is_removed_and_the_refusal_is_generic(database: Path) -> None:
    with native_locks(database, SHARED_W):
        # The set's own record goes, so the exited holder's is the only one left.
        for record in records(database):
            record.unlink()
        payload = record_payload("workspace/w", "exclusive", acquired=time.time() - 60, pid=exited_pid())
        stale = fake_record(database, payload)
        error = _refusal(database, EXCLUSIVE_W)
        assert not stale.exists()
    assert (error.entity_kind, error.entity_name, error.holder) == ("workspace", "w", None)


def test_a_record_whose_process_has_exited_yields_to_a_running_holder(database: Path) -> None:
    earlier = record_payload("workspace/w", "exclusive", acquired=time.time() - 60, pid=exited_pid())
    fake_record(database, earlier)
    with labelled("live"), native_locks(database, EXCLUSIVE_W):
        error = _refusal(database, EXCLUSIVE_W)
        assert len(records(database)) == 1
    assert error.holder is not None
    assert error.holder.command == ("agw", "live")


@pytest.mark.parametrize(
    "content",
    [
        b'{"pid": 1, "comm',
        json.dumps(record_payload("workspace/w", "exclusive", acquired=float("nan"), pid=os.getpid())).encode(),
        json.dumps(record_payload("workspace/w", "exclusive", acquired=float("-inf"), pid=os.getpid())).encode(),
        json.dumps(record_payload("workspace/w", "exclusive", acquired=10**400, pid=os.getpid())).encode(),
        json.dumps(record_payload("workspace/w", "exclusive", acquired=time.time(), pid=0)).encode(),
        json.dumps(record_payload("workspace/w", "exclusive", acquired=time.time(), pid=-1)).encode(),
        json.dumps(record_payload("workspace/w", "exclusive", acquired=time.time(), pid=2**31)).encode(),
        b"[" * 100_000 + b"]" * 100_000,
        b" " * (records_module.RECORD_MAX_BYTES + 1),
    ],
    ids=[
        "partial",
        "nan-acquired",
        "infinite-acquired",
        "overflowing-acquired",
        "zero-pid",
        "negative-pid",
        "huge-pid",
        "deeply-nested",
        "oversized",
    ],
)
def test_a_record_a_reader_cannot_trust_is_skipped_and_kept(database: Path, content: bytes) -> None:
    untrusted = fake_record(database, content)
    with native_locks(database, EXCLUSIVE_W):
        error = _refusal(database, EXCLUSIVE_W)
    assert untrusted.exists()
    assert error.holder is not None
    assert error.holder.command == ("agw",)


def test_a_refusal_sweeps_every_record_whose_process_has_exited(database: Path) -> None:
    unrelated = fake_record(
        database, record_payload("workspace/x", "exclusive", acquired=time.time(), pid=exited_pid()), name="b1" * 8
    )
    with native_locks(database, EXCLUSIVE_W):
        _refusal(database, EXCLUSIVE_W)
        assert not unrelated.exists()
        assert len(records(database)) == 1


def test_records_that_do_not_conflict_are_ignored(database: Path) -> None:
    earlier = time.time() - 60
    fake_record(database, record_payload("workspace/w", "shared", acquired=earlier, pid=os.getpid()), name="a1" * 8)
    fake_record(database, record_payload("workspace/x", "exclusive", acquired=earlier, pid=os.getpid()), name="a2" * 8)
    with labelled("live"), native_locks(database, EXCLUSIVE_W):
        error = _refusal(database, SHARED_W)
    assert error.holder is not None
    assert (error.holder.command, error.holder.mode) == (("agw", "live"), LockMode.EXCLUSIVE)


def test_a_refusal_during_a_holders_release_falls_back(database: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = sets_module._release
    during_release: list[NativeLockBusyError] = []

    def refuse_before_releasing(handles: list[object]) -> None:
        # The holder has removed its record and still holds its entities.
        monkeypatch.setattr(sets_module, "_release", original)
        during_release.append(_refusal(database, EXCLUSIVE_W))
        original(handles)  # type: ignore[arg-type]

    with native_locks(database, EXCLUSIVE_W):
        monkeypatch.setattr(sets_module, "_release", refuse_before_releasing)
    assert [(error.entity_name, error.holder) for error in during_release] == [("w", None)]


def test_a_refusal_at_a_path_names_the_path(database: Path) -> None:
    with labelled("workspace", "rehome"), native_locks(database, LockRequest(exclusive=(path_entity(VM, "/data/b"),))):
        error = _refusal(database, LockRequest(exclusive=(path_entity(VM, "/data/b/new"),)))
    assert (error.entity_kind, error.entity_name, error.mode) == ("path", "/data/b", LockMode.SHARED)
    assert error.holder is not None
    assert (error.holder.command, error.holder.entity) == (("agw", "workspace", "rehome"), "path/data/b")


def test_a_record_names_the_set_and_its_holder(database: Path) -> None:
    with labelled("session", "stop"), native_locks(database, LockRequest(exclusive=(session(),))):
        (path,) = records(database)
        content = json.loads(path.read_bytes())
    assert content == {
        "pid": os.getpid(),
        "command": ["agw", "session", "stop"],
        "acquired": content["acquired"],
        "entities": [
            {"key": f"vm/{VM}", "mode": "shared"},
            {"key": "workspace/w", "mode": "shared"},
            {"key": "account/a", "mode": "shared"},
            {"key": "session/s", "mode": "exclusive"},
        ],
    }
    assert records(database) == []


# -- Crash release --------------------------------------------------------


def test_a_killed_holder_frees_every_entity_and_its_record_goes(database: Path) -> None:
    everything = LockRequest(exclusive=(vm_entity(VM), workspace(), session()))
    with holder_process(database, mode=LockMode.EXCLUSIVE, session_name="s") as process:
        assert len(records(database)) == 1
        process.kill()
        process.wait(timeout=15)
    # Windows may release a terminated process's locks after a short delay.
    deadline = time.monotonic() + 5
    while True:
        try:
            with native_locks(database, everything):
                break
        except NativeLockBusyError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)
    with native_locks(database, EXCLUSIVE_W):
        _refusal(database, EXCLUSIVE_W)
        assert len(records(database)) == 1


# -- An older agw ---------------------------------------------------------


@pytest.mark.parametrize(
    "request_",
    [LockRequest(shared=(vm_entity(VM),)), LockRequest(exclusive=(vm_entity(VM),)), EXCLUSIVE_W],
    ids=["vm-shared", "vm-exclusive", "below-the-vm"],
)
def test_an_older_holder_refuses_new_sets_without_a_name(database: Path, request_: LockRequest) -> None:
    with old_release_process(database) as process:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "held"
        error = _refusal(database, request_)
    assert (error.entity_kind, error.entity_name, error.holder) == ("vm", VM, None)


def test_a_new_shared_holder_refuses_the_older_algorithm(database: Path) -> None:
    with native_locks(database, EXCLUSIVE_W), old_release_process(database) as process:
        assert process.stdout is not None
        outcome, code = process.stdout.readline().split()
    assert outcome == "busy"
    assert int(code) in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}
