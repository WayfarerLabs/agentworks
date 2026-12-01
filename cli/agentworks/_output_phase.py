"""Ownership of the append-only stdout progress line."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from threading import RLock


class DotLine:
    """One active stdout append position, serialized with complete emissions."""

    def __init__(self, lock: RLock) -> None:
        self._lock = lock
        self._owner: DotPhase | None = None
        self._readers: set[object] = set()

    def close_run(self) -> None:
        """Retire the open run under the emission lock before another write."""
        owner = self._owner
        if owner is None or owner._write is None:
            return
        try:
            owner._write("\n")
        except KeyboardInterrupt:
            # The newline might not have reached the stream. Leave it for
            # the cancellation notice or joined disposal to retry.
            raise
        except BaseException as error:
            self._owner = None
            if not isinstance(error, Exception):
                raise
            # A sink failure belongs to the dots, not to the unrelated
            # message that happened to arrive next (possibly on stderr).
            if owner._failure is None:
                owner._failure = error
        else:
            self._owner = None

    @contextmanager
    def pause_for_input(self) -> Iterator[None]:
        reader = object()
        try:
            with self._lock:
                self.close_run()
                self._readers.add(reader)
            yield
        finally:
            with self._lock:
                self._readers.discard(reader)


class DotPhase:
    """The writer and first failure owned by one joined progress phase."""

    def __init__(self, line: DotLine, label: str, write: Callable[[str], None] | None) -> None:
        self._line = line
        self._label = label
        self._write = write
        self._failure: BaseException | None = None

    def start(self) -> None:
        if self._write is not None:
            with self._line._lock:
                self._line.close_run()
                self._line._owner = self
                try:
                    self._write(self._label)
                except BaseException:
                    # The initial write may have partially succeeded, but its
                    # failure remains primary and no reporter owns it yet.
                    with suppress(BaseException):
                        self._line.close_run()
                    raise

    def tick(self) -> bool:
        """Append and flush a dot, or return false when reporting has failed."""
        with self._line._lock:
            if self._failure is not None:
                return False
            if self._line._readers or self._write is None:
                return True
            try:
                if self._line._owner is not self:
                    self._line.close_run()
                    self._line._owner = self
                self._write(".")
            except BaseException as error:
                self._failure = error
                return False
            return True

    def finish(self) -> BaseException | None:
        """Close the remaining run after the reporter has acknowledged exit."""
        with self._line._lock:
            if self._line._owner is self:
                try:
                    self._line.close_run()
                except KeyboardInterrupt:
                    raise
                except BaseException as error:
                    if self._failure is None:
                        self._failure = error
            return self._failure
