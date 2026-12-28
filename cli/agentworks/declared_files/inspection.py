"""Whether a scope's declared files are current: the describe comparison and the pending-change warning.

Both read only the declarations and the ``files`` record: they resolve no
secret, capture no source and connect to nothing. Each entry projects to its
mode and content reference, so a rotated secret or a changed source behind an
unchanged reference is not a pending change.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Literal, NamedTuple

from agentworks.applied_set import compare, warn_pending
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
    ComparisonDifference,
    InstanceComparison,
    InstanceStateDescription,
    InstanceStateIssue,
    InstanceStateIssueCode,
    LifecycleEvidence,
    UnconsumedRecord,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database, InstanceStateInspection, WorkspaceRow
    from agentworks.declared_files.entry import FileEntry
    from agentworks.declared_files.features import DeclaresFiles, EffectiveFile
    from agentworks.declared_files.record import ComponentFiles, FilesComponent, FilesRecord, RecordedFile
    from agentworks.machine_output import JsonObject, JsonValue
    from agentworks.resources import Registry

type FilesOwnerKind = Literal["vm", "agent", "workspace"]

_KEY = AppliedStateKey.FILES.value
_COMPARISON_KEYS: dict[FilesComponent, str] = {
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


def declared_references(component: FilesComponent, files: Mapping[str, EffectiveFile]) -> dict[str, FileReference]:
    """Each declared key's reference, with the mode it declares or its scope gives it."""
    return {key: _declared_reference(component, file.entry) for key, file in files.items()}


def recorded_references(entries: ComponentFiles) -> dict[str, FileReference]:
    """Each recorded key's reference, with the mode it was written with."""
    return {key: _recorded_reference(entry) for key, entry in entries.items()}


def files_remedy(owner_kind: FilesOwnerKind, owner_name: str) -> str:
    """The command that applies an owner's declared files."""
    match owner_kind:
        case "vm":
            return f"agw vm reinit {owner_name}"
        case "agent":
            return f"agw agent reinit {owner_name}"
        case "workspace":
            return f"agw workspace repair {owner_name}"


