"""Shared resolver and declared-file consumers retain the provider contract."""

from __future__ import annotations

import base64
import json

import grpc  # type: ignore[import-untyped]
import pytest
from google.cloud.secretmanager_v1.types import ListSecretsResponse

from agentworks.capabilities.secret_backend import (
    EnvVarBackend,
    EnvVarSourceConfig,
    FailureReason,
    TtyInteractionAccess,
)
from agentworks.declared_files.prepare import PreparedFiles
from agentworks.declared_files.record import encode_files
from agentworks.env import EnvEntry, ResourceContext, compose_env
from agentworks.env.merge import EmittedEnv
from agentworks.errors import AuthorizationError, SecretMappingError
from agentworks.plugins.gcp.secrets import GcpSecretManagerBackend
from agentworks.plugins.gcp.secrets_config import GcpSecretSourceConfig
from agentworks.resources.graph import Readiness
from agentworks.schema import CapabilityBlock
from agentworks.secrets import SecretDecl, SecretSourceDecl
from agentworks.secrets.base import MappingValue
from agentworks.secrets.outcomes import ResolutionStatus
from agentworks.secrets.resolve import ActiveSource, resolve_batch
from tests.declared_files._apply_support import ModeledGuest, plan
from tests.declared_files.test_apply import VM_PLACE, Checkpoints
from tests.plugins._gcp_secret_support import Service, denial, payload, secret


@pytest.fixture
def service(monkeypatch):
    result = Service(monkeypatch)
    try:
        yield result
    finally:
        result.close()


def sources() -> list[ActiveSource]:
    return [
        ActiveSource(
            source=SecretSourceDecl(
                name="gcp", backend=CapabilityBlock.of("gcp-secret-manager", project="synthetic-project")
            ),
            backend_class=GcpSecretManagerBackend,
            config=GcpSecretSourceConfig(name="gcp-secret-manager", project="synthetic-project"),
            readiness=Readiness.ready(),
        ),
        ActiveSource(
            source=SecretSourceDecl(name="fallback", backend=CapabilityBlock.of("env-var")),
            backend_class=EnvVarBackend,
            config=EnvVarSourceConfig(name="env-var"),
            readiness=Readiness.ready(),
        ),
    ]


def resolve(mapping: MappingValue, *, encoding=None):
    return resolve_batch(
        [
            SecretDecl(
                name="token",
                description="synthetic",
                backend_mappings={"gcp": mapping, "fallback": "AGW_GCP_FALLBACK"},
                encoding=encoding,
            )
        ],
        sources(),
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )


def test_genuine_absence_falls_through_but_provider_and_partial_list_failures_stop(
    service: Service, monkeypatch
) -> None:
    monkeypatch.setenv("AGW_GCP_FALLBACK", "fallback")
    service.access[:] = [grpc.StatusCode.NOT_FOUND]
    assert resolve("token").complete_or_raise() == {"token": "fallback"}
    service.access[:] = [grpc.StatusCode.PERMISSION_DENIED]
    batch = resolve("token")
    assert batch.outcomes[0].status is ResolutionStatus.FAILED
    assert batch.outcomes[0].reason is FailureReason.LOOKUP_REJECTED
    service.pages[:] = [
        ListSecretsResponse(secrets=[secret("winner")], next_page_token="next"),
        grpc.StatusCode.NOT_FOUND,
    ]
    assert resolve({"labels": {"app": "bot"}}).outcomes[0].status is ResolutionStatus.FAILED


