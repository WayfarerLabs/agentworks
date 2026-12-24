"""Key Vault tag lookups through the real Azure SDK, its paging, and the resolver."""

from __future__ import annotations

import time
from typing import Any

import azure.identity
import azure.keyvault.secrets
import pytest
from pydantic import ValidationError

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendResolved,
    EnvVarBackend,
    EnvVarSourceConfig,
    FailureReason,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    PreviewIntent,
    PreviewMissing,
    ResolutionIntent,
    TtyInteractionAccess,
)
from agentworks.plugins.azure.keyvault import AzureKeyVaultBackend
from agentworks.plugins.azure.keyvault_config import (
    AzureKeyVaultMapping,
    AzureKeyVaultNameLookup,
    AzureKeyVaultTagLookup,
)
from agentworks.resources.graph import Readiness
from agentworks.schema import CapabilityBlock
from agentworks.secrets import SecretDecl, SecretSourceDecl
from agentworks.secrets.outcomes import ResolutionStatus
from agentworks.secrets.resolve import ActiveSource, resolve_batch
from tests._azure_scripted_transport import _Answer
from tests.plugins._keyvault_sdk_support import _SDK, _VAULT, _context, _request, _source

_NOW = int(time.time())
_TAGS = {"agent": "build-bot", "sponsor": "jane-doe"}
_SECRET_VALUE = "synthetic-certificate-value"


def _item(
    name: str, *, created: int | None, tags: dict[str, str] | None = None, managed: bool = False, **attributes: Any
) -> dict[str, Any]:
    """One Get Secrets list entry, shaped as the service returns it."""
    entry: dict[str, Any] = {
        "id": f"{_VAULT}/secrets/{name}",
        "attributes": {"enabled": True, **({} if created is None else {"created": created}), **attributes},
        "tags": _TAGS if tags is None else tags,
    }
    if managed:
        entry["managed"] = True
    return entry


def _page(*items: dict[str, Any], next_link: str | None = None) -> _Answer:
    return (200, {}, {"value": list(items), "nextLink": next_link})


def _read(name: str) -> _Answer:
    return (200, {}, {"value": _SECRET_VALUE, "id": f"{_VAULT}/secrets/{name}/0123456789abcdef0123456789abcdef"})


def _read_names(sdk: _SDK) -> list[str]:
    """The secret names the client read a value for, in order."""
    reads = [url for url in sdk.adapter.urls if "/secrets/" in url.split("?")[0]]
    return [url.split("?")[0].split("/secrets/")[1].strip("/") for url in reads]


def test_tag_lookup_reads_the_newest_candidate_carrying_every_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    listing = _page(
        _item("undated-legacy", created=None),
        _item("older", created=_NOW - 300),
        _item("newest", created=_NOW - 100, tags={**_TAGS, "extra": "kept"}),
        _item("other-agent", created=_NOW - 10, tags={**_TAGS, "agent": "other-bot"}),
        _item("one-tag-only", created=_NOW - 10, tags={"agent": "build-bot"}),
        _item("untagged", created=_NOW - 10, tags={}),
    )
    sdk = _SDK(monkeypatch, [listing, _read("newest")])
    with _context(ResolutionIntent()) as client:
        result = client.resolve((_request({"tags": _TAGS}),))
    assert result == {"token": BackendResolved(_SECRET_VALUE)}
    assert _read_names(sdk) == ["newest"]


@pytest.mark.parametrize(
    "excluded",
    [{"enabled": False}, {"exp": _NOW - 60}, {"exp": _NOW - 3600, "nbf": _NOW - 7200}, {"nbf": _NOW + 3600}],
    ids=["disabled", "expired", "expired-after-validity", "not-yet-valid"],
)
def test_unreadable_or_not_current_secrets_are_not_candidates(
    monkeypatch: pytest.MonkeyPatch, excluded: dict[str, Any]
) -> None:
    listing = _page(_item("current", created=_NOW - 300), _item("excluded", created=_NOW - 100, **excluded))
    sdk = _SDK(monkeypatch, [listing, _read("current")])
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request({"tags": _TAGS}),)) == {"token": BackendResolved(_SECRET_VALUE)}
    assert _read_names(sdk) == ["current"]


