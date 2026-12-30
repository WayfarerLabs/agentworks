"""The ``env`` applied-state slice: what each of an owner's scopes last applied, and its codec.

Every launch composes from this record, so it holds each entry as authored: a
plaintext entry's text, unrendered, and a secret's name. It never holds a
secret's value, a digest of one or the source that supplies it, so a rotated
secret reaches the next launch with nothing to apply.

A session's record is its last launch: its own table as a component, beside
the variables its ancestors won with, what their features emitted included.
Any other owner's record holds declarations alone: what its features emitted
is applied state already, in its feature setup record.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NamedTuple

from pydantic import TypeAdapter

from agentworks.applied_set import apply_remedy
from agentworks.db import AppliedStateKey, AppliedStateSlice, VersionedPayload
from agentworks.env.entry import EmittedValue, EnvEntry, EnvVarName, emitted_entry
from agentworks.errors import StateError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database
    from agentworks.db.instance_state import InstanceKind, JsonObject, JsonValue

type EnvScope = Literal["vm", "workspace", "admin", "agent", "session"]
"""A component's name and a position on the precedence ladder alike."""

LADDER: tuple[EnvScope, ...] = ("vm", "workspace", "admin", "agent", "session")
"""The scopes from the most general to the most specific, whose variables override the rest."""

_VERSION = 1
_FEATURE = "feature"
_COMPONENTS: dict[InstanceKind, frozenset[EnvScope]] = {
    "vm": frozenset({"vm", "admin"}),
    "agent": frozenset({"agent"}),
    "workspace": frozenset({"workspace"}),
    "session": frozenset({"session"}),
}
_ENV_VAR_NAME: TypeAdapter[str] = TypeAdapter(EnvVarName)


class UnsupportedEnvVersionError(StateError):
    """This release cannot interpret the stored ``env`` record."""


@dataclass(frozen=True)
class RecordedVar:
    """One applied variable: the resource kind and name that supplied it, and its entry.

    That is the declaring layer, with the entry as authored, or ``feature``
    and the name of the feature that emitted it.
    """

    declared_by: tuple[str, str]
    entry: EnvEntry

    @property
    def is_emitted(self) -> bool:
        """Whether a feature supplied it (:func:`emitted_var`), so that no declaration can be pending for it."""
        return self.declared_by[0] == _FEATURE


def emitted_var(feature: str, value: EmittedValue) -> RecordedVar:
    """What ``feature`` emitted, as a variable like any other (:func:`emitted_entry`)."""
    return RecordedVar((_FEATURE, feature), emitted_entry(value))


type Winners = Mapping[str, tuple[EnvScope, RecordedVar]]
"""Each variable a launch gets, with the scope that won it."""


@dataclass(frozen=True)
class EnvRecord:
    """An owner's whole ``env`` record.

    ``components`` holds exactly the owner's scopes, an empty table included,
    since a present record says what each applied.

    The rest is a session's alone. ``ancestors``, which is ``None`` for any
    other owner, holds what the scopes above it won. ``launch_only`` names
    the variables its own features set for that one launch: their values are
    kept nowhere, and no ancestor's entry of the same name reached the
    launch.
    """

    components: Mapping[EnvScope, Mapping[str, RecordedVar]]
    ancestors: Winners | None = None
    launch_only: frozenset[str] = frozenset()


class EnvReference(NamedTuple):
    """What two entries compare by: a digest of the text, or a secret's name."""

    kind: Literal["sha256", "secret"]
    value: str

    def data(self) -> JsonObject:
        """The reference as it is shown and as a setup declaration records it."""
        return {self.kind: self.value}


def env_reference(entry: EnvEntry) -> EnvReference:
    """Project an entry to its reference, which moves only when the declaration does."""
    if entry.secret is not None:
        return EnvReference("secret", entry.secret)
    return EnvReference("sha256", hashlib.sha256((entry.value or "").encode()).hexdigest())


def encode_env(kind: InstanceKind, record: EnvRecord) -> VersionedPayload:
    """Encode canonically, with every entry sorted by key and an empty component kept.

    Refuses a record without its owner kind's shape: stored, it would not
    decode, and its scopes could no longer compose.
    """
    is_session = kind == "session"
    if (
        set(record.components) != _COMPONENTS[kind]
        or (record.ancestors is not None) != is_session
        or (record.launch_only and not is_session)
        or any(var.is_emitted for entries in record.components.values() for var in entries.values())
    ):
        raise StateError("env record does not match its owner")
    payload: JsonObject = {
        "components": {
            scope: {"entries": [_encode_var(key, var) for key, var in sorted(entries.items())]}
            for scope, entries in sorted(record.components.items())
        }
    }
    if record.ancestors is not None:
        payload["ancestors"] = [
            {**_encode_var(key, var), "scope": scope} for key, (scope, var) in sorted(record.ancestors.items())
        ]
        payload["launch_only"] = [*sorted(record.launch_only)]
    return VersionedPayload(_VERSION, payload)


