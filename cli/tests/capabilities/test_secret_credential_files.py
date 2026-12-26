"""The shared credential boundary preserves native absence and checked reads."""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any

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


@pytest.mark.parametrize(
    "path",
    [
        "/dev/stdin",
        "/dev/fd/0",
        "/proc/self/fd/0",
        "/proc/thread-self/fd/0",
        "/DEV/stdin",
        "/DeV/STDOUT",
        "/dev/StDeRr",
        "/DEV/Fd/0",
        "/PROC/SELF/FD/0",
        "/PrOc/Thread-Self/Fd/0",
    ],
)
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


@pytest.mark.windows
@pytest.mark.parametrize("phase", ["read", "close"])
def test_post_open_absence_is_a_read_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, phase: str) -> None:
    path = tmp_path / "credential"
    path.write_bytes(b"credential")
    real_fdopen, real_close = os.fdopen, os.close
    closed: list[int] = []

    class FailedRead:
        def read(self) -> bytes:
            raise FileNotFoundError("synthetic-post-open-failure")

    @contextmanager
    def fdopen(descriptor: int, *args: Any, **kwargs: Any):
        with real_fdopen(descriptor, *args, **kwargs):
            yield FailedRead()

    def close(descriptor: int) -> None:
        real_close(descriptor)
        closed.append(descriptor)
        if phase == "close":
            raise FileNotFoundError("synthetic-post-open-failure")

    monkeypatch.setattr(os, "close", close)
    if phase == "read":
        monkeypatch.setattr(os, "fdopen", fdopen)
    with pytest.raises(OSError) as raised:
        read_regular_file(str(path))
    assert not isinstance(raised.value, FileNotFoundError)
    assert "synthetic-post-open-failure" not in str(raised.value)
    assert len(closed) == 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX descriptor aliases")
@pytest.mark.parametrize("kind", ["absolute", "relative", "parent", "nested", "noncanonical", "loop"])
def test_symlink_traversal_refuses_alias_before_open(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, kind: str
) -> None:
    link = tmp_path / "credential"
    if kind == "absolute":
        link.symlink_to("/dev/stdin")
    elif kind == "relative":
        link.symlink_to(os.path.relpath("/dev/stdin", tmp_path))
    elif kind == "parent":
        link.symlink_to("/dev/../dev/stdin")
    elif kind == "nested":
        (tmp_path / "projected").symlink_to("/dev")
        link.symlink_to("projected/stdin")
    elif kind == "noncanonical":
        link = Path("/dev/../dev/fd/0")
    else:
        link.symlink_to("credential")

    def unexpected_open(*args: object, **kwargs: object) -> int:
        pytest.fail("unsafe alias reached file open")

    monkeypatch.setattr(os, "open", unexpected_open)
    with pytest.raises(OSError) as raised:
        read_regular_file(str(link))
    assert not isinstance(raised.value, FileNotFoundError)


@pytest.mark.skipif(os.name != "posix", reason="POSIX projected-file symlinks")
def test_nested_projected_symlinks_and_parent_segments_keep_native_resolution(tmp_path: Path) -> None:
    version = tmp_path / "version"
    nested = version / "nested"
    nested.mkdir(parents=True)
    (version / "token").write_bytes(b"projected-token")
    (tmp_path / "current").symlink_to("version", target_is_directory=True)
    (tmp_path / "credential").symlink_to("current/nested/../token")
    assert read_regular_file(str(tmp_path / "credential")) == b"projected-token"
