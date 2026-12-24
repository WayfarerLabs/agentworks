"""One isolated native Keychain batch; stdout is a private result pipe."""

from __future__ import annotations

import json
import os
import sys
import time
from typing import TYPE_CHECKING, Protocol

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendResolved,
    FailureReason,
    IndeterminateReason,
    PreviewAvailable,
    PreviewFailed,
    PreviewIndeterminate,
    PreviewMissing,
)
from agentworks.errors import UserAbort
from agentworks.plugins.macos_keychain.config import MacOSKeychainLookup, MacOSKeychainSourceConfig
from agentworks.plugins.macos_keychain.native import (
    AUTH_FAILED,
    INTERACTION_NOT_ALLOWED,
    INTERACTION_REQUIRED,
    ITEM_NOT_FOUND,
    SUCCESS,
    UNLOCKED,
    USER_CANCELLED,
    NativeKeychain,
)

if TYPE_CHECKING:
    from agentworks.capabilities.secret_backend import BackendPreview, BackendResolution


_MONOTONIC = time.monotonic


class KeychainAPI(Protocol):
    """The six native operations whose results cross the OS boundary."""

    def interaction(self, allowed: bool) -> int: ...
    def open(self, path: str | None) -> tuple[int, int | None]: ...
    def status(self, reference: int) -> tuple[int, int]: ...
    def unlock(self, reference: int) -> int: ...
    def read(self, reference: int, service: str, account: str) -> tuple[int, bytes]: ...
    def close(self, reference: int) -> None: ...


def _failure(status: int, *, preview: bool, allow: bool) -> BackendFailed | PreviewFailed | PreviewIndeterminate:
    if status == USER_CANCELLED:
        raise UserAbort("macOS Keychain authentication cancelled")
    if status in (INTERACTION_NOT_ALLOWED, INTERACTION_REQUIRED):
        if preview and not allow:
            return PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)
        reason = FailureReason.AUTHENTICATION
    elif status == AUTH_FAILED:
        reason = FailureReason.AUTHENTICATION
    else:
        reason = FailureReason.LOOKUP_REJECTED
    return PreviewFailed(reason) if preview else BackendFailed(reason)


def run_batch(
    api: KeychainAPI,
    config: MacOSKeychainSourceConfig,
    lookups: dict[str, MacOSKeychainLookup],
    *,
    preview: bool,
    allow: bool,
) -> dict[str, BackendPreview | BackendResolution]:
    """Execute one typed batch while native UI policy remains inside this process."""
    deadline = _MONOTONIC() + config.timeout
    interaction = api.interaction(allow)
    if interaction != SUCCESS:
        return {name: _failure(interaction, preview=preview, allow=allow) for name in lookups}
    reference: int | None = None
    primary_failed = False
    try:
        path = os.path.expanduser(config.keychain) if config.keychain is not None else None
        opened, reference = api.open(path)
        if opened != SUCCESS or reference is None:
            return {name: _failure(opened or -1, preview=preview, allow=allow) for name in lookups}
        status, flags = api.status(reference)
        if status != SUCCESS:
            return {name: _failure(status, preview=preview, allow=allow) for name in lookups}
        if not flags & UNLOCKED:
            if not allow:
                return {name: _failure(INTERACTION_NOT_ALLOWED, preview=preview, allow=allow) for name in lookups}
            unlocked = api.unlock(reference)
            if unlocked != SUCCESS:
                return {name: _failure(unlocked, preview=preview, allow=allow) for name in lookups}
        results: dict[str, BackendPreview | BackendResolution] = {}
        for name, lookup in lookups.items():
            if _MONOTONIC() >= deadline:
                results[name] = (
                    PreviewFailed(FailureReason.DEADLINE_EXCEEDED)
                    if preview
                    else BackendFailed(FailureReason.DEADLINE_EXCEEDED)
                )
                continue
            status, data = api.read(reference, lookup.service, lookup.account)
            if status == ITEM_NOT_FOUND:
                # A reference can outlive its file or unlock state. Recheck before
                # treating this lookup as the absence of an item in a usable source.
                checked, current_flags = api.status(reference)
                if checked != SUCCESS:
                    results[name] = _failure(checked, preview=preview, allow=allow)
                elif not current_flags & UNLOCKED:
                    results[name] = _failure(INTERACTION_NOT_ALLOWED, preview=preview, allow=allow)
                else:
                    results[name] = PreviewMissing() if preview else BackendMissing()
            elif status != SUCCESS:
                results[name] = _failure(status, preview=preview, allow=allow)
            else:
                try:
                    value = data.decode("utf-8")
                except UnicodeDecodeError:
                    results[name] = (
                        PreviewFailed(FailureReason.MALFORMED_VALUE)
                        if preview
                        else BackendFailed(FailureReason.MALFORMED_VALUE)
                    )
                    continue
                if "\0" in value:
                    results[name] = (
                        PreviewFailed(FailureReason.MALFORMED_VALUE)
                        if preview
                        else BackendFailed(FailureReason.MALFORMED_VALUE)
                    )
                else:
                    results[name] = PreviewAvailable() if preview else BackendResolved(value)
        return results
    except BaseException:
        primary_failed = True
        raise
    finally:
        if reference is not None:
            try:
                api.close(reference)
            except Exception:
                if not primary_failed:
                    raise


def _encode(result: BackendPreview | BackendResolution) -> dict[str, str]:
    match result:
        case PreviewAvailable():
            return {"kind": "available"}
        case PreviewMissing() | BackendMissing():
            return {"kind": "missing"}
        case PreviewIndeterminate(reason=reason):
            return {"kind": "indeterminate", "reason": reason.value}
        case PreviewFailed(reason=reason) | BackendFailed(reason=reason):
            return {"kind": "failed", "reason": reason.value}
        case BackendResolved(value=value):
            return {"kind": "resolved", "value": value}
    raise ValueError("unsupported worker result")


def main() -> int:
    """Read a first-party request, containing no secret value, from the parent."""
    try:
        request = json.loads(sys.stdin.buffer.read())
        if type(request) is not dict or set(request) != {"config", "lookups", "preview", "allow"}:
            return 1
        preview, allow = request["preview"], request["allow"]
        if type(preview) is not bool or type(allow) is not bool or (not preview and not allow):
            return 1
        config = MacOSKeychainSourceConfig.model_validate(request["config"])
        raw_lookups = request["lookups"]
        if type(raw_lookups) is not dict or any(type(name) is not str or not name for name in raw_lookups):
            return 1
        lookups = {name: MacOSKeychainLookup.model_validate(mapping) for name, mapping in raw_lookups.items()}
        if sys.platform != "darwin":
            results: dict[str, BackendPreview | BackendResolution] = {
                name: PreviewFailed(FailureReason.EXTERNAL) if preview else BackendFailed(FailureReason.EXTERNAL)
                for name in lookups
            }
        else:
            results = run_batch(NativeKeychain(), config, lookups, preview=preview, allow=allow)
        output = {name: _encode(result) for name, result in results.items()}
        sys.stdout.buffer.write(json.dumps(output, ensure_ascii=True, allow_nan=False).encode("utf-8"))
        return 0
    except UserAbort:
        return 2
    except Exception:
        # Neither native exceptions nor parser diagnostics belong on the IPC pipe.
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
