"""Secrets Manager selection, payload and source lifecycle boundaries."""

from __future__ import annotations

import concurrent.futures
import io
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from botocore.exceptions import ClientError
from pydantic import ValidationError

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendResolved,
    FailureReason,
    OperatorImpact,
    PreviewAvailable,
    PreviewIntent,
    ResolutionIntent,
    SecretLookupRequest,
    TtyInteractionAccess,
)
from agentworks.plugins.aws import secrets_auth
from agentworks.plugins.aws.secrets import AwsSecretsManagerBackend
from agentworks.plugins.aws.secrets_config import AwsSecretsMapping, AwsSecretsSourceConfig

ARN = "arn:aws:secretsmanager:us-east-1:123456789012:secret:token-abcdef"
OTHER = ARN.replace("token-", "other-")
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def request(mapping: object = "token", name: str = "token") -> SecretLookupRequest:
    return SecretLookupRequest(name, AwsSecretsMapping.model_validate(mapping))


def context(intent: Any = None):
    return AwsSecretsManagerBackend.create_client(
        config=AwsSecretsSourceConfig(name="aws-secrets-manager", region="us-east-1"),
        intent=intent or ResolutionIntent(),
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )


def item(arn: str = ARN, created: datetime = NOW, **extra: Any) -> dict[str, Any]:
    return {"ARN": arn, "CreatedDate": created, "Tags": [{"Key": "app", "Value": ""}], **extra}


class SDK:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, pages: list[dict] | None = None, value: object = None) -> None:
        self.pages = pages or [{"SecretList": []}]
        self.value = value if value is not None else {"SecretString": "whole\r\nvalue"}
        self.calls: list[tuple[str, dict]] = []
        self.closed = 0
        self.error: BaseException | None = None
        self.list_error: Exception | None = None
        self.opened = 0

        def factory(**kwargs: Any):
            self.opened += 1
            kwargs["resources"].callback(self.close)
            return self

        monkeypatch.setattr(secrets_auth, "secrets_client", factory)

    def close(self):
        self.closed += 1
        logging.getLogger("botocore.credentials").error("synthetic-sensitive-cleanup")

    def list_secrets(self, **kwargs: Any):
        self.calls.append(("list", kwargs))
        if self.list_error:
            raise self.list_error
        return self.pages.pop(0)

    def get_secret_value(self, **kwargs: Any):
        self.calls.append(("get", kwargs))
        logging.getLogger("botocore.credentials").error("synthetic-sensitive-read")
        if self.error:
            raise self.error
        return self.value


@pytest.mark.parametrize(
    "mapping",
    [
        {"tags": {}},
        {"tags": {"app": "x"}, "name": "token"},
        {"name": "token", "version_id": "x" * 32, "version_stage": "AWSPREVIOUS"},
        {"name": "arn:aws:secretsmanager:us-east-1:123456789012:secret:partial"},
        {"tags": {"a\n": "b"}},
        {"tags": {"x": "\u200b"}},
        {"tags": {"x" * 129: ""}},
        {"tags": {"x": "y" * 257}},
        {"tags": {str(i): "" for i in range(51)}},
    ],
)
def test_closed_mapping_rejects_ambiguous_or_unsafe_inputs(mapping: object):
    with pytest.raises(ValidationError):
        AwsSecretsMapping.model_validate(mapping)


def test_static_and_context_entry_have_no_provider_io(monkeypatch: pytest.MonkeyPatch):
    sdk = SDK(monkeypatch)
    with context():
        assert AwsSecretsManagerBackend.backend_readiness().is_ready
        AwsSecretsManagerBackend.describe_lookup("token", request().mapping)
    assert sdk.opened == 0


@pytest.mark.parametrize(
    "mapping,valid",
    [
        ("token", True),
        ({"tags": {"应用": ""}}, True),
        ({"name": ARN, "version_id": "x" * 32}, True),
        ({"name": ARN, "version_id": "x" * 32, "version_stage": "AWSCURRENT"}, False),
        ({"tags": {"app": ""}, "name": "token"}, False),
        ({"tags": {}}, False),
    ],
)
def test_schema_independently_enforces_lookup_arms(mapping: object, valid: bool):
    from jsonschema import Draft202012Validator

    schema = AwsSecretsMapping.model_json_schema()
    Draft202012Validator.check_schema(schema)
    assert Draft202012Validator(schema).is_valid(mapping) is valid


