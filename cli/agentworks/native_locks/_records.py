"""Holder records: which operation holds a lock set, so a refusal can name it.

Each held set writes one JSON record in its VM's ``holders/`` directory once
it is acquired and removes it on release. A refusal reads the records that
hold the refused entity in a conflicting mode and names the earliest whose
process is still running (:func:`~._os.process_alive`), removing every
record whose process is gone. Records are advisory: the entity locks decide, so a
missing record, or one whose process has exited, only turns a refusal's
message generic. A process ID the OS has given to an unrelated process can
make a record of an exited holder look live, so the refusal names an
operation that has finished; that mislabel is accepted. So is the one left
on Windows when a reader has a record open at the moment its holder
removes it: the record stays until its process is gone.

Records live beside the operator's database in a 0700 directory and carry
only the holder's process ID, its command path, the entity keys and modes,
and the acquisition time: never argument or option values, secrets,
environment, or prompt answers.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import secrets
import time
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._entities import LockMode, modes_conflict
from ._os import process_alive

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from ._entities import Entity

operation_label: ContextVar[tuple[str, ...]] = ContextVar("native_lock_operation_label", default=("agw",))
"""The command path a holder record names, ``("agw", "workspace", "rehome")`` for example.

Only the CLI layer sets it, from the command names Click resolved, so it
never holds an argument or option value. Outside the CLI it stays ``("agw",)``.
"""

RECORD_MAX_BYTES = 1 << 20
"""The most a reader reads of one record; a larger file is not a record this release wrote."""

PID_LIMIT = 1 << 31
"""Every process ID a record names is below this, the bound of ``os.kill``'s C int; Windows' DWORD cannot alias."""

_BINARY = getattr(os, "O_BINARY", 0)
_MODE_NAMES = {LockMode.SHARED: "shared", LockMode.EXCLUSIVE: "exclusive"}
_MODES_BY_NAME = {name: mode for mode, name in _MODE_NAMES.items()}


@dataclass(frozen=True)
class HolderInfo:
    """The live holder a refusal names: its command path, the entity it holds and how, and for how long."""

    command: tuple[str, ...]
    entity: str
    mode: LockMode
    held_for: float
    """Seconds the holder had held its set when the refusal read its record."""


@dataclass(frozen=True)
class _Record:
    pid: int
    command: tuple[str, ...]
    acquired: float
    entities: tuple[tuple[str, LockMode], ...]


def write_record(directory: Path, modes: Mapping[Entity, LockMode], *, acquired: float) -> Path:
    """Write the record of a set this process just acquired and return its path."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = json.dumps(
        {
            "pid": os.getpid(),
            "command": list(operation_label.get()),
            "acquired": acquired,
            "entities": [{"key": entity.key, "mode": _MODE_NAMES[mode]} for entity, mode in modes.items()],
        }
    ).encode()
    path = directory / f"{secrets.token_hex(8)}.json"
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | _BINARY, 0o600)
    try:
        with os.fdopen(fd, "wb") as record:
            record.write(payload)
    except BaseException:
        remove_record(path)
        raise
    return path


def remove_record(path: Path) -> None:
    """Remove a record if this process can: a reader may have removed it already, or have it open on Windows."""
    with contextlib.suppress(FileNotFoundError, PermissionError):
        path.unlink()


def find_holder(directory: Path, refused: Entity, mode: LockMode) -> HolderInfo | None:
    """The earliest running holder whose record holds ``refused`` in a mode conflicting with ``mode``.

    Removes every record whose process has exited, so crashed holders'
    records do not pile up, and skips, leaving in place, any that do not
    parse, which a reader racing its holder's write can see.
    """
    now = time.time()
    found: tuple[float, HolderInfo] | None = None
    for path in sorted(directory.glob("*.json")):
        record = _read(path)
        if record is None:
            continue
        if not process_alive(record.pid):
            remove_record(path)
            continue
        held = next((held for key, held in record.entities if key == refused.key and modes_conflict(held, mode)), None)
        if held is None:
            continue
        if found is None or record.acquired < found[0]:
            found = (record.acquired, HolderInfo(record.command, refused.key, held, max(0.0, now - record.acquired)))
    return None if found is None else found[1]


def _read(path: Path) -> _Record | None:
    """The record at ``path``, or ``None`` when it is gone, unreadable, too large or malformed.

    Boundary: another process wrote it, so at most :data:`RECORD_MAX_BYTES`
    are read.
    """
    try:
        with path.open("rb") as record:
            content = record.read(RECORD_MAX_BYTES + 1)
    except OSError:
        return None
    return None if len(content) > RECORD_MAX_BYTES else _parse(content)


def _parse(content: bytes) -> _Record | None:
    """Validate a record read from disk, which another process wrote and may have left half-written."""
    try:
        data = json.loads(content)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    pid, command, acquired, entities = (data.get(name) for name in ("pid", "command", "acquired", "entities"))
    if not isinstance(pid, int) or isinstance(pid, bool) or not 0 < pid < PID_LIMIT:
        return None
    if not isinstance(acquired, int | float) or isinstance(acquired, bool):
        return None
    try:
        acquired_at = float(acquired)
    except OverflowError:
        # A JSON integer too large for a float, such as 10**400.
        return None
    if not math.isfinite(acquired_at):
        return None
    if not isinstance(command, list) or not all(isinstance(word, str) for word in command):
        return None
    if not isinstance(entities, list):
        return None
    held: list[tuple[str, LockMode]] = []
    for entry in entities:
        if not isinstance(entry, dict):
            return None
        key, mode_name = entry.get("key"), entry.get("mode")
        if not isinstance(key, str) or not isinstance(mode_name, str) or mode_name not in _MODES_BY_NAME:
            return None
        held.append((key, _MODES_BY_NAME[mode_name]))
    return _Record(pid, tuple(command), acquired_at, tuple(held))
