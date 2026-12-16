"""String predicates over ``/``-separated paths, shared by the rules that place operator-declared paths.

Plain string work with no filesystem access and no ``os.path``, so a rule built
from them answers the same on every workstation, Windows included.
"""

from __future__ import annotations


def plain_relative(path: str) -> bool:
    """Whether ``path`` is relative with no empty, ``.`` or ``..`` component, so no leading or trailing ``/``."""
    return all(part not in ("", ".", "..") for part in path.split("/"))


def conflicts(a: str, b: str) -> bool:
    """Whether ``a`` and ``b`` are one path or one lies inside the other.

    Both are relative or both absolute, and normalized as
    :func:`plain_relative` (after one leading ``/``) requires.
    """
    return a == b or within(a, b) or within(b, a)


def within(path: str, place: str) -> bool:
    """Whether ``path`` lies strictly inside ``place``, ``/`` included as a place."""
    return path.startswith(place.rstrip("/") + "/")
