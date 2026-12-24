"""Exercise the ctypes ABI and native buffer ownership with synthetic memory."""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from agentworks.plugins.macos_keychain import native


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
    assert native.NativeKeychain().read(17, "service", "account")[0] == -1


@pytest.mark.windows
@pytest.mark.parametrize("failure", [KeyboardInterrupt(), SystemExit(7)])
def test_cancellation_after_native_read_allocates_releases_buffer_and_preserves_primary(
    monkeypatch: pytest.MonkeyPatch, failure: BaseException
) -> None:
    frameworks = Frameworks()

    def interrupted(*args: Any) -> None:
        frameworks.find(*args)
        raise failure

    def broken_cleanup(*args: Any) -> None:
        frameworks.free(*args)
        raise OSError("synthetic cleanup failure")

    frameworks.security.SecKeychainFindGenericPassword = Function(interrupted)
    frameworks.security.SecKeychainItemFreeContent = Function(broken_cleanup)
    monkeypatch.setattr(ctypes, "CDLL", frameworks.load)
    with pytest.raises(type(failure)) as caught:
        native.NativeKeychain().read(17, "service", "account")
    assert caught.value is failure
    assert frameworks.free_calls == [(None, ctypes.addressof(frameworks.buffer))]


@pytest.mark.windows
@pytest.mark.parametrize("default", [False, True])
def test_cancellation_after_native_open_allocates_releases_reference(
    monkeypatch: pytest.MonkeyPatch, default: bool
) -> None:
    frameworks = Frameworks()
    failure = KeyboardInterrupt()

    def interrupted(path: bytes | None, reference: Any) -> None:
        frameworks.open(path, reference)
        raise failure

    frameworks.security.SecKeychainOpen = Function(interrupted)
    frameworks.security.SecKeychainCopyDefault = Function(lambda reference: interrupted(None, reference))
    monkeypatch.setattr(ctypes, "CDLL", frameworks.load)
    with pytest.raises(KeyboardInterrupt) as caught:
        native.NativeKeychain().open(None if default else "/synthetic.keychain-db")
    assert caught.value is failure
    assert frameworks.released == [17]
