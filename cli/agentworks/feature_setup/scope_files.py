"""What core accepts of the files a feature keeps at its owner's scope."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from pydantic import TypeAdapter, ValidationError

from agentworks.capabilities.feature.base import PRIVATE_FIELDS
from agentworks.declared_files.entry import AccountFiles, FileEntry, SecretFileEntry, VMFiles
from agentworks.errors import StateError, ValueFreeError
from agentworks.feature_setup.inputs import applied_config

if TYPE_CHECKING:
    from pydantic_core import ErrorDetails

    from agentworks.capabilities.feature import Feature, FeatureFacet
    from agentworks.feature_setup.inputs import FeatureInputs
    from agentworks.feature_setup.model import FeatureRecord

_TABLES: dict[FeatureFacet, TypeAdapter[dict[str, FileEntry]]] = {
    "vm": TypeAdapter(VMFiles),
    "user": TypeAdapter(AccountFiles),
}
"""The ``files`` table type of each facet whose owner's scope can keep a feature's files."""


def accepted_scope_files(
    implementation: type[Feature],
    config: Mapping[str, object],
    *,
    facet: FeatureFacet,
    owner_kind: str,
    owner_name: str,
) -> dict[str, FileEntry]:
    """The files an activation of ``implementation`` keeps at its owner's scope, once core can declare each.

    Boundary: a value returned by a feature, which may be a plugin's, and
    whatever its method raises. The feature is asked bound to ``config``
    without its private ``env`` and ``files``, which are never stored: its files cannot
    depend on what a record does not show, and a private value cannot end up
    at rest. Only the vm and user facets may keep files. The table must pass
    the rules of the owner's own ``files`` block, and a ``secret`` entry must
    name a secret that config references, so a feature hands on only what the
    operator gave it to keep.
    """
    if not implementation.overrides("scope_files"):
        return {}

    def refused(problem: str) -> StateError:
        return StateError(f"feature '{implementation.name}' {problem}", entity_kind=owner_kind, entity_name=owner_name)

    # Emptied, not left out: the facet's model may give one a default, which validation would fill back in.
    stored = {**config, **{field: {} for field in PRIVATE_FIELDS}}
    feature = implementation(owner_name, stored, facet=facet, owner_kind=owner_kind)
    try:
        returned: object = feature.scope_files()
        files = dict(returned) if isinstance(returned, Mapping) else None
    except Exception as error:
        # Its message may quote the config, so only its type is shown.
        raise refused(f"could not say which files it keeps: its scope_files raised {type(error).__name__}") from None
    if files is None:
        raise refused(f"returned scope files of type '{type(returned).__name__}', not a map of paths to entries")
    if not files:
        return {}
    adapter = _TABLES.get(facet)
    if adapter is None:
        raise refused(f"keeps files at its owner's scope, which its {facet} facet cannot do")
    try:
        table = adapter.validate_python(files)
    except ValidationError as error:
        problems = "; ".join(_problem(item) for item in error.errors(include_input=False, include_url=False))
        raise refused(f"returned scope files its owner cannot declare: {problems}") from None
    own = feature.secret_names()
    for key, entry in table.items():
        if isinstance(entry.root, SecretFileEntry) and entry.root.secret not in own:
            raise refused(
                f"returned scope file {key!r} holding secret '{entry.root.secret}', which its config outside "
                "its private env and files does not name"
            )
    return table


def scope_files_changed(inputs: FeatureInputs, feature: Feature, record: FeatureRecord) -> bool:
    """Whether ``feature`` keeps scope files, now or as recorded, under a config other than the recorded one.

    A recorded config that no longer validates, or whose files core would no
    longer accept, counts: what it kept cannot be told.
    """
    implementation = type(feature)
    if not implementation.overrides("scope_files"):
        return False
    recorded = inputs.recorded_config(implementation, record)
    if recorded is None:
        return True
    configs = (applied_config(recorded), applied_config(feature.config))
    if configs[0] == configs[1]:
        return False
    try:
        return any(
            accepted_scope_files(
                implementation, config, facet=inputs.facet, owner_kind=inputs.kind, owner_name=inputs.name
            )
            for config in configs
        )
    except StateError:
        return True


def _problem(item: ErrorDetails) -> str:
    """One validation failure by its path and message, or without the message when that may quote an entry's value."""
    cause = item.get("ctx", {}).get("error")
    message = item["msg"] if cause is None or isinstance(cause, ValueFreeError) else "the entry is not valid"
    return f"{item['loc'][0]!r}: {message}" if item["loc"] else message
