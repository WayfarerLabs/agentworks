"""Backend behavior through real SDK messages, interceptors and TLS gRPC calls."""

from __future__ import annotations

import concurrent.futures
import logging
import threading

import grpc  # type: ignore[import-untyped]
import pytest
from google.cloud.secretmanager_v1.types import AccessSecretVersionResponse, ListSecretsResponse, SecretPayload

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendResolved,
    FailureReason,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    PreviewIntent,
)
from agentworks.errors import UserAbort
from agentworks.plugins.gcp.secrets_config import GcpSecretSourceConfig
from tests.plugins._gcp_secret_support import RESOURCE, Service, context, denial, payload, request, secret


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch):
    result = Service(monkeypatch)
    try:
        yield result
    finally:
        result.close()


@pytest.mark.parametrize("value", [b"", b" \r\nline\n", "café 🔑".encode(), b"YWJjZA=="])
def test_exact_payload_and_value_free_preview(service: Service, value: bytes) -> None:
    service.access[:] = [payload(value)]
    with context() as client:
        assert client.resolve((request(),)) == {"token": BackendResolved(value.decode())}
    with context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((request(),)) == {"token": PreviewAvailable()}
    assert len(service.closed) == 2
    assert all(call[1].name == f"{RESOURCE}/versions/latest" for call in service.calls)


@pytest.mark.parametrize(
    "response",
    [
        AccessSecretVersionResponse(),
        AccessSecretVersionResponse(payload=SecretPayload(data=b"")),
        AccessSecretVersionResponse(payload=SecretPayload(data=b"wrong", data_crc32c=0)),
        payload(b"\xff"),
        payload(b"nul\0value"),
    ],
)
def test_malformed_values_fail_preview_and_resolution(service: Service, response: AccessSecretVersionResponse) -> None:
    service.access[:] = [response]
    with context() as client:
        assert client.resolve((request(),))["token"] == BackendFailed(FailureReason.MALFORMED_VALUE)
    with context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((request(),))["token"] == PreviewFailed(FailureReason.MALFORMED_VALUE)


@pytest.mark.parametrize(
    ("status", "result"),
    [
        (grpc.StatusCode.NOT_FOUND, BackendMissing()),
        (grpc.StatusCode.PERMISSION_DENIED, BackendFailed(FailureReason.LOOKUP_REJECTED)),
        (grpc.StatusCode.UNAUTHENTICATED, BackendFailed(FailureReason.AUTHENTICATION)),
        (grpc.StatusCode.DEADLINE_EXCEEDED, BackendFailed(FailureReason.DEADLINE_EXCEEDED)),
        (grpc.StatusCode.UNAVAILABLE, BackendFailed(FailureReason.CONNECTIVITY)),
        (grpc.StatusCode.UNKNOWN, BackendFailed(FailureReason.EXTERNAL)),
    ],
)
def test_structured_status_without_diagnostics(service: Service, status: grpc.StatusCode, result: object) -> None:
    service.access[:] = [status]
    with context() as client:
        assert client.resolve((request(),))["token"] == result
    assert len(service.calls) == (3 if status == grpc.StatusCode.UNAVAILABLE else 1)


@pytest.mark.parametrize("mapping", ["token", {"labels": {"app": "bot"}}])
@pytest.mark.parametrize(
    ("reason", "domain", "expected"),
    [
        ("IAM_PERMISSION_DENIED", "iam.googleapis.com", FailureReason.PERMISSION_DENIED),
        ("IAM_PERMISSION_DENIED", "googleapis.com", FailureReason.PERMISSION_DENIED),
        ("SERVICE_DISABLED", "googleapis.com", FailureReason.LOOKUP_REJECTED),
        ("UNKNOWN", "iam.googleapis.com", FailureReason.LOOKUP_REJECTED),
        ("IAM_PERMISSION_DENIED", "untrusted.example", FailureReason.LOOKUP_REJECTED),
        ("IAM_PERMISSION_DENIED", "", FailureReason.LOOKUP_REJECTED),
    ],
)
def test_only_structured_iam_denial_has_permission_reason(service: Service, mapping, reason, domain, expected) -> None:
    queue = service.pages if isinstance(mapping, dict) else service.access
    queue[:] = [denial(reason, domain)]
    with context() as client:
        assert client.resolve((request(mapping),))["token"] == BackendFailed(expected)
    with context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((request(mapping),))["token"] == PreviewFailed(expected)
    assert len(service.calls) == 2