def test_certificate_backed_secrets_are_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    certificate = _item(
        "agent--build-bot--jane-doe--20261211", created=_NOW - 100, exp=_NOW + 86400, nbf=_NOW - 100, managed=True
    )
    certificate["contentType"] = "application/x-pem-file"
    certificate["kid"] = f"{_VAULT}/keys/agent--build-bot--jane-doe--20261211"
    sdk = _SDK(monkeypatch, [_page(certificate), _read("agent--build-bot--jane-doe--20261211")])
    with _context(PreviewIntent(OperatorImpact.NONE)) as client:
        assert client.preview((_request({"tags": {"agent": "build-bot"}}),)) == {"token": PreviewAvailable()}
    assert _read_names(sdk) == ["agent--build-bot--jane-doe--20261211"]


def test_candidates_on_later_pages_are_considered(monkeypatch: pytest.MonkeyPatch) -> None:
    first = _page(_item("older", created=_NOW - 300), next_link=f"{_VAULT}/secrets?$skiptoken=page-2")
    second = _page(_item("newest", created=_NOW - 100))
    sdk = _SDK(monkeypatch, [first, second, _read("newest")])
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request({"tags": _TAGS}),)) == {"token": BackendResolved(_SECRET_VALUE)}
    assert _read_names(sdk) == ["newest"]


@pytest.mark.parametrize("created", [_NOW - 100, None], ids=["dated", "undated"])
@pytest.mark.parametrize("preview", [False, True])
def test_candidates_created_together_are_refused_without_reading(
    monkeypatch: pytest.MonkeyPatch, created: int | None, preview: bool
) -> None:
    older = _item("older", created=None if created is None else _NOW - 300)
    listing = _page(older, _item("first", created=created), _item("second", created=created))
    sdk = _SDK(monkeypatch, [listing, _read("first")])
    request = _request({"tags": _TAGS})
    if preview:
        with _context(PreviewIntent(OperatorImpact.ALLOW)) as client:
            assert client.preview((request,)) == {"token": PreviewFailed(FailureReason.LOOKUP_REJECTED)}
    else:
        with _context(ResolutionIntent()) as client:
            assert client.resolve((request,)) == {"token": BackendFailed(FailureReason.LOOKUP_REJECTED)}
    assert _read_names(sdk) == []


@pytest.mark.parametrize("preview", [False, True])
def test_no_candidate_is_ordinary_absence(monkeypatch: pytest.MonkeyPatch, preview: bool) -> None:
    listing = _page(_item("disabled", created=_NOW - 100, enabled=False), _item("other", created=_NOW, tags={}))
    sdk = _SDK(monkeypatch, [listing])
    if preview:
        with _context(PreviewIntent(OperatorImpact.NONE)) as client:
            assert client.preview((_request({"tags": _TAGS}),)) == {"token": PreviewMissing()}
    else:
        with _context(ResolutionIntent()) as client:
            assert client.resolve((_request({"tags": _TAGS}),)) == {"token": BackendMissing()}
    assert _read_names(sdk) == []


def _with_fallback(monkeypatch: pytest.MonkeyPatch) -> tuple[list[SecretDecl], list[ActiveSource]]:
    monkeypatch.setenv("AGW_KEYVAULT_FALLBACK", "fallback-value")
    fallback = ActiveSource(
        source=SecretSourceDecl(name="env-var", backend=CapabilityBlock.of("env-var")),
        backend_class=EnvVarBackend,
        config=EnvVarSourceConfig(name="env-var"),
        readiness=Readiness.ready(),
    )
    secret = SecretDecl(
        name="token",
        description="test",
        backend_mappings={
            "work-kv": {"tags": {"agent": "build-bot", "sponsor": "jane-doe"}},
            "env-var": "AGW_KEYVAULT_FALLBACK",
        },
    )
    return [secret], [_source(), fallback]


