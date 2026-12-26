"""1Password tag lookups at the ``op`` subprocess boundary, and through the resolver."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any, cast

import pytest
from pydantic import ValidationError

import agentworks.plugins.onepassword.backend as onepassword_backend
from agentworks.capabilities.secret_backend import (
    BackendFailed,
    BackendMissing,
    BackendPreview,
    BackendResolution,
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
    SecretLookupRequest,
    TtyInteractionAccess,
)
from agentworks.plugins.onepassword.backend import OnePasswordBackend, OnePasswordMapping, OnePasswordSourceConfig

if TYPE_CHECKING:
    from pathlib import Path

_VAULT_ID = "uteieiwkhgv6hau7xkorejyvru"
_OLDER = "4l3udxihvvuhszh2kxyjbblxl4"
_NEWEST = "g52gfotnw7nhnkgq477si2hmmi"
_OTHER = "5ni6bw735myujqe4elwbzuf2ee"
_TAGS = ["agent-build-bot", "sponsor-jane"]
_MAPPING = {"tags": _TAGS, "field": "credential", "vault": "Private"}
_SECRET_VALUE = "synthetic-credential-value"
_PROVIDER_TEXT = "sensitive-provider-text"

_Answer = tuple[int, str | bytes, str] | Exception


@pytest.fixture(autouse=True)
def op_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An installed ``op``, never started: every test scripts ``subprocess.run``."""
    program = tmp_path / ("op.exe" if sys.platform == "win32" else "op")
    program.write_text("")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    for variable in ("OP_SERVICE_ACCOUNT_TOKEN", "OP_CONNECT_HOST", "OP_CONNECT_TOKEN"):
        monkeypatch.delenv(variable, raising=False)


