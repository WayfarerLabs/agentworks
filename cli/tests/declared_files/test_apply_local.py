"""R3, R4 and R6 at the files step, with the real file program against a real local tree.

The program runs on this machine as the test's own user (``local_files``), so
each place here is owned by that user; root's ownership, failing requests and
bind mounts are modeled in ``test_apply.py``. Linux only, as the file
program's own suites are.
"""

from __future__ import annotations

import getpass
import os
import sys
import time
from typing import TYPE_CHECKING

import pytest

from agentworks.declared_files.apply import (
    AppliedComponent,
    Blocker,
    DeclaredFileRefused,
    apply_files,
    buffered_checkpoint,
)
from agentworks.declared_files.places import FilesPlace
from agentworks.declared_files.prepare import PreparedFiles
from agentworks.declared_files.record import PlaintextContent, RecordedFile, SecretContent
from agentworks.execution.files import FileIdentity
from tests.declared_files._apply_support import DECLARER, digest, plan, split_warnings
from tests.vm_access_support import RecordingVMAccess, local_files

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.declared_files.prepare import FilesPlan
    from agentworks.declared_files.record import ComponentFiles
    from agentworks.execution.files import Files
    from tests.conftest import CapturedOutput

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the file program walks paths with Linux's O_PATH")

SECRET_VALUE = "kube-secret-value"
_TICK = 0.05
"""Longer than the change-time clock's coarsest tick, so a later change moves the change time."""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path.resolve() / "home"
    path.mkdir()
    return path


def _own_group() -> str:
    """This process's primary group, which the local writer may give its files."""
    import grp  # POSIX only, as this module's tests are

    return grp.getgrgid(os.getgid()).gr_name


def _place(root: Path, *, forbidden: tuple[str, ...] = ()) -> FilesPlace:
    return FilesPlace("agent", str(root), getpass.getuser(), None, False, forbidden)


def _identity(path: Path) -> FileIdentity:
    metadata = os.stat(path, follow_symlinks=False)
    return FileIdentity(metadata.st_dev, metadata.st_ino, metadata.st_ctime_ns)


def _writes(files: Files) -> int:
    assert isinstance(files.access, RecordingVMAccess)
    return sum(call.request.args[0] == "write_if" for call in files.access.calls)


def _apply(
    files: Files, place: FilesPlace, declared: FilesPlan, recorded: ComponentFiles | None = None
) -> AppliedComponent:
    contents = PreparedFiles(declared, {}).contents({"kube": SECRET_VALUE})
    return apply_files(files, files, place, declared, contents, recorded or {}, buffered_checkpoint)


def test_a_declared_secret_is_written_private_and_recorded_by_the_identity_it_has(home: Path) -> None:
    files = local_files()

    applied = _apply(files, _place(home), plan("agent", {".kube/config": {"secret": "kube"}}))

    written = home / ".kube" / "config"
    assert written.read_text() == SECRET_VALUE
    assert written.stat().st_mode & 0o7777 == 0o600
    assert applied.entries == {".kube/config": RecordedFile(0o600, DECLARER, SecretContent("kube", _identity(written)))}


def test_an_unrecorded_matching_file_is_adopted_by_its_observed_identity_without_a_write(home: Path) -> None:
    existing = home / "token"
    existing.write_text(SECRET_VALUE)
    existing.chmod(0o600)
    files = local_files()

    applied = _apply(files, _place(home), plan("agent", {"token": {"secret": "kube"}}))

    assert _writes(files) == 0
    assert applied.entries["token"].content == SecretContent("kube", _identity(existing))


def test_an_unrecorded_matching_file_with_another_mode_is_rewritten_to_the_scopes_mode(home: Path) -> None:
    existing = home / "notes"
    existing.write_text("n\n")
    existing.chmod(0o755)
    files = local_files()

    applied = _apply(files, _place(home), plan("agent", {"notes": {"text": "n\n"}}))

    assert existing.stat().st_mode & 0o7777 == 0o600
    assert applied.written == ("notes",)


