"""Literal copy placement, archive boundaries, metadata, and staged I/O lifecycle."""

from __future__ import annotations

import io
import os
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO

import pytest

from agentworks.errors import ExternalError, NotFoundError, ValidationError
from agentworks.execution import copy_program
from agentworks.execution.copy import check_local_copy, copy_paths
from agentworks.execution.requests import FromFile, PythonProgram, ToFile
from agentworks.execution.results import Completed, Result
from agentworks.scp import CopyOperands, parse_operands
from tests.conftest import requires_symlinks

pytestmark = pytest.mark.windows


@pytest.mark.parametrize("upload", [True, False])
@pytest.mark.parametrize("local", ["plain", "./a:b", "dir/a:b", "/tmp/a:b", "\\\\srv\\share\\a"])
def test_operands_preserve_native_local_and_literal_remote_paths(upload, local):
    remote = "box:space : ' $() ; 日本語/../file"
    operands = parse_operands(local, remote) if upload else parse_operands(remote, local)
    assert operands == CopyOperands("box", remote[4:], local, upload)


@pytest.mark.parametrize(
    "source,destination", [("a", "b"), ("box:a", "other:b"), ("", "box:a"), ("x", ":a"), ("x\x00", "box:a")]
)
def test_invalid_operands_refuse(source, destination):
    with pytest.raises(ValidationError):
        parse_operands(source, destination)


def test_empty_remote_and_explicit_dot():
    assert parse_operands(".", "box:") == CopyOperands("box", ".", ".", True)
    assert parse_operands("box:.", ".") == CopyOperands("box", ".", ".", False)


def archive(source: Path | str, recursive=True) -> bytes:
    output = io.BytesIO()
    copy_program.pack(str(source), output, recursive)
    return output.getvalue()


def receive(data: bytes, destination: Path | str, recursive=True):
    copy_program.receive(str(destination), io.BytesIO(data), recursive)


@pytest.mark.parametrize("content", [b"", bytes(range(256)) * 20000], ids=["empty", "binary"])
@pytest.mark.parametrize("existing", ["absent", "file", "directory"])
def test_file_placement_overwrite_and_bytes(tmp_path, content, existing):
    source = tmp_path / "space ' $() ; 日本語"
    source.write_bytes(content)
    destination = tmp_path / "destination"
    if existing == "directory":
        destination.mkdir()
    elif existing == "file":
        destination.write_bytes(b"old bytes that must be truncated")
    receive(archive(source), destination)
    target = destination / source.name if existing == "directory" else destination
    assert target.read_bytes() == content


def test_recursive_nested_empty_directories_merge_and_source_dot(tmp_path, monkeypatch):
    source = tmp_path / "tree"
    source.mkdir()
    (source / "empty").mkdir()
    (source / "nested").mkdir()
    (source / "nested" / "data").write_bytes(b"\x00\xff")
    destination = tmp_path / "out"
    destination.mkdir()
    (destination / "tree").mkdir()
    (destination / "tree" / "retained").write_text("keep")
    receive(archive(source), destination)
    assert (destination / "tree" / "nested" / "data").read_bytes() == b"\x00\xff"
    assert (destination / "tree" / "empty").is_dir()
    assert (destination / "tree" / "retained").read_text() == "keep"
    monkeypatch.chdir(source)
    receive(archive("."), destination)
    assert (destination / "nested" / "data").read_bytes() == b"\x00\xff"
    renamed = tmp_path / "renamed"
    receive(archive(source), renamed)
    assert (renamed / "nested" / "data").read_bytes() == b"\x00\xff"


def test_recursive_flag_required_and_trailing_separator_requires_directory(tmp_path):
    source = tmp_path / "tree"
    source.mkdir()
    with pytest.raises(ValueError):
        archive(source, recursive=False)
    with pytest.raises(ValueError):
        receive(archive(source), tmp_path / "out", recursive=False)
    file = tmp_path / "file"
    file.write_text("x")
    with pytest.raises(copy_program.CopyError):
        archive(str(file) + os.sep)
    with pytest.raises(copy_program.CopyError):
        receive(archive(file), str(tmp_path / "new") + os.sep)
    destination = tmp_path / "out"
    destination.mkdir()
    receive(archive(str(source) + os.sep), destination)
    assert (destination / "tree").is_dir()


