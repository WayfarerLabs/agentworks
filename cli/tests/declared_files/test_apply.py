"""R4, R5 and R6 at the files step: ownership decides each key, refusals write nothing, and each change is recorded.

Runs against :class:`ModeledGuest`, which models root's files, owners and
failing requests that a local filesystem cannot show; the local suite
(``test_apply_local.py``) runs the real file program.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.declared_files.apply import (
    AppliedComponent,
    Blocker,
    DeclaredFileRefused,
    apply_files,
    direct_checkpoint,
)
from agentworks.declared_files.places import FilesPlace
from agentworks.declared_files.prepare import PreparedFiles
from agentworks.declared_files.record import (
    PlaintextContent,
    RecordedFile,
    SecretContent,
    encode_files,
    read_files,
    write_files,
)
from agentworks.errors import StateError
from agentworks.execution import file_program
from agentworks.execution.errors import FileConflict, PathRefused
from agentworks.execution.files import FileIdentity
from tests.declared_files._apply_support import DECLARER, ROOT_UID, ModeledGuest, digest, plan

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database
    from agentworks.declared_files.prepare import FilesPlan
    from agentworks.declared_files.record import ComponentFiles
    from tests.conftest import CapturedOutput

SECRET_VALUE = "kube-secret-value"
VM_PLACE = FilesPlace("vm", "/", "root", "root", True, ("/home", "/root", "/run/lock/agentworks-files.lock"))


class Checkpoints(list[dict[str, RecordedFile]]):
    def __call__(self, entries: Mapping[str, RecordedFile]) -> None:
        self.append(dict(entries))


def _apply(
    guest: ModeledGuest,
    files: FilesPlan,
    recorded: ComponentFiles | None = None,
    *,
    place: FilesPlace = VM_PLACE,
    secrets: Mapping[str, str] | None = None,
    selected: Mapping[str, str] | None = None,
    checkpoints: Checkpoints | None = None,
) -> AppliedComponent:
    writer = guest.files()
    return apply_files(
        writer,
        guest.files(),
        place,
        PreparedFiles(files, {}).with_selected_identifiers(selected or {}),
        secrets or {"kube": SECRET_VALUE},
        recorded or {},
        checkpoints if checkpoints is not None else Checkpoints(),
    )


def _refused(kind: str) -> dict[str, str]:
    """The state of a path observed as anything but a file; an unreadable one names its error."""
    return {"kind": kind, "error": "EIO"} if kind == "unreadable" else {"kind": kind}


def _text_record(text: bytes, mode: int = 0o644) -> RecordedFile:
    return RecordedFile(mode, DECLARER, PlaintextContent(digest(text)))


def _writes(guest: ModeledGuest) -> list[dict[str, Any]]:
    return [params for _, params in guest.operations("write_if")]


# -- Writing and adoption (R4, R5) ---------------------------------------------------------


def test_a_vm_file_is_written_as_roots_in_the_root_group_and_recorded_after_its_write() -> None:
    guest = ModeledGuest()
    checkpoints = Checkpoints()

    applied = _apply(guest, plan("vm", {"/etc/team.conf": {"text": "team\n"}}), checkpoints=checkpoints)

    [write] = _writes(guest)
    # The group is passed even as root, so a file under a setgid directory still converges to root:root.
    assert (write["mode"], write["group"], write["parent_mode"], write["expected"]) == (0o644, 0, 0o755, None)
    assert guest.calls[-1].request.elevated
    assert guest.states["/etc/team.conf"]["gid"] == 0
    assert applied.written == ("/etc/team.conf",)
    assert checkpoints == [{"/etc/team.conf": _text_record(b"team\n")}]


def test_a_vm_secret_is_root_only_and_neither_its_value_nor_its_digest_reaches_the_record_or_any_argument() -> None:
    guest = ModeledGuest()

    applied = _apply(guest, plan("vm", {"/etc/kube/config": {"secret": "kube"}}))

    [write] = _writes(guest)
    assert (write["mode"], guest.states["/etc/kube/config"]["uid"]) == (0o600, ROOT_UID)
    identity = FileIdentity(*guest.states["/etc/kube/config"]["identity"])
    assert applied.entries == {"/etc/kube/config": RecordedFile(0o600, DECLARER, SecretContent("kube", identity))}
    hidden = (SECRET_VALUE, digest(SECRET_VALUE.encode()))
    assert all(value not in json.dumps(encode_files({"vm": applied.entries}).value) for value in hidden)
    assert all(value not in argument for call in guest.calls for argument in call.request.args for value in hidden)


@pytest.mark.parametrize("entry", [{"text": "kube-secret-value"}, {"secret": "kube"}], ids=["text", "secret"])
def test_an_unrecorded_file_holding_the_declared_content_is_adopted_without_a_write(entry: dict[str, str]) -> None:
    guest = ModeledGuest()
    mode = 0o600 if "secret" in entry else 0o644
    identity = guest.file("/etc/kube/config", SECRET_VALUE.encode(), mode=mode)

    applied = _apply(guest, plan("vm", {"/etc/kube/config": entry}))

    assert _writes(guest) == []
    recorded = applied.entries["/etc/kube/config"].content
    assert recorded == (
        SecretContent("kube", FileIdentity(*identity))
        if "secret" in entry
        else PlaintextContent(digest(SECRET_VALUE.encode()))
    )


@pytest.mark.parametrize(
    ("mode", "uid", "gid"),
    [(0o755, ROOT_UID, 0), (0o600, 1000, 0), (0o600, ROOT_UID, 50)],
    ids=["mode", "owner", "group"],
)
def test_an_adopted_file_whose_mode_or_owner_differs_is_rewritten_to_its_scopes_mode_and_owner(
    mode: int, uid: int, gid: int
) -> None:
    guest = ModeledGuest()
    guest.file("/etc/kube/config", SECRET_VALUE.encode(), mode=mode, uid=uid, gid=gid)

    applied = _apply(guest, plan("vm", {"/etc/kube/config": {"secret": "kube"}}))

    [write] = _writes(guest)
    assert write["expected"] == digest(SECRET_VALUE.encode())
    written = guest.states["/etc/kube/config"]
    assert (written["mode"], written["uid"], written["gid"]) == (0o600, ROOT_UID, 0)
    assert applied.entries["/etc/kube/config"].content == SecretContent("kube", FileIdentity(*written["identity"]))


def test_an_unrecorded_file_with_other_content_is_refused_with_no_write_and_no_record() -> None:
    guest = ModeledGuest()
    guest.file("/etc/team.conf", b"the operator's\n", mode=0o644)
    checkpoints = Checkpoints()

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(guest, plan("vm", {"/etc/team.conf": {"text": "team\n"}}), checkpoints=checkpoints)

    assert (refused.value.path, refused.value.blocker) == ("/etc/team.conf", Blocker.FILE)
    assert (_writes(guest), checkpoints) == ([], [])


@pytest.mark.parametrize(("on_guest", "uid"), [(b"edited\n", ROOT_UID), (b"team\n", 1000)], ids=["edited", "re-owned"])
def test_a_recorded_file_edited_or_re_owned_on_the_guest_is_rewritten(on_guest: bytes, uid: int) -> None:
    guest = ModeledGuest()
    guest.file("/etc/team.conf", on_guest, mode=0o644, uid=uid)

    applied = _apply(
        guest, plan("vm", {"/etc/team.conf": {"text": "team\n"}}), {"/etc/team.conf": _text_record(b"team\n")}
    )

    [write] = _writes(guest)
    assert write["expected"] == digest(on_guest)
    assert (guest.states["/etc/team.conf"]["data"], guest.states["/etc/team.conf"]["uid"]) == (b"team\n", ROOT_UID)
    assert applied.written == ("/etc/team.conf",)


def test_a_declared_secret_holding_its_value_records_the_observed_identity_without_a_write() -> None:
    guest = ModeledGuest()
    identity = guest.file("/etc/kube/config", SECRET_VALUE.encode(), mode=0o600)
    stale = RecordedFile(0o600, DECLARER, SecretContent("kube", FileIdentity(1, 2, 3)))
    checkpoints = Checkpoints()

    applied = _apply(
        guest,
        plan("vm", {"/etc/kube/config": {"secret": "kube"}}),
        {"/etc/kube/config": stale},
        checkpoints=checkpoints,
    )

    assert _writes(guest) == []
    healed = RecordedFile(0o600, DECLARER, SecretContent("kube", FileIdentity(*identity)))
    assert checkpoints == [{"/etc/kube/config": healed}]
    assert applied.entries == {"/etc/kube/config": healed}


def test_a_written_secret_records_what_it_was_read_from_and_never_its_value() -> None:
    guest = ModeledGuest()
    files = plan("vm", {"/etc/kube/config": {"secret": "kube"}, "/etc/team.conf": {"text": "team\n"}})

    applied = _apply(guest, files, selected={"kube": "kube--20261211", "other": "unrelated"})

    identity = FileIdentity(*guest.states["/etc/kube/config"]["identity"])
    assert applied.entries["/etc/kube/config"].content == SecretContent("kube", identity, "kube--20261211")
    encoded = json.dumps(encode_files({"vm": applied.entries}).value)
    assert all(hidden not in encoded for hidden in (SECRET_VALUE, digest(SECRET_VALUE.encode()), "unrelated"))


def test_a_secret_plan_without_its_selected_identifiers_is_refused_before_anything_is_sent() -> None:
    guest = ModeledGuest()
    checkpoints = Checkpoints()
    files = plan("vm", {"/etc/kube/config": {"secret": "kube"}, "/etc/team.conf": {"text": "team\n"}})

    with pytest.raises(StateError):
        apply_files(
            guest.files(),
            guest.files(),
            VM_PLACE,
            PreparedFiles(files, {}),
            {"kube": SECRET_VALUE},
            {},
            checkpoints,
        )

    assert (guest.calls, checkpoints) == ([], [])


@pytest.mark.parametrize("selected", ["kube--20261211", None], ids=["now-another", "now-unnamed"])
def test_an_unchanged_secret_file_records_what_it_was_read_from_now_without_a_write(selected: str | None) -> None:
    guest = ModeledGuest()
    identity = FileIdentity(*guest.file("/etc/kube/config", SECRET_VALUE.encode(), mode=0o600))
    before = RecordedFile(0o600, DECLARER, SecretContent("kube", identity, "kube--20260901"))
    after = RecordedFile(0o600, DECLARER, SecretContent("kube", identity, selected))
    checkpoints = Checkpoints()

    applied = _apply(
        guest,
        plan("vm", {"/etc/kube/config": {"secret": "kube"}}),
        {"/etc/kube/config": before},
        selected=None if selected is None else {"kube": selected},
        checkpoints=checkpoints,
    )

    assert _writes(guest) == []
    assert checkpoints == [{"/etc/kube/config": after}]
    assert applied.entries == {"/etc/kube/config": after}


# -- Refusals (R3, R4) ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "blocker"),
    [
        ("directory", Blocker.DIRECTORY),
        ("link", Blocker.LINK),
        ("other", Blocker.OTHER),
        ("denied", Blocker.DENIED),
        ("unreadable", Blocker.UNREADABLE),
    ],
)
@pytest.mark.parametrize("recorded", [False, True], ids=["unrecorded", "recorded"])
def test_a_declared_key_at_anything_but_a_file_is_refused_before_any_write(
    kind: str, blocker: Blocker, recorded: bool
) -> None:
    guest = ModeledGuest()
    guest.states["/etc/b.conf"] = _refused(kind)
    files = plan("vm", {"/etc/a.conf": {"text": "a\n"}, "/etc/b.conf": {"text": "b\n"}})
    checkpoints = Checkpoints()

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(guest, files, {"/etc/b.conf": _text_record(b"b\n")} if recorded else None, checkpoints=checkpoints)

    assert (refused.value.path, refused.value.blocker) == ("/etc/b.conf", blocker)
    assert (_writes(guest), checkpoints) == ([], [])


@pytest.mark.parametrize("recorded", [False, True], ids=["unrecorded", "recorded"])
def test_a_vm_key_reaching_a_forbidden_place_by_identity_is_refused(recorded: bool) -> None:
    # A bind mount of an agent's whole home elsewhere: /srv/alias is /home/agt-a1 by device and inode.
    guest = ModeledGuest()
    guest.reaches["/srv/alias/notes"] = ["/home"]

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(
            guest,
            plan("vm", {"/srv/alias/notes": {"text": "n\n"}}),
            {"/srv/alias/notes": _text_record(b"n\n")} if recorded else None,
        )

    assert refused.value.blocker is Blocker.FORBIDDEN
    assert _writes(guest) == []


def test_a_vm_key_at_the_file_lock_is_refused_and_a_recorded_one_there_is_dropped_untouched(
    captured_output: CapturedOutput,
) -> None:
    guest = ModeledGuest()
    lock = file_program.LOCK_PATH
    guest.file(lock, b"", mode=0o644)

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(guest, plan("vm", {lock: {"text": ""}}))
    assert refused.value.blocker is Blocker.FORBIDDEN

    applied = _apply(guest, plan("vm", {}), {lock: _text_record(b"")})

    assert (applied.entries, applied.dropped, applied.removed) == ({}, (lock,), ())
    assert guest.operations("remove_if") == []
    assert lock in guest.states
    assert any(lock in warning for warning in captured_output.warnings)


def test_a_workspace_key_through_a_link_is_refused() -> None:
    guest = ModeledGuest()
    guest.states["/srv/ws/team/notes.md"] = {"kind": "link"}
    place = FilesPlace("workspace", "/srv/ws/team", "admin", "ws-team", False, ())

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(guest, plan("workspace", {"notes.md": {"text": "n\n"}}), place=place)

    assert refused.value.blocker is Blocker.LINK


# -- Retirement (R6) ------------------------------------------------------------------------


def test_an_undeclared_recorded_file_holding_its_digest_is_removed_and_recorded_gone() -> None:
    guest = ModeledGuest()
    guest.file("/etc/old.conf", b"old\n", mode=0o644)
    checkpoints = Checkpoints()

    applied = _apply(guest, plan("vm", {}), {"/etc/old.conf": _text_record(b"old\n")}, checkpoints=checkpoints)

    assert [params["expected"] for _, params in guest.operations("remove_if")] == [digest(b"old\n")]
    assert "/etc/old.conf" not in guest.states
    assert (applied.removed, checkpoints) == (("/etc/old.conf",), [{}])


def test_an_undeclared_recorded_secret_is_removed_by_its_identity() -> None:
    guest = ModeledGuest()
    identity = guest.file("/etc/kube/config", SECRET_VALUE.encode(), mode=0o600)
    recorded = RecordedFile(0o600, DECLARER, SecretContent("kube", FileIdentity(*identity)))

    applied = _apply(guest, plan("vm", {}), {"/etc/kube/config": recorded})

    [(_, params)] = guest.operations("remove_if")
    assert (params["identity"], params["expected"]) == (list(identity), None)
    assert applied.removed == ("/etc/kube/config",)


@pytest.mark.parametrize("change", ["edited", "recreated"])
def test_an_undeclared_secret_edited_in_place_or_recreated_is_dropped_and_left(
    change: str, captured_output: CapturedOutput
) -> None:
    guest = ModeledGuest()
    identity = guest.file("/etc/kube/config", SECRET_VALUE.encode(), mode=0o600)
    recorded = RecordedFile(0o600, DECLARER, SecretContent("kube", FileIdentity(*identity)))
    # Either change gives the file another identity: a new change time, or a new inode.
    guest.file("/etc/kube/config", b"rotated" if change == "edited" else SECRET_VALUE.encode(), mode=0o600)

    applied = _apply(guest, plan("vm", {}), {"/etc/kube/config": recorded})

    assert (applied.entries, applied.dropped) == ({}, ("/etc/kube/config",))
    assert guest.operations("remove_if") == []
    assert "/etc/kube/config" in guest.states
    assert any("/etc/kube/config" in warning for warning in captured_output.warnings)


@pytest.mark.parametrize("kind", ["file", "link", "directory", "other", "denied", "unreadable"])
def test_an_undeclared_recorded_key_no_longer_holding_its_file_is_dropped_with_a_warning(
    kind: str, captured_output: CapturedOutput
) -> None:
    guest = ModeledGuest()
    if kind == "file":
        guest.file("/etc/old.conf", b"edited\n", mode=0o644)
    else:
        guest.states["/etc/old.conf"] = _refused(kind)

    applied = _apply(guest, plan("vm", {}), {"/etc/old.conf": _text_record(b"old\n")})

    assert (applied.entries, applied.dropped, guest.operations("remove_if")) == ({}, ("/etc/old.conf",), [])
    assert len([warning for warning in captured_output.warnings if "/etc/old.conf" in warning]) == 1


def test_an_undeclared_recorded_key_already_gone_is_dropped_silently(captured_output: CapturedOutput) -> None:
    guest = ModeledGuest()

    applied = _apply(guest, plan("vm", {}), {"/etc/old.conf": _text_record(b"old\n")})

    assert (applied.entries, applied.dropped) == ({}, ("/etc/old.conf",))
    assert captured_output.warnings == []


def test_the_step_names_each_path_it_writes_adopts_and_removes_once(captured_output: CapturedOutput) -> None:
    guest = ModeledGuest()
    guest.file("/etc/adopted.conf", b"a\n", mode=0o644)
    guest.file("/etc/same.conf", b"s\n", mode=0o644)
    guest.file("/etc/old.conf", b"o\n", mode=0o644)
    declared = {name: {"text": text} for name, text in [("/etc/adopted.conf", "a\n"), ("/etc/same.conf", "s\n")]}
    declared["/etc/new.conf"] = {"text": "n\n"}
    recorded = {"/etc/same.conf": _text_record(b"s\n"), "/etc/old.conf": _text_record(b"o\n")}

    applied = _apply(guest, plan("vm", declared), recorded)

    assert (applied.written, applied.adopted, applied.removed) == (
        ("/etc/new.conf",),
        ("/etc/adopted.conf",),
        ("/etc/old.conf",),
    )
    assert applied.changed
    for path in ("/etc/new.conf", "/etc/adopted.conf", "/etc/old.conf"):
        assert len([line for line in captured_output.info if path in line]) == 1
    assert not any("/etc/same.conf" in line for line in captured_output.info)


def test_a_step_with_nothing_to_change_reports_no_change(captured_output: CapturedOutput) -> None:
    guest = ModeledGuest()
    guest.file("/etc/same.conf", b"s\n", mode=0o644)

    applied = _apply(guest, plan("vm", {"/etc/same.conf": {"text": "s\n"}}), {"/etc/same.conf": _text_record(b"s\n")})

    assert not applied.changed
    assert captured_output.info == []


def test_nothing_declared_and_nothing_recorded_sends_no_request() -> None:
    guest = ModeledGuest()

    applied = _apply(guest, plan("vm", {}))

    assert (guest.calls, applied.entries) == ([], {})


# -- Failure part way (R6) ------------------------------------------------------------------


def test_a_write_that_fails_part_way_leaves_each_earlier_change_recorded() -> None:
    guest = ModeledGuest()
    guest.failures["write_if", "/etc/b.conf"] = file_program.EXIT_CONFLICT
    checkpoints = Checkpoints()

    with pytest.raises(FileConflict):
        _apply(
            guest, plan("vm", {"/etc/a.conf": {"text": "a\n"}, "/etc/b.conf": {"text": "b\n"}}), checkpoints=checkpoints
        )

    assert checkpoints == [{"/etc/a.conf": _text_record(b"a\n")}]


def test_a_write_the_writer_may_not_open_fails_as_a_denial_naming_it_after_the_earlier_changes() -> None:
    guest = ModeledGuest()
    guest.failures["write_if", "/etc/b.conf"] = file_program.EXIT_DENIED
    guest.file("/etc/old.conf", b"old\n", mode=0o644)
    checkpoints = Checkpoints()

    with pytest.raises(PathRefused) as refused:
        _apply(
            guest,
            plan("vm", {"/etc/a.conf": {"text": "a\n"}, "/etc/b.conf": {"text": "b\n"}}),
            {"/etc/gone.conf": _text_record(b"gone\n"), "/etc/old.conf": _text_record(b"old\n")},
            checkpoints=checkpoints,
        )

    assert refused.value.path == "/etc/b.conf"
    # The vanished key is dropped first, then the first write is recorded; the removal never ran.
    assert checkpoints == [
        {"/etc/old.conf": _text_record(b"old\n")},
        {"/etc/old.conf": _text_record(b"old\n"), "/etc/a.conf": _text_record(b"a\n")},
    ]
    assert "/etc/old.conf" in guest.states


def test_a_removal_that_fails_part_way_leaves_each_earlier_change_recorded() -> None:
    guest = ModeledGuest()
    guest.file("/etc/a.conf", b"a\n", mode=0o644)
    guest.file("/etc/b.conf", b"b\n", mode=0o644)
    guest.failures["remove_if", "/etc/b.conf"] = file_program.EXIT_CONFLICT
    checkpoints = Checkpoints()
    recorded = {"/etc/a.conf": _text_record(b"a\n"), "/etc/b.conf": _text_record(b"b\n")}

    with pytest.raises(FileConflict):
        _apply(guest, plan("vm", {}), recorded, checkpoints=checkpoints)

    assert checkpoints == [{"/etc/b.conf": _text_record(b"b\n")}]


def test_a_direct_checkpoint_replaces_its_component_in_the_owners_record_and_keeps_the_other(db: Database) -> None:
    db.insert_vm("box", site="proxmox", hostname="box")
    admin_files = {".tool": RecordedFile(0o600, DECLARER, PlaintextContent(digest(b"t\n")))}
    write_files(db, "vm", "box", "admin", admin_files, operation="vm-create")
    guest = ModeledGuest()
    guest.failures["write_if", "/etc/b.conf"] = file_program.EXIT_CONFLICT
    files = plan("vm", {"/etc/a.conf": {"text": "a\n"}, "/etc/b.conf": {"text": "b\n"}})

    with pytest.raises(FileConflict):
        apply_files(
            guest.files(),
            guest.files(),
            VM_PLACE,
            PreparedFiles(files, {}),
            {},
            {},
            direct_checkpoint(db, "vm", "box", "vm", operation="vm-reinit"),
        )

    assert read_files(db, "vm", "box") == {"vm": {"/etc/a.conf": _text_record(b"a\n")}, "admin": admin_files}
