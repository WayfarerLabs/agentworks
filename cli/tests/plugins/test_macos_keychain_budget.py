"""Source-turn preparation consumes the allowance handed to the native worker."""

from __future__ import annotations

import json
import subprocess

import pytest

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendResolved,
    EnvVarBackend,
    FailureReason,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    ResolutionIntent,
    SecretLookupRequest,
    TtyInteractionAccess,
)
from agentworks.capabilities.secret_backend.env_var import EnvVarSourceConfig
from agentworks.plugins.macos_keychain import backend
from agentworks.plugins.macos_keychain.config import MacOSKeychainMapping, MacOSKeychainSourceConfig
from agentworks.resources.graph import Readiness
from agentworks.schema import CapabilityBlock
from agentworks.secrets import SecretDecl, SecretSourceDecl
from agentworks.secrets.outcomes import ResolutionFailed
from agentworks.secrets.preview import preview_batch
from agentworks.secrets.resolve import ActiveSource, resolve_batch

pytestmark = pytest.mark.windows


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def _preparation(monkeypatch: pytest.MonkeyPatch, clock: Clock, stage: str, cost: float) -> None:
    owner = {"mapping": MacOSKeychainMapping, "config": MacOSKeychainSourceConfig, "json": json}[stage]
    attribute = "dumps" if stage == "json" else "model_dump"
    original = getattr(owner, attribute)

    def prepare(*args, **kwargs):
        result = original(*args, **kwargs)
        clock.now += cost
        return result

    monkeypatch.setattr(owner, attribute, prepare)


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("cost", [2.0, 5.0, 6.0])
@pytest.mark.parametrize("stage", ["mapping", "config", "json"])
def test_core_turn_charges_preparation_before_native_handoff_or_fallback(
    monkeypatch: pytest.MonkeyPatch, stage: str, cost: float, preview: bool
) -> None:
    source = ActiveSource(
        source=SecretSourceDecl(name="native", backend=CapabilityBlock.of("macos-keychain")),
        backend_class=backend.MacOSKeychainBackend,
        config=MacOSKeychainSourceConfig(name="macos-keychain", timeout=5),
        readiness=Readiness.ready(),
    )
    fallback = ActiveSource(
        source=SecretSourceDecl(name="env-var", backend=CapabilityBlock.of("env-var")),
        backend_class=EnvVarBackend,
        config=EnvVarSourceConfig(name="env-var"),
        readiness=Readiness.ready(),
    )
    declaration = SecretDecl(
        name="token",
        description="synthetic fixture",
        backend_mappings={
            "native": {"service": "service", "account": "account"},
            "env-var": "KEYCHAIN_SYNTHETIC_FALLBACK",
        },
    )
    clock = Clock()
    monkeypatch.setattr(backend, "_MONOTONIC", clock)
    monkeypatch.setattr(backend, "_native_available", lambda: True)
    monkeypatch.setenv("KEYCHAIN_SYNTHETIC_FALLBACK", "synthetic-fallback")
    _preparation(monkeypatch, clock, stage, cost)
    allowances = []

    def execute(command, *, input, timeout):
        allowances.append(timeout)
        reply = (
            b'{"token":{"kind":"available"}}'
            if preview
            else b'{"token":{"kind":"resolved","value":"synthetic-native"}}'
        )
        return subprocess.CompletedProcess(command, 0, reply)

    monkeypatch.setattr(backend, "_execute_worker", execute)
    if preview:
        result = preview_batch(
            [declaration],
            [source, fallback],
            impact=OperatorImpact.NONE,
            tty_access=TtyInteractionAccess.DISABLED,
            interaction_broker=None,
        )["token"]
        assert result.source == "native" and [attempt.source for attempt in result.attempts] == ["native"]
        assert result.result == (PreviewAvailable() if cost < 5 else PreviewFailed(FailureReason.DEADLINE_EXCEEDED))
    else:
        batch = resolve_batch(
            [declaration], [source, fallback], tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None
        )
        if cost < 5:
            assert batch.complete_or_raise() == {"token": "synthetic-native"}
        else:
            assert batch.outcomes[0].result == ResolutionFailed(FailureReason.DEADLINE_EXCEEDED)
    assert allowances == ([5 - cost] if cost < 5 else [])


def test_reusing_client_keeps_one_source_turn_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    monkeypatch.setattr(backend, "_MONOTONIC", clock)
    monkeypatch.setattr(backend, "_native_available", lambda: True)
    _preparation(monkeypatch, clock, "mapping", 2)
    allowances = []

    def execute(command, *, input, timeout):
        allowances.append(timeout)
        return subprocess.CompletedProcess(command, 0, b'{"token":{"kind":"resolved","value":"synthetic-native"}}')

    monkeypatch.setattr(backend, "_execute_worker", execute)
    request = SecretLookupRequest(
        "token", MacOSKeychainMapping.model_validate({"service": "service", "account": "account"})
    )
    with backend.MacOSKeychainBackend.create_client(
        config=MacOSKeychainSourceConfig(name="macos-keychain", timeout=5),
        intent=ResolutionIntent(),
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    ) as client:
        assert client.resolve((request,)) == {"token": BackendResolved("synthetic-native")}
        assert client.resolve((request,)) == {"token": BackendResolved("synthetic-native")}
        assert client.resolve((request,)) == {"token": BackendFailed(FailureReason.DEADLINE_EXCEEDED)}
    assert allowances == [3, 1]
