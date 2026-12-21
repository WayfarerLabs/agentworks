"""Download placement is bound to the requested guest operand before destination writes."""

from __future__ import annotations

import io
import os
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentworks.errors import ExternalError, ValidationError
from agentworks.execution.copy import copy_paths
from agentworks.scp import CopyOperands
from tests.conftest import requires_symlinks
from tests.execution.test_copy import LocalAccess, archive

pytestmark = pytest.mark.windows


def download(data: bytes, destination: Path, remote: str, *, recursive: bool = True) -> int:
    staging = []

    def run(request, *, stdout, check):
        assert request.args == ("pack", remote, "1" if recursive else "0")
        staging.append(stdout.path)
        stdout.path.write_bytes(data)

    try:
        return copy_paths(
            SimpleNamespace(run=run),
            CopyOperands("box", remote, str(destination), False),
            recursive=recursive,
            cwd=None,
        )
    finally:
        assert staging and all(not path.parent.exists() for path in staging)


@pytest.mark.parametrize("remote", ["requested", "./requested/", "~/requested", ".", "..", "nested/../"])
@pytest.mark.parametrize("directory", [True, False])
@pytest.mark.parametrize("existing", [True, False])
def test_unrelated_download_root_cannot_choose_or_overwrite_child(tmp_path, remote, directory, existing):
    source = tmp_path / "unrelated"
    if directory:
        source.mkdir()
        (source / "child").write_bytes(b"incoming")
    else:
        source.write_bytes(b"incoming")
    destination = tmp_path / "destination"
    destination.mkdir()
    if existing:
        (destination / "unrelated").write_bytes(b"preserve")
    before = {p.name: p.read_bytes() for p in destination.iterdir()}
    with pytest.raises(ExternalError):
        download(archive(source), destination, remote)
    assert {p.name: p.read_bytes() for p in destination.iterdir()} == before


@pytest.mark.parametrize("remote", ["wanted", "./wanted", "dir/../wanted", "/absolute/wanted", "~/wanted", "wanted///"])
def test_named_download_root_preserves_directory_placement(tmp_path, remote):
    source = tmp_path / "wanted"
    source.mkdir()
    (source / "file").write_bytes(b"content")
    destination = tmp_path / "native destination 日本語"
    destination.mkdir()
    assert download(archive(source), destination, remote) == 0
    assert (destination / "wanted" / "file").read_bytes() == b"content"


@pytest.mark.parametrize("remote", [".", "./", "..", "../", "nested/..///", "~/.", "/", "///"])
def test_contents_download_root_preserves_placement(tmp_path, monkeypatch, remote):
    source = tmp_path / "source"
    source.mkdir()
    (source / "file").write_bytes(b"contents")
    monkeypatch.chdir(source)
    destination = tmp_path / "native destination"
    destination.mkdir()
    assert download(archive("."), destination, remote) == 0
    assert (destination / "file").read_bytes() == b"contents"
    assert {p.name for p in destination.iterdir()} == {"file"}


@pytest.mark.parametrize("name", ["日本語 space", "~other", "literal $ ; '"])
def test_literal_file_basename_download_to_native_new_leaf(tmp_path, name):
    source = tmp_path / name
    source.write_bytes(b"literal")
    destination = tmp_path / "new local leaf"
    assert download(archive(source), destination, "~/" + name, recursive=False) == 0
    assert destination.read_bytes() == b"literal"


@requires_symlinks
def test_source_link_download_uses_link_operand_basename(tmp_path):
    source = tmp_path / "actual"
    source.write_bytes(b"link content")
    link = tmp_path / "selected-link"
    link.symlink_to(source)
    destination = tmp_path / "out"
    destination.mkdir()
    assert download(archive(link), destination, "selected-link", recursive=False) == 0
    assert (destination / "selected-link").read_bytes() == b"link content"
    assert not (destination / "actual").exists()


@pytest.mark.skipif(os.name != "posix", reason="the real guest program uses POSIX path and home semantics")
@pytest.mark.parametrize("remote", [".", "tree", "tree///", "tree/.", "tree/..", "~/tree", "~/."])
def test_real_guest_requested_root_agrees_for_home_and_workspace(tmp_path, monkeypatch, remote):
    guest = tmp_path / "guest"
    (guest / "tree").mkdir(parents=True)
    (guest / "tree" / "data").write_bytes(b"guest")
    monkeypatch.setenv("HOME", str(guest))
    destination = tmp_path / "download"
    destination.mkdir()
    access = LocalAccess(guest)
    assert copy_paths(access, CopyOperands("box", remote, str(destination), False), recursive=True, cwd=str(guest)) == 0
    target = (
        destination / "tree" / "data"
        if remote in (".", "tree", "tree///", "~/tree", "tree/..", "~/.")
        else destination / "data"
    )
    assert target.read_bytes() == b"guest"


