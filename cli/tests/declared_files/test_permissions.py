"""The permissions the files step changes: which situations a run's decisions put each path in, and their warnings.

:func:`permission_changes` is driven by built observations; the step's
warnings run against :class:`ModeledGuest`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.declared_files.apply import apply_files
from agentworks.declared_files.permissions import (
    Ownership,
    PermissionChanges,
    force_permissions_hint,
    permission_changes,
)
from agentworks.declared_files.places import FilesPlace
from agentworks.declared_files.prepare import CapturedSource, PreparedFiles
from agentworks.declared_files.record import PlaintextContent, RecordedFile
from agentworks.execution.files import Absent, FileIdentity, FilesObservation, ObservedFile, ObservedPath
from tests.declared_files._apply_support import DECLARER, ModeledGuest, digest, plan

if TYPE_CHECKING:
    from agentworks.declared_files.record import ComponentFiles
    from agentworks.execution.files import ObservedState
    from tests.conftest import CapturedOutput

VM_PLACE = FilesPlace("vm", "/", "root", "root", True, ())
ROOT_OWNER = (0, 0)
EXECUTABLE = "file::~/bin/tool"
PLAIN = "file::~/notes.txt"
CAPTURED = {EXECUTABLE: CapturedSource(b"#!/bin/sh\n", True), PLAIN: CapturedSource(b"plain\n", False)}


def _observed(data: bytes, mode: int, uid: int = 0, gid: int = 0) -> ObservedFile:
    return ObservedFile(digest(data), mode, uid, gid, FileIdentity(2049, 7, 99))


def _observation(states: dict[str, ObservedState]) -> FilesObservation:
    return FilesObservation({path: ObservedPath(state, ()) for path, state in states.items()}, 0, 0)


def _prepared(entries: dict[str, dict[str, str]]) -> PreparedFiles:
    return PreparedFiles(plan("vm", entries), CAPTURED)


# -- Which situation each path is in ------------------------------------------------------------


def test_an_existing_file_is_changed_only_when_its_mode_or_owner_differ_from_its_scopes() -> None:
    files = _prepared({"/etc/moded": {"text": "m\n"}, "/etc/owned": {"text": "o\n"}, "/etc/edited": {"text": "e\n"}})
    observation = _observation(
        {
            "/etc/moded": _observed(b"m\n", 0o755),
            "/etc/owned": _observed(b"o\n", 0o644, uid=1000),
            "/etc/edited": _observed(b"edited\n", 0o644),
        }
    )

    changes = permission_changes(
        VM_PLACE, files, observation, ROOT_OWNER, written=["/etc/edited", "/etc/moded", "/etc/owned"], adopted=[]
    )

    assert changes.changed == {
        "/etc/moded": (Ownership(0o755, 0, 0), Ownership(0o644, 0, 0)),
        "/etc/owned": (Ownership(0o644, 1000, 0), Ownership(0o644, 0, 0)),
    }
    assert changes.unexecutable == {}


def test_a_file_from_an_executable_source_written_or_adopted_loses_its_execute_bit() -> None:
    files = _prepared(
        {
            "/usr/local/bin/written": {"source": EXECUTABLE},
            "/usr/local/bin/adopted": {"source": EXECUTABLE},
            "/usr/local/bin/kept": {"source": EXECUTABLE},
            "/usr/local/share/plain": {"source": PLAIN},
        }
    )
    observation = _observation(
        {
            "/usr/local/bin/written": Absent(),
            "/usr/local/bin/adopted": _observed(b"#!/bin/sh\n", 0o644),
            "/usr/local/bin/kept": _observed(b"#!/bin/sh\n", 0o644),
            "/usr/local/share/plain": Absent(),
        }
    )

    changes = permission_changes(
        VM_PLACE,
        files,
        observation,
        ROOT_OWNER,
        written=["/usr/local/bin/written", "/usr/local/share/plain"],
        adopted=["/usr/local/bin/adopted"],
    )

    assert changes.unexecutable == {"/usr/local/bin/adopted": EXECUTABLE, "/usr/local/bin/written": EXECUTABLE}


# -- The warnings ----------------------------------------------------------------------------


def test_each_situation_that_occurred_draws_one_warning_naming_each_of_its_paths_and_the_hint() -> None:
    changes = PermissionChanges(
        VM_PLACE,
        ROOT_OWNER,
        changed={"/c1": (Ownership(0o755, 0, 0), Ownership(0o644, 0, 0)), "/c2": (Ownership(0o600, 9, 9),) * 2},
        unexecutable={"/u1": EXECUTABLE},
    )
    named = ["/c1", "/c2", "/u1"]

    warnings = changes.warnings()

    assert [[path for path in named if path in warning] for warning in warnings] == [["/c1", "/c2"], ["/u1"]]
    assert all(warning.endswith(force_permissions_hint("vm", "root")) for warning in warnings)


def test_a_situation_that_did_not_occur_draws_no_warning() -> None:
    nothing = PermissionChanges(VM_PLACE, ROOT_OWNER, {}, {})
    unexecutable_only = PermissionChanges(VM_PLACE, ROOT_OWNER, {}, {"/u1": EXECUTABLE})

    assert (nothing.warnings(), len(unexecutable_only.warnings())) == ([], 1)


# -- The step ----------------------------------------------------------------------------------


def _apply(guest: ModeledGuest, files: PreparedFiles, recorded: ComponentFiles | None = None) -> ComponentFiles:
    applied = apply_files(
        guest.files(), guest.files(), VM_PLACE, files, {"s": "secret-value"}, recorded or {}, lambda _: None
    )
    return dict(applied.entries)


def test_new_files_and_their_parents_draw_no_warning_but_a_dropped_execute_bit_does_once(
    captured_output: CapturedOutput,
) -> None:
    guest = ModeledGuest()
    files = _prepared(
        {
            "/opt/team/bin/tool": {"source": EXECUTABLE},
            "/opt/team/bin/other": {"source": EXECUTABLE},
            "/opt/team/notes": {"text": "n\n"},
        }
    )

    recorded = _apply(guest, files)
    first = list(captured_output.warnings)
    _apply(guest, files, recorded)

    [warning] = first
    assert warning.endswith(force_permissions_hint("vm", "root"))
    assert ["/opt/team/bin/tool" in warning, "/opt/team/bin/other" in warning, "/opt/team/notes" in warning] == [
        True,
        True,
        False,
    ]
    assert captured_output.warnings == first


def test_existing_files_whose_mode_or_owner_differ_draw_one_warning_naming_each(
    captured_output: CapturedOutput,
) -> None:
    guest = ModeledGuest()
    guest.file("/etc/adopted.conf", b"a\n", mode=0o755)
    guest.file("/etc/owned.conf", b"o\n", mode=0o644, uid=1000)
    guest.file("/etc/kept.conf", b"k\n", mode=0o644)
    files = _prepared(
        {"/etc/adopted.conf": {"text": "a\n"}, "/etc/owned.conf": {"text": "o\n"}, "/etc/kept.conf": {"text": "k\n"}}
    )
    recorded = {
        key: RecordedFile(0o644, DECLARER, PlaintextContent(digest(data)))
        for key, data in (("/etc/owned.conf", b"o\n"), ("/etc/kept.conf", b"k\n"))
    }

    recorded = _apply(guest, files, recorded)
    first = list(captured_output.warnings)
    _apply(guest, files, recorded)

    [warning] = first
    assert warning.endswith(force_permissions_hint("vm", "root"))
    assert ["/etc/adopted.conf" in warning, "/etc/owned.conf" in warning, "/etc/kept.conf" in warning] == [
        True,
        True,
        False,
    ]
    assert captured_output.warnings == first


def test_a_rewrite_for_content_alone_draws_no_permission_warning(captured_output: CapturedOutput) -> None:
    guest = ModeledGuest()
    guest.file("/etc/team.conf", b"old\n", mode=0o644)
    recorded = {"/etc/team.conf": RecordedFile(0o644, DECLARER, PlaintextContent(digest(b"old\n")))}

    _apply(guest, _prepared({"/etc/team.conf": {"text": "new\n"}}), recorded)

    assert captured_output.warnings == []
    assert guest.states["/etc/team.conf"]["data"] == b"new\n"