@requires_symlinks
def test_source_links_dereference_and_broken_and_cycles_fail(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    (external / "file").write_bytes(b"linked bytes")
    (source / "link").symlink_to(external, target_is_directory=True)
    out = tmp_path / "out"
    receive(archive(source), out)
    assert (out / "link" / "file").read_bytes() == b"linked bytes"
    assert not (out / "link").is_symlink()
    (source / "broken").symlink_to(tmp_path / "missing")
    with pytest.raises(FileNotFoundError):
        archive(source)
    (source / "broken").unlink()
    (external / "cycle").symlink_to(source, target_is_directory=True)
    with pytest.raises(ValueError):
        archive(source)


def malicious_archive(entries: list[tuple[str, bytes]]) -> bytes:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as tar:
        for name, kind in entries:
            member = tarfile.TarInfo(name)
            member.type = kind
            member.mode = 0o7777
            member.linkname = "outside"
            tar.addfile(member, io.BytesIO())
    return output.getvalue()


@pytest.mark.parametrize(
    "name", ["../outside", "/absolute", "root/../outside", "root//outside", "root/./outside", "other/file"]
)
def test_archive_member_paths_cannot_escape(tmp_path, name):
    destination = tmp_path / "out"
    data = malicious_archive([("root", tarfile.DIRTYPE), (name, tarfile.REGTYPE)])
    with pytest.raises(ValueError):
        receive(data, destination)
    assert not (tmp_path / "outside").exists()


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE])
def test_archive_special_members_refuse(tmp_path, kind):
    with pytest.raises(ValueError):
        receive(malicious_archive([("root", tarfile.DIRTYPE), ("root/member", kind)]), tmp_path / "out")


@requires_symlinks
def test_destination_child_links_refuse_but_explicit_destination_link_works(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "child").write_text("new")
    outside = tmp_path / "outside"
    outside.write_text("unchanged")
    destination = tmp_path / "out"
    destination.mkdir()
    (destination / "source").mkdir()
    (destination / "source" / "child").symlink_to(outside)
    with pytest.raises(ValueError):
        receive(archive(source), destination / ".")
    assert outside.read_text() == "unchanged"
    receive(archive(source / "child"), destination / "source" / "child")
    assert outside.read_text() == "new"


@requires_symlinks
def test_operator_symlink_dotdot_follows_native_filesystem(tmp_path):
    source = tmp_path / "file"
    source.write_text("new")
    actual = tmp_path / "actual"
    (actual / "nested").mkdir(parents=True)
    (tmp_path / "link").symlink_to(actual / "nested", target_is_directory=True)
    native = tmp_path / "link" / ".." / "native-control"
    native.write_text("control")
    destination = tmp_path / "link" / ".." / "result"
    check_local_copy(CopyOperands("box", "file", str(destination), False), recursive=False)
    receive(archive(source), str(destination))
    assert destination.read_text() == "new"
    for parent in (actual, tmp_path):
        assert (parent / "result").exists() == (parent / "native-control").exists()


def test_truncated_gzip_fails_even_after_tar_end(tmp_path):
    source = tmp_path / "file"
    source.write_bytes(b"content")
    with pytest.raises((EOFError, OSError, tarfile.TarError)):
        receive(archive(source)[:-5], tmp_path / "out")


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits")
def test_creation_policy_source_execute_and_existing_permissions(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"new bytes")
    source.chmod(0o6751)
    old_umask = os.umask(0o027)
    try:
        destination = tmp_path / "new"
        receive(archive(source), destination)
        assert stat.S_IMODE(destination.stat().st_mode) == 0o750
        destination.chmod(0o640)
        receive(archive(source), destination)
        assert stat.S_IMODE(destination.stat().st_mode) == 0o640
        source_dir = tmp_path / "tree"
        source_dir.mkdir()
        (source_dir / "file").write_text("x")
        source_dir.chmod(0o550)
        destination_dir = tmp_path / "tree-out"
        receive(archive(source_dir), destination_dir)
        assert stat.S_IMODE(destination_dir.stat().st_mode) & 0o777 == 0o550
        assert (destination_dir / "file").read_text() == "x"
        destination_dir.chmod(0o700)
    finally:
        os.umask(old_umask)
        if (tmp_path / "tree").exists():
            (tmp_path / "tree").chmod(0o700)


