"""Prove that a failed command keeps the secrets it resolved out of its error and its operation log."""

from __future__ import annotations

import traceback
from typing import TYPE_CHECKING

from agentworks.execution import oplog
from agentworks.secrets.resolver import Resolver

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

SECRET = "resolved-secret"
FAILURE = f"failure-sentinel {SECRET}"
"""What a failing step says: the error must keep the sentinel and lose the secret."""


def resolve_secret(monkeypatch: pytest.MonkeyPatch, log_dir: Path) -> None:
    """Add ``SECRET`` to what every command resolves, and log to ``log_dir`` alone."""
    resolved = vars(Resolver)["values"].fget
    monkeypatch.setattr(Resolver, "values", property(lambda self: {**resolved(self), "probe": SECRET}))
    monkeypatch.setattr(oplog, "LOG_DIR", log_dir)


def assert_hidden(error: BaseException, vm_name: str, stem: str) -> None:
    """``error``, its traceback and the command's one operation log report the failure without the secret.

    The failing step raises a ``RuntimeError``, whose type the traceback keeps.
    """
    shown = "".join(traceback.format_exception(error)) + str(getattr(error, "hint", None))
    (log,) = oplog.vm_logs(vm_name, stem=stem)
    logged = log.read_text(encoding="utf-8")
    assert "failure-sentinel" in str(error) and "failure-sentinel" in logged
    assert SECRET not in shown and SECRET not in logged
    assert "RuntimeError" in shown
