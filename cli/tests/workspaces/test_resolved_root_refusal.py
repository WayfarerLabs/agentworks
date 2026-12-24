"""A stored workspace path that resolves to ``/`` on the guest is refused before recursive work reads it.

Lock planning names trees lexically, so a path reaching ``/`` through a
symbolic link passes it; copy, rehome, and repair refuse it on the guest.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from agentworks.errors import StateError, ValidationError
from agentworks.execution.errors import CommandFailed
from agentworks.execution.requests import Command
from agentworks.execution.results import Completed, Result
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.workspaces.acls import repair_workspace_acl_commands
from agentworks.workspaces.guest import RESOLVES_TO_ROOT_STATUS, archive_tree, repair_tree_command
from agentworks.workspaces.manager import copy as copy_manager
from agentworks.workspaces.manager import rehome
from agentworks.workspaces.manager.repair import repair_workspace
from tests.vm_access_support import Admin, RecordingVMAccess
from tests.workspaces._lifecycle_support import Guest, reachable, repair_argv, route, seed, seed_vm_only
from tests.workspaces._lifecycle_support import make_config as make_config
from tests.workspaces._lifecycle_support import stub_ssh_identity as stub_ssh_identity

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.db import Database
    from tests.vm_access_support import Call

SHELLS = [
    pytest.param(("dash",), id="dash"),
    pytest.param(("bash", "--posix"), id="bash-posix"),
]
"""The shells a guest's ``/bin/sh`` may be: they disagree on how ``pwd -P`` spells ``/``."""


def _run_archive(shell: tuple[str, ...], path: str, tmp_path: Path) -> subprocess.CompletedProcess[bytes]:
    """Run the archive program locally under ``shell``, with a ``tar`` that only reports where it ran."""
    if sys.platform == "win32":
        pytest.skip("runs the guest program under a POSIX shell")
    executable = shutil.which(shell[0])
    if executable is None:
        pytest.skip(f"{shell[0]} is not installed")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_tar = bin_dir / "tar"
    fake_tar.write_text(f'#!{executable}\necho "tar in $(pwd -P)"\n')
    fake_tar.chmod(0o755)
    return subprocess.run(
        [executable, *shell[1:], "-c", archive_tree(path).source],
        capture_output=True,
        env={"PATH": str(bin_dir)},
        check=False,
    )


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("spelling", ["front", "front/", "front/.", "front/..", "front/etc/.."])
def test_the_archive_program_refuses_a_directory_that_resolves_to_the_root(
    tmp_path: Path, shell: tuple[str, ...], spelling: str
) -> None:
    (tmp_path / "front").symlink_to("/")
    finished = _run_archive(shell, f"{tmp_path}/{spelling}", tmp_path)
    assert finished.returncode == RESOLVES_TO_ROOT_STATUS
    assert finished.stdout == b""


@pytest.mark.parametrize("shell", SHELLS)
def test_the_archive_program_archives_the_directory_it_entered(tmp_path: Path, shell: tuple[str, ...]) -> None:
    tree = tmp_path / "tree"
    tree.mkdir()
    (tmp_path / "front").symlink_to(tree)
    finished = _run_archive(shell, str(tmp_path / "front"), tmp_path)
    assert finished.returncode == 0
    assert finished.stdout.decode().strip() == f"tar in {os.path.realpath(tree)}"


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("spelling", ["/", "front", "front/etc/.."])
def test_every_repair_tree_request_refuses_root(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    shell: tuple[str, ...],
    spelling: str,
) -> None:
    if sys.platform != "linux":
        pytest.skip("runs Linux guest requests")
    interpreter = shutil.which(shell[0])
    if interpreter is None:
        pytest.skip(f"{shell[0]} is not installed")
    (tmp_path / "front").symlink_to("/")
    path = str(tmp_path / spelling)
    seed_vm_only(db)
    db.insert_workspace("ws1", vm_name="box", workspace_path=path, template="default", linux_group="ws-ws1")
    fake = Guest()
    route(monkeypatch, fake)
    reachable(monkeypatch, True)
    repair_workspace(db, make_config(), "ws1", interaction=TtyInteractionPolicy.REFUSE)

    # The recording guest lets us exercise every generated request in isolation,
    # including requests after the first one would stop its phase.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tools = {"chown", "chmod", "find", "setfacl", "getfacl"}
    for name in tools:
        stub = bin_dir / name
        stub.write_text(f'#!{interpreter}\nprintf "%s\\n" "$0"\n')
        stub.chmod(0o755)
    tree_requests = [
        request for request in fake.requests if isinstance(request, Command) and repair_argv(request)[0] in tools
    ]
    assert len(tree_requests) == 8
    for request in tree_requests:
        args = request.argv
        if args[0] == "/bin/sh":
            args = (interpreter, *shell[1:], *args[1:])
        result = subprocess.run(args, cwd=request.cwd, env={"PATH": str(bin_dir)}, capture_output=True, check=False)
        assert result.returncode == RESOLVES_TO_ROOT_STATUS, request.argv
        assert result.stdout == b""


