"""Exercise the ctypes ABI and native buffer ownership with synthetic memory."""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    FailureReason,
    PreviewFailed,
)
from agentworks.errors import UserAbort
from agentworks.plugins.macos_keychain import native, worker
from agentworks.plugins.macos_keychain.config import MacOSKeychainLookup, MacOSKeychainSourceConfig


class Function:
    def __init__(self, function: Callable[..., Any]) -> None:
        self.function = function
        self.argtypes = None
        self.restype = None

    def __call__(self, *args: Any) -> Any:
        return self.function(*args)


class Frameworks:
    def __init__(self, payload: bytes = b"synthetic\0native\r\n") -> None:
        self.payload = payload
        self.buffer = ctypes.create_string_buffer(payload)
        self.free_calls: list[tuple[None, int]] = []
        self.released: list[int] = []
        self.lookups: list[tuple[Any, ...]] = []
        self.paths: list[bytes | None] = []
        self.policy: list[bool] = []
        self.unlock_calls: list[tuple[Any, ...]] = []
        self.read_status = 0
        self.free_status = 0
        self.security = SimpleNamespace(
            SecKeychainSetUserInteractionAllowed=Function(self.interaction),
            SecKeychainOpen=Function(self.open),
            SecKeychainCopyDefault=Function(self.default),
            SecKeychainGetStatus=Function(self.status),
            SecKeychainUnlock=Function(self.unlock),
            SecKeychainFindGenericPassword=Function(self.find),
            SecKeychainItemFreeContent=Function(self.free),
        )
        self.core = SimpleNamespace(CFRelease=Function(self.released.append))

    def load(self, path: str):
        if path == "/System/Library/Frameworks/Security.framework/Security":
            return self.security
        assert path == "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        return self.core

    def interaction(self, allowed):
        self.policy.append(allowed)
        return 0

    def open(self, path: bytes | None, reference: Any) -> int:
        self.paths.append(path)
        ctypes.cast(reference, ctypes.POINTER(ctypes.c_void_p)).contents.value = 17
        return 0

    def default(self, reference):
        return self.open(None, reference)

    def status(self, reference, flags):
        assert reference == 17
        ctypes.cast(flags, ctypes.POINTER(ctypes.c_uint32)).contents.value = native.UNLOCKED
        return 0

    def unlock(self, *args):
        self.unlock_calls.append(args)
        return 0

    def find(
        self,
        reference: Any,
        service_length: Any,
        service: Any,
        account_length: Any,
        account: Any,
        length: Any,
        data: Any,
        item: Any,
    ) -> int:
        self.lookups.append((reference, service_length, service, account_length, account, item))
        ctypes.cast(length, ctypes.POINTER(ctypes.c_uint32)).contents.value = len(self.payload)
        ctypes.cast(data, ctypes.POINTER(ctypes.c_void_p)).contents.value = ctypes.addressof(self.buffer)
        return self.read_status

    def free(self, attributes: Any, data: Any) -> int:
        self.free_calls.append((attributes, data.value))
        return self.free_status


@pytest.mark.windows
@pytest.mark.parametrize("payload", [b"", b"synthetic\0native\r\n", "exact雪\n".encode()])
def test_length_delimited_identifiers_and_bytes_are_not_c_strings(
    monkeypatch: pytest.MonkeyPatch, payload: bytes
) -> None:
    frameworks = Frameworks(payload)
    monkeypatch.setattr(ctypes, "CDLL", frameworks.load)
    api = native.NativeKeychain()
    assert api.interaction(False) == 0
    assert api.open(None) == (0, 17)
    assert api.open("/synthetic雪.keychain-db") == (0, 17)
    assert frameworks.paths == [None, "/synthetic雪.keychain-db".encode()]
    assert api.status(17) == (0, native.UNLOCKED)
    assert api.unlock(17) == 0
    assert frameworks.unlock_calls == [(17, 0, None, False)]
    assert api.read(17, "雪-service", "account") == (0, payload)
    assert frameworks.lookups == [(17, len("雪-service".encode()), "雪-service".encode(), 7, b"account", None)]
    assert frameworks.free_calls == [(None, ctypes.addressof(frameworks.buffer))]
    api.close(17)
    assert frameworks.released == [17]
    assert frameworks.policy == [False]
    # The ABI crosses native code; exact widths and pointer outputs matter.
    assert frameworks.security.SecKeychainFindGenericPassword.restype is ctypes.c_int32
    assert frameworks.security.SecKeychainSetUserInteractionAllowed.argtypes == [ctypes.c_ubyte]
    assert frameworks.core.CFRelease.restype is None


