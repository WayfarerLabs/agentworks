"""Synthetic native boundary for portable Keychain worker tests."""

from __future__ import annotations

import os

from agentworks.plugins.macos_keychain.native import SUCCESS, UNLOCKED


class FakeKeychain:
    def __init__(self) -> None:
        self.allowed: bool | None = None
        self.opened: list[str | None] = []
        self.closed: list[int] = []
        self.reads: list[tuple[int, str, str]] = []
        self.unlocks: list[int] = []
        self.interaction_status = SUCCESS
        self.open_status = SUCCESS
        self.reference: int | None = 17
        self.statuses = [(SUCCESS, UNLOCKED)]
        self.unlock_status = SUCCESS
        self.read_status = SUCCESS
        self.value = os.environ.get("KEYCHAIN_SYNTHETIC_VALUE", "synthetic-value").encode("utf-8")
        self.read_error: BaseException | None = None
        self.close_error: BaseException | None = None

    def interaction(self, allowed: bool) -> int:
        self.allowed = allowed
        return self.interaction_status

    def open(self, path: str | None) -> tuple[int, int | None]:
        self.opened.append(path)
        return self.open_status, self.reference

    def status(self, reference: int) -> tuple[int, int]:
        status = self.statuses[0]
        if len(self.statuses) > 1:
            self.statuses.pop(0)
        return status

    def unlock(self, reference: int) -> int:
        self.unlocks.append(reference)
        return self.unlock_status

    def read(self, reference: int, service: str, account: str) -> tuple[int, bytes]:
        self.reads.append((reference, service, account))
        if self.read_error is not None:
            raise self.read_error
        return self.read_status, self.value

    def close(self, reference: int) -> None:
        self.closed.append(reference)
        if self.close_error is not None:
            raise self.close_error
