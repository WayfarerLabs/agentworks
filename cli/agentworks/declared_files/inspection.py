"""Whether a scope's declared files are current, for describe and for the pending-change warning.

Both read only the declarations and the ``files`` record: they resolve no
secret, capture no source and connect to nothing. Each entry projects to its
mode and content reference, so a rotated secret or a changed source behind an
unchanged reference is not a pending change.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Literal, NamedTuple

from agentworks.applied_inspection import NoRecord, compared, include_applied_record
from agentworks.applied_set import apply_remedy, compare
from agentworks.db import AppliedStateKey
from agentworks.declared_files.entry import SecretFileEntry, SourceFileEntry, TextFileEntry, declared_mode
from agentworks.declared_files.features import scope_files_table, unavailable_features
from agentworks.declared_files.record import (
    PlaintextContent,
    SecretContent,
    SourceContent,
    UnsupportedFilesVersionError,
    decode_files,
    read_files,
)
from agentworks.errors import AgentworksError, StateError
from agentworks.instance_description import (
    InstanceComparison,
    InstanceStateDescription,
    InstanceStateIssue,
    InstanceStateIssueCode,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.applied_set import ProvisionedScope, SetComparison
    from agentworks.db import Database, InstanceStateInspection
    from agentworks.declared_files.entry import FileEntry
    from agentworks.declared_files.features import DeclaresFiles, EffectiveFile
    from agentworks.declared_files.record import ComponentFiles, FilesRecord, RecordedFile
    from agentworks.machine_output import JsonObject, JsonValue
    from agentworks.resources.registry import Registry

type FilesOwnerKind = Literal["vm", "agent", "workspace"]

_KEY = AppliedStateKey.FILES.value
_COMPARISON_KEYS: dict[ProvisionedScope, str] = {
    "vm": "vm-files",
    "admin": "admin-files",
    "agent": _KEY,
    "workspace": _KEY,
}


class FileReference(NamedTuple):
    """What a declared or recorded entry is compared by: its mode and its content reference.

    ``reference`` is a ``plaintext`` entry's digest, a ``secret`` entry's
    secret name or a ``source`` entry's source.
    """

    mode: int
    kind: Literal["plaintext", "secret", "source"]
    reference: str

    def data(self) -> JsonObject:
        """The reference as describe shows it, with the mode in octal."""
        field = {"plaintext": "sha256", "secret": "secret", "source": "source"}[self.kind]
        return {"mode": f"{self.mode:04o}", "kind": self.kind, field: self.reference}


def declared_references(component: ProvisionedScope, files: Mapping[str, EffectiveFile]) -> dict[str, FileReference]:
    """Each declared key's reference, with the mode it declares or its scope gives it."""
    return {key: _declared_reference(component, file.entry) for key, file in files.items()}


def recorded_references(entries: ComponentFiles) -> dict[str, FileReference]:
    """Each recorded key's reference, with the mode it was written with."""
    return {key: _recorded_reference(entry) for key, entry in entries.items()}


