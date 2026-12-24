"""Resolve and preview 1Password lookups through the bounded ``op`` CLI."""

from __future__ import annotations

import os
import subprocess
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
)

from agentworks.capabilities.secret_backend.base import SecretBackend
from agentworks.capabilities.secret_backend.client import (
    BackendFailed,
    BackendMissing,
    BackendPreview,
    BackendResolution,
    BackendResolved,
    FailureReason,
    IndeterminateReason,
    InteractionBroker,
    LookupDescription,
    LookupDisposition,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    PreviewIndeterminate,
    PreviewIntent,
    PreviewMissing,
    ResolutionIntent,
    SecretClientIntent,
    SecretLookupRequest,
    SecretSourceClient,
    TtyInteractionAccess,
    safe_identity,
)
from agentworks.errors import ConfigError, StateError
from agentworks.programs import is_installed, resolve_program
from agentworks.schema import AgwModel, AgwRootModel, NonBlankStr, NonEmptyStr, ScalarShorthand, StructuralUnion
from agentworks.topics import TopicProse

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.resources.graph import Readiness


_OP_BINARY = "op"
_MONOTONIC = time.monotonic

_SIGNED_OUT_MARKERS = (
    "not currently signed in",
    "no account found",
    "session expired",
    "account is not signed in",
)
_NOT_FOUND_MARKERS = (
    "isn't an item",
    "isn't a field",
    "no such item",
    "no such field",
)
_CONNECTIVITY_MARKERS = (
    "connection refused",
    "network is unreachable",
    "temporary failure in name resolution",
    "dial tcp",
)


class AppAuthenticationImpact(StrEnum):
    """How app authentication counts for zero-impact preview."""

    OPERATOR_ACTION = "operator-action"
    NONE = "none"


def _parse_app_authentication_impact(value: object) -> object:
    """Convert an exact operator-authored string into the strict internal enum."""
    return AppAuthenticationImpact(value) if type(value) is str else value


@dataclass(frozen=True, slots=True, repr=False)
class _BoundedRead:
    value: str | None = None
    failure: FailureReason | None = None

    def __post_init__(self) -> None:
        if (self.value is None) == (self.failure is None):
            raise ValueError("onepassword read must carry exactly one outcome")

    def __repr__(self) -> str:
        return "_BoundedRead(value=<redacted>)"