def include_declared_files(
    state: InstanceStateDescription,
    inspection: InstanceStateInspection,
    *,
    registry: Registry | None,
    owner_kind: FilesOwnerKind,
    owner_name: str,
    declared: Mapping[FilesComponent, DeclaresFiles | None],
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
    record, state = _inspected_record(state, inspection)
    issues = list(state.issues)
    comparisons: list[InstanceComparison] = []
    remedy = files_remedy(owner_kind, owner_name)
    for component, declaration in declared.items():
        key = _COMPARISON_KEYS[component]
        files = _effective_files(registry, component, owner_name, declaration)
        if files is None and registry is not None and declaration is not None:
            issues.extend(
                InstanceStateIssue(InstanceStateIssueCode.FEATURE_UNAVAILABLE, slot=component, feature=name)
                for name in unavailable_features(registry, component, owner_name, declaration)
            )
        if files is None or record is None:
            comparisons.append(InstanceComparison(key, "unverifiable"))
            continue
        wanted = declared_references(component, files)
        recorded = recorded_references(record.get(component, {}))
        changes = compare(wanted, recorded)
        differences = tuple(
            ComparisonDifference(
                path,
                _reference_data(recorded.get(path)),
                _reference_data(wanted.get(path)),
            )
            for path in sorted((*changes.added, *changes.changed, *changes.removed))
        )
        comparisons.append(
            InstanceComparison(key, "match", ())
            if changes.current
            else InstanceComparison(key, "drift", differences, remedy=remedy)
        )
    return replace(state, comparisons=(*state.comparisons, *comparisons), issues=tuple(issues))


def warn_if_pending(
    db: Database,
    registry: Registry,
    owner_kind: FilesOwnerKind,
    owner_name: str,
    declared: Mapping[FilesComponent, DeclaresFiles | None],
) -> None:
    """Warn once per request for each composed component whose declared files differ from its record.

    A component whose declaration does not resolve or activates a feature that
    cannot be bound, or an owner whose record does not decode, is left to
    describe, which reports it as unverifiable.
    """
    try:
        record = read_files(db, owner_kind, owner_name)
    except StateError:
        return
    for component, declaration in declared.items():
        files = _effective_files(registry, component, owner_name, declaration)
        if files is None:
            continue
        warn_pending(
            _KEY,
            owner_kind,
            owner_name,
            component,
            compare(declared_references(component, files), recorded_references(record.get(component, {}))),
            remedy=files_remedy(owner_kind, owner_name),
        )


def warn_if_workspace_pending(db: Database, registry: Registry, workspace: WorkspaceRow) -> None:
    """:func:`warn_if_pending` for a composed workspace, whose declared files come from strict selection."""
    warn_if_pending(
        db,
        registry,
        "workspace",
        workspace.name,
        {"workspace": _strict_workspace_declaration(db, registry, workspace)},
    )


def _effective_files(
    registry: Registry | None, component: FilesComponent, owner_name: str, declaration: DeclaresFiles | None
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


def _strict_workspace_declaration(db: Database, registry: Registry, workspace: WorkspaceRow) -> DeclaresFiles | None:
    """A workspace's declaration by strict selection, or ``None`` when its binding does not resolve.

    Strict selection resolves the selected template with the stored overlay and
    never falls back to the overlay alone, which would leave the template's
    files undeclared and so show them as removals.
    """
    from agentworks.workspaces.templates import resolve_strict_template_with_provenance

    try:
        return resolve_strict_template_with_provenance(db, registry, workspace.name, workspace.template).value
    except AgentworksError:
        return None


def _inspected_record(
    state: InstanceStateDescription, inspection: InstanceStateInspection
) -> tuple[FilesRecord | None, InstanceStateDescription]:
    """The decoded record, empty when none is stored, or ``None`` with the evidence of why it is unavailable."""
    selected = next(
        (item.record for item in inspection.applied_slices if item.record.key is AppliedStateKey.FILES),
        None,
    )
    if selected is None:
        damaged = any(
            item.metadata.record_type == "applied-state" and item.metadata.record_key == _KEY
            for item in inspection.malformed_records
        )
        if damaged:
            # The metadata projection already reports the damaged record's issue.
            return None, _with_evidence(state, LifecycleEvidence(_KEY, "unavailable"))
        return {}, state
    try:
        record = decode_files(selected)
    except UnsupportedFilesVersionError:
        return None, replace(
            _with_evidence(state, LifecycleEvidence(_KEY, "unavailable")),
            unconsumed_records=(
                *state.unconsumed_records,
                UnconsumedRecord("applied-state", _KEY, selected.payload.payload_version, selected.recorded_at),
            ),
            issues=(
                *state.issues,
                InstanceStateIssue(InstanceStateIssueCode.APPLIED_RECORD_UNSUPPORTED, record_key=_KEY),
            ),
        )
    except StateError:
        return None, replace(
            _with_evidence(state, LifecycleEvidence(_KEY, "unavailable")),
            issues=(
                *state.issues,
                InstanceStateIssue(InstanceStateIssueCode.APPLIED_RECORD_MALFORMED, record_key=_KEY),
            ),
        )
    value: JsonObject = {
        component: [_listed(path, entry) for path, entry in sorted(entries.items())]
        for component, entries in sorted(record.items())
    }
    evidence = LifecycleEvidence(_KEY, "recorded", selected.recorded_at, selected.operation, value)
    return record, _with_evidence(state, evidence)


def _with_evidence(state: InstanceStateDescription, evidence: LifecycleEvidence) -> InstanceStateDescription:
    return replace(state, lifecycle_evidence=(*state.lifecycle_evidence, evidence))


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


def _reference_data(reference: FileReference | None) -> JsonValue:
    return None if reference is None else reference.data()


def _declared_reference(component: FilesComponent, entry: FileEntry) -> FileReference:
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
