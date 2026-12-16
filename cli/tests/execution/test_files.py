"""``Files``: the workstation half of file operations, over a recording access and the L lane."""

from __future__ import annotations

import hashlib
import json
import signal
import sys
from pathlib import Path

import pytest

from agentworks.errors import StateError
from agentworks.execution import file_program
from agentworks.execution.errors import (
    CommandFailed,
    ExecutionIncomplete,
    FileConflict,
    FileContentMismatch,
    FileLockTimeout,
    PathRefusal,
    PathRefused,
    PermissionDenied,
)
from agentworks.execution.files import (
    Absent,
    Denied,
    Directory,
    FileIdentity,
    Files,
    Link,
    ObservedFile,
    ObservedPath,
    OtherType,
    Pruned,
    RegularFile,
    Unreadable,
    guest_path,
)
from agentworks.execution.oplog import format_record
from agentworks.execution.requests import Bytes, PythonProgram
from agentworks.execution.results import Completed, Result, Unknown, UnknownReason
from tests.vm_access_support import Admin, Agent, RecordingVMAccess, account_shell, local_vm_access
from tests.vm_access_support import local_files as recorded_local_files

DIGEST = hashlib.sha256(b"current").hexdigest()
WRITTEN = Result(Completed(0), b"[2049,7,99]\n")
"""A write's reply: the identity of the file it published."""

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="the file program walks paths with Linux's O_PATH")


def recording(*outcomes: Result | BaseException) -> tuple[Files, RecordingVMAccess]:
    access = RecordingVMAccess([], Admin())
    access.run_outcomes = list(outcomes)
    return access.files(deadline=60), access


def operations(access: RecordingVMAccess) -> list[tuple[str, dict]]:
    requests = access.requests()
    assert all(isinstance(request, PythonProgram) and request.deadline == 60 for request in requests)
    return [(request.args[0], json.loads(request.args[1])) for request in requests]  # type: ignore[union-attr]


# -- Status mapping ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status,error",
    [
        (1, CommandFailed),
        (file_program.EXIT_CONFLICT, FileConflict),
        (file_program.EXIT_UNSUITABLE, PathRefused),
        (file_program.EXIT_DENIED, PathRefused),
        (file_program.EXIT_CORRUPT_INPUT, FileContentMismatch),
        (file_program.EXIT_LOCK_TIMEOUT, FileLockTimeout),
        (128 + signal.SIGTERM, CommandFailed),
        (99, CommandFailed),
    ],
)
def test_each_failing_status_raises_its_error(status: int, error: type[Exception]) -> None:
    files, _ = recording(Result(Completed(status)))

    with pytest.raises(error):
        files.write_if("/home/a/file", b"x", expected=None, mode=0o600, parent_mode=0o700)


def test_a_failed_operation_says_whether_its_streams_were_logged() -> None:
    files, _ = recording(Result(Completed(1)), Result(Completed(1)))

    with pytest.raises(CommandFailed) as read:
        files.read("/home/a/file")
    with pytest.raises(CommandFailed) as written:
        files.write("/home/a/file", b"x", mode=0o600, parent_mode=0o700)

    assert (read.value.streams_logged, written.value.streams_logged) == (False, True)


@pytest.mark.parametrize(
    "status,reason",
    [(file_program.EXIT_UNSUITABLE, PathRefusal.UNSUITABLE), (file_program.EXIT_DENIED, PathRefusal.DENIED)],
)
def test_a_refusal_names_the_path_and_its_reason(status: int, reason: PathRefusal) -> None:
    files, _ = recording(Result(Completed(status)))

    with pytest.raises(PathRefused) as refused:
        files.remove_if("/home/a/file", expected=DIGEST)

    assert (refused.value.path, refused.value.reason) == ("/home/a/file", reason)


