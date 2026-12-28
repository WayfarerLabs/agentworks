"""Prove that a failed command keeps the secrets it resolved out of its operation log.

The CLI keeps them out of the error itself, for every command (``tests/test_error_redaction.py``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.execution import oplog
from agentworks.secrets.resolver import Resolver

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

SECRET = "resolved-secret"
FAILURE = f"failure-sentinel {SECRET}"
"""What a failing step says: the log must keep the sentinel and lose the secret."""


def resolve_secret(monkeypatch: pytest.MonkeyPatch, log_dir: Path) -> None:
    """Add ``SECRET`` to what every command resolves, and log to ``log_dir`` alone."""
    resolved = vars(Resolver)["values"].fget
    monkeypatch.setattr(Resolver, "values", property(lambda self: {**resolved(self), "probe": SECRET}))
    monkeypatch.setattr(oplog, "LOG_DIR", log_dir)


def assert_log_hides_secret(vm_name: str, stem: str, *, sentinel: str = "failure-sentinel") -> None:
    """The command's one operation log reports the failure without the secret."""
    (log,) = oplog.vm_logs(vm_name, stem=stem)
    logged = log.read_text(encoding="utf-8")
    assert sentinel in logged and SECRET not in logged
