"""Native binding operations through searchable, non-readable Linux ancestors."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.plugins.antigravity.conversation_probe import INSPECTION

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or os.geteuid() == 0,
    reason="requires Linux directory search permissions enforced for a non-root user",
)
_SESSION = "dfb4e814-f42d-42eb-ab17-2d0b714c9389"
_RUN = "90a1e799-e767-46b5-a759-f79b974a4c7c"
_NEXT = "36e6a393-e793-4ec8-8ca7-2d17915d5419"
_CID = "45a9188f-66d8-4279-bd0b-f0585e054049"


@pytest.fixture
def native() -> SimpleNamespace:
    namespace: dict[str, Any] = {}
    exec(INSPECTION, namespace)
    return SimpleNamespace(**namespace)


@pytest.fixture
def search_home(tmp_path: Path) -> Iterator[Path]:
    ancestor = tmp_path / "search-only"
    ancestor.mkdir(mode=0o700)
    home = ancestor / "home"
    home.mkdir(mode=0o700)
    ancestor.chmod(0o111)
    try:
        # The fixture must enforce the permission distinction the regression needs.
        with pytest.raises(PermissionError):
            list(ancestor.iterdir())
        yield home
    finally:
        ancestor.chmod(0o700)
        assert stat.S_IMODE(ancestor.stat().st_mode) == 0o700


def _record(home: Path, run: str = _RUN) -> Path:
    return home / ".agentworks/antigravity" / _SESSION / run / "binding.json"


def _seed(home: Path) -> tuple[Path, Path]:
    binding = _record(home)
    binding.parent.mkdir(parents=True, mode=0o700)
    binding.write_text(json.dumps({"version": 1, "session_uuid": _SESSION, "run_id": _RUN, "conversation_id": _CID}))
    binding.chmod(0o600)
    database = home / ".gemini/antigravity-cli/conversations" / f"{_CID}.db"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE trajectory_meta (cascade_id TEXT)")
        connection.execute("INSERT INTO trajectory_meta VALUES (?)", (_CID,))
    return binding, database


def _inspect(native: SimpleNamespace, home: Path) -> object:
    return native.inspect_conversation(
        {"home": str(home), "session_uuid": _SESSION, "run_id": _RUN, "conversation_id": _CID}, str(home)
    )


def test_prepare_record_and_prune_through_search_only_ancestor(native: SimpleNamespace, search_home: Path) -> None:
    native.prepare(str(search_home), _SESSION, _RUN)
    binding = _record(search_home)
    binding.parent.chmod(0o755)
    binding.parent.parent.chmod(0o755)
    native.prepare(str(search_home), _SESSION, _RUN)
    assert stat.S_IMODE(binding.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(binding.parent.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(binding.stat().st_mode) == 0o600

    native.record(str(search_home), _SESSION, _RUN, json.dumps({"conversation_id": _CID}))
    assert json.loads(binding.read_bytes())["conversation_id"] == _CID
    native.prepare(str(search_home), _SESSION, _NEXT)
    assert not binding.parent.exists()
    assert _record(search_home, _NEXT).exists()
    with pytest.raises(FileNotFoundError):
        native.record(str(search_home), _SESSION, _RUN, json.dumps({"conversation_id": _CID}))


def test_exact_resume_probe_through_search_only_ancestor(native: SimpleNamespace, search_home: Path) -> None:
    binding, database = _seed(search_home)
    # Absolute file reads and SQLite access already work without listing the ancestor.
    assert json.loads(binding.read_bytes())["conversation_id"] == _CID
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        assert connection.execute("SELECT cascade_id FROM trajectory_meta").fetchall() == [(_CID,)]
    assert _inspect(native, search_home) == {"status": "present", "conversation_id": _CID}


def test_record_and_probe_need_search_instead_of_directory_listing(native: SimpleNamespace, search_home: Path) -> None:
    binding, database = _seed(search_home)
    prior_run = stat.S_IMODE(binding.parent.stat().st_mode)
    prior_native = stat.S_IMODE(database.parent.stat().st_mode)
    binding.parent.chmod(0o300)
    database.parent.chmod(0o111)
    try:
        with pytest.raises(PermissionError):
            list(binding.parent.iterdir())
        native.record(str(search_home), _SESSION, _RUN, json.dumps({"conversation_id": _CID}))
        assert _inspect(native, search_home) == {"status": "present", "conversation_id": _CID}
    finally:
        binding.parent.chmod(prior_run)
        database.parent.chmod(prior_native)
        assert stat.S_IMODE(binding.parent.stat().st_mode) == prior_run
        assert stat.S_IMODE(database.parent.stat().st_mode) == prior_native


@pytest.mark.parametrize("unreadable", ["binding", "database", "ancestor"])
def test_genuinely_unreadable_state_still_refuses(native: SimpleNamespace, search_home: Path, unreadable: str) -> None:
    binding, database = _seed(search_home)
    target = {"binding": binding, "database": database, "ancestor": search_home.parent}[unreadable]
    previous = stat.S_IMODE(target.stat().st_mode)
    target.chmod(0o400 if unreadable == "ancestor" else 0)
    try:
        assert _inspect(native, search_home) == {"status": "unreadable", "conversation_id": _CID}
    finally:
        target.chmod(previous)
        assert stat.S_IMODE(target.stat().st_mode) == previous


@pytest.mark.parametrize("linked", ["state-parent", "native-parent", "binding", "database"])
def test_search_only_traversal_still_refuses_symlinks(native: SimpleNamespace, search_home: Path, linked: str) -> None:
    binding, database = _seed(search_home)
    target = {
        "state-parent": search_home / ".agentworks",
        "native-parent": search_home / ".gemini",
        "binding": binding,
        "database": database,
    }[linked]
    original = target.with_name(target.name + "-original")
    target.rename(original)
    target.symlink_to(original, target_is_directory=original.is_dir())
    assert _inspect(native, search_home) == {"status": "invalid", "conversation_id": _CID}
    if linked == "state-parent":
        with pytest.raises(OSError):
            native.prepare(str(search_home), _SESSION, _NEXT)
