"""Preparing a component's declared files before its lock: the plan and its captured sources.

A command builds one :class:`FilesPlan` per component from the resolved
template and its provenance, then, before it locks, registers the plan's
secrets on its resolver and captures its sources with :func:`prepare_files`
(:func:`capture_files` for a batch, which carries the bytes to its workers).
After the operation's one resolve pass, :meth:`PreparedFiles.contents` gives
each key's bytes. The operation's log redacts every value that pass resolved.
Nothing here connects to a VM.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from agentworks.declared_files.entry import SecretFileEntry, SourceFileEntry, TextFileEntry, declared_mode
from agentworks.declared_files.features import scope_files_table
from agentworks.errors import ConfigError
from agentworks.package_sources import PackageCapture
from agentworks.path_predicates import conflicts
from agentworks.sources import SourceRefError
from agentworks.value_provenance import longest_prefix_value

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database, WorkspaceRow
    from agentworks.declared_files.features import DeclaresFiles
    from agentworks.declared_files.record import FilesComponent
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry
    from agentworks.secrets.resolver import Resolver

type FileContent = TextFileEntry | SecretFileEntry | SourceFileEntry


@dataclass(frozen=True)
class CapturedSource:
    """The one file a ``source`` selects, as captured: its bytes and whether it was executable there."""

    data: bytes
    executable: bool


type CapturedSources = Mapping[str, CapturedSource]
"""Each captured source, by its source reference."""

FILE_LABELS: dict[FilesComponent, str] = {
    "vm": "VM file",
    "admin": "admin file",
    "agent": "agent file",
    "workspace": "workspace file",
}
"""How a message names one of a component's files, which also names its scope."""


@dataclass(frozen=True)
class PlannedFile:
    """One declared file as its component writes it: its mode, its declaring layer and its content.

    ``mode`` is the entry's declared mode or else its scope's
    (:func:`declared_mode`). ``content`` is the declaration itself, so a
    ``text`` entry carries its literal text and a ``secret`` or ``source``
    entry only its reference, and its ``mode`` says whether one was declared.
    """

    mode: int
    declared_by: tuple[str, str]
    content: FileContent


@dataclass(frozen=True)
class FilesPlan:
    """A component's declared files, by key, as the files step will apply them."""

    component: FilesComponent
    files: Mapping[str, PlannedFile]

    @property
    def sources(self) -> tuple[str, ...]:
        """Each distinct source the plan declares, in key order."""
        return tuple(
            dict.fromkeys(
                planned.content.source
                for planned in self.files.values()
                if isinstance(planned.content, SourceFileEntry)
            )
        )

    @property
    def secret_names(self) -> tuple[str, ...]:
        """Each distinct secret the plan's files hold, in key order."""
        return tuple(
            dict.fromkeys(
                planned.content.secret
                for planned in self.files.values()
                if isinstance(planned.content, SecretFileEntry)
            )
        )

    def register_secrets(self, resolver: Resolver) -> None:
        """Join the plan's secrets to the operation's one resolve pass, by name."""
        for name in self.secret_names:
            resolver.register_name(name)


@dataclass(frozen=True)
class PreparedFiles:
    """A component's plan with its sources captured: all its files step needs but the resolved secrets.

    A command prepares it before its lock and hands it to the step, which
    takes each key's bytes from :meth:`contents` once the operation's one
    resolve pass has run. ``captured`` holds each of the plan's sources,
    whose executable bit sets no mode. ``selected_identifiers`` holds what
    that pass read each secret from, by secret name
    (``Resolver.selected_identifiers``), which a command adds with
    :meth:`with_selected_identifiers` when it hands the files to setup. It is
    ``None`` until then, and the step refuses a plan that holds a secret while
    it is.
    """

    plan: FilesPlan
    captured: CapturedSources
    selected_identifiers: Mapping[str, str] | None = None

    def with_selected_identifiers(self, selected_identifiers: Mapping[str, str]) -> PreparedFiles:
        """These files once their secrets have resolved, with what each was read from."""
        return replace(self, selected_identifiers=selected_identifiers)

    def contents(self, values: Mapping[str, str]) -> dict[str, bytes]:
        """Each key's bytes: a ``text`` entry's own text and a secret's value as UTF-8, and a source's bytes verbatim.

        ``values`` are the operation's resolved secrets, which hold every name
        the plan registered. A value read from bytes that are not valid UTF-8
        gives those same bytes (``surrogateescape``), and resolution has
        already refused any value that cannot be encoded this way.
        """
        result: dict[str, bytes] = {}
        for key, planned in self.plan.files.items():
            match planned.content:
                case TextFileEntry(text=text):
                    result[key] = text.encode()
                case SecretFileEntry(secret=name):
                    result[key] = values[name].encode("utf-8", "surrogateescape")
                case SourceFileEntry(source=source):
                    result[key] = self.captured[source].data
        return result