@pytest.mark.windows
@pytest.mark.parametrize("status", [native.AUTH_FAILED, native.ITEM_NOT_FOUND])
def test_error_output_buffer_is_freed_without_returning_its_contents(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    frameworks = Frameworks()
    frameworks.read_status = status
    monkeypatch.setattr(ctypes, "CDLL", frameworks.load)
    api = native.NativeKeychain()
    assert api.read(17, "service", "account") == (status, b"")
    assert frameworks.free_calls == [(None, ctypes.addressof(frameworks.buffer))]


@pytest.mark.windows
def test_native_free_failure_does_not_report_success(monkeypatch: pytest.MonkeyPatch) -> None:
    frameworks = Frameworks()
    frameworks.free_status = -1
    monkeypatch.setattr(ctypes, "CDLL", frameworks.load)
    assert native.NativeKeychain().read(17, "service", "account") == (-1, b"")


@pytest.mark.windows
@pytest.mark.parametrize("lookup_status", [native.SUCCESS, native.ITEM_NOT_FOUND])
@pytest.mark.parametrize(
    "cleanup_status", [native.ITEM_NOT_FOUND, native.USER_CANCELLED, native.INTERACTION_REQUIRED, -1]
)
@pytest.mark.parametrize("preview", [False, True])
def test_cleanup_failure_cannot_supply_lookup_or_authentication_evidence(
    monkeypatch: pytest.MonkeyPatch, lookup_status: int, cleanup_status: int, preview: bool
) -> None:
    frameworks = Frameworks(b"synthetic-private-value")
    frameworks.read_status = lookup_status
    frameworks.free_status = cleanup_status
    monkeypatch.setattr(ctypes, "CDLL", frameworks.load)
    results = worker.run_batch(
        native.NativeKeychain(),
        MacOSKeychainSourceConfig(name="macos-keychain"),
        {"token": MacOSKeychainLookup(service="service", account="account")},
        preview=preview,
        allow=not preview,
    )
    assert results == {
        "token": PreviewFailed(FailureReason.LOOKUP_REJECTED)
        if preview
        else BackendFailed(FailureReason.LOOKUP_REJECTED)
    }
    assert frameworks.free_calls == [(None, ctypes.addressof(frameworks.buffer))]
    assert frameworks.released == [17]
    assert "synthetic-private-value" not in repr(results)


@pytest.mark.windows
@pytest.mark.parametrize("cleanup_status", [native.SUCCESS, native.ITEM_NOT_FOUND, native.USER_CANCELLED, -1])
def test_genuine_lookup_cancellation_survives_cleanup_status(
    monkeypatch: pytest.MonkeyPatch, cleanup_status: int
) -> None:
    frameworks = Frameworks()
    frameworks.read_status = native.USER_CANCELLED
    frameworks.free_status = cleanup_status
    monkeypatch.setattr(ctypes, "CDLL", frameworks.load)
    with pytest.raises(UserAbort):
        worker.run_batch(
            native.NativeKeychain(),
            MacOSKeychainSourceConfig(name="macos-keychain"),
            {"token": MacOSKeychainLookup(service="service", account="account")},
            preview=False,
            allow=True,
        )
    assert frameworks.free_calls == [(None, ctypes.addressof(frameworks.buffer))]
    assert frameworks.released == [17]


@pytest.mark.windows
@pytest.mark.parametrize("lookup_status", [native.SUCCESS, native.ITEM_NOT_FOUND])
@pytest.mark.parametrize("cleanup_status", [native.ITEM_NOT_FOUND, native.USER_CANCELLED, native.INTERACTION_REQUIRED])
def test_cleanup_failure_stops_core_source_fallback(
    monkeypatch: pytest.MonkeyPatch, lookup_status: int, cleanup_status: int
) -> None:
    import json
    import subprocess

    from agentworks.capabilities.secret_backend import EnvVarBackend, TtyInteractionAccess
    from agentworks.capabilities.secret_backend.env_var import EnvVarSourceConfig
    from agentworks.plugins.macos_keychain import backend
    from agentworks.resources.graph import Readiness
    from agentworks.schema import CapabilityBlock
    from agentworks.secrets import SecretDecl, SecretSourceDecl
    from agentworks.secrets.outcomes import ResolutionFailed
    from agentworks.secrets.resolve import ActiveSource, resolve_batch

    frameworks = Frameworks(b"synthetic-private-value")
    frameworks.read_status = lookup_status
    frameworks.free_status = cleanup_status
    monkeypatch.setattr(ctypes, "CDLL", frameworks.load)
    monkeypatch.setattr(backend, "_native_available", lambda: True)
    monkeypatch.setenv("KEYCHAIN_SYNTHETIC_FALLBACK", "synthetic-fallback")

    def execute(command, *, input, timeout):
        request = json.loads(input)
        results = worker.run_batch(
            native.NativeKeychain(),
            MacOSKeychainSourceConfig.model_validate(request["config"]),
            {name: MacOSKeychainLookup.model_validate(mapping) for name, mapping in request["lookups"].items()},
            preview=request["preview"],
            allow=request["allow"],
        )
        reply = json.dumps({name: worker._encode(result) for name, result in results.items()}).encode()
        return subprocess.CompletedProcess(command, 0, reply)

    monkeypatch.setattr(backend, "_execute_worker", execute)
    source = ActiveSource(
        source=SecretSourceDecl(name="native", backend=CapabilityBlock.of("macos-keychain")),
        backend_class=backend.MacOSKeychainBackend,
        config=MacOSKeychainSourceConfig(name="macos-keychain"),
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
    batch = resolve_batch(
        [declaration], [source, fallback], tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None
    )
    assert batch.outcomes[0].result == ResolutionFailed(FailureReason.LOOKUP_REJECTED)
    assert frameworks.free_calls == [(None, ctypes.addressof(frameworks.buffer))]
    assert frameworks.released == [17]
    assert "synthetic-private-value" not in repr(batch)
