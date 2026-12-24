"""What core accepts of the files a feature keeps at its owner's scope."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from pydantic import TypeAdapter, ValidationError

from agentworks.declared_files.entry import AccountFiles, FileEntry, SecretFileEntry, VMFiles
from agentworks.errors import StateError

if TYPE_CHECKING:
    from agentworks.capabilities.feature import Feature, FeatureFacet

_TABLES: dict[FeatureFacet, TypeAdapter[dict[str, FileEntry]]] = {
    "vm": TypeAdapter(VMFiles),
    "user": TypeAdapter(AccountFiles),
}
"""The ``files`` table type of each facet whose owner's scope can keep a feature's files."""


def accepted_scope_files(feature: Feature, facet: FeatureFacet) -> dict[str, FileEntry]:
    """The files ``feature`` keeps at its owner's scope, once core can declare every one of them.

    Boundary: a value returned by a feature, which may be a plugin's. Only
    the vm and user facets may keep files. The table must pass the rules of
    the owner's own ``files`` block, and a ``secret`` entry must name one of
    the activation's own secrets, so a feature hands on only what the
    operator gave it.
    """
    files = feature.scope_files()
    if not isinstance(files, Mapping):
        raise _refused(feature, f"returned scope files of type '{type(files).__name__}', not a map of paths to entries")
    if not files:
        return {}
    adapter = _TABLES.get(facet)
    if adapter is None:
        raise _refused(feature, f"keeps files at its owner's scope, which its {facet} facet cannot do")
    try:
        table = adapter.validate_python(dict(files))
    except ValidationError as error:
        problems = "; ".join(item["msg"] for item in error.errors(include_input=False, include_url=False))
        raise _refused(feature, f"returned scope files its owner cannot declare: {problems}") from None
    own = feature.secret_names()
    for key, entry in table.items():
        if isinstance(entry.root, SecretFileEntry) and entry.root.secret not in own:
            raise _refused(
                feature,
                f"returned scope file {key!r} holding secret '{entry.root.secret}', which its config does not name",
            )
    return table


def _refused(feature: Feature, problem: str) -> StateError:
    return StateError(
        f"feature '{feature.name}' {problem}", entity_kind=feature.owner_kind, entity_name=feature.owner_name
    )