@pytest.mark.parametrize("operation", ["chown", "getfacl", "setfacl"])
def test_repair_reports_root_refusal_as_a_workspace_failure(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    guest = Guest()
    recorder = route(monkeypatch, guest)
    seed(db)
    reachable(monkeypatch, True)

    def answer(call: Call) -> Result:
        argv = repair_argv(call.request)
        if argv[:1] == (operation,) or (operation == "setfacl" and argv[:1] == ("find",) and operation in argv):
            return Result(Completed(RESOLVES_TO_ROOT_STATUS))
        return guest.answer(call)

    recorder.answer = answer
    with pytest.raises(StateError) as refused:
        repair_workspace(db, make_config(), "ws1", interaction=TtyInteractionPolicy.REFUSE)

    assert refused.value.entity_kind == "workspace"
    assert refused.value.entity_name == "ws1"
    assert isinstance(refused.value.__cause__, CommandFailed)
    assert refused.value.__cause__.status == RESOLVES_TO_ROOT_STATUS


def _guest_command(request: Command) -> str:
    return subprocess.run(request.argv, cwd=request.cwd, capture_output=True, check=True, text=True).stdout


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("setfacl") is None or shutil.which("getfacl") is None,
    reason="requires POSIX ACL tools on Linux",
)
def test_repair_preserves_the_tools_final_symlink_behaviors(tmp_path: Path) -> None:
    directory = tmp_path / "tree"
    directory.mkdir()
    child = directory / "child"
    child.mkdir()
    child.chmod(0o755)
    link = tmp_path / "front"
    link.symlink_to(directory)
    original_link = link.lstat()
    original_directory = directory.stat()
    original_child = child.stat()
    _guest_command(Command(("setfacl", "-d", "-m", "o::r-x", str(directory))))
    original_acl = _guest_command(Command(("getfacl", "-n", str(directory))))
    original_default = [line for line in original_acl.splitlines() if line.startswith("default:")]
    assert "default:other::r-x" in original_default

    uid, gid = os.getuid(), os.getgid()
    for command in (
        Command(("chown", "-R", "-c", f"{uid}:{gid}", ".")),
        Command(("chmod", "-c", "2770", ".")),
        Command(("find", ".", "-type", "d", "-exec", "chmod", "-c", "g+s", "{}", "+")),
    ):
        _guest_command(repair_tree_command(str(link), command))
    for command in repair_workspace_acl_commands(str(link)):
        _guest_command(command)
    snapshot = _guest_command(repair_tree_command(str(link), Command(("getfacl", "-R", "-n", "."))))

    repaired_link = link.lstat()
    repaired_directory = directory.stat()
    repaired_child = child.stat()
    assert os.path.samestat(repaired_link, original_link)
    assert link.readlink() == directory
    assert (repaired_link.st_uid, repaired_link.st_gid) == (uid, gid)
    assert (repaired_directory.st_uid, repaired_directory.st_gid) == (
        original_directory.st_uid,
        original_directory.st_gid,
    )
    assert (repaired_child.st_uid, repaired_child.st_gid) == (original_child.st_uid, original_child.st_gid)
    assert stat.S_IMODE(repaired_directory.st_mode) == 0o2770
    assert stat.S_IMODE(repaired_child.st_mode) == 0o755
    assert snapshot.count("# file: ") == 1
    assert [line for line in snapshot.splitlines() if line.startswith("default:")] == original_default


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("setfacl") is None or shutil.which("getfacl") is None,
    reason="requires POSIX ACL tools on Linux",
)
def test_repair_acl_passes_prune_private_clones_at_the_root_and_below_it(tmp_path: Path) -> None:
    workspace = tmp_path / "tree"
    workspace.mkdir()
    nested_clone = workspace / "tree.agentworks-clone-child"
    nested_clone.mkdir()
    top_clone = tmp_path / "tree.agentworks-clone-top"
    top_clone.mkdir()
    clones = (nested_clone, top_clone)
    for clone in clones:
        _guest_command(Command(("setfacl", "-d", "-m", "o::r-x", str(clone))))
    snapshots = [Command(("getfacl", "-n", str(clone))) for clone in clones]
    original_acls = [_guest_command(snapshot) for snapshot in snapshots]
    for tree in (workspace, top_clone):
        for command in repair_workspace_acl_commands(str(tree)):
            _guest_command(command)

    assert "default:other::---" in _guest_command(Command(("getfacl", "-n", str(workspace))))
    assert [_guest_command(snapshot) for snapshot in snapshots] == original_acls


def _pack(status: int, tmp_path: Path) -> Path:
    access = RecordingVMAccess([], Admin())
    access.default_outcome = Result(Completed(status))
    archive = tmp_path / "source.tgz"
    copy_manager._pack(access, "/srv/front/..", archive, "ws1")
    return archive


def test_copy_refuses_a_source_that_resolves_to_the_root(tmp_path: Path) -> None:
    with pytest.raises(StateError):
        _pack(RESOLVES_TO_ROOT_STATUS, tmp_path)


def test_copy_reports_any_other_failed_source_read(tmp_path: Path) -> None:
    with pytest.raises(CommandFailed):
        _pack(2, tmp_path)


@pytest.mark.parametrize(("old", "new"), [("/", "/dst/ws"), ("/srv/ws", "/")])
def test_rehome_counts_the_root_as_overlapping_every_path(old: str, new: str) -> None:
    with pytest.raises(ValidationError):
        rehome._refuse_overlap(old, new, ws_name="ws1")


def test_rehome_still_runs_paths_that_only_share_a_prefix() -> None:
    rehome._refuse_overlap("/srv/ws", "/srv/ws2", ws_name="ws1")


def test_rehome_refuses_a_source_the_guest_resolves_to_the_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rehome, "_is_directory", lambda access, path: True)
    monkeypatch.setattr(rehome, "probe_presence", lambda access, probe, absent_status: None)
    monkeypatch.setattr(rehome, "_resolved_paths", lambda access, old, new: ("/", "/dst/ws"))
    probe = RecordingVMAccess([], Admin())
    with pytest.raises(StateError):
        rehome._refuse_unusable_paths(probe, "/srv/front/..", "/dst/ws", ws_name="ws1")