def decode_env(record: AppliedStateSlice) -> EnvRecord:
    """Validate a persisted record without echoing any of its values.

    Boundary: the record is persisted state a release wrote. Each entry is
    validated as a declaration's is, so whatever a declaration can hold reads
    back as the type composition takes.
    """
    if record.key is not AppliedStateKey.ENV:
        raise TypeError("an env record requires its matching owner slice")
    if record.payload.payload_version != _VERSION:
        raise UnsupportedEnvVersionError(
            f"the env record of {record.instance_kind} '{record.instance_name}' requires a different "
            "Agentworks version",
            entity_kind=record.instance_kind,
            entity_name=record.instance_name,
            hint="Use a release that understands this env record. The stored record was retained.",
        )
    try:
        return _decode_payload(record.instance_kind, record.payload.value)
    except (KeyError, TypeError, ValueError):
        raise _malformed(record.instance_kind, record.instance_name) from None


def _malformed(kind: InstanceKind, name: str) -> StateError:
    return StateError(
        f"the stored env record of {kind} '{name}' is malformed",
        entity_kind=kind,
        entity_name=name,
        hint=f"Run '{apply_remedy(kind, name)}' to record it again.",
    )


def read_env(db: Database, kind: InstanceKind, name: str) -> EnvRecord | None:
    """The owner's decoded ``env`` record, or ``None`` when it never applied one."""
    try:
        stored = db.instance_state.get_applied_slice(kind, name, AppliedStateKey.ENV)
    except StateError:
        raise _malformed(kind, name) from None
    return None if stored is None else decode_env(stored)


def write_env(db: Database, kind: InstanceKind, name: str, record: EnvRecord, *, operation: str) -> None:
    """Replace the owner's whole ``env`` record, keeping its other slices.

    The stored record is never read, so applying the scope replaces one that
    no longer decodes.
    """
    db.instance_state.replace_applied_slices(kind, name, operation, {AppliedStateKey.ENV: encode_env(kind, record)})


def canonicalize_env(record: AppliedStateSlice) -> VersionedPayload:
    """Validate a known record into its canonical form, and keep a future version's payload as it is."""
    if record.payload.payload_version != _VERSION:
        return record.payload
    return encode_env(record.instance_kind, decode_env(record))


def _encode_var(key: str, var: RecordedVar) -> JsonObject:
    kind, name = var.declared_by
    content: JsonObject = {"plaintext": var.entry.value} if var.entry.secret is None else {"secret": var.entry.secret}
    return {"key": key, "declared_by": {"kind": kind, "name": name}, "content": content}


def _decode_payload(owner_kind: InstanceKind, payload: JsonObject) -> EnvRecord:
    is_session = owner_kind == "session"
    if set(payload) != ({"components", "ancestors", "launch_only"} if is_session else {"components"}):
        raise ValueError
    stored = payload["components"]
    if not isinstance(stored, dict) or set(stored) != _COMPONENTS[owner_kind]:
        raise ValueError
    components = {scope: _decode_component(stored[scope]) for scope in _COMPONENTS[owner_kind]}
    if not is_session:
        return EnvRecord(components)
    ancestors = _decode_ancestors(payload["ancestors"])
    launch_only = _decode_names(payload["launch_only"])
    # Each name reached the launch from one place.
    if ancestors.keys() & components["session"].keys() or launch_only & (
        ancestors.keys() | components["session"].keys()
    ):
        raise ValueError
    return EnvRecord(components, ancestors, launch_only)


def _decode_component(value: JsonValue) -> dict[str, RecordedVar]:
    if not isinstance(value, dict) or set(value) != {"entries"} or not isinstance(value["entries"], list):
        raise ValueError
    entries: dict[str, RecordedVar] = {}
    for item in value["entries"]:
        if not isinstance(item, dict) or set(item) != {"key", "declared_by", "content"}:
            raise ValueError
        key, var = _decode_var(item)
        # A component holds declarations alone: composing one entry as emitted would have no owner to name.
        if key in entries or var.is_emitted:
            raise ValueError
        entries[key] = var
    return entries


def _decode_names(value: JsonValue) -> frozenset[str]:
    if not isinstance(value, list):
        raise ValueError
    names = frozenset(_ENV_VAR_NAME.validate_python(item) for item in value)
    if len(names) != len(value):
        raise ValueError
    return names


def _decode_ancestors(value: JsonValue) -> dict[str, tuple[EnvScope, RecordedVar]]:
    if not isinstance(value, list):
        raise ValueError
    ancestors: dict[str, tuple[EnvScope, RecordedVar]] = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != {"key", "scope", "declared_by", "content"}:
            raise ValueError
        key, var = _decode_var(item)
        scope = next((known for known in LADDER[:-1] if known == item["scope"]), None)
        if scope is None or key in ancestors:
            raise ValueError
        ancestors[key] = (scope, var)
    if {"admin", "agent"} <= {scope for scope, _ in ancestors.values()}:
        raise ValueError
    return ancestors


def _decode_var(item: JsonObject) -> tuple[str, RecordedVar]:
    declarer = item["declared_by"]
    if not isinstance(declarer, dict) or set(declarer) != {"kind", "name"}:
        raise ValueError
    key = _ENV_VAR_NAME.validate_python(item["key"])
    return key, RecordedVar((_text(declarer["kind"]), _text(declarer["name"])), _decode_content(item["content"]))


def _decode_content(value: JsonValue) -> EnvEntry:
    if not isinstance(value, dict) or len(value) != 1:
        raise ValueError
    match value:
        case {"plaintext": str(text)}:
            return EnvEntry.model_validate({"value": text})
        case {"secret": str(name)}:
            return EnvEntry.model_validate({"secret": name})
    raise ValueError


def _text(value: JsonValue) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError
    return value
