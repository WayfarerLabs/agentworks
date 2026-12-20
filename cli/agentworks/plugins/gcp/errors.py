"""Secret-free Google API and extended-operation error translation."""

from __future__ import annotations

from enum import Enum
from functools import partial
from typing import TYPE_CHECKING, Any, TypedDict

from agentworks.capabilities.vm_platform.wall_bound import CallTimedOut, call_within
from agentworks.errors import (
    AgentworksError,
    AlreadyExistsError,
    AuthorizationError,
    ConnectivityError,
    NotFoundError,
    ProvisioningError,
    TokenRejectedError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from google.api_core.exceptions import GoogleAPICallError


class _Entity(TypedDict):
    """The entity fields every translated error carries."""

    entity_kind: str | None
    entity_name: str | None


class GCEError(ProvisioningError):
    """A sanitized Compute Engine provider failure."""


class GCEQuotaError(GCEError):
    """Google Cloud refused an operation because quota is exhausted."""


class GCERequestRefusedError(GCEError):
    """Google Cloud answered a request with a client error no narrower type names, so it was not applied.

    That is any ``ClientError`` subclass api_core raises but ``Cancelled``. A
    4xx api_core has no class for arrives as the base ``GoogleAPICallError``
    and stays a plain ``GCEError``, whose outcome is unknown.
    """


class GCEOperationError(GCEError):
    """A completed Compute Engine operation failed definitively."""


class GCECapacityError(GCEOperationError):
    """A completed Compute Engine operation failed for provider capacity."""


class GCEIndeterminateOperationError(GCEError):
    """A Compute Engine wait ended without a known outcome."""


DEFINITE_REFUSALS: tuple[type[AgentworksError], ...] = (
    AlreadyExistsError,
    AuthorizationError,
    NotFoundError,
    TokenRejectedError,
    GCEQuotaError,
    GCERequestRefusedError,
)
"""What :func:`google_error` maps a Google Cloud client error (4xx) to: an answer refusing the request it answers.

Refusing the only request sent settles a mutation as not applied; refusing
a retry says nothing about the try before it.
"""

_ZONE_CAPACITY_CODE = "ZONE_RESOURCE_POOL_EXHAUSTED"


class _StructuredOperationError(Enum):
    """The safe classification of a cached structured error collection."""

    NONE = "none"
    OTHER = "other"
    CAPACITY = "capacity"


def google_error(exc: Exception, *, operation: str, resource: str | None = None) -> AgentworksError:
    """Map one Google exception without retaining its text or object.

    Provider exceptions can retain credentials, request bodies, or reflected
    server text. The returned error contains only caller-authored labels.
    Each class is matched with its subclasses, since the REST transport
    raises the HTTP status's class (``Forbidden``, ``TooManyRequests``) and
    gRPC the status code's (``PermissionDenied``, ``ResourceExhausted``). Every
    ``ClientError`` subclass api_core raises but ``Cancelled``, which a client
    can raise of its own, maps to one of :data:`DEFINITE_REFUSALS`; a 4xx it
    has no class for is the base ``GoogleAPICallError`` and stays unknown. A
    403 whose error reasons name a rate limit or quota is a quota refusal,
    as Compute Engine answers some of them.
    """
    from google.api_core import exceptions as api_exceptions
    from google.auth import exceptions as auth_exceptions

    target = f" for {resource}" if resource else ""
    common: _Entity = {
        "entity_kind": "gcp-resource" if resource else None,
        "entity_name": resource,
    }
    if isinstance(exc, auth_exceptions.RefreshError | api_exceptions.Unauthorized):
        return TokenRejectedError(
            f"Google Cloud rejected the selected credential while {operation}{target}",
            hint="check the vm-site auth mode and selected credential",
            **common,
        )
    if isinstance(exc, api_exceptions.Forbidden) and _names_a_quota(exc):
        return _quota_error(operation, target, common)
    if isinstance(exc, api_exceptions.Forbidden):
        return AuthorizationError(
            f"Google Cloud denied permission while {operation}{target}",
            hint="grant the selected identity the documented Compute Engine permissions",
            **common,
        )
    if isinstance(exc, api_exceptions.NotFound):
        return NotFoundError(f"Google Cloud resource was not found while {operation}{target}", **common)
    if isinstance(exc, api_exceptions.Conflict):
        return AlreadyExistsError(f"Google Cloud resource already exists while {operation}{target}", **common)
    if isinstance(exc, api_exceptions.TooManyRequests):
        return _quota_error(operation, target, common)
    if isinstance(exc, api_exceptions.ClientError) and not isinstance(exc, api_exceptions.Cancelled):
        return GCERequestRefusedError(
            f"Google Cloud refused the request while {operation}{target}",
            hint="inspect the Agentworks debug log and the named Google Cloud resource before retrying",
            **common,
        )
    if isinstance(exc, CallTimedOut):
        # Ours, not Google's: the call ran out of its bound, or had none left to be sent with.
        return ConnectivityError(
            f"a Google Cloud call ran out of its time bound while {operation}{target}",
            hint="retry the operation once Google Cloud answers promptly",
            **common,
        )
    if isinstance(
        exc,
        (
            auth_exceptions.TransportError,
            auth_exceptions.TimeoutError,
            api_exceptions.BadGateway,
            api_exceptions.DeadlineExceeded,
            api_exceptions.GatewayTimeout,
            api_exceptions.ServiceUnavailable,
            TimeoutError,
            ConnectionError,
        ),
    ):
        return ConnectivityError(
            f"Google Cloud was unreachable while {operation}{target}",
            hint="check network access to Google Cloud and retry the operation",
            **common,
        )
    return GCEError(
        f"Google Cloud failed while {operation}{target}",
        hint="inspect the Agentworks debug log and the named Google Cloud resource before retrying",
        **common,
    )


_QUOTA_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"})
"""The error reasons a Compute Engine 403 carries when it refuses for a rate limit or quota rather than a grant."""


def _names_a_quota(exc: GoogleAPICallError) -> bool:
    """Whether ``exc``'s error reasons, the provider's tokens and nothing of its text, name a rate limit or quota."""
    try:
        return any(isinstance(error, dict) and error.get("reason") in _QUOTA_REASONS for error in exc.errors)
    except (AttributeError, TypeError):  # no errors list, one that is not iterable, or an unhashable reason
        return False


def _quota_error(operation: str, target: str, common: _Entity) -> GCEQuotaError:
    return GCEQuotaError(
        f"Google Cloud quota or rate limit was exhausted while {operation}{target}",
        hint="review the project's Compute Engine quotas before retrying",
        **common,
    )


def call_google[T](call: Callable[[], T], *, operation: str, resource: str | None = None) -> T:
    """Invoke one provider call and raise a detached sanitized error."""
    failure: AgentworksError | None = None
    try:
        return call()
    except Exception as exc:
        failure = google_error(exc, operation=operation, resource=resource)
    raise failure


def call_google_optional[T](call: Callable[[], T], *, operation: str, resource: str) -> T | None:
    """Invoke one provider get, returning ``None`` only for not-found."""
    failure: AgentworksError | None = None
    try:
        return call()
    except Exception as exc:
        mapped = google_error(exc, operation=operation, resource=resource)
        if isinstance(mapped, NotFoundError):
            return None
        failure = mapped
    raise failure


def wait_for_extended_operation(operation: Any, *, label: str, zone: str | None, timeout: float) -> None:
    """Wait once, at most ``timeout`` on the wall clock, for a Compute extended operation and sanitize failure data.

    The operation checks its own ``timeout`` only between the status reads
    it polls with, each bounded by nothing but its silence, so the wait runs
    as a bounded call (see
    :mod:`~agentworks.capabilities.vm_platform.wall_bound`); one that runs
    out is an indeterminate outcome like any other unfinished wait.
    """
    failure: AgentworksError | None = None
    try:
        call_within(partial(operation.result, timeout=timeout), timeout)
    except Exception:
        failure = _operation_wait_failure(operation, label=label, zone=zone, wait_failed=True)
    else:
        failure = _operation_wait_failure(operation, label=label, zone=zone, wait_failed=False)
    if failure is not None:
        raise failure


def wait_for_power_operation(operation: Any, *, label: str, zone: str | None, timeout: float) -> None:
    """Wait on the caller with a nominal polling timeout, without an escaped SDK waiter.

    An in-flight refresh can exceed ``timeout``. Interruption propagates
    without canceling the already-submitted cloud action, whose outcome
    may still be unknown.
    """
    failure: AgentworksError | None = None
    try:
        operation.result(timeout=timeout)
    except Exception:
        failure = _operation_wait_failure(operation, label=label, zone=zone, wait_failed=True)
    else:
        failure = _operation_wait_failure(operation, label=label, zone=zone, wait_failed=False)
    if failure is not None:
        raise failure


def _operation_wait_failure(
    operation: Any, *, label: str, zone: str | None, wait_failed: bool
) -> AgentworksError | None:
    """Classify the wait using cached DONE/error evidence only, without refreshing."""
    if _cached_operation_is_done(operation):
        structured_error = _structured_operation_error(operation)
        if wait_failed or structured_error is not _StructuredOperationError.NONE:
            return _completed_operation_failure(structured_error, label=label, zone=zone)
    elif wait_failed:
        return GCEIndeterminateOperationError(
            f"Google Cloud operation did not complete while waiting for {label}",
            entity_kind="gcp-resource",
            entity_name=label,
            hint="inspect the named resource before retrying because the operation outcome is indeterminate",
        )
    return None


def _cached_operation_is_done(operation: Any) -> bool:
    """Read only the operation's cached status, never a refreshing predicate."""
    from google.cloud import compute_v1

    try:
        return bool(operation.status == compute_v1.Operation.Status.DONE)
    except Exception:
        return False


def _completed_operation_failure(
    structured_error: _StructuredOperationError,
    *,
    label: str,
    zone: str | None,
) -> GCEOperationError:
    """Classify one DONE failure from its allowlisted structured code only."""
    if structured_error is _StructuredOperationError.CAPACITY:
        location = f" in zone '{zone}'" if zone is not None else ""
        hint = f"retry later or select another zone instead of '{zone}'" if zone is not None else "retry later"
        return GCECapacityError(
            f"Google Cloud had insufficient capacity{location} while waiting for {label}",
            entity_kind="gcp-resource",
            entity_name=label,
            hint=hint,
        )
    return GCEOperationError(
        f"Google Cloud operation failed while waiting for {label}",
        entity_kind="gcp-resource",
        entity_name=label,
    )


def _structured_operation_error(operation: Any) -> _StructuredOperationError:
    """Classify nonempty cached error entries from their code fields only."""
    try:
        details = operation.error.errors
    except Exception:
        return _StructuredOperationError.NONE
    found = False
    try:
        for detail in details:
            found = True
            if detail.code == _ZONE_CAPACITY_CODE:
                return _StructuredOperationError.CAPACITY
    except Exception:
        pass
    return _StructuredOperationError.OTHER if found else _StructuredOperationError.NONE