def test_successful_statuses_and_their_results() -> None:
    stat_reply = json.dumps({"kind": "file", "mode": 0o644, "digest": DIGEST}).encode()
    files, access = recording(
        Result(Completed(0), b"current"),
        Result(Completed(file_program.EXIT_ABSENT)),
        Result(Completed(0), stat_reply),
        Result(Completed(0), b'{"kind": "directory", "mode": null, "digest": null}'),
        Result(Completed(0), b'{"kind": "absent", "mode": null, "digest": null}'),
        Result(Completed(0)),
        Result(Completed(file_program.EXIT_ROOT_RETAINED)),
    )

    assert files.read("/home/a/file") == b"current"
    assert files.read("/home/a/absent") is None
    assert files.stat("/home/a/file") == RegularFile(DIGEST, 0o644)
    assert files.stat("/home/a") == Directory()
    assert files.stat("/home/a/absent") == Absent()
    assert files.prune_empty_parents("/home/a/pkg/x/file", root="/home/a/pkg") is Pruned.COMPLETE
    assert files.prune_empty_parents("/home/a/pkg/x/file", root="/home/a/pkg") is Pruned.ROOT_RETAINED
    reads = [request for request in access.requests() if request.args[0] in ("read", "stat")]  # type: ignore[union-attr]
    assert all(not request.log_streams for request in reads)


@pytest.mark.parametrize("reply", [b"", b"not json", b'{"kind": "file", "mode": 420, "digest": "short"}'])
def test_an_unreadable_stat_reply_is_an_external_error(reply: bytes) -> None:
    from agentworks.errors import ExternalError

    files, _ = recording(Result(Completed(0), reply))

    with pytest.raises(ExternalError):
        files.stat("/home/a/file")


def test_an_incomplete_outcome_raises_its_transport_error() -> None:
    files, _ = recording(Result(Unknown(UnknownReason.DEADLINE)))

    with pytest.raises(ExecutionIncomplete):
        files.write_if("/home/a/file", b"x", expected=None, mode=0o600, parent_mode=0o700)


def test_the_operation_log_holds_no_content_and_no_digest_or_length_of_it() -> None:
    files, access = recording(WRITTEN, WRITTEN, Result(Completed(0)))

    files.write_if("/home/a/file", b"secret content", expected=DIGEST, mode=0o640, parent_mode=0o750, group="ws")
    files.write("/home/a/file", b"secret content", mode=0o640, parent_mode=0o750, owner="a", group="ws")
    files.remove_if("/home/a/file", expected=DIGEST)

    records = "".join(format_record(request, Result(Completed(0)), label="file") for request in access.requests())
    assert "/home/a/file" in records
    for secret in ("secret content", DIGEST, hashlib.sha256(b"secret content").hexdigest()):
        assert secret not in records
    for request in access.requests():
        assert isinstance(request, PythonProgram)
        assert "size" not in json.loads(request.args[1])


# -- Identities ----------------------------------------------------------------------------------


def test_writes_return_the_identity_the_program_printed() -> None:
    files, _ = recording(WRITTEN, WRITTEN)

    conditional = files.write_if("/home/a/file", b"x", expected=None, mode=0o600, parent_mode=0o700)
    unconditional = files.write("/home/a/file", b"x", mode=0o600, parent_mode=0o700)

    assert conditional == unconditional == FileIdentity(2049, 7, 99)


@pytest.mark.parametrize("reply", [b"", b"[1, 2]", b"[1, 2, -3]", b"[1, 2, true]", b'{"dev": 1}'])
def test_an_unreadable_write_reply_is_an_external_error(reply: bytes) -> None:
    from agentworks.errors import ExternalError

    files, _ = recording(Result(Completed(0), reply))

    with pytest.raises(ExternalError):
        files.write_if("/home/a/file", b"x", expected=None, mode=0o600, parent_mode=0o700)


def test_remove_if_by_identity_sends_the_identity_and_no_digest() -> None:
    files, access = recording(Result(Completed(0)))

    files.remove_if("/home/a/file", identity=FileIdentity(2049, 7, 99))

    request = access.requests()[0]
    assert isinstance(request, PythonProgram) and isinstance(request.stdin, Bytes)
    assert json.loads(request.args[1]) == {"path": "/home/a/file", "identity": [2049, 7, 99]}
    assert json.loads(request.stdin.data) == {"expected": None}


def test_remove_if_takes_exactly_one_of_a_digest_and_an_identity() -> None:
    files, access = recording()

    with pytest.raises(TypeError):
        files.remove_if("/home/a/file")  # type: ignore[call-overload]
    with pytest.raises(TypeError):
        files.remove_if("/home/a/file", expected=DIGEST, identity=FileIdentity(1, 2, 3))  # type: ignore[call-overload]
    assert access.requests() == []


# -- Observe ------------------------------------------------------------------------------------


