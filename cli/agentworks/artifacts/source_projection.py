"""Lexically bind copied artifact declarations to their own document, without I/O."""

from __future__ import annotations

import os
import posixpath
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from pydantic import BaseModel

from agentworks.artifacts.declarations import ArtifactDefinitions, ArtifactsConfig, ArtifactSpec
from agentworks.artifacts.source_selector import _Source
from agentworks.package_sources import validate_artifact_source
from agentworks.source_location import SYNTHESIZED_PATH, SourceLocation
from agentworks.sources import SourceRefError

if TYPE_CHECKING:
    from agentworks.sources import SourceRef


def git_address(repository: str, path: str, ref: str) -> str:
    return f"git::{repository}" + (f"//{path}" if path else "") + (f"?ref={ref}" if ref else "")


def relative_source(source: str, document: str) -> str:
    """Bind an untrusted imported address, enforcing its pinned repository boundary."""
    reference = validate_artifact_source(source)
    base = validate_artifact_source(document)
    if base.kind == "git":
        if reference.kind == "git":
            if (reference.path, reference.ref) != (base.path, base.ref):
                raise SourceRefError("an imported bundle cannot access another repository or revision")
            return source
        if (
            Path(reference.path).is_absolute()
            or PureWindowsPath(reference.path).is_absolute()
            or reference.path.startswith("~")
        ):
            raise SourceRefError("an imported Git bundle cannot read workstation paths")
        path = posixpath.normpath(posixpath.join(posixpath.dirname(base.subpath), reference.path.replace("\\", "/")))
        if path == ".." or path.startswith("../") or path.startswith("/"):
            raise SourceRefError("an imported source escapes its repository")
        return git_address(base.path, "" if path == "." else path, base.ref)
    if reference.kind == "git" or _explicit(reference):
        return source
    return str(Path(os.path.normpath(Path(base.path).expanduser().parent / reference.path)))


def _explicit(reference: SourceRef) -> bool:
    return (
        Path(reference.path).is_absolute()
        or PureWindowsPath(reference.path).is_absolute()
        or reference.path.startswith("~")
    )


def project_definitions[T: ArtifactDefinitions](definitions: T, document: str | None) -> T:
    updates: dict[str, object] = {}
    for kind, entries in definitions.type_maps():
        selected: dict[str, ArtifactSpec] = {}
        for name, spec in entries.items():
            if spec.source is None:
                selected[name] = spec
                continue
            reference = validate_artifact_source(spec.source)
            if document is None:
                if reference.kind != "git" and not _explicit(reference):
                    raise SourceRefError(
                        f"artifact {kind.value} '{name}' needs an absolute, home-based or Git source "
                        "without a declaring file"
                    )
                selected[name] = spec
            else:
                selected[name] = spec.model_copy(update={"source": relative_source(spec.source, document)})
        if entries:
            updates[kind.map_name] = selected
    return definitions.model_copy(update=updates)


def project_declaration[T: BaseModel](declaration: T) -> T:
    """Copy artifact-only values before existing folds and lifecycle comparisons."""
    location = getattr(declaration, "declared_at", None)
    origin = getattr(declaration, "origin", None)
    document = None
    if (
        isinstance(location, SourceLocation)
        and location.file != SYNTHESIZED_PATH
        and (origin is None or origin.variant == "operator-declared")
    ):
        document = str(location.file.absolute())
    updates: dict[str, object] = {}
    if isinstance(declaration, ArtifactDefinitions):
        projected = project_definitions(declaration, document)
        updates.update(
            {kind.map_name: getattr(projected, kind.map_name) for kind, entries in declaration.type_maps() if entries}
        )
        selector = getattr(declaration, "source", None)
        if isinstance(selector, _Source):
            reference = validate_artifact_source(selector.location)
            if document is None and reference.kind != "git" and not _explicit(reference):
                raise SourceRefError(
                    "a bundle source needs an absolute, home-based or Git location without a declaring file"
                )
            if document is not None:
                updates["source"] = selector.model_copy(
                    update={"location": relative_source(selector.location, document)}
                )
    config = getattr(declaration, "artifacts", None)
    if isinstance(config, ArtifactsConfig) and config.declare is not None:
        updates["artifacts"] = config.model_copy(update={"declare": project_definitions(config.declare, document)})
    return declaration.model_copy(update=updates) if updates else declaration
