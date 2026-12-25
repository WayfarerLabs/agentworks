"""Native file-keychain lookup through one operation-owned worker process."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, ClassVar

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendResolved,
    FailureReason,
    IndeterminateReason,
    LookupDescription,
    LookupDisposition,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    PreviewIndeterminate,
    PreviewIntent,
    PreviewMissing,
    ResolutionIntent,
    SecretBackend,
    processes,
)
from agentworks.errors import ConfigError, StateError, UserAbort
from agentworks.plugins.macos_keychain.config import MacOSKeychainMapping, MacOSKeychainSourceConfig
from agentworks.topics import TopicProse

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import BaseModel

    from agentworks.capabilities.secret_backend import (
        BackendPreview,
        BackendResolution,
        InteractionBroker,
        SecretClientIntent,
        SecretLookupRequest,
        SecretSourceClient,
        TtyInteractionAccess,
    )
    from agentworks.resources.graph import Readiness
    from agentworks.schema import AgwModel, AgwRootModel


_MONOTONIC = time.monotonic
_execute_worker = processes.run_private_process


def _native_available() -> bool:
    return sys.platform == "darwin"


def _decode_reply(raw: bytes, *, preview: bool) -> dict[str, BackendPreview | BackendResolution]:
    """Convert the private reply to closed types; core validates the result map."""
    document = json.loads(raw.decode("utf-8"))
    results: dict[str, BackendPreview | BackendResolution] = {}
    for name, reply in document.items():
        match reply["kind"]:
            case "available":
                results[name] = PreviewAvailable()
            case "missing":
                results[name] = PreviewMissing() if preview else BackendMissing()
            case "failed":
                reason = FailureReason(reply["reason"])
                results[name] = PreviewFailed(reason) if preview else BackendFailed(reason)
            case "indeterminate":
                results[name] = PreviewIndeterminate(IndeterminateReason(reply["reason"]))
            case "resolved":
                value = reply["value"]
                # File consumers require encodable text; the core also rejects NUL.
                value.encode("utf-8")
                results[name] = BackendResolved(value)
            case _:
                raise ValueError("unknown worker result")
    return results


class _KeychainClient:
    def __init__(self, config: MacOSKeychainSourceConfig, intent: SecretClientIntent) -> None:
        self._config = config
        self._intent = intent
        self._deadline = _MONOTONIC() + config.timeout

    def _perform(self, requests: tuple[SecretLookupRequest, ...]) -> dict[str, BackendPreview | BackendResolution]:
        preview = isinstance(self._intent, PreviewIntent)
        allow = not isinstance(self._intent, PreviewIntent) or self._intent.impact is OperatorImpact.ALLOW
        failed = PreviewFailed if preview else BackendFailed
        results: dict[str, BackendPreview | BackendResolution] = {}
        lookups: dict[str, object] = {}
        for request in requests:
            if not isinstance(request.mapping, MacOSKeychainMapping):
                results[request.name] = failed(FailureReason.INVALID_MAPPING)
            else:
                lookups[request.name] = request.mapping.model_dump(mode="json")
        if not lookups:
            return results
        if not _native_available():
            results.update({name: failed(FailureReason.EXTERNAL) for name in lookups})
            return results
        payload = json.dumps(
            {"config": self._config.model_dump(mode="json"), "lookups": lookups, "preview": preview, "allow": allow},
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
        remaining = self._deadline - _MONOTONIC()
        if remaining <= 0:
            results.update({name: failed(FailureReason.DEADLINE_EXCEEDED) for name in lookups})
            return results
        try:
            completed = _execute_worker(
                [sys.executable, "-I", "-m", "agentworks.plugins.macos_keychain.worker"],
                input=payload,
                timeout=remaining,
            )
        except subprocess.TimeoutExpired:
            results.update({name: failed(FailureReason.DEADLINE_EXCEEDED) for name in lookups})
            return results
        except OSError:
            results.update({name: failed(FailureReason.CONNECTIVITY) for name in lookups})
            return results
        if completed.returncode == 2:
            raise UserAbort("macOS Keychain authentication cancelled")
        if completed.returncode != 0:
            results.update({name: failed(FailureReason.EXTERNAL) for name in lookups})
            return results
        try:
            decoded = _decode_reply(completed.stdout, preview=preview)
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
            results.update({name: failed(FailureReason.EXTERNAL) for name in lookups})
            return results
        results.update(decoded)
        return results

    def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
        if not isinstance(self._intent, PreviewIntent):
            raise StateError("resolution client cannot perform preview")
        from typing import cast

        return cast("Mapping[str, BackendPreview]", self._perform(requests))

    def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
        if not isinstance(self._intent, ResolutionIntent):
            raise StateError("preview client cannot perform resolution")
        from typing import cast

        return cast("Mapping[str, BackendResolution]", self._perform(requests))


class _KeychainContext(AbstractContextManager["SecretSourceClient"]):
    def __init__(self, config: MacOSKeychainSourceConfig, intent: SecretClientIntent) -> None:
        self._config = config
        self._intent = intent

    def __enter__(self) -> SecretSourceClient:
        return _KeychainClient(self._config, self._intent)

    def __exit__(self, *args: object) -> None:
        return None


class MacOSKeychainBackend(SecretBackend):
    """Read exact generic-password text from one native file keychain."""

    name: ClassVar[str] = "macos-keychain"
    description: ClassVar[str] = "reads generic passwords from a native macOS file keychain"
    contract_version: ClassVar[int] = 3
    supports_tty_interaction: ClassVar[bool] = False
    config_model: ClassVar[type[AgwModel]] = MacOSKeychainSourceConfig
    mapping_model: ClassVar[type[AgwRootModel[Any]]] = MacOSKeychainMapping
    prose: ClassVar[TopicProse | None] = TopicProse(
        title="macOS Keychain",
        overview="""
        Reads a generic-password item by explicit service and account from one
        traditional file keychain. The source's optional keychain path selects
        an existing keychain; omission uses the user's native default, never
        the complete search list. This backend requires macOS. Apple Passwords,
        iCloud/data-protection items and Internet passwords are separate stores
        and are not searched.

        Zero-impact preview prevents native UI and returns no value. Allowed
        preview and resolution may show native unlock/access dialogs even when
        terminal input is disabled. Approval can unlock the keychain or persist
        an access grant, potentially for other scripts run by the same Python
        interpreter. Cleanup does not undo grants or relock shared state.
        One source-turn deadline covers preparation and the remaining child
        communication allowance; process creation may delay cancellation.
        Items are read only and values retain exact UTF-8 text. During resolution,
        only proven item absence in a usable source permits fallback. An
        indeterminate preview may use availability evidence from a later source.
        """,
    )

    @classmethod
    def backend_readiness(cls) -> Readiness:
        from agentworks.resources.graph import Readiness

        return Readiness.ready() if _native_available() else Readiness.blocked("macOS Keychain requires macOS")

    @classmethod
    def describe_lookup(cls, secret_name: str, mapping: BaseModel | None) -> LookupDescription:
        if not isinstance(mapping, MacOSKeychainMapping):
            return LookupDescription(LookupDisposition.NOT_APPLICABLE, None)
        return LookupDescription(
            LookupDisposition.CANDIDATE,
            f"service {json.dumps(mapping.root.service, ensure_ascii=False)} "
            f"account {json.dumps(mapping.root.account, ensure_ascii=False)}",
        )

    @classmethod
    def create_client(
        cls,
        *,
        config: AgwModel,
        intent: SecretClientIntent,
        tty_access: TtyInteractionAccess,
        interaction_broker: InteractionBroker | None,
    ) -> AbstractContextManager[SecretSourceClient]:
        if not isinstance(config, MacOSKeychainSourceConfig):
            raise ConfigError("macos-keychain received the wrong source config model")
        return _KeychainContext(config, intent)