@pytest.mark.parametrize(
    "selector,field",
    [({}, None), ({"version_id": "x" * 32}, "VersionId"), ({"version_stage": "AWSPREVIOUS"}, "VersionStage")],
)
def test_direct_address_and_versions(monkeypatch: pytest.MonkeyPatch, selector: dict, field: str | None):
    sdk = SDK(monkeypatch)
    with context() as client:
        assert client.resolve((request({"name": ARN, **selector}),)) == {"token": BackendResolved("whole\r\nvalue")}
    expected = {"SecretId": ARN}
    if field:
        expected[field] = next(iter(selector.values()))
    assert sdk.calls == [("get", expected)]
    assert sdk.closed == 1


@pytest.mark.parametrize("preview", [False, True])
def test_complete_pagination_exact_tags_creation_precision_and_batch_cache(
    monkeypatch: pytest.MonkeyPatch, preview: bool
):
    sdk = SDK(
        monkeypatch,
        [
            {"SecretList": [], "NextToken": "a"},
            {
                "SecretList": [
                    item(OTHER),
                    item(ARN, NOW + timedelta(microseconds=1)),
                    item(ARN, NOW + timedelta(microseconds=1)),
                ]
            },
        ],
    )
    mappings = (request({"tags": {"app": ""}}), request({"tags": {"app": ""}}, "second"))
    with context(PreviewIntent(OperatorImpact.NONE) if preview else ResolutionIntent()) as client:
        expected = PreviewAvailable(ARN) if preview else BackendResolved("whole\r\nvalue", ARN)
        assert (client.preview(mappings) if preview else client.resolve(mappings)) == {
            "token": expected,
            "second": expected,
        }
    assert sdk.calls[:2] == [
        ("list", {"IncludePlannedDeletion": False}),
        ("list", {"IncludePlannedDeletion": False, "NextToken": "a"}),
    ]
    assert sdk.calls[2:] == [("get", {"SecretId": ARN})] * 2


@pytest.mark.parametrize(
    "entries,reason",
    [
        ([item(), item(OTHER)], FailureReason.LOOKUP_REJECTED),
        ([item(CreatedDate=None)], FailureReason.EXTERNAL),
        ([item(ARN="unsafe\n")], FailureReason.EXTERNAL),
    ],
)
def test_unsafe_or_ambiguous_matching_metadata_fails(
    monkeypatch: pytest.MonkeyPatch, entries: list, reason: FailureReason
):
    sdk = SDK(monkeypatch, [{"SecretList": entries}])
    with context() as client:
        assert client.resolve((request({"tags": {"app": ""}}),)) == {"token": BackendFailed(reason)}
    assert len(sdk.calls) == 1


def test_repeated_pagination_token_fails(monkeypatch: pytest.MonkeyPatch):
    SDK(monkeypatch, [{"SecretList": [], "NextToken": "a"}] * 2)
    with context() as client:
        assert client.resolve((request({"tags": {"app": ""}}),)) == {"token": BackendFailed(FailureReason.EXTERNAL)}


def test_contradictory_duplicate_item_metadata_fails(monkeypatch: pytest.MonkeyPatch):
    SDK(monkeypatch, [{"SecretList": [item(), item(Tags=[{"Key": "app", "Value": "changed"}])]}])
    with context() as client:
        assert client.resolve((request({"tags": {"app": ""}}),)) == {"token": BackendFailed(FailureReason.EXTERNAL)}


@pytest.mark.parametrize("tagged,listing", [(False, False), (True, False), (True, True)])
def test_not_found_is_absence_only_for_direct_read(monkeypatch: pytest.MonkeyPatch, tagged: bool, listing: bool):
    sdk = SDK(monkeypatch, [{"SecretList": [item()]}])
    error = ClientError(
        {
            "Error": {"Code": "ResourceNotFoundException", "Message": "sensitive"},
            "ResponseMetadata": {"HTTPStatusCode": 400},
        },
        "GetSecretValue",
    )
    if listing:
        sdk.list_error = error
    else:
        sdk.error = error
    with context() as client:
        assert client.resolve((request({"tags": {"app": ""}} if tagged else "token"),)) == {
            "token": BackendFailed(FailureReason.LOOKUP_REJECTED) if tagged else BackendMissing()
        }


@pytest.mark.parametrize(
    "payload,expected",
    [
        ({"SecretBinary": b"c2VjcmV0"}, "c2VjcmV0"),
        ({"SecretBinary": "secret"}, None),
        ({"SecretBinary": b"\xff"}, None),
        ({"SecretString": "\ud800"}, None),
        ({"SecretString": "\0"}, None),
        ({"SecretString": "", "SecretBinary": b""}, None),
        ({"SecretString": ""}, ""),
        ({"SecretString": '{"token":"whole"}'}, '{"token":"whole"}'),
    ],
)
def test_whole_utf8_payload_once(monkeypatch: pytest.MonkeyPatch, payload: dict, expected: str | None):
    SDK(monkeypatch, value=payload)
    with context() as client:
        assert client.resolve((request(),)) == {
            "token": BackendResolved(expected) if expected is not None else BackendFailed(FailureReason.MALFORMED_VALUE)
        }