def files_plan(
    registry: Registry, component: FilesComponent, owner_name: str, resolution: LayeredResolution[DeclaresFiles]
) -> FilesPlan:
    """Plan ``component``'s effective files (:func:`scope_files_table`) from its resolved template and provenance.

    An authored key's declaring layer is the last layer that contributed it,
    and a feature's is the feature. Refuses what the table refuses, and a
    table holding a key and another beneath it, such as a template's ``tool``
    and an instance's ``tool/settings``, since one path cannot be both a file
    and a directory: a ``ConfigError`` naming both keys
    and the layers that declared them, raised before anything is resolved,
    prompted for, captured or requested.
    """
    files = {
        key: PlannedFile(
            declared_mode(component, file.entry),
            _declarer(resolution, key) if file.feature is None else ("feature", file.feature),
            file.entry.root,
        )
        for key, file in scope_files_table(registry, component, owner_name, resolution.value).items()
    }
    keys = sorted(files)
    for index, key in enumerate(keys):
        beneath = next((other for other in keys[index + 1 :] if conflicts(key, other)), None)
        if beneath is not None:
            label = FILE_LABELS[component]
            raise ConfigError(
                f"{label} {key!r}, declared by {_layer(files[key])}, and {label} {beneath!r}, declared by "
                f"{_layer(files[beneath])}, nest: one path cannot be both a file and a directory",
                hint=_nesting_hint(files[key], files[beneath]),
            )
    return FilesPlan(component, files)


def workspace_files_plan(db: Database, registry: Registry, workspace: WorkspaceRow) -> FilesPlan:
    """A persisted workspace's plan, by strict selection: its selected template with its stored overlay.

    A binding that does not resolve, as when its template is gone, raises
    rather than falling back to the overlay alone, which would leave the
    template's files undeclared and so removed.
    """
    from agentworks.workspaces.templates import resolve_strict_template_with_provenance

    return files_plan(
        registry,
        "workspace",
        workspace.name,
        resolve_strict_template_with_provenance(db, registry, workspace.name, workspace.template),
    )


def prepare_files(plan: FilesPlan) -> PreparedFiles:
    """``plan`` with each of its sources captured once (:func:`capture_files`)."""
    return PreparedFiles(plan, capture_files(plan))


def capture_files(*plans: FilesPlan) -> dict[str, CapturedSource]:
    """Capture each distinct source the plans declare once, on the workstation, as artifact sources are.

    ``plans`` are one component's: a batch passes every plan it will apply,
    so a source several declare is captured once. A source must select one
    file. A failure is a ``SourceRefError`` naming the source and the keys
    that declare it.
    """
    sources = dict.fromkeys(source for plan in plans for source in plan.sources)
    if not sources:
        return {}
    captured: dict[str, CapturedSource] = {}
    with PackageCapture() as operation:
        for source in sources:
            try:
                package = operation.capture(source)
                if package.is_directory or len(package.members) != 1:
                    raise SourceRefError("a file's source must select one file")
            except SourceRefError as error:
                raise SourceRefError(f"{_declaring(plans, source)} from {source!r}: {error}") from None
            member = package.members[0]
            captured[source] = CapturedSource(member.data, member.executable)
    return captured


def _declaring(plans: tuple[FilesPlan, ...], source: str) -> str:
    """The files that declare ``source``, by their component's label and each key once."""
    keys = dict.fromkeys(
        key
        for plan in plans
        for key, planned in plan.files.items()
        if isinstance(planned.content, SourceFileEntry) and planned.content.source == source
    )
    return f"{FILE_LABELS[plans[0].component]} {', '.join(repr(key) for key in keys)}"


def _declarer(resolution: LayeredResolution[DeclaresFiles], key: str) -> tuple[str, str]:
    sources = longest_prefix_value(resolution.provenance, ("files", key))
    if not sources:
        raise AssertionError("a resolved template records the provenance of each of its fields")
    return sources[-1].resource_kind, sources[-1].name


def _nesting_hint(*nesting: PlannedFile) -> str:
    """The remedy for two files that nest, whose key the operator can change only where they authored it."""
    features = [name for kind, name in (planned.declared_by for planned in nesting) if kind == "feature"]
    match features:
        case []:
            return "Remove or rename one of the two keys."
        case [feature]:
            return f"Remove or rename the key you declared, or remove the activation of feature '{feature}'."
        case _:
            return f"Remove the activation of {' or '.join(repr(name) for name in dict.fromkeys(features))}."


def _layer(planned: PlannedFile) -> str:
    kind, name = planned.declared_by
    return f"{kind} {name!r}"
