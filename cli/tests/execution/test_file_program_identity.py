"""The guest file program's identities, against a real local filesystem.

Runs through ``_file_program_support`` as ``test_file_program.py`` does, and is
Linux only for the same reason.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

from agentworks.execution import file_program
from tests.execution._file_program_support import Guest, digest
from tests.execution._file_program_support import guest as guest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the file program walks paths with Linux's O_PATH")

_TICK = 0.05
"""Longer than the change-time clock's coarsest tick, so a later change moves the change time."""


def _identity(path: Path) -> list[int]:
    metadata = os.stat(path, follow_symlinks=False)
    return [metadata.st_dev, metadata.st_ino, metadata.st_ctime_ns]


# -- Written identities --------------------------------------------------------------------


@pytest.mark.parametrize("operation", ["write", "write_if"])
def test_a_write_prints_the_identity_of_the_file_it_published(guest: Guest, operation: str) -> None:
    destination = guest.tree / "nested" / "file"

    written = guest.write(destination, b"content") if operation == "write" else guest.write_if(destination, b"content")

    assert written.returncode == 0, written.stderr
    assert json.loads(written.stdout) == _identity(destination)


def test_a_preserving_write_prints_the_identity_after_its_metadata_is_copied(guest: Guest) -> None:
    destination = guest.tree / "file"
    destination.write_bytes(b"before")
    destination.chmod(0o640)

    written = guest.write_if(destination, b"after", expected=digest(b"before"), preserve=True)

    assert written.returncode == 0, written.stderr
    assert json.loads(written.stdout) == _identity(destination)


def test_a_refused_write_prints_nothing(guest: Guest) -> None:
    destination = guest.tree / "file"
    destination.write_bytes(b"someone else's")

    refused = guest.write_if(destination, b"ours", expected=None)

    assert (refused.returncode, refused.stdout) == (file_program.EXIT_CONFLICT, b"")


# -- Removal by identity -------------------------------------------------------------------


def test_remove_if_removes_a_file_that_still_has_the_written_identity(guest: Guest) -> None:
    destination = guest.tree / "file"
    identity = json.loads(guest.write_if(destination, b"secret").stdout)

    removed = guest.remove_if(destination, identity=identity)

    assert removed.returncode == 0, removed.stderr
    assert not destination.exists()


@pytest.mark.parametrize("change", ["edited in place", "recreated", "re-moded", "absent"])
def test_remove_if_refuses_a_file_whose_identity_changed_and_leaves_it(guest: Guest, change: str) -> None:
    destination = guest.tree / "file"
    identity = json.loads(guest.write_if(destination, b"secret").stdout)
    time.sleep(_TICK)
    if change == "edited in place":
        with destination.open("r+b") as handle:
            handle.write(b"SECRET")
    elif change == "recreated":
        destination.unlink()
        destination.write_bytes(b"secret")
    elif change == "re-moded":
        destination.chmod(0o644)
    else:
        destination.unlink()

    refused = guest.remove_if(destination, identity=identity)

    assert refused.returncode == file_program.EXIT_CONFLICT
    assert destination.exists() is (change != "absent")


def test_remove_if_by_identity_refuses_a_link_leaving_its_target(guest: Guest) -> None:
    target = guest.root / "target"
    target.write_bytes(b"target")
    (guest.tree / "link").symlink_to(target)

    refused = guest.remove_if(guest.tree / "link", identity=_identity(target))

    assert refused.returncode == file_program.EXIT_UNSUITABLE
    assert target.read_bytes() == b"target"
