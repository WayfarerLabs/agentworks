"""String predicates over ``/``-separated paths, shared by the rules that place operator-declared paths.

Plain string work with no filesystem access and no ``os.path``, so a rule built
from them answers the same on every workstation, Windows included.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


def plain_relative(path: str) -> bool:
    """Whether ``path`` is relative with no empty, ``.`` or ``..`` component, so no leading or trailing ``/``."""
    return all(part not in ("", ".", "..") for part in path.split("/"))


def conflicts(path: str, paths: Iterable[str]) -> bool:
    """Whether ``path`` is, holds, or lies inside one of ``paths``.

    ``path`` and ``paths`` are all relative or all absolute, and normalized as
    :func:`plain_relative` (after one leading ``/``) requires.
    """
    prefix = path.rstrip("/") + "/"
    return any(other == path or other.startswith(prefix) or path.startswith(other.rstrip("/") + "/") for other in paths)