def test_child_logging_contained_and_cancellation_closes(monkeypatch: pytest.MonkeyPatch):
    output = io.StringIO()
    logger = logging.getLogger("botocore.credentials")
    handler = logging.StreamHandler(output)
    logger.addHandler(handler)
    sdk = SDK(monkeypatch)
    sdk.error = concurrent.futures.CancelledError()
    try:
        with pytest.raises(concurrent.futures.CancelledError), context() as client:
            client.resolve((request(),))
        assert output.getvalue() == ""
        assert handler in logger.handlers
        assert sdk.closed == 1
    finally:
        logger.removeHandler(handler)


def test_tag_rotation_reenumerates_between_operations(monkeypatch: pytest.MonkeyPatch):
    sdk = SDK(monkeypatch, [{"SecretList": [item()]}, {"SecretList": [item(OTHER, NOW + timedelta(seconds=1))]}])
    with context() as client:
        assert client.resolve((request({"tags": {"app": ""}}),))["token"] == BackendResolved("whole\r\nvalue", ARN)
    with context() as client:
        assert client.resolve((request({"tags": {"app": ""}}),))["token"] == BackendResolved("whole\r\nvalue", OTHER)
    assert len([call for call in sdk.calls if call[0] == "list"]) == 2


def test_impact_limited_preview_only_for_reached_process(monkeypatch: pytest.MonkeyPatch):
    from agentworks.capabilities.secret_backend import IndeterminateReason, PreviewFailed, PreviewIndeterminate

    sdk = SDK(monkeypatch)
    sdk.error = secrets_auth.OperatorImpactRequired()
    with context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((request(),)) == {
            "token": PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)
        }
    sdk.error = ClientError({"Error": {"Code": "ExpiredTokenException"}}, "GetSecretValue")
    with context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((request(),)) == {"token": PreviewFailed(FailureReason.AUTHENTICATION)}


def test_partial_construction_resources_close_on_failure(monkeypatch: pytest.MonkeyPatch):
    closed: list[bool] = []

    def failing(**kwargs: Any):
        kwargs["resources"].callback(lambda: closed.append(True))
        raise ValueError("sensitive-provider-detail")

    monkeypatch.setattr(secrets_auth, "secrets_client", failing)
    with context() as client:
        assert client.resolve((request(),)) == {"token": BackendFailed(FailureReason.EXTERNAL)}
    assert closed == [True]


def test_resolver_encoding_and_file_consumer_share_whole_text(monkeypatch: pytest.MonkeyPatch):
    from agentworks.declared_files.prepare import PreparedFiles
    from agentworks.resources.graph import Readiness
    from agentworks.schema import CapabilityBlock
    from agentworks.secrets import SecretDecl, SecretSourceDecl
    from agentworks.secrets.resolve import ActiveSource, resolve_batch
    from tests.declared_files._apply_support import plan

    sdk = SDK(monkeypatch, [{"SecretList": [item()]}], {"SecretBinary": b"whole\r\nvalue"})
    config = AwsSecretsSourceConfig(name="aws-secrets-manager", region="us-east-1")
    source = ActiveSource(
        source=SecretSourceDecl(name="work-aws", backend=CapabilityBlock.of("aws-secrets-manager", region="us-east-1")),
        backend_class=AwsSecretsManagerBackend,
        config=config,
        readiness=Readiness.ready(),
    )
    declaration = SecretDecl(
        name="token", description="test", encoding="base64", backend_mappings={"work-aws": {"tags": {"app": ""}}}
    )
    batch = resolve_batch([declaration], [source], tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None)
    values = batch.complete_or_raise()
    assert values == {"token": "d2hvbGUNCnZhbHVl"}
    assert batch.selected_identifiers == {"token": ARN}
    prepared = PreparedFiles(plan("agent", {"a": {"secret": "token"}, "b": {"secret": "token"}}), {})
    assert prepared.contents(values) == {"a": b"d2hvbGUNCnZhbHVl", "b": b"d2hvbGUNCnZhbHVl"}
    assert sdk.calls == [("list", {"IncludePlannedDeletion": False}), ("get", {"SecretId": ARN})]