def _observe_reply(*states: dict, uid: int | None = 0, gid: int | None = None) -> Result:
    return Result(Completed(0), json.dumps({"uid": uid, "gid": gid, "paths": list(states)}).encode() + b"\n")


def test_observe_sends_its_batch_on_stdin_and_keeps_its_reply_out_of_the_log() -> None:
    files, access = recording(_observe_reply({"kind": "absent", "missing_parents": 0, "reaches": []}))

    files.observe(["/srv/ws/file", "/srv/ws/file"], forbidden=["/srv/ws"], owner="root", group="root", elevated=True)

    (call,) = access.calls
    request = call.request
    assert isinstance(request, PythonProgram) and isinstance(request.stdin, Bytes)
    assert "/srv/ws" not in "".join(request.args)
    assert json.loads(request.stdin.data) == {"paths": ["/srv/ws/file"], "forbidden": ["/srv/ws"]}
    assert (request.elevated, request.log_streams) == (True, False)
    assert call.options["stdout"].limit == 64 * 1_048_576


def test_observe_decodes_each_state_and_names_the_places_reached() -> None:
    file_state = {
        "kind": "file",
        "mode": 0o600,
        "uid": 0,
        "gid": 0,
        "identity": [2049, 7, 99],
        "digest": DIGEST,
        "reaches": [1],
    }
    absent = {"kind": "absent", "missing_parents": 0, "reaches": []}
    kinds = ["directory", "link", "other", "denied"]
    unreadable = {"kind": "unreadable", "error": "ENAMETOOLONG", "reaches": []}
    files, _ = recording(
        _observe_reply(file_state, absent, *({"kind": kind, "reaches": []} for kind in kinds), unreadable, gid=7)
    )
    paths = ["/a/file", "/a/absent", "/a/dir", "/a/link", "/a/other", "/a/denied", "/a/unreadable"]

    observation = files.observe(paths, forbidden=["/srv/ws", "/etc/grant"], owner="root", group="adm")

    assert observation.uid == 0 and observation.gid == 7
    assert observation.paths == {
        "/a/file": ObservedPath(ObservedFile(DIGEST, 0o600, 0, 0, FileIdentity(2049, 7, 99)), ("/etc/grant",)),
        "/a/absent": ObservedPath(Absent(), ()),
        "/a/dir": ObservedPath(Directory(), ()),
        "/a/link": ObservedPath(Link(), ()),
        "/a/other": ObservedPath(OtherType(), ()),
        "/a/denied": ObservedPath(Denied(), ()),
        "/a/unreadable": ObservedPath(Unreadable("ENAMETOOLONG"), ()),
    }


@pytest.mark.parametrize(("missing", "parents"), [(0, ()), (1, ("/a/b",)), (2, ("/a", "/a/b"))])
def test_observe_names_each_missing_parent_of_an_absent_path_outermost_first(
    missing: int, parents: tuple[str, ...]
) -> None:
    files, _ = recording(_observe_reply({"kind": "absent", "missing_parents": missing, "reaches": []}))

    observation = files.observe(["/a/b/file"])

    assert observation.paths["/a/b/file"] == ObservedPath(Absent(), (), parents)


@pytest.mark.parametrize(
    "state",
    [
        {"kind": "socket", "reaches": []},
        {"kind": "absent", "missing_parents": 0, "reaches": [2]},
        {"kind": "absent", "missing_parents": 0},
        {"kind": "absent", "reaches": []},
        {"kind": "absent", "missing_parents": 2, "reaches": []},
        {"kind": "absent", "missing_parents": -1, "reaches": []},
        {"kind": "unreadable", "reaches": []},
        {"kind": "unreadable", "error": "", "reaches": []},
        {"kind": "unreadable", "error": "E\nIO", "reaches": []},
        {"kind": "file", "mode": 0o600, "uid": 0, "gid": 0, "identity": [1, 2], "digest": DIGEST, "reaches": []},
        {"kind": "file", "mode": 0o600, "uid": -1, "gid": 0, "identity": [1, 2, 3], "digest": DIGEST, "reaches": []},
        {"kind": "file", "mode": 0o600, "uid": 0, "gid": 0, "identity": [1, 2, 3], "digest": "short", "reaches": []},
    ],
)
def test_an_unreadable_observe_reply_is_an_external_error(state: dict) -> None:
    from agentworks.errors import ExternalError

    files, _ = recording(_observe_reply(state), _observe_reply(state, state))

    with pytest.raises(ExternalError):
        files.observe(["/a/file"], forbidden=["/srv/ws"])
    with pytest.raises(ExternalError):
        files.observe(["/a/file"], forbidden=["/srv/ws"])


