"""The permissions the files step assumes: which situations a run's decisions put each path in, and their warnings.

:func:`assumed_permissions` is driven by built observations; the step's
warnings run against :class:`ModeledGuest`, and the parents a write creates
on a real filesystem are in ``test_apply_local.py``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.declared_files.apply import apply_files
from agentworks.declared_files.permissions import (
    AssumedPermissions,
    Ownership,
    assumed_permissions,
    force_permissions_hint,
)
from agentworks.declared_files.places import FilesPlace
from agentworks.declared_files.prepare import CapturedSource, PreparedFiles
from agentworks.declared_files.record import PlaintextContent, RecordedFile
from agentworks.execution.files import Absent, FileIdentity, FilesObservation, ObservedFile, ObservedPath
from tests.declared_files._apply_support import DECLARER, ModeledGuest, digest, plan, split_warnings

if TYPE_CHECKING:
    from agentworks.declared_files.prepare import FilesPlan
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


def _observation(states: dict[str, ObservedState | tuple[str, ...]]) -> FilesObservation:
    """An observation of ``states``, each a path's state or, for an absent path, the parents missing on its way."""
    paths = {
        path: ObservedPath(Absent(), (), state) if isinstance(state, tuple) else ObservedPath(state, ())
        for path, state in states.items()
    }
    return FilesObservation(paths, 0, 0)


def _prepared(entries: dict[str, dict[str, str]]) -> FilesPlan:
    return PreparedFiles(plan("vm", entries), CAPTURED).plan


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

    assumed = assumed_permissions(
        VM_PLACE, files, observation, ROOT_OWNER, written=["/etc/edited", "/etc/moded", "/etc/owned"], adopted=[]
    )

    assert assumed.changed == {
        "/etc/moded": (Ownership(0o755, 0, 0), Ownership(0o644, 0, 0)),
        "/etc/owned": (Ownership(0o644, 1000, 0), Ownership(0o644, 0, 0)),
    }
    assert (assumed.new, assumed.created, assumed.unexecutable) == ({}, (), {})


def test_a_file_written_where_none_was_is_new_and_each_missing_parent_is_created_once() -> None:
    files = _prepared({"/etc/a/b/one": {"text": "1\n"}, "/etc/a/b/two": {"secret": "s"}, "/etc/top": {"text": "t\n"}})
    observation = _observation(
        {"/etc/a/b/one": ("/etc/a", "/etc/a/b"), "/etc/a/b/two": ("/etc/a", "/etc/a/b"), "/etc/top": ()}
    )

    assumed = assumed_permissions(
        VM_PLACE, files, observation, ROOT_OWNER, written=["/etc/a/b/one", "/etc/a/b/two", "/etc/top"], adopted=[]
    )

    assert assumed.new == {"/etc/a/b/one": 0o644, "/etc/a/b/two": 0o600, "/etc/top": 0o644}
    assert assumed.created == ("/etc/a", "/etc/a/b")
    assert assumed.changed == {}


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
            "/usr/local/bin/written": (),
            "/usr/local/bin/adopted": _observed(b"#!/bin/sh\n", 0o644),
            "/usr/local/bin/kept": _observed(b"#!/bin/sh\n", 0o644),
            "/usr/local/share/plain": (),
        }
    )

    assumed = assumed_permissions(
        VM_PLACE,
        files,
        observation,
        ROOT_OWNER,
        written=["/usr/local/bin/written", "/usr/local/share/plain"],
        adopted=["/usr/local/bin/adopted"],
    )

    assert assumed.unexecutable == {"/usr/local/bin/adopted": EXECUTABLE, "/usr/local/bin/written": EXECUTABLE}


# -- The warnings ----------------------------------------------------------------------------


def test_each_situation_that_occurred_draws_one_warning_naming_each_of_its_paths_and_the_hint() -> None:
    assumed = AssumedPermissions(
        VM_PLACE,
        ROOT_OWNER,
        changed={"/c1": (Ownership(0o755, 0, 0), Ownership(0o644, 0, 0)), "/c2": (Ownership(0o600, 9, 9),) * 2},
        unexecutable={"/u1": EXECUTABLE},
        created=("/d1", "/d2"),
        new={"/n1": 0o644},
    )
    named = ["/c1", "/c2", "/u1", "/d1", "/d2", "/n1"]

    warnings = assumed.warnings()

    assert [[path for path in named if path in warning] for warning in warnings] == [
        ["/c1", "/c2"],
        ["/u1"],
        ["/d1", "/d2"],
        ["/n1"],
    ]
    assert all(warning.endswith(force_permissions_hint("vm", "root")) for warning in warnings)


def test_a_situation_that_did_not_occur_draws_no_warning() -> None:
    nothing = AssumedPermissions(VM_PLACE, ROOT_OWNER, {}, {}, (), {})
    created_only = AssumedPermissions(VM_PLACE, ROOT_OWNER, {}, {}, ("/d1",), {})

    assert (nothing.warnings(), len(created_only.warnings())) == ([], 1)


# -- The step ----------------------------------------------------------------------------------


def _apply(guest: ModeledGuest, files: FilesPlan, recorded: ComponentFiles | None = None) -> ComponentFiles:
    contents = PreparedFiles(files, CAPTURED).contents({"s": "secret-value"})
    applied = apply_files(guest.files(), guest.files(), VM_PLACE, files, contents, recorded or {}, lambda _: None)
    return dict(applied.entries)


def test_the_step_warns_once_per_situation_and_a_second_run_with_nothing_changed_is_silent(
    captured_output: CapturedOutput,
) -> None:
    guest = ModeledGuest(missing_parents={"/opt/team/bin/tool": 2, "/opt/team/bin/other": 2})
    files = _prepared({"/opt/team/bin/tool": {"source": EXECUTABLE}, "/opt/team/bin/other": {"source": EXECUTABLE}})

    recorded = _apply(guest, files)
    first = list(captured_output.warnings)
    guest.missing_parents.clear()
    _apply(guest, files, recorded)

    hinted, others = split_warnings(first, "vm", "root")
    # The executable bit dropped, the parents created and the new files: one warning each.
    assert (len(hinted), others) == (3, [])
    # The two about files name both; the one about parents names the directories (test above).
    assert sum("/opt/team/bin/tool" in warning and "/opt/team/bin/other" in warning for warning in hinted) == 2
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
