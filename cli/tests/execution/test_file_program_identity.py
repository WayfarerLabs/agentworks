"""The guest file program's identities and its batched ``observe``, against a real local filesystem.

Runs through ``_file_program_support`` as ``test_file_program.py`` does, and is
Linux only for the same reason.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest

from agentworks.execution import file_program
from tests.execution._file_program_support import Guest, digest
from tests.execution._file_program_support import guest as guest

if sys.platform == "linux":
    import grp
    import pwd

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the file program walks paths with Linux's O_PATH")

_TICK = 0.05
"""Longer than the change-time clock's coarsest tick, so a later change moves the change time."""


def _identity(path: Path) -> list[int]:
    metadata = os.stat(path, follow_symlinks=False)
    return [metadata.st_dev, metadata.st_ino, metadata.st_ctime_ns]


def _observe(guest: Guest, paths: list[Path], *, forbidden: tuple[Path, ...] = (), **names: str | None) -> dict:
    params = {
        "paths": [str(path) for path in paths],
        "forbidden": [str(place) for place in forbidden],
        "owner": names.get("owner"),
        "group": names.get("group"),
    }
    result = guest.run("observe", params)
    assert result.returncode == 0, result.stderr
    assert result.stdout.count(b"\n") == 1
    report: dict = json.loads(result.stdout)
    return report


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


# -- Observe -----------------------------------------------------------------------------------


def test_observe_reports_each_path_s_state_in_order(guest: Guest) -> None:
    tree = guest.tree
    (tree / "dir").mkdir()
    (tree / "dir" / "file").write_bytes(b"content")
    (tree / "dir" / "file").chmod(0o640)
    (tree / "plain").write_bytes(b"plain")
    os.mkfifo(tree / "fifo")
    paths = [tree / "dir" / "file", tree / "dir", tree / "missing", tree / "gone" / "file", tree / "plain" / "x"]
    paths.append(tree / "fifo")

    observed = _observe(guest, paths)["paths"]

    metadata = os.stat(tree / "dir" / "file")
    assert observed[0] == {
        "kind": "file",
        "mode": 0o640,
        "uid": metadata.st_uid,
        "gid": metadata.st_gid,
        "identity": _identity(tree / "dir" / "file"),
        "digest": digest(b"content"),
        "reaches": [],
    }
    assert [state["kind"] for state in observed[1:]] == ["directory", "absent", "absent", "other", "other"]


def test_observe_counts_the_missing_parents_of_an_absent_path(guest: Guest) -> None:
    tree = guest.tree
    (tree / "here").mkdir()
    paths = [tree / "here" / "file", tree / "here" / "gone" / "file", tree / "gone" / "deeper" / "file"]

    observed = _observe(guest, paths)["paths"]

    assert [state["missing_parents"] for state in observed] == [0, 1, 2]


@pytest.mark.parametrize("where", ["destination", "parent", "root"])
def test_observe_reports_a_link_on_any_component_and_reads_nothing_through_it(guest: Guest, where: str) -> None:
    real = guest.root / "real"
    (real / "place").mkdir(parents=True)
    (real / "place" / "file").write_bytes(b"target")
    if where == "destination":
        (guest.tree / "file").symlink_to(real / "place" / "file")
        path = guest.tree / "file"
    elif where == "parent":
        (guest.tree / "place").mkdir()
        (guest.tree / "place" / "sub").symlink_to(real / "place", target_is_directory=True)
        path = guest.tree / "place" / "sub" / "file"
    else:
        # The place's own root is a link: every key beneath it is reached through one.
        (guest.tree / "place").symlink_to(real / "place", target_is_directory=True)
        path = guest.tree / "place" / "file"

    (observed,) = _observe(guest, [path])["paths"]

    assert observed["kind"] == "link"
    assert "digest" not in observed


def test_observe_resolves_the_owner_and_group_names(guest: Guest) -> None:
    account = pwd.getpwuid(os.getuid())
    owner, group = account.pw_name, grp.getgrgid(os.getgid()).gr_name

    named = _observe(guest, [], owner=owner, group=group)
    primary = _observe(guest, [], owner=owner)
    unknown = _observe(guest, [], owner="agw-no-such-user", group="agw-no-such-group")
    unnamed = _observe(guest, [])

    assert (named["uid"], named["gid"]) == (os.getuid(), os.getgid())
    # With no group named, the owner's primary group as the account database has it.
    assert (primary["uid"], primary["gid"]) == (os.getuid(), account.pw_gid)
    assert (unknown["uid"], unknown["gid"]) == (None, None)
    assert (unnamed["uid"], unnamed["gid"]) == (None, None)


def test_observe_names_each_forbidden_place_a_path_reaches_by_identity(guest: Guest) -> None:
    tree = guest.tree
    (tree / "workspaces" / "ws").mkdir(parents=True)
    (tree / "elsewhere").mkdir()
    (tree / "grant").write_bytes(b"grant")
    os.link(tree / "grant", tree / "elsewhere" / "hard")
    # A link to a place stands for the place: the program stats it following the link.
    (tree / "alias").symlink_to(tree / "workspaces", target_is_directory=True)
    forbidden = (tree / "alias", tree / "grant", tree / "never")
    paths = [tree / "workspaces" / "ws" / "file", tree / "elsewhere" / "hard", tree / "workspaces", tree / "elsewhere"]

    observed = _observe(guest, paths, forbidden=forbidden)["paths"]

    assert [state["reaches"] for state in observed] == [[0], [1], [0], []]


def test_observe_reports_a_path_it_may_not_look_at_as_denied(guest: Guest) -> None:
    if os.geteuid() == 0:
        pytest.skip("root is never denied a search")
    closed = guest.tree / "closed"
    closed.mkdir()
    (closed / "file").write_bytes(b"x")
    closed.chmod(0)
    try:
        observed = _observe(guest, [closed / "file", guest.tree])["paths"]
    finally:
        closed.chmod(stat.S_IRWXU)

    assert [state["kind"] for state in observed] == ["denied", "directory"]


def test_observe_reports_a_path_it_cannot_read_as_unreadable_and_still_observes_the_rest(guest: Guest) -> None:
    long = "x" * 256
    paths = [guest.tree / long / "file", guest.tree / long, guest.tree]

    observed = _observe(guest, paths)["paths"]

    assert [state["kind"] for state in observed] == ["unreadable", "unreadable", "directory"]
    assert {state["error"] for state in observed[:2]} == {"ENAMETOOLONG"}
