"""A stored workspace path that resolves to ``/`` on the guest is refused before recursive work reads it.

Lock planning names trees lexically, so a path reaching ``/`` through a
symbolic link passes it; copy's source archive and rehome's path resolution
refuse it on the guest.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from agentworks.errors import StateError, ValidationError
from agentworks.execution.errors import CommandFailed
from agentworks.execution.results import Completed, Result
from agentworks.workspaces.guest import RESOLVES_TO_ROOT_STATUS, archive_tree
from agentworks.workspaces.manager import copy as copy_manager
from agentworks.workspaces.manager import rehome
from tests.vm_access_support import Admin, RecordingVMAccess

if TYPE_CHECKING:
    from pathlib import Path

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