def test_a_failed_observe_raises_without_its_streams() -> None:
    files, _ = recording(Result(Completed(1)))

    with pytest.raises(CommandFailed) as failed:
        files.observe(["/a/file"])

    assert failed.value.streams_logged is False


# -- Update ------------------------------------------------------------------------------------


def test_an_update_to_what_was_read_sends_nothing_and_reports_no_write() -> None:
    files, access = recording()

    wrote = files.update("/etc/x", b"same", observed=b"same", mode=0o644, parent_mode=0o755, elevated=True)

    assert wrote is False
    assert access.requests() == []


@linux_only
def test_an_update_publishes_against_the_digest_of_what_was_read(tmp_path: Path) -> None:
    files = recorded_local_files()
    present, absent = tmp_path / "present", tmp_path / "absent" / "file"
    present.write_bytes(b"read")

    assert files.update(str(present), b"new", observed=b"read", mode=0o640, parent_mode=0o700) is True
    assert files.update(str(absent), b"made", observed=None, mode=0o600, parent_mode=0o700) is True

    assert (present.read_bytes(), absent.read_bytes()) == (b"new", b"made")


@linux_only
def test_an_update_over_a_file_changed_since_the_read_conflicts_and_keeps_the_other_writers_bytes(
    tmp_path: Path,
) -> None:
    files = recorded_local_files()
    destination = tmp_path / "file"
    destination.write_bytes(b"read")
    destination.write_bytes(b"another writer's")
    created = tmp_path / "created"
    created.write_bytes(b"appeared after the read")

    with pytest.raises(FileConflict):
        files.update(str(destination), b"ours", observed=b"read", mode=0o644, parent_mode=0o755)
    with pytest.raises(FileConflict):
        files.update(str(created), b"ours", observed=None, mode=0o644, parent_mode=0o755)

    assert destination.read_bytes() == b"another writer's"
    assert created.read_bytes() == b"appeared after the read"


def test_a_conflicting_update_is_sent_once() -> None:
    files, access = recording(Result(Completed(file_program.EXIT_CONFLICT)))

    with pytest.raises(FileConflict):
        files.update("/etc/x", b"ours", observed=b"read", mode=0o644, parent_mode=0o755)

    assert [operation for operation, _ in operations(access)] == ["write_if"]


# -- Refusals before dispatch ------------------------------------------------------------------


@pytest.mark.parametrize("path", ["relative", "/a//b", "/a/./b", "/a/../b", "/a/", "/a/b\n", ""])
def test_unnormalized_paths_are_refused_before_dispatch(path: str) -> None:
    files, access = recording()

    with pytest.raises(StateError):
        files.read(path)
    with pytest.raises(StateError):
        guest_path(path)
    assert access.requests() == []


def test_prune_refuses_a_root_that_is_not_a_proper_ancestor() -> None:
    files, access = recording()

    for root in ("/home/a/pkg/file", "/home/b"):
        with pytest.raises(StateError):
            files.prune_empty_parents("/home/a/pkg/file", root=root)
    assert access.requests() == []


def test_an_agent_access_refuses_an_elevated_file_operation_before_dispatch() -> None:
    from agentworks.execution.access import VMAccess

    access = VMAccess(
        vm_name="box",
        host="100.64.0.9",
        user="worker",
        identity=Agent("worker", "worker"),
        identity_file=Path("/nonexistent/key"),
    )

    with pytest.raises(PermissionDenied):
        access.files().write_if("/etc/x", b"x", expected=None, mode=0o644, parent_mode=0o755, elevated=True)
    with pytest.raises(PermissionDenied):
        access.files().write("/etc/x", b"x", mode=0o644, parent_mode=0o755, elevated=True)
    with pytest.raises(PermissionDenied):
        access.files().update("/etc/x", b"x", observed=None, mode=0o644, parent_mode=0o755, elevated=True)
    with pytest.raises(PermissionDenied):
        access.files().ensure_directory("/home/other/.ssh", mode=0o700, owner="other", elevated=True)


