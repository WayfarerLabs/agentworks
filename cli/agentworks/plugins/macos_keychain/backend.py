"""Native file-keychain lookup through one operation-owned worker process."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from contextlib import AbstractContextManager, suppress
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


def _native_available() -> bool:
    return sys.platform == "darwin"


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate worker field")
        result[key] = value
    return result


def _decode_reply(
    raw: bytes, names: set[str], *, preview: bool, allow: bool
) -> dict[str, BackendPreview | BackendResolution]:
    """Validate the external-process reply without retaining native diagnostics."""
    document: object = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(document, dict) or set(document) != names:
        raise ValueError("incomplete worker result")
    results: dict[str, BackendPreview | BackendResolution] = {}
    for name, reply in document.items():
        if type(reply) is not dict:
            raise ValueError("invalid worker result")
        match reply:
            case {"kind": "available"} if set(reply) == {"kind"} and preview:
                results[name] = PreviewAvailable()
            case {"kind": "missing"} if set(reply) == {"kind"}:
                results[name] = PreviewMissing() if preview else BackendMissing()
            case {"kind": "failed", "reason": reason} if set(reply) == {"kind", "reason"} and type(reason) is str:
                failure = FailureReason(reason)
                if failure in (FailureReason.BACKEND_PROTOCOL, FailureReason.UNEXPECTED):
                    raise ValueError("core-owned worker failure")
                results[name] = PreviewFailed(failure) if preview else BackendFailed(failure)
            case {"kind": "indeterminate", "reason": "operator-impact-limited"} if (
                set(reply) == {"kind", "reason"} and preview and not allow
            ):
                results[name] = PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)
            case {"kind": "resolved", "value": value} if (
                set(reply) == {"kind", "value"} and not preview and type(value) is str
            ):
                value.encode("utf-8")
                results[name] = BackendResolved(value)
            case _:
                raise ValueError("invalid worker result")
    return results


def _execute_worker(command: list[str], *, input: bytes, timeout: float) -> subprocess.CompletedProcess[bytes]:
    """Own the private child and reap it before propagating any exceptional exit."""
    started = _MONOTONIC()
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=os.name == "posix",
    )
    try:
        remaining = timeout - (_MONOTONIC() - started)
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, timeout)
        stdout, stderr = process.communicate(input=input, timeout=remaining)
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    except BaseException:
        # Popen's KeyboardInterrupt handling can return before waitpid has reaped
        # the killed child. Explicit wait completes ownership before cancellation.
        with suppress(Exception):
            process.kill()
        with suppress(Exception):
            process.wait()
        raise
    finally:
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                with suppress(Exception):
                    stream.close()


class _KeychainClient:
    def __init__(self, config: MacOSKeychainSourceConfig, intent: SecretClientIntent) -> None:
        self._config = config
        self._intent = intent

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
        started = _MONOTONIC()
        payload = json.dumps(
            {"config": self._config.model_dump(mode="json"), "lookups": lookups, "preview": preview, "allow": allow},
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
        remaining = self._config.timeout - (_MONOTONIC() - started)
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
        if _MONOTONIC() - started >= self._config.timeout:
            results.update({name: failed(FailureReason.DEADLINE_EXCEEDED) for name in lookups})
            return results
        if completed.returncode != 0:
            results.update({name: failed(FailureReason.EXTERNAL) for name in lookups})
            return results
        try:
            decoded = _decode_reply(completed.stdout, set(lookups), preview=preview, allow=allow)
        except (ValueError, TypeError, UnicodeError, RecursionError):
            results.update({name: failed(FailureReason.EXTERNAL) for name in lookups})
            return results
        results.update(decoded)
        return results

    def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
        if not isinstance(self._intent, PreviewIntent):
            raise StateError("resolution client cannot perform preview")
        # The IPC decoder admits only preview results under this intent.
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
        A timeout bounds the child batch; native process creation may delay
        cancellation. Items are read only and values retain exact UTF-8 text.
        Only proven item absence in a usable source permits source fallback.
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