def include_declared_files(
    state: InstanceStateDescription,
    inspection: InstanceStateInspection,
    *,
    registry: Registry | None,
    owner_kind: FilesOwnerKind,
    owner_name: str,
    declared: Mapping[ProvisionedScope, DeclaresFiles | None],
) -> InstanceStateDescription:
    """Add the ``files`` record as lifecycle evidence and one comparison per component.

    ``declared`` maps each of the owner's components to its current
    declaration, or ``None`` when that does not resolve. A component is
    ``match`` or ``drift`` against its record, and ``unverifiable`` when
    either side is unavailable. An unavailable declaration adds no issue of
    its own: its slot already reports why, as an unavailable spec, an
    unavailable registry or an unresolved declaration. A declaration that
    resolves but activates a feature that cannot say which files it keeps is
    unavailable too, and each such feature adds a ``feature-unavailable``
    issue, since nothing else reports it.
    """
    included = include_applied_record(
        state,
        inspection,
        AppliedStateKey.FILES,
        decode=decode_files,
        unsupported=UnsupportedFilesVersionError,
        listed=_record_data,
    )
    found, state = included
    # An owner with no record has applied no files.
    record: FilesRecord | NoRecord = {} if found is NoRecord.ABSENT else found
    remedy = apply_remedy(owner_kind, owner_name)

    issues = list(state.issues)

    def comparison(component: ProvisionedScope, declaration: DeclaresFiles | None) -> InstanceComparison:
        key = _COMPARISON_KEYS[component]
        files = _effective_files(registry, component, owner_name, declaration)
        if files is None and registry is not None and declaration is not None:
            issues.extend(
                InstanceStateIssue(InstanceStateIssueCode.FEATURE_UNAVAILABLE, slot=component, feature=name)
                for name in unavailable_features(registry, component, owner_name, declaration)
            )
        if files is None or isinstance(record, NoRecord):
            return InstanceComparison(key, "unverifiable")
        recorded = recorded_references(record.get(component, {}))
        return compared(key, declared_references(component, files), recorded, remedy=remedy)

    comparisons = [comparison(component, declaration) for component, declaration in declared.items()]
    return replace(state, comparisons=(*state.comparisons, *comparisons), issues=tuple(issues))


def pending_files(
    db: Database,
    registry: Registry,
    owner_kind: FilesOwnerKind,
    owner_name: str,
    declared: Mapping[ProvisionedScope, DeclaresFiles],
) -> dict[ProvisionedScope, SetComparison]:
    """Each declared component's comparison with the ``files`` record, or none when that does not decode.

    A component that activates a feature that cannot be bound is left out.
    """
    try:
        record = read_files(db, owner_kind, owner_name)
    except StateError:
        return {}
    return {
        component: compare(declared_references(component, files), recorded_references(record.get(component, {})))
        for component, declaration in declared.items()
        if (files := _effective_files(registry, component, owner_name, declaration)) is not None
    }


def _effective_files(
    registry: Registry | None, component: ProvisionedScope, owner_name: str, declaration: DeclaresFiles | None
) -> Mapping[str, EffectiveFile] | None:
    """The component's effective files, or ``None`` when they cannot be told.

    Setup refuses a feature that cannot be bound before it changes anything,
    so its files are still in place: they are unknown here, never removed.
    """
    if registry is None or declaration is None:
        return None
    try:
        return scope_files_table(registry, component, owner_name, declaration)
    except AgentworksError:
        return None


def _record_data(record: FilesRecord) -> JsonObject:
    """The record as describe lists it."""
    return {
        component: [_listed(path, entry) for path, entry in sorted(entries.items())]
        for component, entries in sorted(record.items())
    }


def _listed(path: str, entry: RecordedFile) -> JsonValue:
    """A recorded entry as describe lists it, with the template, instance or feature that declared it.

    A secret's ``last_selected_identifier`` is what the application that
    recorded it read, never a lookup made now, which preview reports as
    ``selected_identifier``.
    """
    declarer_kind, declarer_name = entry.declared_by
    listed: JsonObject = {
        "path": path,
        "kind": _recorded_reference(entry).kind,
        "mode": f"{entry.mode:04o}",
        "declared_by": {"kind": declarer_kind, "name": declarer_name},
    }
    if isinstance(entry.content, SecretContent) and entry.content.selected_identifier is not None:
        listed["last_selected_identifier"] = entry.content.selected_identifier
    return listed


def _declared_reference(component: ProvisionedScope, entry: FileEntry) -> FileReference:
    mode = declared_mode(component, entry)
    match entry.root:
        case TextFileEntry() as text:
            return FileReference(mode, "plaintext", text.sha256())
        case SecretFileEntry(secret=secret):
            return FileReference(mode, "secret", secret)
        case SourceFileEntry(source=source):
            return FileReference(mode, "source", source)


def _recorded_reference(entry: RecordedFile) -> FileReference:
    match entry.content:
        case PlaintextContent(sha256=sha256):
            return FileReference(entry.mode, "plaintext", sha256)
        case SecretContent(name=name):
            return FileReference(entry.mode, "secret", name)
        case SourceContent(source=source):
            return FileReference(entry.mode, "source", source)
