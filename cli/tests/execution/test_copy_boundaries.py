"""Bounded archive metadata and value-free copy failures at untrusted boundaries."""

from __future__ import annotations

import os
import tarfile
from types import SimpleNamespace

import pytest

from agentworks.errors import AuthorizationError, ExternalError, NotFoundError, ValidationError
from agentworks.execution import copy_program
from agentworks.execution.copy import copy_paths
from agentworks.execution.results import Completed, Result
from agentworks.scp import CopyOperands
from tests.execution.test_copy import archive, malicious_archive, receive

pytestmark = pytest.mark.windows


def pax_record(key: bytes, value: bytes) -> bytes:
    record = key + b"=" + value + b"\n"
    length = len(record) + 2
    while len(str(length)) + 1 + len(record) != length:
        length = len(str(length)) + 1 + len(record)
    return str(length).encode() + b" " + record


def raw_entry(kind: bytes, body: bytes = b"", *, declared: int | None = None) -> bytes:
    member = tarfile.TarInfo("file")
    member.type = kind
    member.size = len(body) if declared is None else declared
    return member.tobuf(format=tarfile.USTAR_FORMAT) + body + b"\0" * (-len(body) % 512)


@pytest.mark.parametrize(
    "kind",
    [
        tarfile.XHDTYPE,
        tarfile.XGLTYPE,
        tarfile.GNUTYPE_LONGNAME,
        tarfile.GNUTYPE_LONGLINK,
        tarfile.GNUTYPE_SPARSE,
        tarfile.SOLARIS_XHDTYPE,
    ],
)
def test_receiver_refuses_extension_declarations_before_body_allocation(tmp_path, kind):
    import gzip

    data = gzip.compress(raw_entry(kind, declared=copy_program.MAX_PAX_BYTES + 1))
    with pytest.raises(copy_program.CopyError) as refused:
        receive(data, tmp_path / "out")
    assert refused.value.category == copy_program.EXIT_ARCHIVE
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("kind", [tarfile.XHDTYPE, tarfile.XGLTYPE])
def test_receiver_rejects_cumulative_extension_chains(tmp_path, kind):
    import gzip

    body = pax_record(b"path", b"file")
    data = gzip.compress(raw_entry(kind, body) * 20 + raw_entry(tarfile.REGTYPE))
    with pytest.raises(copy_program.CopyError):
        receive(data, tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("key", [b"GNU.sparse.map", b"GNU.sparse.major", b"GNU.sparse.size", b"comment"])
def test_receiver_rejects_unsupported_pax_fields_before_member_processing(tmp_path, key):
    import gzip

    data = gzip.compress(raw_entry(tarfile.XHDTYPE, pax_record(key, b"1")) + raw_entry(tarfile.REGTYPE))
    with pytest.raises(copy_program.CopyError):
        receive(data, tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("filename", ["日本語" * 25, "long-name-" * 12])
def test_receiver_preserves_producer_unicode_and_long_pax_paths(tmp_path, filename):
    source = tmp_path / filename
    source.write_bytes(b"PAX file content")
    output = tmp_path / "out"
    output.mkdir()
    receive(archive(source), output)
    assert (output / filename).read_bytes() == source.read_bytes()


@pytest.mark.skipif(os.name != "posix", reason="POSIX surrogateescape filenames")
def test_receiver_preserves_producer_binary_pax_path(tmp_path):
    name = os.fsdecode(b"binary-\xff-name")
    source = tmp_path / name
    source.write_bytes(b"binary filename content")
    output = tmp_path / "out"
    output.mkdir()
    receive(archive(source), output)
    assert (output / name).read_bytes() == source.read_bytes()


def test_large_pax_file_size_is_not_a_metadata_or_file_size_quota(tmp_path):
    import gzip

    body = pax_record(b"size", str(8 * 1024**3 + 1).encode())
    data = gzip.compress(raw_entry(tarfile.XHDTYPE, body) + raw_entry(tarfile.REGTYPE))
    # The accepted size describes truncated content, rather than oversized metadata.
    with pytest.raises(tarfile.ReadError):
        receive(data, tmp_path / "out")
    assert (tmp_path / "out").is_file()


@pytest.mark.parametrize("name", ["CONIN$", "conout$.txt", "COM¹", "LPT².txt", "COM³.log", "LPT1 .txt"])
def test_receiver_rejects_windows_device_names_without_device_io(tmp_path, monkeypatch, name):
    from agentworks.execution.copy_program import _parts

    # Exercise the real receiver while selecting only its Windows name-validation branch.
    original = copy_program._parts

    def windows_parts(member_name):
        with monkeypatch.context() as patch:
            patch.setattr(copy_program, "os", SimpleNamespace(name="nt"))
            return _parts(member_name)

    data = malicious_archive([(name, tarfile.REGTYPE)])
    monkeypatch.setattr(copy_program, "_parts", windows_parts)
    with pytest.raises(copy_program.CopyError):
        receive(data, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    monkeypatch.setattr(copy_program, "_parts", original)


@pytest.mark.parametrize(
    "status,expected",
    [
        (copy_program.EXIT_RECURSIVE, ValidationError),
        (copy_program.EXIT_MISSING, NotFoundError),
        (copy_program.EXIT_DENIED, AuthorizationError),
        (copy_program.EXIT_CYCLE, ValidationError),
        (copy_program.EXIT_TYPE, ValidationError),
        (copy_program.EXIT_ARCHIVE, ExternalError),
        (copy_program.EXIT_IO, ExternalError),
    ],
)
def test_remote_fixed_categories_become_typed_errors_without_peer_streams(tmp_path, status, expected):
    from agentworks.execution.errors import CommandFailed

    marker = b"arbitrary peer stderr must never be displayed"
    source = tmp_path / "source"
    source.write_bytes(b"source bytes")
    staging = []

    def run(request, **kwargs):
        staging.append(request.stdin.path)
        raise CommandFailed("box", status, Result(Completed(status), marker, marker), streams_logged=False)

    with pytest.raises(expected) as refused:
        copy_paths(SimpleNamespace(run=run), CopyOperands("box", ".", str(source), True), recursive=False, cwd=None)
    assert refused.value.hint
    assert marker.decode() not in str(refused.value) and marker.decode() not in refused.value.hint
    assert all(not path.parent.exists() for path in staging)


@pytest.mark.parametrize("status", [1, 125, 126, 137])
def test_unrelated_remote_status_is_preserved(tmp_path, status):
    from agentworks.execution.errors import CommandFailed

    source = tmp_path / "source"
    source.write_bytes(b"source bytes")
    original = CommandFailed("box", status, Result(Completed(status)), streams_logged=False)

    def run(request, **kwargs):
        raise original

    with pytest.raises(CommandFailed) as refused:
        copy_paths(SimpleNamespace(run=run), CopyOperands("box", ".", str(source), True), recursive=False, cwd=None)
    assert refused.value is original and refused.value.hint


def malformed_gzip(late: bool) -> bytes:
    import gzip

    if not late:
        return b"not gzip"
    # A valid tar member is received before a second gzip member's invalid block.
    invalid_member = b"\x1f\x8b\x08\x00" + b"\0" * 6 + b"\x07" + b"\0" * 8
    return gzip.compress(raw_entry(tarfile.REGTYPE) + b"\0" * (16 * 1024)) + invalid_member


@pytest.mark.parametrize("late", [False, True], ids=["invalid-magic", "late-deflate"])
def test_corrupt_gzip_has_archive_category_typed_error_and_staging_cleanup(tmp_path, monkeypatch, late):
    import gzip
    import zlib

    import agentworks.execution.copy as copy_service

    data = malformed_gzip(late)
    raw_destination = tmp_path / "raw-destination"
    with pytest.raises((gzip.BadGzipFile, zlib.error)) as raw_failure:
        receive(data, raw_destination)
    assert copy_program.failure_category(raw_failure.value) == copy_program.EXIT_ARCHIVE
    assert raw_destination.exists() == late
    classified = []
    staging = []
    original = copy_service._copy_failure

    def classify(category):
        classified.append(category)
        return original(category)

    def download(request, *, stdout, check):
        assert not request.log_streams
        staging.append(stdout.path)
        stdout.path.write_bytes(data)
        return Result(Completed(0), stderr=b"peer diagnostics must remain hidden")

    monkeypatch.setattr(copy_service, "_copy_failure", classify)
    destination = tmp_path / "destination"
    with pytest.raises(ExternalError) as refused:
        copy_paths(
            SimpleNamespace(run=download),
            CopyOperands("box", "file", str(destination), False),
            recursive=False,
            cwd=None,
        )
    assert classified == [copy_program.EXIT_ARCHIVE]
    assert refused.value.hint
    assert "peer diagnostics" not in str(refused.value) and "peer diagnostics" not in refused.value.hint
    assert destination.exists() == late
    assert staging and all(not path.parent.exists() for path in staging)


@pytest.mark.parametrize("late", [False, True], ids=["invalid-magic", "late-deflate"])
@pytest.mark.parametrize("interpreter", ["controller", "system-guest"])
def test_guest_corrupt_gzip_returns_archive_status_without_traceback(tmp_path, late, interpreter):
    import subprocess
    import sys
    from pathlib import Path

    python = sys.executable if interpreter == "controller" else "/usr/bin/python3"
    if not Path(python).is_file():
        pytest.skip("system guest interpreter unavailable on this controller")
    destination = tmp_path / "destination"
    result = subprocess.run(
        [python, "-I", "-S", copy_program.__file__, "receive", str(destination), "1"],
        input=malformed_gzip(late),
        capture_output=True,
    )
    assert result.returncode == copy_program.EXIT_ARCHIVE
    assert result.stdout == result.stderr == b""
    assert destination.exists() == late


@pytest.mark.parametrize("name,reserved", [("CONOUT$", True), ("ordinary-file", False)])
def test_available_windows_predicate_avoids_legacy_fallback(monkeypatch, name, reserved):
    calls = []

    def modern(part):
        calls.append(part)
        return reserved

    def legacy(part):
        raise AssertionError("legacy fallback called despite modern predicate availability")

    monkeypatch.setattr(copy_program, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(copy_program, "ntpath", SimpleNamespace(isreserved=modern))
    monkeypatch.setattr(copy_program, "PureWindowsPath", legacy)
    if reserved:
        with pytest.raises(copy_program.CopyError):
            copy_program._parts(name)
    else:
        assert copy_program._parts(name) == [name]
    assert calls == [name]