class _Op:
    """Answer ``op`` calls from a script, recording each argv and its keywords."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *answers: _Answer) -> None:
        self._answers = iter(answers)
        self.calls: list[list[str]] = []
        self.timeouts: list[float] = []
        monkeypatch.setattr(subprocess, "run", self._run)

    def _run(self, args: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert kwargs.get("shell", False) is False
        self.calls.append(args[1:])
        self.timeouts.append(cast("float", kwargs["timeout"]))
        answer = next(self._answers)
        if isinstance(answer, Exception):
            raise answer
        returncode, stdout, stderr = answer
        written = stdout.encode() if isinstance(stdout, str) else stdout
        return subprocess.CompletedProcess(args, returncode, stdout=written, stderr=stderr.encode())

    @property
    def references(self) -> list[str]:
        """The references read, in order."""
        return [call[-1] for call in self.calls if call[0] == "read"]


def _item(item_id: str, created: str, tags: list[str] | None = None, **changes: object) -> dict[str, Any]:
    """One ``op item list`` entry; ``changes`` replaces keys, and ``None`` drops one."""
    entry: dict[str, Any] = {
        "id": item_id,
        "title": "Build; bot = \x1b[31mcredential",
        "tags": _TAGS if tags is None else tags,
        "version": 1,
        "vault": {"id": _VAULT_ID, "name": "Private"},
        "category": "API_CREDENTIAL",
        "created_at": created,
        "updated_at": "2026-12-01T00:00:00Z",
        **changes,
    }
    return {key: value for key, value in entry.items() if value is not None}


def _listing(*items: object) -> _Answer:
    return (0, json.dumps(items), "")


_READ: _Answer = (0, _SECRET_VALUE, "")


def _requests(mapping: object, *names: str) -> tuple[SecretLookupRequest, ...]:
    return tuple(SecretLookupRequest(name, OnePasswordMapping.model_validate(mapping)) for name in names)


def _resolve(mapping: object = _MAPPING, account: str | None = None) -> BackendResolution:
    with OnePasswordBackend.create_client(
        config=OnePasswordSourceConfig(name="onepassword", account=account),
        intent=ResolutionIntent(),
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    ) as client:
        return client.resolve(_requests(mapping, "token"))["token"]


def _preview(mapping: object = _MAPPING, impact: OperatorImpact = OperatorImpact.ALLOW) -> BackendPreview:
    with OnePasswordBackend.create_client(
        config=OnePasswordSourceConfig(name="onepassword"),
        intent=PreviewIntent(impact),
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    ) as client:
        return client.preview(_requests(mapping, "token"))["token"]


@pytest.mark.parametrize("field", ["credential", "api access/token"], ids=["top-level", "in-a-section"])
def test_reads_the_field_of_the_newest_item_carrying_every_tag(monkeypatch: pytest.MonkeyPatch, field: str) -> None:
    op = _Op(
        monkeypatch,
        _listing(
            _item(_OLDER, "2026-11-01T00:00:00Z"),
            _item(_NEWEST, "2026-12-01T00:00:00Z", [*_TAGS, "extra"]),
            _item(_OTHER, "2026-12-02T00:00:00Z", [_TAGS[0]]),
            _item(_OTHER, "2026-12-03T00:00:00Z", [f"{_TAGS[0]}/nested", _TAGS[1]]),
            _item(_OTHER, "2026-12-04T00:00:00Z", [_TAGS[0].upper(), _TAGS[1]]),
        ),
        _READ,
    )
    assert _resolve({**_MAPPING, "field": field}) == BackendResolved(_SECRET_VALUE, _NEWEST)
    assert op.references == [f"op://{_VAULT_ID}/{_NEWEST}/{field}"]


def test_creation_times_compare_as_instants(monkeypatch: pytest.MonkeyPatch) -> None:
    op = _Op(
        monkeypatch,
        _listing(_item(_OLDER, "2026-12-01T05:00:00+09:00"), _item(_NEWEST, "2026-12-01T00:00:00Z")),
        _READ,
    )
    assert _resolve() == BackendResolved(_SECRET_VALUE, _NEWEST)
    assert op.references == [f"op://{_VAULT_ID}/{_NEWEST}/credential"]


def test_operator_text_is_never_a_separate_listing_argument(monkeypatch: pytest.MonkeyPatch) -> None:
    op = _Op(monkeypatch, _listing())
    mapping = {"tags": ["--debug", "$(id)"], "field": "credential", "vault": "--favorite"}
    assert _resolve(mapping, account="--long") == BackendMissing()
    [listing] = op.calls
    assert listing == [
        "item",
        "list",
        "--format=json",
        "--cache=false",
        "--include-archive=false",
        "--tags=--debug",
        "--vault=--favorite",
        "--account=--long",
    ]


def test_same_newest_creation_time_is_refused_without_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    op = _Op(
        monkeypatch,
        _listing(
            _item(_OLDER, "2026-11-01T00:00:00Z"),
            _item(_NEWEST, "2026-12-01T00:00:00Z"),
            _item(_OTHER, "2026-12-01T00:00:00Z"),
        ),
    )
    assert _resolve() == BackendFailed(FailureReason.LOOKUP_REJECTED)
    assert op.references == []


@pytest.mark.parametrize("items", [[], [_item(_OTHER, "2026-12-01T00:00:00Z", [_TAGS[0]])]], ids=["empty", "partial"])
def test_no_candidate_in_a_successful_listing_is_ordinary_absence(
    monkeypatch: pytest.MonkeyPatch, items: list[dict[str, Any]]
) -> None:
    op = _Op(monkeypatch, _listing(*items), _listing(*items))
    assert _resolve() == BackendMissing()
    assert _preview() == PreviewMissing()
    assert op.references == []


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ((1, "[]", f"{_PROVIDER_TEXT} not currently signed in"), FailureReason.AUTHENTICATION),
        ((1, "[]", f"{_PROVIDER_TEXT} no such item"), FailureReason.LOOKUP_REJECTED),
        ((1, "[]", _PROVIDER_TEXT), FailureReason.EXTERNAL),
        (subprocess.TimeoutExpired("op", 1, output=_PROVIDER_TEXT), FailureReason.DEADLINE_EXCEEDED),
        (OSError(_PROVIDER_TEXT), FailureReason.CONNECTIVITY),
        ((0, b"[\xff]", ""), FailureReason.MALFORMED_VALUE),
    ],
    ids=["signed-out", "not-found", "unknown", "timeout", "oserror", "undecodable"],
)
def test_a_failed_listing_is_never_absence(
    monkeypatch: pytest.MonkeyPatch, answer: _Answer, reason: FailureReason
) -> None:
    op = _Op(monkeypatch, answer, answer)
    assert _resolve() == BackendFailed(reason)
    assert _preview() == PreviewFailed(reason)
    assert op.references == []


@pytest.mark.parametrize(
    "stdout",
    [
        _PROVIDER_TEXT,
        json.dumps({"items": []}),
        json.dumps([_item(_NEWEST, "2026-12-01T00:00:00Z", tags=None, created_at=None)]),
        json.dumps([_item(_NEWEST, _PROVIDER_TEXT)]),
        json.dumps([_item(_NEWEST, "2026-12-01T00:00:00")]),
        json.dumps([{key: v for key, v in _item(_NEWEST, "2026-12-01T00:00:00Z").items() if key != "tags"}]),
        json.dumps([_item(_NEWEST, "2026-12-01T00:00:00Z", vault={"name": "Private"})]),
        json.dumps([_item(_NEWEST, "2026-12-01T00:00:00Z", vault={"id": "../Other", "name": "Private"})]),
        json.dumps([_item("../../Other/item; x=\x1b[2J", "2026-12-01T00:00:00Z")]),
    ],
    ids=[
        "not-json",
        "not-a-list",
        "undated",
        "bad-date",
        "no-timezone",
        "untagged",
        "no-vault-id",
        "bad-vault-id",
        "bad-item-id",
    ],
)
def test_malformed_listing_is_a_failure_and_leaks_nothing(monkeypatch: pytest.MonkeyPatch, stdout: str) -> None:
    op = _Op(monkeypatch, (0, stdout, ""), (0, stdout, ""))
    assert _resolve() == BackendFailed(FailureReason.EXTERNAL)
    assert _preview() == PreviewFailed(FailureReason.EXTERNAL)
    assert op.references == []


def test_a_selected_item_that_cannot_be_read_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    listing = _listing(_item(_OLDER, "2026-11-01T00:00:00Z"), _item(_NEWEST, "2026-12-01T00:00:00Z"))
    gone: _Answer = (1, "", f"{_PROVIDER_TEXT} isn't an item")
    op = _Op(monkeypatch, listing, gone, listing, gone)
    assert _resolve() == BackendFailed(FailureReason.LOOKUP_REJECTED)
    assert _preview() == PreviewFailed(FailureReason.LOOKUP_REJECTED)
    assert op.references == [f"op://{_VAULT_ID}/{_NEWEST}/credential"] * 2


def test_definitive_preview_names_the_selected_item(monkeypatch: pytest.MonkeyPatch) -> None:
    _Op(monkeypatch, _listing(_item(_NEWEST, "2026-12-01T00:00:00Z")), _READ)
    assert _preview() == PreviewAvailable(_NEWEST)


def test_zero_impact_preview_lists_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    op = _Op(monkeypatch)
    assert _preview(impact=OperatorImpact.NONE) == PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)
    assert op.calls == []


def test_listing_and_read_share_the_source_turn_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter((100.0, 101.0, 103.0, 106.0, 111.0))
    monkeypatch.setattr(onepassword_backend, "_MONOTONIC", lambda: next(clock))
    listing = _listing(_item(_NEWEST, "2026-12-01T00:00:00Z"))
    op = _Op(monkeypatch, listing, _READ, listing)
    with OnePasswordBackend.create_client(
        config=OnePasswordSourceConfig(name="onepassword", timeout=10.0),
        intent=ResolutionIntent(),
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    ) as client:
        results = client.resolve(_requests(_MAPPING, "first", "second"))
    assert results == {
        "first": BackendResolved(_SECRET_VALUE, _NEWEST),
        "second": BackendFailed(FailureReason.DEADLINE_EXCEEDED),
    }
    assert op.timeouts == [9.0, 7.0, 4.0]


def test_static_lookup_shows_the_whole_selector() -> None:
    def identifier(mapping: object) -> str:
        shown = OnePasswordBackend.describe_lookup("token", OnePasswordMapping.model_validate(mapping)).identifier
        assert shown is not None
        return shown

    shown = identifier(_MAPPING)
    assert all(text in shown for text in (*_TAGS, "credential", "Private"))


@pytest.mark.parametrize(
    "changes",
    [
        {"tags": []},
        {"tags": "agent-build-bot"},
        {"tags": [""]},
        {"tags": ["one,two"]},
        {"tags": ['"quoted"']},
        {"tags": [" padded"]},
        {"tags": ["bad\x1b[2J"]},
        {"field": None},
        {"field": ""},
        {"field": "/credential"},
        {"field": "?attribute=otp"},
        {"field": "bad\u202e"},
        {"vault": " "},
        {"vault": "bad\n"},
        {"reference": "op://Work/item/password"},
        {"account": "work.example.com"},
    ],
)
def test_invalid_tag_mappings_are_refused(changes: dict[str, object]) -> None:
    mapping = {key: value for key, value in {**_MAPPING, **changes}.items() if value is not None}
    with pytest.raises(ValidationError):
        OnePasswordMapping.model_validate(mapping)