@pytest.mark.parametrize("trailer", [b"\xff", b"\x08\x10"])
def test_malformed_grpc_status_details_remain_ambiguous(service: Service, trailer: bytes) -> None:
    def reject(request, rpc_context):
        rpc_context.set_trailing_metadata((("grpc-status-details-bin", trailer),))
        rpc_context.abort(grpc.StatusCode.PERMISSION_DENIED, "sensitive-provider-diagnostic")

    service.access[:] = [reject]
    with context() as client:
        assert client.resolve((request(),))["token"] == BackendFailed(FailureReason.LOOKUP_REJECTED)
    with context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((request(),))["token"] == PreviewFailed(FailureReason.LOOKUP_REJECTED)


def test_regional_routing_foreground_refresh_and_immutable_retry_headers(service: Service) -> None:
    service.access[:] = [grpc.StatusCode.UNAVAILABLE, payload()]
    config = GcpSecretSourceConfig(name="gcp-secret-manager", project="synthetic-project", location="us-central1")
    with context(config=config) as client:
        result = client.resolve((request({"name": "token", "version": "release"}),))
    assert result == {"token": BackendResolved("synthetic-value")}
    assert service.channels[0][0] == "secretmanager.us-central1.rep.googleapis.com:443"
    assert [call[2]["authorization"] for call in service.calls] == ["Bearer synthetic-1", "Bearer synthetic-2"]
    assert all(call[2]["x-goog-user-project"] == "quota-project" for call in service.calls)
    assert all(
        call[2]["x-goog-request-params"]
        == ("name=projects%2Fsynthetic-project%2Flocations%2Fus-central1%2Fsecrets%2Ftoken%2Fversions%2Frelease")
        for call in service.calls
    )
    assert all(call[2] == threading.get_ident() for call in service.credential.calls)
    assert all(thread != threading.get_ident() for _, thread in service.callbacks)
    # The public callback carries the actual native method and service URL.
    for (method, url, _), (ctx, _) in zip(service.credential.calls, service.callbacks, strict=True):
        assert method == ctx.method_name
        assert url == ctx.service_url


def test_full_pagination_selects_newest_nanos_once_per_operation(service: Service) -> None:
    newer = secret("new", nanos=123456789)
    service.pages[:] = [
        ListSecretsResponse(secrets=[secret("old", nanos=123456788)], next_page_token="page-two"),
        ListSecretsResponse(next_page_token="page-three"),
        ListSecretsResponse(secrets=[newer, newer]),
    ]
    with context() as client:
        result = client.resolve((request({"labels": {"app": "bot"}}), request({"labels": {"app": "bot"}}, "other")))
    assert result == {name: BackendResolved("synthetic-value", newer.name) for name in ("token", "other")}
    listed = [call for call in service.calls if call[0] == "ListSecrets"]
    assert [call[1].page_token for call in listed] == ["", "page-two", "page-three"]
    assert all(call[1].filter == "" and call[1].parent == "projects/synthetic-project" for call in listed)
    assert [call[1].name for call in service.calls if call[0] == "AccessSecretVersion"] == [
        f"{newer.name}/versions/latest"
    ] * 2


@pytest.mark.parametrize(
    "pages",
    [
        [ListSecretsResponse(secrets=[secret("one", nanos=123456789), secret("two", nanos=123456789)])],
        [
            ListSecretsResponse(secrets=[secret("one")], next_page_token="repeat"),
            ListSecretsResponse(next_page_token="repeat"),
        ],
        [ListSecretsResponse(secrets=[secret("one")]), grpc.StatusCode.PERMISSION_DENIED],
    ],
)
def test_ties_and_repeated_page_tokens_fail_without_read(service: Service, pages: list[object]) -> None:
    # Include a partial-list failure rather than accidentally stopping at page one.
    if len(pages) == 2 and isinstance(pages[1], grpc.StatusCode):
        assert isinstance(pages[0], ListSecretsResponse)
        pages[0].next_page_token = "next"
    service.pages[:] = pages
    with context() as client:
        result = client.resolve((request({"labels": {"app": "bot"}}),))["token"]
    assert isinstance(result, BackendFailed)
    assert all(call[0] == "ListSecrets" for call in service.calls)


