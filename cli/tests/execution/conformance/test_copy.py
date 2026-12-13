"""Real execution-channel copies over the owned rootless SSH lane."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agentworks.errors import AuthorizationError, ExternalError, NotFoundError, ValidationError
from agentworks.execution.copy import copy_paths
from agentworks.execution.errors import RequestRefused
from agentworks.scp import CopyOperands

pytestmark = pytest.mark.skipif(os.name != "posix", reason="rootless Linux SSH guest")


@pytest.mark.parametrize("upload", [True, False], ids=["upload", "download"])
def test_loopback_destination_hardlinks_refuse_member_collision(sshd_lane, tmp_path, upload):
    source = tmp_path / "source"
    source.mkdir()
    (source / "first").write_bytes(b"first contents")
    (source / "second").write_bytes(b"second contents")
    destination = tmp_path / "destination"
    (destination / "source").mkdir(parents=True)
    first = destination / "source" / "first"
    first.write_bytes(b"old")
    second = destination / "source" / "second"
    second.hardlink_to(first)
    remote, local = (destination, source) if upload else (source, destination)
    with pytest.raises(ExternalError):
        copy_paths(sshd_lane.access, CopyOperands("box", str(remote), str(local), upload), recursive=True, cwd=None)
    assert os.path.samefile(first, second)
    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes() in (b"first contents", b"second contents")


def test_loopback_upload_excludes_source_nested_stage(sshd_lane, tmp_path, monkeypatch):
    source = tmp_path / "source"
    staging = source / "tmp"
    staging.mkdir(parents=True)
    (staging / "agw-scp-user").mkdir()
    (staging / "agw-scp-user" / "file").write_bytes(b"user temporary data")
    (source / "empty").mkdir()
    (source / "file").write_bytes(b"\x00\xffordinary data")
    monkeypatch.setattr("tempfile.tempdir", str(staging))
    remote = tmp_path / "remote"
    assert (
        copy_paths(sshd_lane.access, CopyOperands("box", str(remote), str(source), True), recursive=True, cwd=None) == 0
    )
    assert (remote / "file").read_bytes() == b"\x00\xffordinary data"
    assert (remote / "empty").is_dir()
    assert (remote / "tmp" / "agw-scp-user" / "file").read_bytes() == b"user temporary data"
    assert {entry.name for entry in (remote / "tmp").iterdir()} == {"agw-scp-user"}
    assert {entry.name for entry in staging.iterdir()} == {"agw-scp-user"}


@pytest.mark.parametrize("recursive", [True, False])
def test_loopback_upload_download_and_remote_permissions(sshd_lane, recursive, tmp_path):
    source = tmp_path / "source literal ' ; $() 日本語:colon"
    content = os.urandom(3 * 1024 * 1024) + b"\r\n\x00\xff"
    if recursive:
        source.mkdir()
        (source / "empty").mkdir()
        (source / "data").write_bytes(content)
    else:
        source.write_bytes(content)
    remote = tmp_path / "remote copy"
    local = tmp_path / "download"
    observed = []
    access = sshd_lane.access_with_log(lambda request, result: observed.append((request, result)))
    assert copy_paths(access, CopyOperands("box", str(remote), str(source), True), recursive=recursive, cwd=None) == 0
    assert copy_paths(access, CopyOperands("box", str(remote), str(local), False), recursive=recursive, cwd=None) == 0
    copied = local / "data" if recursive else local
    assert copied.read_bytes() == content
    if recursive:
        assert (local / "empty").is_dir()
    assert all(not request.elevated and not request.login and not request.log_streams for request, _ in observed)
    assert all(result.stdout == b"" for _, result in observed)
    assert all(content not in repr(request).encode() for request, _ in observed)
    assert all(not arg.startswith(content[:50].hex()) for request, _ in observed for arg in request.args)


def test_loopback_workspace_relative_and_missing_base_does_not_fall_back(sshd_lane, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = tmp_path / "file"
    source.write_bytes(b"workspace bytes")
    assert (
        copy_paths(
            sshd_lane.access, CopyOperands("box", "relative", str(source), True), recursive=False, cwd=str(workspace)
        )
        == 0
    )
    assert (workspace / "relative").read_bytes() == source.read_bytes()
    with pytest.raises(RequestRefused):
        copy_paths(
            sshd_lane.access,
            CopyOperands("box", "must-not-exist", str(source), True),
            recursive=False,
            cwd=str(tmp_path / "missing"),
        )


def test_loopback_denial_never_elevates_and_cleans_download_staging(sshd_lane, tmp_path, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("root bypasses ordinary permission denial")
    remote = tmp_path / "remote"
    remote.write_bytes(b"old")
    remote.chmod(0o400)
    source = tmp_path / "source"
    source.write_bytes(b"new")
    staging = tmp_path / "staging"
    staging.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(staging))
    try:
        with pytest.raises(AuthorizationError):
            copy_paths(sshd_lane.access, CopyOperands("box", str(remote), str(source), True), recursive=False, cwd=None)
        assert remote.read_bytes() == b"old"
        remote.chmod(0)
        with pytest.raises(AuthorizationError):
            copy_paths(
                sshd_lane.access, CopyOperands("box", str(remote), str(source), False), recursive=False, cwd=None
            )
        assert list(staging.iterdir()) == []
    finally:
        remote.chmod(0o600)


def test_loopback_interrupt_after_archive_bytes_reaps_client_and_removes_staging(sshd_lane, tmp_path, monkeypatch):
    import signal
    from dataclasses import replace

    from agentworks.execution import ssh_process

    remote = tmp_path / "large"
    remote.write_bytes(os.urandom(8 * 1024 * 1024))
    staging = tmp_path / "staging"
    staging.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(staging))
    real_spawn = ssh_process.spawn
    clients = []
    received = []

    def spawn(*args, **kwargs):
        process = real_spawn(*args, **kwargs)
        clients.append(process)
        return process

    def interrupt(size):
        received.append(size)
        signal.raise_signal(signal.SIGINT)

    class InterruptingAccess:
        def run(self, request, *, stdout, check):
            return sshd_lane.access.run(request, stdout=replace(stdout, on_progress=interrupt), check=check)

    monkeypatch.setattr(ssh_process, "spawn", spawn)
    destination = tmp_path / "download"
    with pytest.raises(KeyboardInterrupt):
        copy_paths(
            InterruptingAccess(), CopyOperands("box", str(remote), str(destination), False), recursive=False, cwd=None
        )
    assert received and received[0] > 0
    assert clients and all(client.returncode is not None for client in clients)
    assert list(staging.iterdir()) == []
    assert not destination.exists()


def test_loopback_home_tilde_empty_and_workspace_absolute_paths(sshd_lane, tmp_path):
    home = tmp_path / "selected-account-home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    sshd_lane.rewrite_launcher(b"home = entry.pw_dir", b"home = " + repr(str(home)).encode())
    source = tmp_path / "file"
    source.write_bytes(b"home bytes")
    access = sshd_lane.access
    copy_paths(access, CopyOperands("box", ".", str(source), True), recursive=False, cwd=None)
    assert (home / "file").read_bytes() == source.read_bytes()
    copy_paths(access, CopyOperands("box", "~/tilde", str(source), True), recursive=False, cwd=str(workspace))
    assert (home / "tilde").read_bytes() == source.read_bytes()
    absolute = tmp_path / "absolute"
    copy_paths(access, CopyOperands("box", str(absolute), str(source), True), recursive=False, cwd=str(workspace))
    assert absolute.read_bytes() == source.read_bytes()
    literal = workspace / "~other"
    copy_paths(access, CopyOperands("box", "~other", str(source), True), recursive=False, cwd=str(workspace))
    assert literal.read_bytes() == source.read_bytes()


def test_loopback_remote_022_policy_and_existing_file_mode(sshd_lane, tmp_path):
    import shutil
    import stat
    import subprocess

    if shutil.which("setfacl") is None:
        pytest.skip("requires ACL tools to isolate umask from default ACL inheritance")
    parent = tmp_path / "no-default-acl"
    parent.mkdir()
    subprocess.run(["setfacl", "-k", str(parent)], check=True)
    source = tmp_path / "executable"
    source.write_bytes(b"execute intent")
    source.chmod(0o777)
    remote = parent / "new"
    copy_paths(sshd_lane.access, CopyOperands("box", str(remote), str(source), True), recursive=False, cwd=None)
    assert stat.S_IMODE(remote.stat().st_mode) == 0o755
    remote.chmod(0o640)
    copy_paths(sshd_lane.access, CopyOperands("box", str(remote), str(source), True), recursive=False, cwd=None)
    assert stat.S_IMODE(remote.stat().st_mode) == 0o640


def test_loopback_broken_and_cyclic_source_fail_without_local_destination(sshd_lane, tmp_path):
    source = tmp_path / "source-links"
    source.mkdir()
    link = source / "link"
    link.symlink_to(source / "missing")
    destination = tmp_path / "destination"
    for cyclic in (False, True):
        if cyclic:
            link.unlink()
            link.symlink_to(source, target_is_directory=True)
        with pytest.raises(ValidationError if cyclic else NotFoundError):
            copy_paths(
                sshd_lane.access, CopyOperands("box", str(source), str(destination), False), recursive=True, cwd=None
            )
        assert not destination.exists()


@pytest.mark.parametrize(
    "name", ["日本語" * 25, "long-name-" * 20, b"binary-\xff-name"], ids=["unicode", "long", "binary"]
)
def test_loopback_pax_paths_cross_both_python_versions(sshd_lane, tmp_path, name):
    if isinstance(name, bytes):
        name = os.fsdecode(name)
    source = tmp_path / name
    source.write_bytes(b"PAX compatibility bytes")
    remote = tmp_path / "remote-pax"
    remote.mkdir()
    downloaded = tmp_path / "download-pax"
    downloaded.mkdir()
    copy_paths(sshd_lane.access, CopyOperands("box", str(remote), str(source), True), recursive=False, cwd=None)
    copy_paths(
        sshd_lane.access, CopyOperands("box", str(remote / name), str(downloaded), False), recursive=False, cwd=None
    )
    assert (downloaded / name).read_bytes() == source.read_bytes()


def test_loopback_recursive_and_type_failures_are_actionable(sshd_lane, tmp_path):
    from agentworks.execution import copy_program
    from agentworks.execution.requests import PythonProgram
    from agentworks.execution.results import Completed

    directory = tmp_path / "directory"
    directory.mkdir()
    program = Path(copy_program.__file__).read_text(encoding="utf-8")
    result = sshd_lane.access.run(PythonProgram(program, ("pack", str(directory), "0"), log_streams=False))
    assert result.completion == Completed(copy_program.EXIT_RECURSIVE)
    with pytest.raises(ValidationError) as refused:
        copy_paths(
            sshd_lane.access,
            CopyOperands("box", str(directory), str(tmp_path / "out"), False),
            recursive=False,
            cwd=None,
        )
    assert refused.value.hint
    file = tmp_path / "file"
    file.write_bytes(b"content")
    (directory / "file").mkdir()
    with pytest.raises(ValidationError) as refused:
        copy_paths(sshd_lane.access, CopyOperands("box", str(directory), str(file), True), recursive=False, cwd=None)
    assert refused.value.hint and (directory / "file").is_dir()
