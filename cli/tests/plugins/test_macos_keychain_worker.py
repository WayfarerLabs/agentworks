"""Native outcome/ownership tests without loading a real keychain."""

from __future__ import annotations

import pytest

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendPreview,
    BackendResolution,
    BackendResolved,
    FailureReason,
    IndeterminateReason,
    PreviewAvailable,
    PreviewFailed,
    PreviewIndeterminate,
    PreviewMissing,
)
from agentworks.errors import UserAbort
from agentworks.plugins.macos_keychain import worker
from agentworks.plugins.macos_keychain.config import MacOSKeychainLookup, MacOSKeychainSourceConfig
from agentworks.plugins.macos_keychain.native import (
    AUTH_FAILED,
    INTERACTION_NOT_ALLOWED,
    INTERACTION_REQUIRED,
    ITEM_NOT_FOUND,
    SUCCESS,
    UNLOCKED,
    USER_CANCELLED,
)
from tests.plugins._keychain_support import FakeKeychain

pytestmark = pytest.mark.windows


def _run(
    api: FakeKeychain,
    *,
    preview: bool = False,
    allow: bool = True,
) -> BackendPreview | BackendResolution:
    return worker.run_batch(
        api,
        MacOSKeychainSourceConfig(name="macos-keychain", keychain="/synthetic.keychain-db"),
        {"token": MacOSKeychainLookup(service="service", account="account")},
        preview=preview,
        allow=allow,
    )["token"]


@pytest.mark.parametrize("value", [b"", b"  exact\r\n\n", "café 🔑\rtrailing\n".encode()])
@pytest.mark.parametrize("preview", [False, True])
def test_exact_native_bytes_and_preview_containment(value: bytes, preview: bool) -> None:
    api = FakeKeychain()
    api.value = value
    result = _run(api, preview=preview)
    assert result == (PreviewAvailable() if preview else BackendResolved(value.decode()))
    assert api.opened == ["/synthetic.keychain-db"]
    assert api.reads == [(17, "service", "account")]
    assert api.closed == [17]
    if preview:
        assert worker._encode(result) == {"kind": "available"}


@pytest.mark.parametrize("value", [b"not\0text", b"\xff", b"\xed\xa0\x80"])
@pytest.mark.parametrize("preview", [False, True])
def test_invalid_native_payload_fails_before_return(value: bytes, preview: bool) -> None:
    api = FakeKeychain()
    api.value = value
    assert _run(api, preview=preview) == (
        PreviewFailed(FailureReason.MALFORMED_VALUE) if preview else BackendFailed(FailureReason.MALFORMED_VALUE)
    )
    assert api.closed == [17]


@pytest.mark.parametrize("preview", [False, True])
def test_only_item_absence_in_a_still_usable_keychain_is_missing(preview: bool) -> None:
    api = FakeKeychain()
    api.read_status = ITEM_NOT_FOUND
    assert _run(api, preview=preview) == (PreviewMissing() if preview else BackendMissing())
    assert api.closed == [17]


@pytest.mark.parametrize("phase", ["open", "status", "unlock"])
def test_source_absence_never_falls_through(phase: str) -> None:
    api = FakeKeychain()
    if phase == "open":
        api.open_status = ITEM_NOT_FOUND
    elif phase == "status":
        api.statuses = [(ITEM_NOT_FOUND, 0)]
    else:
        api.statuses = [(SUCCESS, 0)]
        api.unlock_status = ITEM_NOT_FOUND
    assert _run(api) == BackendFailed(FailureReason.LOOKUP_REJECTED)
    assert api.reads == []
    assert api.closed == [17]


def test_open_error_without_reference_needs_no_release() -> None:
    api = FakeKeychain()
    api.open_status, api.reference = ITEM_NOT_FOUND, None
    assert _run(api) == BackendFailed(FailureReason.LOOKUP_REJECTED)
    assert api.closed == []


def test_locked_zero_impact_prevents_native_unlock_and_lookup() -> None:
    api = FakeKeychain()
    api.statuses = [(SUCCESS, 0)]
    assert _run(api, preview=True, allow=False) == PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)
    assert api.allowed is False
    assert api.unlocks == []
    assert api.reads == []
    assert api.closed == [17]


def test_allowed_authentication_unlocks_without_restoring_shared_state() -> None:
    api = FakeKeychain()
    api.statuses = [(SUCCESS, 0)]
    assert _run(api) == BackendResolved("synthetic-value")
    assert api.allowed is True
    assert api.unlocks == [17]
    assert api.closed == [17]


@pytest.mark.parametrize("status", [INTERACTION_NOT_ALLOWED, INTERACTION_REQUIRED])
def test_item_approval_at_zero_impact_is_indeterminate(status: int) -> None:
    api = FakeKeychain()
    api.read_status = status
    assert _run(api, preview=True, allow=False) == PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)
    assert api.allowed is False


@pytest.mark.parametrize("status", [AUTH_FAILED, INTERACTION_NOT_ALLOWED, INTERACTION_REQUIRED])
def test_authentication_refusal_is_not_missing(status: int) -> None:
    api = FakeKeychain()
    api.read_status = status
    assert _run(api) == BackendFailed(FailureReason.AUTHENTICATION)


def test_keychain_removed_or_locked_during_lookup_is_not_item_absence() -> None:
    api = FakeKeychain()
    api.read_status = ITEM_NOT_FOUND
    api.statuses = [(SUCCESS, UNLOCKED), (ITEM_NOT_FOUND, 0)]
    assert _run(api) == BackendFailed(FailureReason.LOOKUP_REJECTED)
    api.statuses = [(SUCCESS, UNLOCKED), (SUCCESS, 0)]
    assert _run(api, preview=True, allow=False) == PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)


@pytest.mark.parametrize("phase", ["interaction", "open", "status", "unlock", "read"])
def test_native_cancellation_stops_the_batch_and_releases_owned_reference(phase: str) -> None:
    api = FakeKeychain()
    setattr(api, phase + "_status", USER_CANCELLED)
    if phase == "status":
        api.statuses = [(USER_CANCELLED, 0)]
    if phase == "unlock":
        api.statuses = [(SUCCESS, 0)]
    with pytest.raises(UserAbort):
        _run(api)
    assert api.closed == ([] if phase == "interaction" else [17])


@pytest.mark.parametrize("signal", [KeyboardInterrupt(), UserAbort("cancel"), SystemExit(9)])
def test_cleanup_does_not_mask_primary_interruption(signal: BaseException) -> None:
    api = FakeKeychain()
    api.read_error = signal
    api.close_error = OSError("synthetic-private-cleanup")
    with pytest.raises(type(signal)) as captured:
        _run(api)
    assert captured.value is signal
    assert api.closed == [17]


def test_source_timeout_budget_is_shared_by_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeKeychain()
    ticks = iter([0.0, 0.0, 2.0])
    monkeypatch.setattr(worker, "_MONOTONIC", lambda: next(ticks))
    mapping = MacOSKeychainLookup(service="service", account="account")
    results = worker.run_batch(
        api,
        MacOSKeychainSourceConfig(name="macos-keychain", timeout=1),
        {"first": mapping, "second": mapping},
        preview=False,
        allow=True,
    )
    assert results == {
        "first": BackendResolved("synthetic-value"),
        "second": BackendFailed(FailureReason.DEADLINE_EXCEEDED),
    }
    assert len(api.reads) == 1
    assert api.closed == [17]
