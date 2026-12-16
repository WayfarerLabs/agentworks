"""Preparing a component's declared files before its lock: the plan, its captured sources, its redactions.

A command builds one :class:`FilesPlan` per component from the resolved
template and its provenance, then, before it locks, registers the plan's
secrets on its resolver and captures its sources with :func:`prepare_files`
(:func:`capture_files` for a batch, which carries the bytes to its workers).
After the operation's one resolve pass, :meth:`PreparedFiles.contents` gives
each key's bytes and :meth:`PreparedFiles.redactions` the values its operation
log redacts. Nothing here connects to a VM.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from agentworks.declared_files.entry import SecretFileEntry, SourceFileEntry, TextFileEntry, declared_mode
from agentworks.errors import ConfigError
from agentworks.package_sources import PackageCapture
from agentworks.path_predicates import conflicts
from agentworks.sources import SourceRefError
from agentworks.value_provenance import longest_prefix_value

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database, WorkspaceRow
    from agentworks.declared_files.entry import FileEntry
    from agentworks.declared_files.record import FilesComponent
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry
    from agentworks.secrets.resolver import Resolver

type FileContent = TextFileEntry | SecretFileEntry | SourceFileEntry

type CapturedSources = Mapping[str, bytes]
"""Each captured source's bytes, by its source reference."""

FILE_LABELS: dict[FilesComponent, str] = {
    "vm": "VM file",
    "admin": "admin file",
    "agent": "agent file",
    "workspace": "workspace file",
}
"""How a message names one of a component's files, which also names its scope."""


class DeclaresFiles(Protocol):
    """A resolved declaration with a ``files`` table: a VM, admin, agent or workspace template."""

    @property
    def files(self) -> Mapping[str, FileEntry]: ...


@dataclass(frozen=True)
class PlannedFile:
    """One declared file as its component writes it: its fixed mode, its declaring layer and its content.

    ``content`` is the declaration itself, so a ``text`` entry carries its
    literal text and a ``secret`` or ``source`` entry only its reference.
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

    def contents(self, captured: CapturedSources, values: Mapping[str, str]) -> dict[str, bytes]:
        """Each key's bytes: a ``text`` entry's own text and a secret's value as UTF-8, and a source's bytes verbatim.

        ``captured`` is :func:`capture_files`' result for this plan and
        ``values`` the operation's resolved secrets, which hold every name the
        plan registered.
        """
        result: dict[str, bytes] = {}
        for key, planned in self.files.items():
            match planned.content:
                case TextFileEntry(text=text):
                    result[key] = text.encode()
                case SecretFileEntry(secret=name):
                    result[key] = values[name].encode()
                case SourceFileEntry(source=source):
                    result[key] = captured[source]
        return result

    def redactions(self, values: Mapping[str, str]) -> tuple[str, ...]:
        """The values of the plan's secrets, which every operation log the files step writes into redacts."""
        return tuple(dict.fromkeys(values[name] for name in self.secret_names))


@dataclass(frozen=True)
class PreparedFiles:
    """A component's plan with its sources captured: all its files step needs but the resolved secrets.

    A command prepares it before its lock and hands it to the step, which
    takes each key's bytes from :meth:`contents` once the operation's one
    resolve pass has run.
    """

    plan: FilesPlan
    captured: CapturedSources

    def contents(self, values: Mapping[str, str]) -> dict[str, bytes]:
        """Each key's bytes, given the operation's resolved secrets (:meth:`FilesPlan.contents`)."""
        return self.plan.contents(self.captured, values)

    def redactions(self, values: Mapping[str, str]) -> tuple[str, ...]:
        """The values of the plan's secrets (:meth:`FilesPlan.redactions`)."""
        return self.plan.redactions(values)


def files_plan(component: FilesComponent, resolution: LayeredResolution[DeclaresFiles]) -> FilesPlan:
    """Plan ``component``'s declared files from its resolved template and that resolution's provenance.

    Each key's declaring layer is the last layer that contributed it. Refuses
    a merged table holding a key and another beneath it, such as a
    template's ``tool`` and an instance's ``tool/settings``, since one path
    cannot be both a file and a directory: a ``ConfigError`` naming both keys
    and the layers that declared them, raised before anything is resolved,
    prompted for, captured or requested.
    """
    files = {
        key: PlannedFile(declared_mode(component, entry), _declarer(resolution, key), entry.root)
        for key, entry in resolution.value.files.items()
    }
    keys = sorted(files)
    for index, key in enumerate(keys):
        beneath = next((other for other in keys[index + 1 :] if conflicts(key, (other,))), None)
        if beneath is not None:
            label = FILE_LABELS[component]
            raise ConfigError(
                f"{label} {key!r}, declared by {_layer(files[key])}, and {label} {beneath!r}, declared by "
                f"{_layer(files[beneath])}, nest: one path cannot be both a file and a directory",
                hint="Remove or rename one of the two keys.",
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
        "workspace", resolve_strict_template_with_provenance(db, registry, workspace.name, workspace.template)
    )


def prepare_files(plan: FilesPlan) -> PreparedFiles:
    """``plan`` with each of its sources captured once (:func:`capture_files`)."""
    return PreparedFiles(plan, capture_files(plan))


def capture_files(plan: FilesPlan) -> dict[str, bytes]:
    """Capture each of the plan's sources once, on the workstation, as artifact sources are.

    A source must select one file. A failure is a ``SourceRefError`` naming
    the source and the keys that declare it.
    """
    if not plan.sources:
        return {}
    captured: dict[str, bytes] = {}
    with PackageCapture() as operation:
        for source in plan.sources:
            try:
                package = operation.capture(source)
                if package.is_directory or len(package.members) != 1:
                    raise SourceRefError("a file's source must select one file")
            except SourceRefError as error:
                keys = ", ".join(
                    repr(key)
                    for key, planned in plan.files.items()
                    if isinstance(planned.content, SourceFileEntry) and planned.content.source == source
                )
                raise SourceRefError(f"{FILE_LABELS[plan.component]} {keys} from {source!r}: {error}") from None
            captured[source] = package.members[0].data
    return captured


def _declarer(resolution: LayeredResolution[DeclaresFiles], key: str) -> tuple[str, str]:
    sources = longest_prefix_value(resolution.provenance, ("files", key))
    if not sources:
        raise AssertionError("a resolved template records the provenance of each of its fields")
    return sources[-1].resource_kind, sources[-1].name


def _layer(planned: PlannedFile) -> str:
    kind, name = planned.declared_by
    return f"{kind} {name!r}"