class LocalAccess:
    """Execute exactly the staged guest program against owned local fixtures."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.staging: list[Path] = []

    def run(self, request: PythonProgram, *, stdout: ToFile | None = None, check: bool = False) -> Result:
        assert not request.login and not request.elevated and not request.log_streams
        stdin: int | BinaryIO = subprocess.DEVNULL
        if isinstance(request.stdin, FromFile):
            self.staging.append(request.stdin.path)
            stdin = request.stdin.path.open("rb")
        output: int | BinaryIO = subprocess.PIPE
        if isinstance(stdout, ToFile):
            self.staging.append(stdout.path)
            output = stdout.path.open("xb")
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-c", request.source, *request.args],
                cwd=request.cwd or self.directory,
                stdin=stdin,
                stdout=output,
                stderr=subprocess.PIPE,
                check=check,
            )
            return Result(Completed(result.returncode), result.stdout or b"", result.stderr)
        finally:
            if not isinstance(stdin, int):
                stdin.close()
            if not isinstance(output, int):
                output.close()


@pytest.mark.parametrize("upload", [True, False])
@pytest.mark.parametrize("recursive", [True, False])
def test_staging_real_guest_program_both_directions(tmp_path, upload, recursive):
    local = tmp_path / "local"
    remote = tmp_path / "remote"
    remote.mkdir()
    if recursive:
        local.mkdir()
        (local / "nested").mkdir()
        (local / "nested" / "bytes").write_bytes(bytes(range(256)) * 10000)
    else:
        local.write_bytes(b"\x00\xff")
    access = LocalAccess(remote)
    operands = CopyOperands("box", "received", str(local), True)
    assert copy_paths(access, operands, recursive=recursive, cwd=str(remote)) == 0
    if not upload:
        operands = CopyOperands("box", "received", str(tmp_path / "download"), False)
        assert copy_paths(access, operands, recursive=recursive, cwd=str(remote)) == 0
    destination = tmp_path / "download" if not upload else remote / "received"
    if recursive:
        assert (destination / "nested" / "bytes").read_bytes() == (local / "nested" / "bytes").read_bytes()
    else:
        assert destination.read_bytes() == local.read_bytes()
    assert all(not path.parent.exists() for path in access.staging)


@pytest.mark.parametrize("error", [KeyboardInterrupt, OSError])
def test_staging_cleanup_after_dispatch_failure_or_interrupt(tmp_path, error):
    source = tmp_path / "source"
    source.write_bytes(b"private data")
    staging = []

    def run(request, **kwargs):
        staging.append(request.stdin.path)
        raise error()

    expected = error if error is KeyboardInterrupt else ExternalError
    with pytest.raises(expected):
        copy_paths(SimpleNamespace(run=run), CopyOperands("box", ".", str(source), True), recursive=False, cwd=None)
    assert staging and all(not path.parent.exists() for path in staging)


def test_source_read_failure_does_not_dispatch_or_leave_staging(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    staging.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(staging))
    source = tmp_path / "source"
    source.write_bytes(b"source removed after preflight")
    operands = CopyOperands("box", ".", str(source), True)
    check_local_copy(operands, recursive=False)
    source.unlink()
    with pytest.raises(NotFoundError):
        copy_paths(SimpleNamespace(), operands, recursive=False, cwd=None)
    assert list(staging.iterdir()) == []


def test_download_parent_removed_after_preflight_still_refuses_at_receive_and_cleans_staging(tmp_path):
    remote = tmp_path / "remote"
    remote.mkdir()
    (remote / "file").write_bytes(b"download")
    parent = tmp_path / "parent"
    parent.mkdir()
    operands = CopyOperands("box", "file", str(parent / "new"), False)
    check_local_copy(operands, recursive=False)
    parent.rmdir()
    access = LocalAccess(remote)
    with pytest.raises(NotFoundError):
        copy_paths(access, operands, recursive=False, cwd=None)
    assert access.staging and all(not path.parent.exists() for path in access.staging)
    assert not parent.exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX ACL inheritance")
def test_default_acl_inheritance_and_existing_file_acl_survive(tmp_path):
    if not shutil.which("setfacl") or not shutil.which("getfacl"):
        pytest.skip("requires ACL tools")
    source = tmp_path / "source"
    source.mkdir()
    (source / "script").write_text("executable")
    (source / "script").chmod(0o775)
    source.chmod(0o550)
    parent = tmp_path / "shared"
    parent.mkdir()
    parent.chmod(0o2770)
    # Named group entry exercises the inherited mask, beyond basic mode bits.
    subprocess.run(
        ["setfacl", "-m", f"d:u::rwx,d:g::rwx,d:g:{os.getgid()}:rwx,d:m::rwx,d:o::---", str(parent)], check=True
    )
    destination = parent / "new"
    try:
        receive(archive(source), destination)
        assert destination.stat().st_mode & stat.S_ISGID
        acl = subprocess.check_output(["getfacl", "-ncp", str(destination)], text=True)
        assert f"group:{os.getgid()}:rwx" in acl
        assert "mask::r-x" in acl
        file = destination / "script"
        subprocess.run(["setfacl", "-m", f"g:{os.getgid()}:r--,m::r--", str(file)], check=True)
        before = subprocess.check_output(["getfacl", "-ncp", str(file)])
        receive(archive(source / "script"), file)
        assert subprocess.check_output(["getfacl", "-ncp", str(file)]) == before
    finally:
        source.chmod(0o700)
        if destination.exists():
            destination.chmod(0o700)


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission denials")
def test_local_destination_denial_is_not_elevated(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root bypasses ordinary permission denial")
    source = tmp_path / "source"
    source.write_text("new")
    destination = tmp_path / "destination"
    destination.write_text("old")
    destination.chmod(0o400)
    try:
        with pytest.raises(PermissionError):
            receive(archive(source), destination)
        assert destination.read_text() == "old"
    finally:
        destination.chmod(0o600)


@pytest.mark.skipif(os.name != "posix", reason="POSIX FIFO")
def test_special_destination_refuses_without_blocking(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"bytes")
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    with pytest.raises(copy_program.CopyError):
        receive(archive(source), fifo)


@pytest.mark.parametrize("windows", [True, False])
@pytest.mark.parametrize("operand", ["c:file", "c:/absolute/path", "C:\\native\\path"])
def test_drive_detection_is_native_and_posix_one_letter_endpoints_work(monkeypatch, windows, operand):
    import agentworks.scp as scp

    monkeypatch.setattr(scp, "os", SimpleNamespace(name="nt" if windows else "posix", path=os.path))
    if windows:
        assert parse_operands(operand, "box:dest").local == operand
    else:
        result = parse_operands(operand, "./local:dest")
        assert result.name == operand[0] and result.remote == operand[2:] and not result.upload


def test_download_local_unpack_interrupt_preserves_partial_effect_and_cleans_staging(tmp_path, monkeypatch):
    remote = tmp_path / "remote"
    remote.mkdir()
    (remote / "file").write_bytes(b"first bytes and remaining bytes")
    destination = tmp_path / "destination"
    access = LocalAccess(remote)

    def interrupt(source, destination, length):
        destination.write(source.read(5))
        raise KeyboardInterrupt

    monkeypatch.setattr(shutil, "copyfileobj", interrupt)
    with pytest.raises(KeyboardInterrupt):
        copy_paths(access, CopyOperands("box", "file", str(destination), False), recursive=False, cwd=str(remote))
    assert destination.read_bytes() == b"first"
    assert access.staging and all(not path.parent.exists() for path in access.staging)


@pytest.mark.parametrize(
    "name",
    [
        "root/.. ",
        "root/parent./file",
        "root/C:ads",
        "root/a\\..\\b",
        "root/NUL",
        "root/COM1.txt",
        "root/file?",
        "root/control\x01",
    ],
)
def test_incoming_windows_names_cannot_alias_parents_devices_or_streams(monkeypatch, name):
    monkeypatch.setattr(copy_program, "os", SimpleNamespace(name="nt"))
    with pytest.raises(copy_program.CopyError):
        copy_program._parts(name)
    assert copy_program._parts("./日本語/file.txt") == [".", "日本語", "file.txt"]


@pytest.mark.skipif(os.name != "nt", reason="native Windows junction")
def test_incoming_directory_cannot_write_through_windows_junction(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "file").write_bytes(b"new")
    destination = tmp_path / "out"
    destination.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    junction = destination / "source"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(outside)], capture_output=True, check=True)
    try:
        with pytest.raises(copy_program.CopyError):
            receive(archive(source), destination)
        assert not (outside / "file").exists()
    finally:
        junction.rmdir()


@pytest.mark.parametrize("advertised", [0, 3, 12])
@pytest.mark.parametrize("upload", [True, False])
def test_inconsistent_source_size_refuses_before_destination_write(tmp_path, monkeypatch, advertised, upload):
    source = tmp_path / "source"
    source.write_bytes(b"sixsix")
    destination = tmp_path / "destination"
    destination.write_bytes(b"preserve populated destination")
    metadata = source.stat()
    altered = list(metadata)
    altered[6] = advertised
    original = copy_program.source_metadata

    def source_metadata(path, recursive):
        return os.stat_result(altered) if str(path) == str(source) else original(path, recursive)

    monkeypatch.setattr(copy_program, "source_metadata", source_metadata)
    calls = []

    def run(request, *, stdout=None, check=False):
        calls.append(request)
        assert stdout is not None
        with stdout.path.open("wb") as output:
            copy_program.pack(str(source), output, False)
        pytest.fail("inconsistent source unexpectedly packed")

    operands = CopyOperands(
        "box", str(destination if upload else source), str(source if upload else destination), upload
    )
    with pytest.raises(ExternalError):
        copy_paths(SimpleNamespace(run=run), operands, recursive=False, cwd=None)
    assert destination.read_bytes() == b"preserve populated destination"
    assert bool(calls) == (not upload)