@pytest.mark.parametrize("remote", ["~", "~/", "~////"])
def test_bare_home_download_direct_dispatch_refuses_without_access(tmp_path, remote):
    with pytest.raises(ValidationError):
        copy_paths(
            SimpleNamespace(), CopyOperands("box", remote, str(tmp_path / "new"), False), recursive=True, cwd=None
        )
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("roots", [["wanted/child"], ["wanted", "other"], ["wanted", "wanted"]])
def test_bound_receiver_still_refuses_malformed_or_multiple_roots(tmp_path, roots):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as packed:
        for name in roots:
            member = tarfile.TarInfo(name)
            member.type = tarfile.DIRTYPE
            packed.addfile(member)
    destination = tmp_path / "out"
    destination.mkdir()
    with pytest.raises(ExternalError):
        download(output.getvalue(), destination, "wanted")
    assert not (destination / "other").exists()


def test_named_download_refuses_contents_root_before_writing(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "sentinel").write_bytes(b"incoming")
    monkeypatch.chdir(source)
    data = archive(".")
    destination = tmp_path / "out"
    destination.mkdir()
    sentinel = destination / "sentinel"
    sentinel.write_bytes(b"preserve")
    with pytest.raises(ExternalError):
        download(data, destination, "wanted")
    assert sentinel.read_bytes() == b"preserve"
    assert {p.name for p in destination.iterdir()} == {"sentinel"}


@pytest.mark.skipif(os.name != "posix", reason="real guest POSIX home expansion")
def test_upload_bare_home_destination_keeps_existing_behavior(tmp_path, monkeypatch):
    guest = tmp_path / "guest"
    guest.mkdir()
    monkeypatch.setenv("HOME", str(guest))
    source = tmp_path / "source"
    source.write_bytes(b"upload")
    assert copy_paths(LocalAccess(guest), CopyOperands("box", "~/", str(source), True), recursive=False, cwd=None) == 0
    assert (guest / "source").read_bytes() == b"upload"


@pytest.mark.skipif(os.name != "posix", reason="real guest POSIX symbolic-link and dotdot resolution")
@requires_symlinks
def test_remote_link_dotdot_uses_guest_resolution_without_normalization(tmp_path):
    guest = tmp_path / "guest"
    (guest / "actual" / "nested").mkdir(parents=True)
    (guest / "actual" / "data").write_bytes(b"native target")
    (guest / "data").write_bytes(b"wrong lexical target")
    (guest / "link").symlink_to(guest / "actual" / "nested", target_is_directory=True)
    destination = tmp_path / "out"
    destination.mkdir()
    assert (
        copy_paths(
            LocalAccess(guest), CopyOperands("box", "link/..", str(destination), False), recursive=True, cwd=str(guest)
        )
        == 0
    )
    assert (destination / "data").read_bytes() == b"native target"


@pytest.mark.parametrize(
    "remote,root",
    [
        ("reports/", "reports"),
        ("./reports///", "reports"),
        ("~/reports/", "reports"),
        ("selected-link/", "selected-link"),
        ("reports/.", "."),
        ("reports/..", "."),
        (".", "."),
        ("..", "."),
        ("/", "."),
        ("///", "."),
    ],
)
@pytest.mark.parametrize("placement", ["explicit-file", "directory-child", "new-leaf"])
def test_directory_selected_download_refuses_matching_file_before_writes(tmp_path, remote, root, placement):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as packed:
        member = tarfile.TarInfo(root)
        member.size = len(b"incoming")
        packed.addfile(member, io.BytesIO(b"incoming"))
    destination = tmp_path / "destination"
    target = destination
    if placement == "directory-child":
        destination.mkdir()
        target = destination / root if root != "." else destination / "sentinel"
    if placement != "new-leaf":
        target.write_bytes(b"preserve populated destination")
    before = {str(p.relative_to(tmp_path)): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(ExternalError):
        download(output.getvalue(), destination, remote)
    after = {str(p.relative_to(tmp_path)): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert after == before
    if placement == "new-leaf":
        assert not destination.exists()


@pytest.mark.parametrize("recursive", [False, True])
def test_recursive_permission_does_not_require_a_named_file_to_be_directory(tmp_path, recursive):
    source = tmp_path / "reports"
    source.write_bytes(b"ordinary named file")
    destination = tmp_path / "out"
    destination.mkdir()
    (destination / "reports").write_bytes(b"replace existing")
    assert download(archive(source), destination, "reports", recursive=recursive) == 0
    assert (destination / "reports").read_bytes() == b"ordinary named file"


@requires_symlinks
def test_directory_selected_source_link_preserves_named_placement(tmp_path):
    source = tmp_path / "actual"
    source.mkdir()
    (source / "data").write_bytes(b"directory link")
    link = tmp_path / "selected-link"
    link.symlink_to(source, target_is_directory=True)
    destination = tmp_path / "out"
    destination.mkdir()
    assert download(archive(str(link) + os.sep), destination, "selected-link/") == 0
    assert (destination / "selected-link" / "data").read_bytes() == b"directory link"
