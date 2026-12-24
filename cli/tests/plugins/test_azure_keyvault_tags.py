"""Key Vault tag lookups through the real Azure SDK, its paging, and the resolver."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import azure.identity
import azure.keyvault.secrets
import pytest
import requests
from azure.core.exceptions import ClientAuthenticationError
from pydantic import ValidationError

from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendResolved,
    FailureReason,
    IndeterminateReason,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    PreviewIndeterminate,
    PreviewIntent,
    PreviewMissing,
    ResolutionIntent,
)
from agentworks.plugins.azure import keyvault
from agentworks.plugins.azure.keyvault_config import (
    AzureKeyVaultMapping,
)
from agentworks.secrets.outcomes import ResolutionStatus
from tests._azure_scripted_transport import _Answer, _ScriptedAdapter
from tests.plugins._keyvault_sdk_support import (
    _CHALLENGE,
    _SDK,
    _VAULT,
    _Adapter,
    _context,
    _Credential,
    _forbidden,
    _request,
    _resolve_with_fallback,
)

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
    assert result == {"token": BackendResolved(_SECRET_VALUE, "newest")}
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
        assert client.resolve((_request({"tags": _TAGS}),)) == {"token": BackendResolved(_SECRET_VALUE, "current")}
    assert _read_names(sdk) == ["current"]


def test_a_name_lookup_names_no_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    _SDK(monkeypatch, [_read("npm-token")])
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request("npm-token"),)) == {"token": BackendResolved(_SECRET_VALUE)}


def test_certificate_backed_secrets_are_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    certificate = _item(
        "agent--build-bot--jane-doe--20261211", created=_NOW - 100, exp=_NOW + 86400, nbf=_NOW - 100, managed=True
    )
    certificate["contentType"] = "application/x-pem-file"
    certificate["kid"] = f"{_VAULT}/keys/agent--build-bot--jane-doe--20261211"
    sdk = _SDK(monkeypatch, [_page(certificate), _read("agent--build-bot--jane-doe--20261211")])
    with _context(PreviewIntent(OperatorImpact.NONE)) as client:
        result = client.preview((_request({"tags": {"agent": "build-bot"}}),))
    assert result == {"token": PreviewAvailable("agent--build-bot--jane-doe--20261211")}
    assert _read_names(sdk) == ["agent--build-bot--jane-doe--20261211"]


@pytest.mark.parametrize("name", ["evil\u202ename", "bad.name", "escape%1bname"])
def test_selected_name_outside_the_key_vault_grammar_is_never_read_or_shown(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    sdk = _SDK(monkeypatch, [_page(_item(name, created=_NOW - 100)), _read(name)])
    with _context(PreviewIntent(OperatorImpact.NONE)) as client:
        result = client.preview((_request({"tags": _TAGS}),))
    assert result == {"token": PreviewFailed(FailureReason.EXTERNAL)}
    assert _read_names(sdk) == []


def test_candidates_on_later_pages_are_considered(monkeypatch: pytest.MonkeyPatch) -> None:
    first = _page(_item("older", created=_NOW - 300), next_link=f"{_VAULT}/secrets?$skiptoken=page-2")
    second = _page(_item("newest", created=_NOW - 100))
    sdk = _SDK(monkeypatch, [first, second, _read("newest")])
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request({"tags": _TAGS}),)) == {"token": BackendResolved(_SECRET_VALUE, "newest")}
    assert _read_names(sdk) == ["newest"]


def test_validity_window_includes_its_start_and_excludes_its_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keyvault, "_UTC_NOW", lambda: datetime.fromtimestamp(_NOW, UTC))
    listing = _page(
        _item("at-not-before", created=_NOW - 300, nbf=_NOW),
        _item("at-expiry", created=_NOW - 100, exp=_NOW),
    )
    sdk = _SDK(monkeypatch, [listing, _read("at-not-before")])
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request({"tags": _TAGS}),)) == {
            "token": BackendResolved(_SECRET_VALUE, "at-not-before")
        }
    assert _read_names(sdk) == ["at-not-before"]


@pytest.mark.parametrize("created", [_NOW - 100, None], ids=["dated", "undated"])
def test_candidates_created_together_are_refused_without_reading(
    monkeypatch: pytest.MonkeyPatch, created: int | None
) -> None:
    older = _item("older", created=None if created is None else _NOW - 300)
    listing = _page(older, _item("first", created=created), _item("second", created=created))
    sdk = _SDK(monkeypatch, [listing, _read("first")])
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request({"tags": _TAGS}),)) == {"token": BackendFailed(FailureReason.LOOKUP_REJECTED)}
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


def _not_found(code: str) -> _Answer:
    return (404, {}, {"error": {"code": code, "message": "sensitive-provider-text"}})


@pytest.mark.parametrize(
    ("answers", "reads"),
    [
        ([_forbidden("SecretDisabled")], []),
        ([(400, {}, {"error": {"code": "BadParameter", "message": "sensitive-provider-text"}})], []),
        ([_not_found("VaultNotFound")], []),
        ([_not_found("SecretNotFound")], []),
        ([_page(_item("deleted-since", created=_NOW - 100)), _not_found("SecretNotFound")], ["deleted-since"]),
    ],
    ids=["listing-refused", "listing-rejected", "listing-vault-not-found", "listing-not-found", "read-not-found"],
)
def test_provider_rejection_stops_lookup_and_never_reads_as_missing(
    monkeypatch: pytest.MonkeyPatch, answers: list[_Answer], reads: list[str]
) -> None:
    sdk = _SDK(monkeypatch, answers)
    batch = _resolve_with_fallback(monkeypatch, {"tags": {"agent": "build-bot", "sponsor": "jane-doe"}})
    outcome = batch.outcomes[0]
    assert outcome.status is ResolutionStatus.FAILED
    assert outcome.reason is FailureReason.LOOKUP_REJECTED
    assert outcome.source == "work-kv"
    assert outcome.identifier == "tags agent=build-bot,sponsor=jane-doe"
    assert "sensitive-provider-text" not in repr(batch)
    assert _read_names(sdk) == reads


@pytest.mark.parametrize("refused", ["listing", "read"])
def test_missing_permission_has_its_own_reason_and_stops_the_chain(
    monkeypatch: pytest.MonkeyPatch, refused: str
) -> None:
    listing = [_page(_item("first", created=_NOW - 100))] if refused == "read" else []
    sdk = _SDK(monkeypatch, [*listing, _forbidden("ForbiddenByRbac")])
    batch = _resolve_with_fallback(monkeypatch, {"tags": _TAGS})
    assert batch.outcomes[0].status is ResolutionStatus.FAILED
    assert batch.outcomes[0].reason is FailureReason.PERMISSION_DENIED
    assert batch.outcomes[0].source == "work-kv"
    assert "sensitive-provider-text" not in repr(batch)
    assert _read_names(sdk) == (["first"] if refused == "read" else [])


def test_failure_on_a_later_listing_page_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    first = _page(_item("older", created=_NOW - 300), next_link=f"{_VAULT}/secrets?$skiptoken=page-2")
    sdk = _SDK(monkeypatch, [first, requests.ConnectionError("sensitive-network-detail")])
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request({"tags": _TAGS}),)) == {"token": BackendFailed(FailureReason.CONNECTIVITY)}
    assert _read_names(sdk) == []


class _ChallengingAdapter(_Adapter):
    """Challenge every unauthenticated request; answer only authenticated ones from the script.

    The SDK caches a vault's challenge for the whole process, so whether a
    new client sends its first request with or without a token depends on
    which tests ran before. Answering by request state keeps the script
    independent of that cache.
    """

    def _answer(self, request: requests.PreparedRequest) -> requests.Response:
        if not request.headers.get("Authorization"):
            return _ScriptedAdapter([(401, _CHALLENGE, {})])._answer(request)
        return super()._answer(request)


def _ambient_rejected_browser_accepted(
    monkeypatch: pytest.MonkeyPatch, answers: list[_Answer]
) -> tuple[_SDK, list[str]]:
    """Fail the ambient chain and accept the browser credential, recording construction order."""
    sdk = _SDK(monkeypatch, answers)
    sdk.adapter = _ChallengingAdapter(answers)
    constructed: list[str] = []

    def ambient(**kwargs: object) -> _Credential:
        constructed.append("ambient")
        return _Credential(ClientAuthenticationError("sensitive-auth-detail"))

    def browser(**kwargs: object) -> _Credential:
        constructed.append("browser")
        return _Credential()

    monkeypatch.setattr(keyvault, "ambient_credential", ambient)
    monkeypatch.setattr(azure.identity, "InteractiveBrowserCredential", browser)
    return sdk, constructed


def test_listing_authentication_failure_reaches_the_browser_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    sdk, constructed = _ambient_rejected_browser_accepted(
        monkeypatch, [_page(_item("newest", created=_NOW - 100)), _read("newest")]
    )
    with _context(ResolutionIntent()) as client:
        assert client.resolve((_request({"tags": _TAGS}),)) == {"token": BackendResolved(_SECRET_VALUE, "newest")}
    assert constructed == ["ambient", "browser"]
    assert _read_names(sdk) == ["newest"]


def test_zero_impact_listing_authentication_failure_starts_no_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    sdk, constructed = _ambient_rejected_browser_accepted(
        monkeypatch, [_page(_item("newest", created=_NOW - 100)), _read("newest")]
    )
    with _context(PreviewIntent(OperatorImpact.NONE)) as client:
        result = client.preview((_request({"tags": _TAGS}),))
    assert result == {"token": PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)}
    assert constructed == ["ambient"]
    assert _read_names(sdk) == []


@pytest.mark.parametrize(
    "mapping",
    [
        {"tags": _TAGS, "name": "npm-token"},
        {"tags": _TAGS, "version": "0123456789abcdef0123456789abcdef"},
        {"tags": {}},
        {"tags": {"agent": ""}},
        {"tags": {" ": "build-bot"}},
        {"tags": {"agent": "build-bot\x1b[2J"}},
        {"tags": {"agent\u202e": "build-bot"}},
        {"tags": {"agent": "x" * 513}},
        {"tags": {f"tag-{index}": "value" for index in range(16)}},
    ],
)
def test_invalid_tag_mappings_are_refused(mapping: object) -> None:
    with pytest.raises(ValidationError):
        AzureKeyVaultMapping.model_validate(mapping)