def _bounded_read(args: list[str], *, timeout: float, encoding: str | None = None) -> _BoundedRead:
    """Run one bounded read and discard provider-native failure text.

    Output is decoded with ``encoding``, or the locale's when it is ``None``.
    """
    if timeout <= 0:
        return _BoundedRead(failure=FailureReason.DEADLINE_EXCEEDED)
    try:
        completed = subprocess.run(  # noqa: S603 - explicit argv, no shell
            [resolve_program(_OP_BINARY), *args],
            capture_output=True,
            text=True,
            encoding=encoding,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return _BoundedRead(failure=FailureReason.DEADLINE_EXCEEDED)
    except OSError:
        return _BoundedRead(failure=FailureReason.CONNECTIVITY)
    except UnicodeDecodeError:
        return _BoundedRead(failure=FailureReason.MALFORMED_VALUE)

    if completed.returncode == 0:
        if "\0" in completed.stdout:
            return _BoundedRead(failure=FailureReason.MALFORMED_VALUE)
        return _BoundedRead(value=completed.stdout)

    stderr = completed.stderr.lower()
    if any(marker in stderr for marker in _SIGNED_OUT_MARKERS):
        failure = FailureReason.AUTHENTICATION
    elif any(marker in stderr for marker in _NOT_FOUND_MARKERS):
        failure = FailureReason.LOOKUP_REJECTED
    elif any(marker in stderr for marker in _CONNECTIVITY_MARKERS):
        failure = FailureReason.CONNECTIVITY
    else:
        failure = FailureReason.EXTERNAL
    return _BoundedRead(failure=failure)


def _check_op_uri(uri: str) -> str:
    """Reject a locally malformed ``op://vault/item/field`` reference."""
    prefix = "op://"
    if not uri.startswith(prefix):
        raise ValueError("onepassword reference must start with 'op://'")
    path = uri[len(prefix) :].split("?", 1)[0]
    segments = path.split("/")
    if len(segments) < 3 or not all(segments[:3]):
        raise ValueError("onepassword reference requires non-empty vault, item, and field segments")
    return uri


OpUri = Annotated[NonEmptyStr, AfterValidator(_check_op_uri)]


def _check_displayable(value: str) -> str:
    """Refuse text that cannot be shown as part of a lookup identifier.

    Boundary: operator-authored mapping input. A tag lookup is displayed as
    its own fields, which the secret-backend contract accepts only as
    terminal-safe text, so it is checked against that same contract here
    rather than failing later at description time.
    """
    try:
        safe_identity(value)
    except ValueError:
        raise ValueError("must not contain control or format characters") from None
    return value


def _check_tag(value: str) -> str:
    """Refuse a tag ``op`` could read as something other than this one label.

    Boundary: operator-authored mapping input. ``op`` takes its tag filter as
    a comma-separated list. A label it split, unquoted, or trimmed would filter
    out the matching items, and an empty listing reads as ordinary absence.
    """
    if "," in value or '"' in value or value != value.strip():
        raise ValueError("a tag must not contain a comma or double quote, or start or end with whitespace")
    return value


def _check_field(value: str) -> str:
    """Hold a field to the rules for the end of an ``op://`` reference.

    Boundary: operator-authored mapping input.
    """
    try:
        _check_op_uri(f"op://vault/item/{value}")
    except ValueError:
        raise ValueError("field must be written as in an op:// reference: 'field' or 'section/field'") from None
    return value


DisplayableStr = Annotated[NonBlankStr, AfterValidator(_check_displayable)]
Tag = Annotated[DisplayableStr, AfterValidator(_check_tag)]
FieldPath = Annotated[DisplayableStr, AfterValidator(_check_field)]


class OnePasswordSourceConfig(AgwModel):
    """Shared config for one 1Password source."""

    name: Literal["onepassword"]
    account: NonEmptyStr | None = None
    """Optional 1Password account shorthand passed to ``op``."""
    timeout: float = Field(default=300.0, gt=0, allow_inf_nan=False)
    """Maximum seconds for the complete source turn."""
    app_authentication_impact: Annotated[
        AppAuthenticationImpact,
        BeforeValidator(_parse_app_authentication_impact),
    ] = AppAuthenticationImpact.OPERATOR_ACTION
    """Whether app authentication counts as operator action during preview."""


class OnePasswordReferenceLookup(AgwModel):
    """The 1Password field to read by its secret reference."""

    model_config = ConfigDict(title="reference")

    scalar_shorthand: ClassVar = ScalarShorthand(annotation=str, field="reference")

    reference: OpUri = Field(examples=["op://Engineering/npm/token"])
    """The ``op://vault/item/field`` reference; a bare string means this field."""


class OnePasswordTagLookup(AgwModel):
    """The 1Password item to select by its tags, and the field to read from it."""

    model_config = ConfigDict(title="tags")

    tags: Annotated[list[Tag], Field(min_length=1)] = Field(examples=[["agent-build-bot"]])
    """Tags an item must all carry, compared exactly. The most recently
    created item that matches is read."""
    field: FieldPath = Field(examples=["credential"])
    """The field to read, written as at the end of an ``op://`` reference; a
    field inside a section is ``section/field``."""
    vault: DisplayableStr | None = None
    """The name or ID of the vault to search; omitted means every vault the
    account can read. A service account with several vaults must set it."""


class OnePasswordMapping(
    AgwRootModel[
        Annotated[
            OnePasswordReferenceLookup | OnePasswordTagLookup,
            StructuralUnion(),
        ]
    ]
):
    """An ``op://`` reference, or a table selecting an item by its tags."""

    scalar_shorthand: ClassVar = OnePasswordReferenceLookup.scalar_shorthand
    """Treat a bare string as the reference."""


# 1Password's documented unique identifier: 26 letters and digits.
_ObjectId = Annotated[str, Field(pattern=r"^[A-Za-z0-9]{26}$")]


class _ListedVault(BaseModel):
    id: _ObjectId


class _ListedItem(BaseModel):
    """The parts of one ``op item list`` entry that selection depends on.

    Every one is required. The listing is already filtered by a tag, so an
    entry without tags is output this backend does not understand, not an
    item that fails to match.
    """

    id: _ObjectId
    vault: _ListedVault
    tags: list[str]
    created_at: AwareDatetime


_LISTING = TypeAdapter(list[_ListedItem])


def _select_tagged(listing: str, tags: list[str]) -> _ListedItem | BackendFailed | BackendMissing:
    """Choose the most recently created listed item carrying every tag.

    Boundary: provider output. ``op`` also lists items whose tag is nested
    under the one requested, so each candidate is matched exactly here. Two
    candidates created at the same newest time are refused rather than guessed
    between. Output that is not a well-formed listing proves nothing about
    absence.
    """
    try:
        listed = _LISTING.validate_json(listing)
    except ValidationError:
        return BackendFailed(FailureReason.EXTERNAL)
    candidates = [item for item in listed if set(tags) <= set(item.tags)]
    if not candidates:
        return BackendMissing()
    newest = max(item.created_at for item in candidates)
    selected = [item for item in candidates if item.created_at == newest]
    if len(selected) != 1:
        return BackendFailed(FailureReason.LOOKUP_REJECTED)
    return selected[0]


@dataclass(frozen=True, slots=True)
class _Lookup:
    """One lookup's result, and the item ID a tag lookup selected for it."""

    result: BackendFailed | BackendMissing | BackendResolved
    selected_id: str | None = None


def _known_unattended_authentication() -> bool:
    """Return whether ambient provider facts prove a non-app auth mode."""
    if os.environ.get("OP_SERVICE_ACCOUNT_TOKEN"):
        return True
    return bool(os.environ.get("OP_CONNECT_HOST") and os.environ.get("OP_CONNECT_TOKEN"))


class _OnePasswordClient:
    def __init__(
        self,
        *,
        config: OnePasswordSourceConfig,
        intent: SecretClientIntent,
    ) -> None:
        self._config = config
        self._intent = intent
        self._deadline = _MONOTONIC() + config.timeout

    def _remaining(self) -> float:
        return max(0.0, self._deadline - _MONOTONIC())

    def _read_reference(self, reference: str) -> BackendFailed | BackendResolved:
        args = ["read", "--no-newline"]
        if self._config.account is not None:
            args += ["--account", self._config.account]
        args.append(reference)
        read = _bounded_read(args, timeout=self._remaining())
        if read.value is not None:
            return BackendResolved(read.value)
        assert read.failure is not None
        return BackendFailed(read.failure)

    def _select_item(self, lookup: OnePasswordTagLookup) -> _ListedItem | BackendFailed | BackendMissing:
        # Several tags would list items carrying any of them, so one narrows
        # the listing best. Each value is joined to its flag so that it can
        # never be read as another. Archiving can be how an old credential is
        # retired, so an ambient OP_INCLUDE_ARCHIVE must not bring it back.
        args = ["item", "list", "--format=json", "--include-archive=false", f"--tags={lookup.tags[0]}"]
        if lookup.vault is not None:
            args.append(f"--vault={lookup.vault}")
        if self._config.account is not None:
            args.append(f"--account={self._config.account}")
        # ``op`` writes UTF-8 whatever the locale; a mis-decoded tag would
        # look like an absent one.
        listing = _bounded_read(args, timeout=self._remaining(), encoding="utf-8")
        if listing.value is None:
            assert listing.failure is not None
            return BackendFailed(listing.failure)
        return _select_tagged(listing.value, lookup.tags)

    def _look_up(self, request: SecretLookupRequest) -> _Lookup:
        mapping = request.mapping
        if not isinstance(mapping, OnePasswordMapping):
            return _Lookup(BackendFailed(FailureReason.INVALID_MAPPING))
        lookup = mapping.root
        if isinstance(lookup, OnePasswordReferenceLookup):
            return _Lookup(self._read_reference(lookup.reference))
        item = self._select_item(lookup)
        if not isinstance(item, _ListedItem):
            return _Lookup(item)
        return _Lookup(self._read_reference(f"op://{item.vault.id}/{item.id}/{lookup.field}"), item.id)

    def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
        if not isinstance(self._intent, PreviewIntent):
            raise StateError("resolution client cannot perform preview")
        if (
            self._intent.impact is OperatorImpact.NONE
            and self._config.app_authentication_impact is AppAuthenticationImpact.OPERATOR_ACTION
            and not _known_unattended_authentication()
        ):
            return {
                request.name: PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED) for request in requests
            }
        results: dict[str, BackendPreview] = {}
        for request in requests:
            lookup = self._look_up(request)
            if isinstance(lookup.result, BackendResolved):
                results[request.name] = PreviewAvailable(lookup.selected_id)
            elif isinstance(lookup.result, BackendMissing):
                results[request.name] = PreviewMissing()
            else:
                results[request.name] = PreviewFailed(lookup.result.reason)
        return results

    def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
        if not isinstance(self._intent, ResolutionIntent):
            raise StateError("preview client cannot perform resolution")
        return {request.name: self._look_up(request).result for request in requests}


