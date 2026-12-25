"""Scoped diagnostic containment for native secret providers."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from threading import RLock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

_LOCK = RLock()


@contextmanager
def quiet_provider_logging(*roots: str) -> Iterator[None]:
    """Serialize handler replacement and restore it across nested operations."""
    with _LOCK:
        names = set(roots)
        names.update(
            name for name in logging.Logger.manager.loggerDict if name.startswith(tuple(root + "." for root in roots))
        )
        saved: list[tuple[logging.Logger, list[logging.Handler], bool]] = []
        for name in names:
            logger = logging.getLogger(name)
            saved.append((logger, logger.handlers, logger.propagate))
            logger.handlers = [logging.NullHandler()]
            logger.propagate = False
        try:
            yield
        finally:
            for logger, handlers, propagate in saved:
                logger.handlers = handlers
                logger.propagate = propagate