# -- Over the L lane ------------------------------------------------------------------------------


@pytest.fixture
def local_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Files:
    if sys.platform != "linux":
        pytest.skip("the L lane runs agw-launch, a Linux guest program, on this machine")
    return local_vm_access(monkeypatch, home=tmp_path, shell=account_shell(tmp_path)).files(deadline=60)


def test_operations_round_trip_on_a_real_filesystem(local_files: Files, tmp_path: Path) -> None:
    package = tmp_path / "package"
    destination = package / "nested" / "file"

    written = local_files.write_if(str(destination), b"first", expected=None, mode=0o640, parent_mode=0o700)
    first = hashlib.sha256(b"first").hexdigest()
    metadata = destination.stat()
    assert written == FileIdentity(metadata.st_dev, metadata.st_ino, metadata.st_ctime_ns)
    observed = local_files.observe([str(destination)], forbidden=[str(package)]).paths[str(destination)]
    assert observed == ObservedPath(
        ObservedFile(first, 0o640, metadata.st_uid, metadata.st_gid, written), (str(package),)
    )
    assert local_files.read(str(destination)) == b"first"
    assert local_files.stat(str(destination)) == RegularFile(first, 0o640)
    assert local_files.stat(str(destination.parent)) == Directory()
    with pytest.raises(FileConflict):
        local_files.write_if(str(destination), b"second", expected=None, mode=0o640, parent_mode=0o700)
    local_files.remove_if(str(destination), expected=first)
    assert local_files.prune_empty_parents(str(destination), root=str(package)) is Pruned.COMPLETE
    assert not package.exists()
    local_files.ensure_directory(str(package / "made"), mode=0o700)
    assert local_files.stat(str(package / "made")) == Directory()
    local_files.write(str(package / "written"), b"whatever was there", mode=0o644, parent_mode=0o700)
    replaced = local_files.write(str(package / "written"), b"replaced", mode=0o600, parent_mode=0o700)
    assert local_files.stat(str(package / "written")) == RegularFile(hashlib.sha256(b"replaced").hexdigest(), 0o600)
    local_files.remove_if(str(package / "written"), identity=replaced)
    assert not (package / "written").exists()


def test_programs_run_on_this_machine_take_the_private_lock(
    local_files: Files, file_lock_path: Path, tmp_path: Path
) -> None:
    for name, files in (("lane", local_files), ("recorded", recorded_local_files())):
        file_lock_path.unlink(missing_ok=True)

        files.write_if(str(tmp_path / name), b"content", expected=None, mode=0o600, parent_mode=0o700)

        assert file_lock_path.is_file()


def test_a_link_is_refused_as_unsuitable(local_files: Files, tmp_path: Path) -> None:
    (tmp_path / "target").write_bytes(b"target")
    (tmp_path / "link").symlink_to(tmp_path / "target")

    with pytest.raises(PathRefused) as refused:
        local_files.read(str(tmp_path / "link"))

    assert refused.value.reason is PathRefusal.UNSUITABLE


def test_an_observe_batch_past_one_argument_s_cap_and_one_mib_of_reply_is_one_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    if sys.platform != "linux":
        pytest.skip("the L lane runs agw-launch, a Linux guest program, on this machine")
    from agentworks.execution.envelope import MAX_STRING_BYTES
    from agentworks.execution.requests import CAPTURE_LIMIT_BYTES

    logged: list[tuple[object, Result]] = []
    access = local_vm_access(
        monkeypatch, home=tmp_path, shell=account_shell(tmp_path), log=lambda *record: logged.append(record)
    )
    tree = tmp_path / ("batch-" + "d" * 100)
    tree.mkdir()
    paths = []
    for index in range(6000):
        (tree / f"file-{index:05}").write_bytes(b"x")
        paths.append(str(tree / f"file-{index:05}"))
    assert len("".join(paths)) > MAX_STRING_BYTES

    observation = access.files(deadline=120).observe(paths)

    ((request, result),) = logged
    assert isinstance(request, PythonProgram)
    assert len(result.stdout) > CAPTURE_LIMIT_BYTES
    assert str(tree) not in "".join(request.args)
    assert list(observation.paths) == paths
    assert {type(observed.state) for observed in observation.paths.values()} == {ObservedFile}
