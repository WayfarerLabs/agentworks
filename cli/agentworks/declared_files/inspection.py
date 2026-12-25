"""Whether a scope's declared files are current: the describe comparison and the pending-change warning.

Both read only the declarations and the ``files`` record: they resolve no
secret, capture no source and connect to nothing. Each entry projects to its
mode and content reference, so a rotated secret or a changed source behind an
unchanged reference is not a pending change.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Literal, NamedTuple

from agentworks.applied_set import apply_remedy, compare, warn_pending
from agentworks.db import AppliedStateKey
from agentworks.declared_files.entry import SecretFileEntry, SourceFileEntry, TextFileEntry, declared_mode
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
    from collections.abc import Callable, Mapping

    from agentworks.db import AgentRow, Database, InstanceStateInspection, VMRow, WorkspaceRow
    from agentworks.declared_files.entry import FileEntry
    from agentworks.declared_files.prepare import DeclaresFiles
    from agentworks.declared_files.record import ComponentFiles, FilesComponent, FilesRecord, RecordedFile
    from agentworks.machine_output import JsonObject, JsonValue
    from agentworks.resources import Registry

type FilesOwnerKind = Literal["vm", "agent", "workspace"]
type DeclaredFiles = Mapping[str, FileEntry]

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


def declared_references(component: FilesComponent, files: DeclaredFiles) -> dict[str, FileReference]:
    """Each declared key's reference, with the mode it declares or its scope gives it."""
    return {key: _declared_reference(component, entry) for key, entry in files.items()}


def recorded_references(entries: ComponentFiles) -> dict[str, FileReference]:
    """Each recorded key's reference, with the mode it was written with."""
    return {key: _recorded_reference(entry) for key, entry in entries.items()}


def include_declared_files(
    state: InstanceStateDescription,
    inspection: InstanceStateInspection,
    *,
    owner_kind: FilesOwnerKind,
    owner_name: str,
    declared: Mapping[FilesComponent, DeclaredFiles | None],
) -> InstanceStateDescription:
    """Add the ``files`` record as lifecycle evidence and one comparison per component.

    ``declared`` maps each of the owner's components to its current declared
    table, or ``None`` when the declaration does not resolve. A component is
    ``match`` or ``drift`` against its record, and ``unverifiable`` when either
    side is unavailable. An unavailable declaration adds no issue of its own:
    its slot already reports why, as an unavailable spec, an unavailable
    registry or an unresolved declaration.
    """
    record, state = _inspected_record(state, inspection)
    comparisons: list[InstanceComparison] = []
    remedy = apply_remedy(owner_kind, owner_name)
    for component, files in declared.items():
        key = _COMPARISON_KEYS[component]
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
    return replace(state, comparisons=(*state.comparisons, *comparisons))


def warn_if_pending(
    db: Database,
    owner_kind: FilesOwnerKind,
    owner_name: str,
    declared: Mapping[FilesComponent, DeclaredFiles | None],
) -> None:
    """Warn once per request for each composed component whose declared files differ from its record.

    A component whose declaration does not resolve, or an owner whose record
    does not decode, is left to describe, which reports it as unverifiable.
    """
    try:
        record = read_files(db, owner_kind, owner_name)
    except StateError:
        return
    for component, files in declared.items():
        if files is None:
            continue
        warn_pending(
            _KEY,
            owner_kind,
            owner_name,
            component,
            compare(declared_references(component, files), recorded_references(record.get(component, {}))),
            remedy=apply_remedy(owner_kind, owner_name),
        )


def warn_if_composed_pending(
    db: Database,
    registry: Registry,
    vm: VMRow,
    *,
    workspace: WorkspaceRow | None = None,
    agent: AgentRow | None = None,
    admin: bool = False,
) -> None:
    """:func:`warn_if_pending` for each scope a command composes, whose current declarations it resolves."""
    from agentworks.agents.templates import resolve_live_template as resolve_agent
    from agentworks.vms.admin_templates import resolve_live_template as resolve_admin
    from agentworks.vms.templates import resolve_live_template as resolve_vm

    def declared(resolve: Callable[[], DeclaresFiles]) -> DeclaredFiles | None:
        try:
            return resolve().files
        except AgentworksError:
            return None

    components: dict[FilesComponent, DeclaredFiles | None] = {
        "vm": declared(lambda: resolve_vm(db, registry, vm.name, vm.template))
    }
    if admin:
        components["admin"] = declared(lambda: resolve_admin(db, registry, vm.name, vm.admin_template))
    warn_if_pending(db, "vm", vm.name, components)
    if workspace is not None:
        warn_if_workspace_pending(db, registry, workspace)
    if agent is not None:
        files = declared(lambda: resolve_agent(db, registry, agent.name, agent.template))
        warn_if_pending(db, "agent", agent.name, {"agent": files})


def warn_if_workspace_pending(db: Database, registry: Registry, workspace: WorkspaceRow) -> None:
    """:func:`warn_if_pending` for a composed workspace, whose declared files come from strict selection."""
    warn_if_pending(db, "workspace", workspace.name, {"workspace": _strict_workspace_files(db, registry, workspace)})


def _strict_workspace_files(db: Database, registry: Registry, workspace: WorkspaceRow) -> DeclaredFiles | None:
    """A workspace's declared files by strict selection, or ``None`` when its binding does not resolve.

    Strict selection resolves the selected template with the stored overlay and
    never falls back to the overlay alone, which would leave the template's
    files undeclared and so show them as removals.
    """
    from agentworks.workspaces.templates import resolve_strict_template_with_provenance

    try:
        return resolve_strict_template_with_provenance(db, registry, workspace.name, workspace.template).value.files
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
    """A recorded entry as describe lists it.

    A secret's ``last_selected_identifier`` is what the application that
    recorded it read, never a lookup made now, which preview reports as
    ``selected_identifier``.
    """
    listed: JsonObject = {"path": path, "kind": _recorded_reference(entry).kind, "mode": f"{entry.mode:04o}"}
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
