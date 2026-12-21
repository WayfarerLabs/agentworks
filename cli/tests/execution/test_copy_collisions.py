"""Receiving filesystem identities preserve distinct source entries."""

from __future__ import annotations

import io
import os
import stat
import tarfile
from types import SimpleNamespace

import pytest

from agentworks.execution import copy_program

pytestmark = pytest.mark.windows


def archive(entries: list[tuple[str, bytes | None]]) -> bytes:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as packed:
        for name, content in entries:
            member = tarfile.TarInfo(name)
            member.mode = 0o755 if content is None else 0o644
            if content is None:
                member.type = tarfile.DIRTYPE
                packed.addfile(member)
            else:
                member.size = len(content)
                packed.addfile(member, io.BytesIO(content))
    return output.getvalue()


def simulate_name_alias(monkeypatch, first: str, second: str) -> None:
    """Simulate one receiver name-resolution rule, without changing native stat."""
    native_join = os.path.join

    def join(parent: str, name: str) -> str:
        prior = native_join(parent, first)
        return prior if name == second and os.path.lexists(prior) else native_join(parent, name)

    path = SimpleNamespace(**{**vars(os.path), "join": join})
    monkeypatch.setattr(copy_program, "os", SimpleNamespace(**{**vars(os), "path": path}))


def test_native_case_sensitive_entries_remain_distinct(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "Alpha").write_bytes(b"first")
    if (source / "alpha").exists():
        pytest.skip("native source filesystem does not support case-distinct entries")
    (source / "alpha").write_bytes(b"second")
    packed = io.BytesIO()
    copy_program.pack(str(source), packed, True)
    destination = tmp_path / "destination"
    copy_program.receive(str(destination), io.BytesIO(packed.getvalue()), True)
    assert (destination / "Alpha").read_bytes() == b"first"
    assert (destination / "alpha").read_bytes() == b"second"


@pytest.mark.parametrize("first,second", [("Alpha", "alpha"), ("\u00e9", "e\u0301")], ids=["case", "normalization"])
def test_simulated_file_alias_refuses_before_overwriting_first_member(tmp_path, monkeypatch, first, second):
    simulate_name_alias(monkeypatch, first, second)
    destination = tmp_path / "destination"
    packed = archive([("source", None), (f"source/{first}", b"first"), (f"source/{second}", b"second")])
    with pytest.raises(copy_program.CopyError) as caught:
        copy_program.receive(str(destination), io.BytesIO(packed), True)
    assert caught.value.category == copy_program.EXIT_ARCHIVE
    assert (destination / first).read_bytes() == b"first"
    assert list(destination.iterdir()) == [destination / first]


@pytest.mark.parametrize("second_header", [True, False], ids=["explicit-directory", "implicit-parent"])
def test_simulated_directory_alias_refuses_subtree_merge(tmp_path, monkeypatch, second_header):
    simulate_name_alias(monkeypatch, "Alpha", "alpha")
    entries = [("source", None), ("source/Alpha", None), ("source/Alpha/file", b"first")]
    if second_header:
        entries.append(("source/alpha", None))
    entries.append(("source/alpha/other", b"second"))
    destination = tmp_path / "destination"
    with pytest.raises(copy_program.CopyError) as caught:
        copy_program.receive(str(destination), io.BytesIO(archive(entries)), True)
    assert caught.value.category == copy_program.EXIT_ARCHIVE
    assert (destination / "Alpha" / "file").read_bytes() == b"first"
    assert not (destination / "Alpha" / "other").exists()


def test_native_existing_hardlinks_refuse_second_source_member(tmp_path):
    destination = tmp_path / "destination"
    (destination / "source").mkdir(parents=True)
    first = destination / "source" / "first"
    first.write_bytes(b"old")
    second = destination / "source" / "second"
    second.hardlink_to(first)
    packed = archive([("source", None), ("source/first", b"first contents"), ("source/second", b"second contents")])
    with pytest.raises(copy_program.CopyError) as caught:
        copy_program.receive(str(destination), io.BytesIO(packed), True)
    assert caught.value.category == copy_program.EXIT_ARCHIVE
    assert os.path.samefile(first, second)
    assert first.read_bytes() == second.read_bytes() == b"first contents"


@pytest.mark.parametrize("directory", [True, False], ids=["directory", "file"])
def test_simulated_preexisting_alias_first_use_preserves_overwrite_policy(tmp_path, monkeypatch, directory):
    simulate_name_alias(monkeypatch, "Alpha", "alpha")
    destination = tmp_path / "destination"
    (destination / "source").mkdir(parents=True)
    existing = destination / "source" / "Alpha"
    if directory:
        existing.mkdir()
        existing = existing / "file"
    existing.write_bytes(b"long previous contents")
    if os.name == "posix":
        existing.chmod(0o640)
    mode = stat.S_IMODE(existing.stat().st_mode)
    entries = [("source", None)]
    if directory:
        entries.append(("source/alpha", None))
        entries.append(("source/alpha/file", b"new"))
    else:
        entries.append(("source/alpha", b"new"))
    copy_program.receive(str(destination), io.BytesIO(archive(entries)), True)
    assert existing.read_bytes() == b"new"
    assert stat.S_IMODE(existing.stat().st_mode) == mode


def test_native_preexisting_hardlink_first_use_still_overwrites_in_place(tmp_path):
    first = tmp_path / "first"
    first.write_bytes(b"long old contents")
    alias = tmp_path / "alias"
    alias.hardlink_to(first)
    mode = stat.S_IMODE(first.stat().st_mode)
    copy_program.receive(str(alias), io.BytesIO(archive([("source", b"new")])), False)
    assert first.read_bytes() == alias.read_bytes() == b"new"
    assert os.path.samefile(first, alias)
    assert stat.S_IMODE(alias.stat().st_mode) == mode