@pytest.mark.parametrize("mapping", ["token", {"labels": {"app": "bot"}}])
@pytest.mark.parametrize("structured", [False, True])
def test_permission_denial_reaches_core_without_fallback_or_diagnostics(
    service: Service, monkeypatch, mapping, structured
):
    monkeypatch.setenv("AGW_GCP_FALLBACK", "fallback-value")
    queue = service.pages if isinstance(mapping, dict) else service.access
    queue[:] = [denial() if structured else grpc.StatusCode.PERMISSION_DENIED]
    batch = resolve(mapping)
    outcome = batch.outcomes[0]
    assert outcome.status is ResolutionStatus.FAILED
    assert outcome.source == "gcp"
    assert outcome.reason is (FailureReason.PERMISSION_DENIED if structured else FailureReason.LOOKUP_REJECTED)
    with pytest.raises(AuthorizationError if structured else SecretMappingError) as caught:
        batch.complete_or_raise()
    assert "sensitive-provider-diagnostic" not in str(caught.value)
    assert "sensitive-provider-diagnostic" not in (caught.value.hint or "")
    assert len(service.calls) == 1


@pytest.mark.parametrize("encoding", [None, "base64"])
def test_environment_and_file_share_exact_value_once_encoding_and_historical_selection(
    service: Service, encoding
) -> None:
    from agentworks.declared_files.apply import apply_files

    raw = "  café\r\nsecond line\n"
    expected = raw if encoding is None else base64.b64encode(raw.encode()).decode()
    service.access[:] = [payload(raw.encode())]
    service.pages[:] = [ListSecretsResponse(secrets=[secret("first")])]
    batch = resolve({"labels": {"app": "bot"}}, encoding=encoding)
    values = batch.complete_or_raise()
    assert values == {"token": expected}
    env = compose_env(
        values=values,
        ctx=ResourceContext(vm_name="synthetic", platform="gcp-gce", site="synthetic", user="synthetic"),
        vm={"TOKEN": EnvEntry({"secret": "token"})},
        emitted=EmittedEnv(),
    )
    assert env["TOKEN"] == expected
    declared = plan("vm", {"/etc/test/token": {"secret": "token"}})
    prepared = PreparedFiles(declared, {}).with_selected_identifiers(batch.selected_identifiers)
    assert prepared.contents(values) == {"/etc/test/token": expected.encode()}
    guest = ModeledGuest()
    applied = apply_files(guest.files(), guest.files(), VM_PLACE, prepared, values, {}, Checkpoints())
    encoded = json.dumps(encode_files({"vm": applied.entries}).value)
    assert secret("first").name in encoded
    assert expected not in encoded
    assert guest.states["/etc/test/token"]["data"] == expected.encode()
    assert len([call for call in service.calls if call[0] == "AccessSecretVersion"]) == 1
    assert len([call for call in service.calls if call[0] == "ListSecrets"]) == 1
    # A new operation re-resolves; application evidence changes with the selected item.
    service.pages[:] = [ListSecretsResponse(secrets=[secret("rotated")])]
    service.access[:] = [payload(b"rotated\r\n")]
    rotated = resolve({"labels": {"app": "bot"}}, encoding=encoding)
    next_prepared = PreparedFiles(declared, {}).with_selected_identifiers(rotated.selected_identifiers)
    reapplied = apply_files(
        guest.files(),
        guest.files(),
        VM_PLACE,
        next_prepared,
        rotated.complete_or_raise(),
        applied.entries,
        Checkpoints(),
    )
    assert secret("rotated").name in json.dumps(encode_files({"vm": reapplied.entries}).value)
    assert secret("first").name not in json.dumps(encode_files({"vm": reapplied.entries}).value)


@pytest.mark.parametrize(("seconds", "nanos"), [(1, 1_000_000_000), (253402300800, 0)])
def test_malformed_creation_time_stops_before_access_or_fallback(service: Service, monkeypatch, seconds, nanos) -> None:
    monkeypatch.setenv("AGW_GCP_FALLBACK", "fallback-value")
    service.pages[:] = [
        ListSecretsResponse(
            secrets=[
                secret("older", seconds=1),
                secret("malformed", seconds=seconds, nanos=nanos),
            ]
        )
    ]
    batch = resolve({"labels": {"app": "bot"}})
    assert batch.outcomes[0].status is ResolutionStatus.FAILED
    assert batch.outcomes[0].reason is FailureReason.EXTERNAL
    assert batch.outcomes[0].source == "gcp"
    assert [call[0] for call in service.calls] == ["ListSecrets"]