def test_no_candidate_falls_through_to_the_next_source(monkeypatch: pytest.MonkeyPatch) -> None:
    _SDK(monkeypatch, [_page()])
    secrets, sources = _with_fallback(monkeypatch)
    batch = resolve_batch(secrets, sources, tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None)
    assert batch.complete_or_raise() == {"token": "fallback-value"}
    assert batch.outcomes[0].source == "env-var"


@pytest.mark.parametrize(
    ("status", "code"),
    [(403, "Forbidden"), (404, "SecretNotFound"), (404, "VaultNotFound"), (400, "BadParameter")],
)
def test_failed_listing_stops_lookup_and_never_reads_as_missing(
    monkeypatch: pytest.MonkeyPatch, status: int, code: str
) -> None:
    sdk = _SDK(monkeypatch, [(status, {}, {"error": {"code": code, "message": "sensitive-provider-text"}})])
    secrets, sources = _with_fallback(monkeypatch)
    batch = resolve_batch(secrets, sources, tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None)
    outcome = batch.outcomes[0]
    assert outcome.status is ResolutionStatus.FAILED
    assert outcome.reason is FailureReason.LOOKUP_REJECTED
    assert outcome.source == "work-kv"
    assert outcome.identifier == "tags agent=build-bot,sponsor=jane-doe"
    assert "sensitive-provider-text" not in repr(batch)
    assert _read_names(sdk) == []


def test_tie_failure_carries_no_value(monkeypatch: pytest.MonkeyPatch) -> None:
    listing = _page(_item("first", created=_NOW - 100), _item("second", created=_NOW - 100))
    _SDK(monkeypatch, [listing, _read("first")])
    secrets, sources = _with_fallback(monkeypatch)
    batch = resolve_batch(secrets, sources, tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None)
    assert batch.outcomes[0].reason is FailureReason.LOOKUP_REJECTED
    assert _SECRET_VALUE not in repr(batch)
    assert "fallback-value" not in repr(batch)


def test_tag_description_is_sorted_and_starts_no_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("provider constructed for a no-I/O description")

    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", forbidden)
    monkeypatch.setattr(azure.keyvault.secrets, "SecretClient", forbidden)
    mapping = _request({"tags": {"sponsor": "jane doe", "agent": "build-bot"}}).mapping
    described = AzureKeyVaultBackend.describe_lookup("token", mapping)
    assert described.identifier == "tags agent=build-bot,sponsor=jane doe"


def test_bare_string_still_names_the_secret() -> None:
    assert AzureKeyVaultMapping.model_validate("npm-token").root == AzureKeyVaultNameLookup(name="npm-token")
    assert AzureKeyVaultMapping.model_validate({"tags": _TAGS}).root == AzureKeyVaultTagLookup(tags=_TAGS)


@pytest.mark.parametrize(
    "mapping",
    [
        {"tags": _TAGS, "name": "npm-token"},
        {"tags": _TAGS, "version": "0123456789abcdef0123456789abcdef"},
        {"tags": {}},
        {"tags": None},
        {"tags": ["agent=build-bot"]},
        {"tags": {"agent": 1}},
        {"tags": {"agent": ""}},
        {"tags": {" ": "build-bot"}},
        {"tags": {"agent": "build-bot\x1b[2J"}},
        {"tags": {"agent‮": "build-bot"}},
        {"tags": {"agent": "x" * 513}},
        {"tags": {f"tag-{index}": "value" for index in range(16)}},
    ],
)
def test_invalid_tag_mappings_are_refused(mapping: object) -> None:
    with pytest.raises(ValidationError):
        AzureKeyVaultMapping.model_validate(mapping)
