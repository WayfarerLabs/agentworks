"""The ``files`` applied-state slice: each component's recorded entries, and their codec.

A record holds references, never content: a ``text`` or ``source`` entry's
digest of the bytes written, and a secret's name and the identity of the file
the step wrote, adopted or healed, which is no fingerprint of its value. A
secret whose backend named the provider item its lookup selected keeps that
name too, as what the last application read.

Version 2 added that name. A version-1 record still decodes, with no name on
any secret, and becomes version 2 when its owner's files are next recorded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from agentworks.capabilities.secret_backend.client import safe_identity
from agentworks.db import AppliedStateKey, AppliedStateSlice, VersionedPayload
from agentworks.declared_files.paths import has_key_form
from agentworks.errors import StateError
from agentworks.execution.files import FileIdentity

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database
    from agentworks.db.instance_state import InstanceKind, JsonObject, JsonValue

type FilesComponent = Literal["vm", "admin", "agent", "workspace"]

_VERSION = 2
_KNOWN_VERSIONS = frozenset({1, _VERSION})
_COMPONENTS: dict[str, frozenset[FilesComponent]] = {
    "vm": frozenset({"vm", "admin"}),
    "agent": frozenset({"agent"}),
    "workspace": frozenset({"workspace"}),
}
_SHA256 = re.compile(r"[0-9a-f]{64}")
_MAX_MODE = 0o7777


class UnsupportedFilesVersionError(StateError):
    """This release cannot interpret the stored ``files`` record."""


@dataclass(frozen=True)
class PlaintextContent:
    """A ``text`` entry, by the digest of the bytes written."""

    sha256: str


@dataclass(frozen=True)
class SecretContent:
    """A ``secret`` entry, by its secret's name and the identity of the file it is held in.

    ``selected_identifier`` names the provider item the last application read
    the value from. ``None`` means none was recorded: the backend named none,
    or an earlier version wrote the record.
    """

    name: str
    identity: FileIdentity
    selected_identifier: str | None = None


@dataclass(frozen=True)
class SourceContent:
    """A ``source`` entry, by its reference and the digest of the bytes written."""

    source: str
    sha256: str


type RecordedContent = PlaintextContent | SecretContent | SourceContent


@dataclass(frozen=True)
class RecordedFile:
    """One recorded entry: the mode it was written with, its declaring layer and its content reference."""

    mode: int
    declared_by: tuple[str, str]
    content: RecordedContent


type ComponentFiles = dict[str, RecordedFile]
"""A component's recorded entries by key: absolute for ``vm``, relative to the scope's root otherwise."""

type FilesRecord = dict[FilesComponent, ComponentFiles]
"""An owner's ``files`` record. An absent component is the empty mapping."""


def encode_files(record: Mapping[FilesComponent, Mapping[str, RecordedFile]]) -> VersionedPayload:
    """Encode canonically: components and entries sorted, and an empty component left out."""
    components: dict[str, JsonValue] = {
        component: {"entries": [_encode_entry(key, entry) for key, entry in sorted(entries.items())]}
        for component, entries in sorted(record.items())
        if entries
    }
    return VersionedPayload(_VERSION, {"components": components})


def decode_files(record: AppliedStateSlice) -> FilesRecord:
    """Validate a persisted record without echoing any of its values.

    Boundary: the record is persisted state a release wrote. Each key keeps
    its scope's form, but not the reserved lists, so a key a later release
    reserves still decodes and meets that list where the key lands.
    """
    if record.key is not AppliedStateKey.FILES or record.instance_kind not in _COMPONENTS:
        raise TypeError("a files record requires its matching owner slice")
    if record.payload.payload_version not in _KNOWN_VERSIONS:
        raise UnsupportedFilesVersionError(
            "the files record requires a different Agentworks version",
            hint="Use a release that understands this files record. The stored record and its files were retained.",
        )
    try:
        payload = record.payload.value
        components = payload["components"]
        if set(payload) != {"components"} or not isinstance(components, dict):
            raise ValueError
        result: FilesRecord = {}
        for component, value in components.items():
            if component not in _COMPONENTS[record.instance_kind]:
                raise ValueError
            result[component] = _decode_component(component, value)
        if record.payload.payload_version == 1 and any(
            isinstance(entry.content, SecretContent) and entry.content.selected_identifier is not None
            for entries in result.values()
            for entry in entries.values()
        ):
            raise ValueError  # version 1 has no selected identifier
        return result
    except (KeyError, TypeError, ValueError, RecursionError):
        raise StateError(
            "stored files record is malformed",
            hint=(
                "Back up the state database before repairing it, or restore a known-good backup; "
                "the declared files on the VM were left in place."
            ),
        ) from None