def test_the_parents_a_write_creates_draw_one_warning_and_existing_ones_none(
    home: Path, captured_output: CapturedOutput
) -> None:
    files = local_files()
    _apply(files, _place(home), plan("agent", {"a/b/one": {"text": "1\n"}, "a/b/two": {"text": "2\n"}}))
    creating = split_warnings(captured_output.warnings, "agent", getpass.getuser())[0]
    captured_output.warnings.clear()

    _apply(files, _place(home), plan("agent", {"a/b/three": {"text": "3\n"}}))
    existing = split_warnings(captured_output.warnings, "agent", getpass.getuser())[0]

    # Creating the parents and writing new files is two warnings; writing a new file beside them is one.
    assert (len(creating), len(existing)) == (2, 1)
    assert {(home / "a").stat().st_mode & 0o7777, (home / "a" / "b").stat().st_mode & 0o7777} == {0o700}


def test_an_unrecorded_file_with_other_content_is_refused_and_left_as_it_is(home: Path) -> None:
    existing = home / "notes"
    existing.write_text("the operator's\n")
    files = local_files()

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(files, _place(home), plan("agent", {"notes": {"text": "n\n"}, "a-first": {"text": "a\n"}}))

    assert (refused.value.path, refused.value.blocker) == (str(existing), Blocker.FILE)
    assert existing.read_text() == "the operator's\n"
    assert (_writes(files), (home / "a-first").exists()) == (0, False)


@pytest.mark.parametrize("linked", ["component", "root"])
def test_an_account_key_through_a_link_is_refused(tmp_path: Path, home: Path, linked: str) -> None:
    real = home / "real"
    real.mkdir()
    (home / "alias").symlink_to(real)
    root = home
    if linked == "root":
        root = tmp_path.resolve() / "linked-home"
        root.symlink_to(home)
    files = local_files()

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(files, _place(root), plan("agent", {"alias/f" if linked == "component" else "f": {"text": "x\n"}}))

    assert refused.value.blocker is Blocker.LINK
    assert _writes(files) == 0


def test_a_vm_key_reaching_a_forbidden_place_through_a_link_to_it_is_refused_by_identity(tmp_path: Path) -> None:
    # The forbidden place is spelled through a link; the key names the directory it resolves to.
    real = tmp_path.resolve() / "workspaces"
    real.mkdir()
    alias = tmp_path.resolve() / "configured-workspaces"
    alias.symlink_to(real)
    place = FilesPlace("vm", "/", getpass.getuser(), _own_group(), False, (str(alias),))
    files = local_files()
    key = str(real / "team" / "notes")

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(files, place, plan("vm", {key: {"text": "x\n"}}))

    assert refused.value.blocker is Blocker.FORBIDDEN
    assert not (real / "team").exists()


def test_an_undeclared_recorded_file_is_removed_and_its_parents_kept(home: Path) -> None:
    files = local_files()
    _apply(files, _place(home), plan("agent", {"a/b/c": {"text": "c\n"}}))

    applied = _apply(
        files,
        _place(home),
        plan("agent", {}),
        {"a/b/c": RecordedFile(0o600, DECLARER, PlaintextContent(digest(b"c\n")))},
    )

    assert applied.removed == ("a/b/c",)
    assert not (home / "a" / "b" / "c").exists()
    assert (home / "a" / "b").is_dir()


def test_an_undeclared_recorded_link_is_dropped_and_left(home: Path, captured_output: CapturedOutput) -> None:
    (home / "target").write_text("c\n")
    (home / "c").symlink_to(home / "target")
    files = local_files()

    applied = _apply(
        files, _place(home), plan("agent", {}), {"c": RecordedFile(0o600, DECLARER, PlaintextContent(digest(b"c\n")))}
    )

    assert (applied.entries, applied.dropped) == ({}, ("c",))
    assert (home / "c").is_symlink()
    assert len(captured_output.warnings) == 1


@pytest.mark.parametrize("change", ["edited", "recreated"])
def test_an_undeclared_secret_changed_since_its_write_is_dropped_not_removed(
    home: Path, change: str, captured_output: CapturedOutput
) -> None:
    files = local_files()
    written = _apply(files, _place(home), plan("agent", {"token": {"secret": "kube"}}))
    token = home / "token"
    time.sleep(_TICK)
    if change == "edited":
        with token.open("r+") as edited:
            edited.write("K")
    else:
        token.unlink()
        token.write_text(SECRET_VALUE)

    applied = _apply(files, _place(home), plan("agent", {}), dict(written.entries))

    assert (applied.dropped, applied.removed) == (("token",), ())
    assert token.exists()
    assert len(split_warnings(captured_output.warnings, "agent", getpass.getuser())[1]) == 1
