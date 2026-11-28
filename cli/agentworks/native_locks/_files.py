"""Where each entity's lock file and each VM's holder records live.

The vm file keeps the path every release since v0.19.0 locks, so older and
newer processes contend on one file. Every file is created on first use and
never unlinked: unlinking could let two processes lock different inodes.

Everything below the vm file is named by a 16-hex-character digest prefix,
so no lock path is longer than the vm file, and every lock path fits
Windows' default 260-character limit whenever the vm file does. A short digest is safe. A collision
between two entities makes them contend on one file, a spurious refusal;
one between two VMs makes them share a holders directory, so a refusal may
name the other VM's holder. Neither ever lets two holders hold one entity.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from ._entities import EntityKind

if TYPE_CHECKING:
    from pathlib import Path

    from ._entities import Entity

_SHORT_DIGEST_LENGTH = 16


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _short_digest(text: str) -> str:
    return _digest(text)[:_SHORT_DIGEST_LENGTH]


def _lock_directory(database_path: Path) -> Path:
    return database_path.parent / f".{database_path.name}.native-locks"


def _vm_directory(database_path: Path, vm: str) -> Path:
    return _lock_directory(database_path) / f"{_short_digest(vm)}.d"


def entity_lock_path(database_path: Path, entity: Entity) -> Path:
    """The lock file of ``entity``, whose directory the caller creates.

    ``database_path`` must already be resolved.
    """
    if entity.kind is EntityKind.VM:
        return _lock_directory(database_path) / _digest(entity.vm)
    directory = _vm_directory(database_path, entity.vm)
    if entity.kind is EntityKind.GRANT_ALL:
        return directory / str(entity.kind)
    if entity.kind is EntityKind.GRANT:
        workspace, account = entity.parents
        file_key = workspace.name + "\0" + account.name
    else:
        file_key = entity.name
    return directory / f"{entity.kind}-{_short_digest(file_key)}"


def holders_directory(database_path: Path, vm: str) -> Path:
    """The directory of ``vm``'s holder records; it may not exist yet."""
    return _vm_directory(database_path, vm) / "holders"
