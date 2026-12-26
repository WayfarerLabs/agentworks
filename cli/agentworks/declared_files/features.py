"""A component's effective files: what its declaration authors, and what its features keep at its scope.

Every reader of a component's declared files goes through
:func:`scope_files_table`, so the files step, its records, describe and the
pending-change warning agree on what is declared.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from agentworks.errors import AgentworksError, ConfigError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.declared_files.entry import FileEntry
    from agentworks.declared_files.record import FilesComponent
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig


class DeclaresFiles(Protocol):
    """A resolved declaration with ``files`` and ``features``: a VM, admin, agent or workspace template."""

    @property
    def files(self) -> Mapping[str, FileEntry]: ...

    @property
    def features(self) -> Mapping[str, CapabilityConfig | None]: ...


@dataclass(frozen=True)
class EffectiveFile:
    """One file at a component's scope: its entry, and the feature that keeps it unless it is authored."""

    entry: FileEntry
    feature: str | None = None


def scope_files_table(
    registry: Registry, component: FilesComponent, owner_name: str, declaration: DeclaresFiles
) -> dict[str, EffectiveFile]:
    """``component``'s effective files by key: the authored ones, then its features' at keys no author declared.

    Binds the declaration's features, so it refuses whatever binding refuses,
    and refuses two features that keep a file at one key. It reads only the
    declaration: no secret, no record and no VM. A workspace's features can
    keep no files, which its setup refuses where it binds them, so its table
    is the authored one whether or not they bind.
    """
    table = _authored(declaration)
    for name, config in _file_keeping_activations(component, declaration).items():
        _join(table, registry, component, owner_name, name, config)
    return table


def unavailable_features(
    registry: Registry, component: FilesComponent, owner_name: str, declaration: DeclaresFiles
) -> tuple[str, ...]:
    """The features :func:`scope_files_table` refuses the declaration for, in declaration order."""
    table = _authored(declaration)
    refused: list[str] = []
    for name, config in _file_keeping_activations(component, declaration).items():
        try:
            _join(table, registry, component, owner_name, name, config)
        except AgentworksError:
            refused.append(name)
    return tuple(refused)


def _authored(declaration: DeclaresFiles) -> dict[str, EffectiveFile]:
    return {key: EffectiveFile(entry) for key, entry in declaration.files.items()}


def _file_keeping_activations(component: FilesComponent, declaration: DeclaresFiles) -> dict[str, CapabilityConfig]:
    """The activations whose feature may keep files at ``component``'s scope."""
    if component == "workspace":
        return {}
    return {name: config for name, config in declaration.features.items() if config is not None}


def _join(
    table: dict[str, EffectiveFile],
    registry: Registry,
    component: FilesComponent,
    owner_name: str,
    name: str,
    config: CapabilityConfig,
) -> None:
    """Bind the activation of ``name`` and add the files it keeps to ``table``, below the authored ones."""
    from agentworks.feature_setup.inputs import COMPONENT_FACET, bind_activations
    from agentworks.feature_setup.scope_files import accepted_scope_files

    facet = COMPONENT_FACET[component]
    owner_kind = "agent" if component == "agent" else "vm"
    bound = bind_activations(registry, {name: config}, facet=facet, owner_kind=owner_kind, owner_name=owner_name)
    kept = accepted_scope_files(
        type(bound[name]), config.config, facet=facet, owner_kind=owner_kind, owner_name=owner_name
    )
    for key, entry in kept.items():
        standing = table.setdefault(key, EffectiveFile(entry, name))
        if standing.feature not in (None, name):
            raise ConfigError(
                f"features '{standing.feature}' and '{name}' of {component} '{owner_name}' both keep a file at {key!r}",
                entity_kind=owner_kind,
                entity_name=owner_name,
                hint="Remove one of the two activations, or declare the file yourself in the template's files.",
            )