class _OnePasswordContext(AbstractContextManager[SecretSourceClient]):
    def __init__(
        self,
        *,
        config: OnePasswordSourceConfig,
        intent: SecretClientIntent,
    ) -> None:
        self._config = config
        self._intent = intent

    def __enter__(self) -> SecretSourceClient:
        return _OnePasswordClient(
            config=self._config,
            intent=self._intent,
        )

    def __exit__(self, *args: object) -> None:
        return None


class OnePasswordBackend(SecretBackend):
    """Resolve secret values from 1Password via the ``op`` CLI."""

    contract_version: ClassVar[int] = 3
    config_model: ClassVar[type[AgwModel]] = OnePasswordSourceConfig
    mapping_model: ClassVar[type[AgwRootModel[Any]]] = OnePasswordMapping
    name: ClassVar[str] = "onepassword"
    description: ClassVar[str] = "resolves via the 1Password CLI, by op:// reference or item tags"
    prose: ClassVar[TopicProse | None] = TopicProse(
        title="1Password",
        overview="""
        Reads a secret through the `op` CLI. Each secret needs an explicit
        `backend_mappings.<source-name>` entry. A bare string is an
        `op://vault/item/field` reference. A table with `tags` and `field`, and
        optionally `vault`, instead reads that field from the most recently
        created item carrying every given tag; use it for a credential that is
        reissued as a new item at rotation. Tags match exactly, archived items
        are left out, and two matches created at the same time are refused as a
        rejected lookup. An available preview names the selected item's ID; `op
        item get` with that ID shows the item. Only a successful listing
        without a match is ordinary absence.

        1Password Connect does not support listing items, so a tag lookup needs
        another way to sign in. A service account that can read several vaults
        needs `vault` set. Account selection, timeout, and preview
        app-authentication impact belong to the source config.

        Actual resolution always attempts the bounded provider read. Global
        `--non-interactive` disables terminal input only and does not suppress app,
        biometric, browser, or device approval.
        """,
    )
    supports_tty_interaction: ClassVar[bool] = False

    @classmethod
    def backend_readiness(cls) -> Readiness:
        from agentworks.resources.graph import Readiness

        if not is_installed(_OP_BINARY):
            return Readiness.blocked("op CLI not installed")
        return Readiness.ready()

    @classmethod
    def describe_lookup(cls, secret_name: str, mapping: BaseModel | None) -> LookupDescription:
        if not isinstance(mapping, OnePasswordMapping):
            return LookupDescription(LookupDisposition.NOT_APPLICABLE, None)
        lookup = mapping.root
        if isinstance(lookup, OnePasswordReferenceLookup):
            return LookupDescription(LookupDisposition.CANDIDATE, lookup.reference)
        # A reference starts with op://, so this never reads as one.
        identifier = f"tags {','.join(lookup.tags)} field {lookup.field}"
        if lookup.vault is not None:
            identifier += f" vault {lookup.vault}"
        return LookupDescription(LookupDisposition.CANDIDATE, identifier)

    @classmethod
    def create_client(
        cls,
        *,
        config: AgwModel,
        intent: SecretClientIntent,
        tty_access: TtyInteractionAccess,
        interaction_broker: InteractionBroker | None,
    ) -> AbstractContextManager[SecretSourceClient]:
        if not isinstance(config, OnePasswordSourceConfig):
            raise ConfigError("onepassword received the wrong source config model")
        return _OnePasswordContext(config=config, intent=intent)
