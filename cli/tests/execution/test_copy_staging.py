"""An upload never consumes its own private staging directory."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from agentworks.errors import ExternalError
from agentworks.execution import copy_program
from agentworks.execution.copy import copy_paths
from agentworks.scp import CopyOperands
from tests.conftest import requires_symlinks
from tests.execution.test_copy import LocalAccess

pytestmark = pytest.mark.windows


@pytest.mark.parametrize("alias", [False, pytest.param(True, marks=requires_symlinks)])
def test_upload_excludes_owned_stage_and_alias_but_preserves_user_contents(tmp_path, monkeypatch, alias):
    source = tmp_path / "source"
    staging = source / "tmp"
    staging.mkdir(parents=True)
    (staging / "agw-scp-user").mkdir()
    (staging / "agw-scp-user" / "file").write_bytes(b"user temporary data")
    (source / "nested").mkdir()
    (source / "nested" / "empty").mkdir()
    (source / "nested" / "file").write_bytes(b"\x00\xffordinary data")
    monkeypatch.setattr("tempfile.tempdir", str(staging))
    pack = copy_program.pack
    owned = []

    def observe_pack(path, output, recursive, **kwargs):
        owned.append(Path(output.name).parent)
        if alias:
            (source / "stage-alias").symlink_to(owned[-1], target_is_directory=True)
        return pack(path, output, recursive, **kwargs)

    monkeypatch.setattr(copy_program, "pack", observe_pack)
    access = LocalAccess(tmp_path)
    destination = tmp_path / "received"
    assert copy_paths(access, CopyOperands("box", str(destination), str(source), True), recursive=True, cwd=None) == 0
    assert (destination / "nested" / "file").read_bytes() == b"\x00\xffordinary data"
    assert (destination / "nested" / "empty").is_dir()
    assert (destination / "tmp" / "agw-scp-user" / "file").read_bytes() == b"user temporary data"
    assert {entry.name for entry in (destination / "tmp").iterdir()} == {"agw-scp-user"}
    assert not (destination / "stage-alias").exists()
    assert owned and all(not directory.exists() for directory in owned)


@pytest.mark.parametrize("error", [KeyboardInterrupt, OSError])
@pytest.mark.parametrize("during_pack", [True, False])
def test_source_nested_stage_cleanup_after_pack_or_dispatch_failure(tmp_path, monkeypatch, error, during_pack):
    source = tmp_path / "source"
    source.mkdir()
    (source / "file").write_bytes(b"ordinary data")
    monkeypatch.setattr("tempfile.tempdir", str(source))
    pack = copy_program.pack
    owned = []
    dispatched = []

    def failing_pack(path, output, recursive, **kwargs):
        owned.append(Path(output.name).parent)
        pack(path, output, recursive, **kwargs)
        if during_pack:
            raise error()

    def fail_dispatch(request, **kwargs):
        dispatched.append(request)
        raise error()

    monkeypatch.setattr(copy_program, "pack", failing_pack)
    with pytest.raises(error if error is KeyboardInterrupt else ExternalError):
        copy_paths(
            SimpleNamespace(run=fail_dispatch),
            CopyOperands("box", "received", str(source), True),
            recursive=True,
            cwd=None,
        )
    assert bool(dispatched) is not during_pack
    assert owned and all(not directory.exists() for directory in owned)
    assert {entry.name for entry in source.iterdir()} == {"file"}