def test_full_no_match_missing_but_selected_not_found_hard_failure(service: Service) -> None:
    service.pages[:] = [ListSecretsResponse(secrets=[secret("one", labels={"app": "other"})])]
    with context() as client:
        assert client.resolve((request({"labels": {"app": "bot"}}),))["token"] == BackendMissing()
    service.pages[:] = [ListSecretsResponse(secrets=[secret("selected")])]
    service.access[:] = [grpc.StatusCode.NOT_FOUND]
    with context() as client:
        assert client.resolve((request({"labels": {"app": "bot"}}),))["token"] == BackendFailed(
            FailureReason.LOOKUP_REJECTED
        )


def test_preview_reports_selected_item_and_fresh_operation_relists(service: Service) -> None:
    service.pages[:] = [ListSecretsResponse(secrets=[secret("old")])]
    with context(PreviewIntent(OperatorImpact.ALLOW)) as client:
        assert client.preview((request({"labels": {"app": "bot"}}),))["token"] == PreviewAvailable(secret("old").name)
    service.pages[:] = [ListSecretsResponse(secrets=[secret("new")])]
    with context() as client:
        assert client.resolve((request({"labels": {"app": "bot"}}),))["token"].selected_identifier == secret("new").name


@pytest.mark.parametrize(
    "error", [KeyboardInterrupt(), SystemExit(), UserAbort("cancelled"), concurrent.futures.CancelledError()]
)
def test_interrupts_propagate_and_close_operation_resources(service: Service, error: BaseException) -> None:
    service.credential.error = error
    with pytest.raises(type(error)), context() as client:
        client.resolve((request(),))
    assert len(service.closed) == 1


