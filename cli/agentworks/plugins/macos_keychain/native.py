"""Small lazy binding to traditional file-keychain APIs, used only by the worker."""

from __future__ import annotations

import ctypes

# OSStatus and SecKeychainStatus values from Apple's Security headers.
SUCCESS = 0
ITEM_NOT_FOUND = -25300
USER_CANCELLED = -128
AUTH_FAILED = -25293
INTERACTION_NOT_ALLOWED = -25308
INTERACTION_REQUIRED = -25315
UNLOCKED = 1


class NativeKeychain:
    """Own loaded frameworks; callers own each returned keychain reference."""

    def __init__(self) -> None:
        security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
        core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self._security = security
        self._core = core
        status = ctypes.c_int32
        ref = ctypes.c_void_p
        size = ctypes.c_uint32
        boolean = ctypes.c_ubyte
        security.SecKeychainSetUserInteractionAllowed.argtypes = [boolean]
        security.SecKeychainSetUserInteractionAllowed.restype = status
        security.SecKeychainOpen.argtypes = [ctypes.c_char_p, ctypes.POINTER(ref)]
        security.SecKeychainOpen.restype = status
        security.SecKeychainCopyDefault.argtypes = [ctypes.POINTER(ref)]
        security.SecKeychainCopyDefault.restype = status
        security.SecKeychainGetStatus.argtypes = [ref, ctypes.POINTER(size)]
        security.SecKeychainGetStatus.restype = status
        security.SecKeychainUnlock.argtypes = [ref, size, ref, boolean]
        security.SecKeychainUnlock.restype = status
        security.SecKeychainFindGenericPassword.argtypes = [
            ref,
            size,
            ctypes.c_char_p,
            size,
            ctypes.c_char_p,
            ctypes.POINTER(size),
            ctypes.POINTER(ref),
            ctypes.POINTER(ref),
        ]
        security.SecKeychainFindGenericPassword.restype = status
        security.SecKeychainItemFreeContent.argtypes = [ref, ref]
        security.SecKeychainItemFreeContent.restype = status
        core.CFRelease.argtypes = [ref]
        core.CFRelease.restype = None

    def interaction(self, allowed: bool) -> int:
        return int(self._security.SecKeychainSetUserInteractionAllowed(allowed))

    def open(self, path: str | None) -> tuple[int, int | None]:
        reference = ctypes.c_void_p()
        if path is None:
            status = self._security.SecKeychainCopyDefault(ctypes.byref(reference))
        else:
            status = self._security.SecKeychainOpen(path.encode("utf-8"), ctypes.byref(reference))
        return int(status), reference.value

    def status(self, reference: int) -> tuple[int, int]:
        flags = ctypes.c_uint32()
        status = self._security.SecKeychainGetStatus(reference, ctypes.byref(flags))
        return int(status), flags.value

    def unlock(self, reference: int) -> int:
        # A null password with usePassword=False requests native authentication UI.
        return int(self._security.SecKeychainUnlock(reference, 0, None, False))

    def read(self, reference: int, service: str, account: str) -> tuple[int, bytes]:
        service_bytes = service.encode("utf-8")
        account_bytes = account.encode("utf-8")
        length = ctypes.c_uint32()
        data = ctypes.c_void_p()
        status = -1
        value = b""
        try:
            status = int(
                self._security.SecKeychainFindGenericPassword(
                    reference,
                    len(service_bytes),
                    service_bytes,
                    len(account_bytes),
                    account_bytes,
                    ctypes.byref(length),
                    ctypes.byref(data),
                    None,
                )
            )
            if status == SUCCESS:
                if length.value and data.value is None:
                    return -1, b""
                value = ctypes.string_at(data, length.value) if length.value else b""
        finally:
            if data.value is not None:
                freed = int(self._security.SecKeychainItemFreeContent(None, data))
                if freed != SUCCESS and status != USER_CANCELLED:
                    # Cleanup cannot establish item absence or authentication state.
                    status = -1
        return status, value if status == SUCCESS else b""

    def close(self, reference: int) -> None:
        self._core.CFRelease(reference)
