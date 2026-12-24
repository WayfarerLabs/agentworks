"""The shared credential boundary preserves native absence and checked reads."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agentworks.capabilities.secret_backend.files import read_regular_file


@pytest.mark.windows
def test_regular_file_preserves_bytes_and_symlink_resolution(tmp_path: Path) -> None:
    target = tmp_path / "credential"
    target.write_bytes(b"\x00credential\r\n\xff")
    assert read_regular_file(str(target)) == target.read_bytes()
    link = tmp_path / "link"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("host does not permit symlinks")
    assert read_regular_file(str(link)) == target.read_bytes()


@pytest.mark.windows
def test_missing_file_retains_native_absence(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_regular_file(str(tmp_path / "missing"))


@pytest.mark.windows
def test_directory_is_an_opaque_failure(tmp_path: Path) -> None:
    with pytest.raises(OSError) as raised:
        read_regular_file(str(tmp_path))
    assert not isinstance(raised.value, FileNotFoundError)
    assert str(tmp_path) not in str(raised.value)


@pytest.mark.parametrize("path", ["/dev/stdin", "/dev/fd/0", "/proc/self/fd/0", "/proc/thread-self/fd/0"])
def test_descriptor_alias_is_refused_before_open(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    def unexpected_open(*args: object, **kwargs: object) -> int:
        pytest.fail("descriptor alias reached open")

    monkeypatch.setattr(os, "open", unexpected_open)
    with pytest.raises(OSError) as raised:
        read_regular_file(path)
    assert not isinstance(raised.value, FileNotFoundError)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="host has no named pipes")
def test_fifo_does_not_block(tmp_path: Path) -> None:
    path = tmp_path / "fifo"
    os.mkfifo(path)
    with pytest.raises(OSError):
        read_regular_file(str(path))