def test_interceptor_refresh_and_child_logging_do_not_disclose(
    service: Service, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    logger = logging.getLogger("google.auth.synthetic-child")
    handler = logging.StreamHandler()
    logger.addHandler(handler)
    original = service.credential.before_request

    def noisy(*args: object) -> None:
        logger.warning("synthetic-private-token")
        original(*args)

    monkeypatch.setattr(service.credential, "before_request", noisy)
    caplog.set_level(logging.DEBUG)
    service.access[:] = [payload(b"synthetic-private-token")]
    try:
        with context() as client:
            assert client.resolve((request(),))["token"].value == "synthetic-private-token"
        assert "synthetic-private-token" not in caplog.text
        assert logger.handlers == [handler]
    finally:
        logger.removeHandler(handler)


def test_context_entry_and_static_description_do_no_credential_or_channel_work(service: Service) -> None:
    from agentworks.plugins.gcp.secrets import GcpSecretManagerBackend

    assert GcpSecretManagerBackend.describe_lookup("token", request().mapping).identifier == "token/versions/latest"
    with context():
        assert service.credential.calls == []
        assert service.channels == []


def test_late_timed_out_callback_keeps_its_own_headers(service: Service, monkeypatch: pytest.MonkeyPatch) -> None:
    from agentworks.plugins.gcp import secrets

    original = grpc.metadata_call_credentials
    release = threading.Event()
    first_started = threading.Event()
    applied: list[tuple[tuple[str, str], ...]] = []
    counter = 0

    def credentials(callback):
        nonlocal counter
        counter += 1
        ordinal = counter

        def delayed(ctx, done):
            if ordinal == 1:
                first_started.set()
                assert release.wait(3)
            else:
                release.set()

            def capture(headers, error):
                applied.append(headers)
                done(headers, error)

            callback(ctx, capture)

        return original(delayed)

    monkeypatch.setattr(grpc, "metadata_call_credentials", credentials)
    monkeypatch.setattr(secrets, "_RPC_TIMEOUT", 0.2)
    try:
        with context() as client:
            first = client.resolve((request(),))["token"]
            assert first == BackendFailed(FailureReason.DEADLINE_EXCEEDED)
            assert first_started.is_set()
            second = client.resolve((request(),))["token"]
            assert second == BackendResolved("synthetic-value")
    finally:
        release.set()
    assert {dict(headers)["authorization"] for headers in applied} == {"Bearer synthetic-1", "Bearer synthetic-2"}
    assert len(service.closed) == 1


def test_cleanup_error_is_opaque_and_does_not_replace_primary_abort(service: Service, monkeypatch) -> None:
    from agentworks.errors import StateError

    def broken_close():
        logging.getLogger("google.auth.synthetic-child").warning("synthetic-cleanup-secret")
        raise ValueError("synthetic-cleanup-secret")

    with pytest.raises(StateError) as error, context() as client:
        client.resolve((request(),))
        client._resources.callback(broken_close)
    assert "synthetic-cleanup-secret" not in str(error.value)
    assert error.value.__context__ is None
    with pytest.raises(UserAbort), context() as client:
        client.resolve((request(),))
        client._resources.callback(broken_close)
        raise UserAbort("cancelled")


@pytest.mark.parametrize(
    "kind", ["missing-time", "invalid-nanos", "invalid-seconds", "foreign-parent", "conflicting-duplicate"]
)
def test_malformed_matching_metadata_fails_without_access(service: Service, kind: str) -> None:
    from google.cloud.secretmanager_v1.types import Secret

    item = secret("candidate")
    items = [item]
    if kind == "missing-time":
        Secret.pb(item).ClearField("create_time")
    elif kind == "invalid-nanos":
        Secret.pb(item).create_time.nanos = 1_000_000_000
    elif kind == "invalid-seconds":
        Secret.pb(item).create_time.seconds = 253402300800
    elif kind == "foreign-parent":
        item.name = "projects/foreign-project/secrets/candidate"
    else:
        items.append(secret("candidate", nanos=1))
    service.pages[:] = [ListSecretsResponse(secrets=items)]
    with context() as client:
        assert client.resolve((request({"labels": {"app": "bot"}}),))["token"] == BackendFailed(FailureReason.EXTERNAL)
    assert all(call[0] == "ListSecrets" for call in service.calls)


def test_exact_all_pairs_include_empty_unicode_and_ignore_newer_nonmatch(service: Service) -> None:
    chosen = secret("chosen", labels={"app": "bot", "équipe": "東京", "empty": "", "generation": "²Ⅷ"})
    service.pages[:] = [
        ListSecretsResponse(
            secrets=[
                chosen,
                secret("wrong", seconds=20),
                secret("other", seconds=30, labels={"app": "bot", "équipe": "京", "empty": ""}),
            ]
        )
    ]
    with context() as client:
        assert client.resolve(
            (request({"labels": {"app": "bot", "équipe": "東京", "empty": "", "generation": "²Ⅷ"}}),)
        )["token"] == BackendResolved("synthetic-value", chosen.name)


def test_transport_constructor_failure_closes_owned_channel(service: Service, monkeypatch) -> None:
    from google.cloud.secretmanager_v1.services.secret_manager_service.transports import grpc as transport

    def fail(**kwargs):
        raise ValueError("synthetic-constructor-private-detail")

    monkeypatch.setattr(transport, "SecretManagerServiceGrpcTransport", fail)
    with context() as client:
        assert client.resolve((request(),))["token"] == BackendFailed(FailureReason.EXTERNAL)
    assert len(service.closed) == 1


def test_no_default_auth_or_certificate_discovery_can_run(service: Service, monkeypatch) -> None:
    import subprocess

    import google.auth.transport.requests

    def forbidden(*args, **kwargs):
        pytest.fail("default auth or helper process was invoked")

    monkeypatch.setattr(google.auth.transport.requests, "Request", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    with context() as client:
        assert client.resolve((request(),))["token"] == BackendResolved("synthetic-value")


def test_unavailable_attempts_back_off_before_fresh_foreground_auth(service: Service) -> None:
    import time

    attempts: list[float] = []

    def answer(request, rpc_context):
        attempts.append(time.monotonic())
        if len(attempts) < 3:
            rpc_context.abort(grpc.StatusCode.UNAVAILABLE, "synthetic-transient-failure")
        return payload()

    service.access[:] = [answer]
    with context() as client:
        assert client.resolve((request(),))["token"] == BackendResolved("synthetic-value")
    assert len(attempts) == 3
    assert attempts[1] - attempts[0] >= 0.09
    assert attempts[2] - attempts[1] >= 0.19
    assert len(service.credential.calls) == 3