def read_files(db: Database, kind: InstanceKind, name: str) -> FilesRecord:
    """The owner's decoded ``files`` record, or an empty one when none is stored."""
    for record in db.instance_state.get_applied_slices(kind, name):
        if record.key is AppliedStateKey.FILES:
            return decode_files(record)
    return {}


def write_files(
    db: Database,
    kind: InstanceKind,
    name: str,
    component: FilesComponent,
    entries: Mapping[str, RecordedFile],
    *,
    operation: str,
) -> None:
    """Replace one component's entries in the owner's record, keeping its other component and other slices."""
    record = read_files(db, kind, name)
    record[component] = dict(entries)
    db.instance_state.replace_applied_slices(kind, name, operation, {AppliedStateKey.FILES: encode_files(record)})


def canonicalize_files(record: AppliedStateSlice) -> VersionedPayload:
    """Validate a known record into its canonical form, and keep a future version's payload as it is."""
    if record.payload.payload_version not in _KNOWN_VERSIONS:
        return record.payload
    return encode_files(decode_files(record))


def _encode_entry(key: str, entry: RecordedFile) -> JsonValue:
    content: JsonObject
    match entry.content:
        case PlaintextContent(sha256=sha256):
            content = {"kind": "plaintext", "sha256": sha256}
        case SecretContent(name=secret, identity=identity, selected_identifier=selected):
            content = {"kind": "secret", "name": secret, "identity": list(identity.as_list())}
            if selected is not None:
                content["selected_identifier"] = selected
        case SourceContent(source=source, sha256=sha256):
            content = {"kind": "source", "source": source, "sha256": sha256}
    kind, declarer = entry.declared_by
    return {"key": key, "mode": entry.mode, "declared_by": {"kind": kind, "name": declarer}, "content": content}


def _decode_component(component: FilesComponent, value: object) -> ComponentFiles:
    if not isinstance(value, dict) or set(value) != {"entries"} or not isinstance(value["entries"], list):
        raise ValueError
    entries: ComponentFiles = {}
    for item in value["entries"]:
        if not isinstance(item, dict) or set(item) != {"key", "mode", "declared_by", "content"}:
            raise ValueError
        key = item["key"]
        if not isinstance(key, str) or not has_key_form(key, absolute=component == "vm") or key in entries:
            raise ValueError
        mode = item["mode"]
        if type(mode) is not int or not 0 <= mode <= _MAX_MODE:
            raise ValueError
        entries[key] = RecordedFile(
            mode, _decode_declarer(item["declared_by"]), _decode_content(component, item["content"])
        )
    return entries


def _decode_declarer(value: object) -> tuple[str, str]:
    if not isinstance(value, dict) or set(value) != {"kind", "name"}:
        raise ValueError
    return _text(value["kind"]), _text(value["name"])


def _decode_content(component: FilesComponent, value: object) -> RecordedContent:
    if not isinstance(value, dict):
        raise ValueError
    match value.get("kind"):
        case "plaintext" if set(value) == {"kind", "sha256"}:
            return PlaintextContent(_sha256(value["sha256"]))
        case "secret" if (
            set(value) - {"selected_identifier"} == {"kind", "name", "identity"} and component != "workspace"
        ):
            selected = safe_identity(value["selected_identifier"]) if "selected_identifier" in value else None
            return SecretContent(_text(value["name"]), _identity(value["identity"]), selected)
        case "source" if set(value) == {"kind", "source", "sha256"}:
            return SourceContent(_text(value["source"]), _sha256(value["sha256"]))
    raise ValueError


def _text(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError
    return value


def _sha256(value: object) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError
    return value


def _identity(value: object) -> FileIdentity:
    if not isinstance(value, list) or len(value) != 3 or any(type(part) is not int or part < 0 for part in value):
        raise ValueError
    return FileIdentity(value[0], value[1], value[2])
