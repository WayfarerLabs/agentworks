"""Domain codec and replacement of feature setup instance evidence."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from pydantic import ValidationError

from agentworks.db import AppliedStateKey, AppliedStateSlice, VersionedPayload
from agentworks.errors import StateError
from agentworks.feature_setup.model import FeatureComponent, FeatureSetupState

if TYPE_CHECKING:
    from agentworks.db import Database
    from agentworks.db.instance_state import InstanceKind, JsonObject

# Version 2 added ``emitted_env``, version 3 ``emitted_hints``, and version 4 the emitted env entry
# that names a secret. An older record is a current one that emitted nothing of what its version lacks.
_VERSION = 4
_READABLE_VERSIONS = (1, 2, 3, _VERSION)
_COMPONENTS: dict[str, frozenset[FeatureComponent]] = {
    "vm": frozenset({"vm", "admin"}),
    "agent": frozenset({"agent"}),
    "workspace": frozenset({"workspace"}),
}


class UnsupportedFeatureSetupVersionError(StateError):
    """This release cannot interpret the stored feature setup domain payload."""


def encode_feature_setup(state: FeatureSetupState) -> VersionedPayload:
    """Encode typed evidence; its env and hints are what features emitted, never a secret's or an authored value."""
    return VersionedPayload(_VERSION, cast("JsonObject", state.model_dump(mode="json")))


def decode_feature_setup(record: AppliedStateSlice) -> FeatureSetupState:
    """Validate persisted evidence without echoing malformed input contents."""
    if record.key is not AppliedStateKey.FEATURE_SETUP or record.instance_kind not in _COMPONENTS:
        raise TypeError("feature setup requires its matching owner slice")
    if record.payload.payload_version not in _READABLE_VERSIONS:
        raise UnsupportedFeatureSetupVersionError(
            "feature setup evidence requires a different Agentworks version",
            hint="Use a release that understands this feature setup record. The stored evidence was retained.",
        )
    try:
        state = FeatureSetupState.model_validate(record.payload.value)
        if any(item.component not in _COMPONENTS[record.instance_kind] for item in state.records):
            raise ValueError("component does not belong to this owner")
    except (ValidationError, ValueError, RecursionError):
        raise StateError("stored feature setup evidence is malformed") from None
    return state


def canonicalize_feature_setup(record: AppliedStateSlice) -> VersionedPayload:
    """Validate a known exported payload and preserve an uninterpreted future version."""
    try:
        return encode_feature_setup(decode_feature_setup(record))
    except UnsupportedFeatureSetupVersionError:
        return record.payload


def read_feature_setup(db: Database, kind: InstanceKind, name: str) -> FeatureSetupState:
    """Read one owner's slice; an owner with none has no feature evidence.

    A slice this release cannot read raises an error that names the owner.
    """
    for record in db.instance_state.get_applied_slices(kind, name):
        if record.key is not AppliedStateKey.FEATURE_SETUP:
            continue
        try:
            return decode_feature_setup(record)
        except UnsupportedFeatureSetupVersionError as error:
            raise UnsupportedFeatureSetupVersionError(
                f"feature setup evidence for {kind} '{name}' requires a different Agentworks version",
                entity_kind=kind,
                entity_name=name,
                hint=error.hint,
            ) from None
        except StateError:
            raise StateError(
                f"stored feature setup evidence for {kind} '{name}' is malformed",
                entity_kind=kind,
                entity_name=name,
                hint="Run 'agw doctor' to inspect the record. Back up the state database before repairing it.",
            ) from None
    return FeatureSetupState()


def write_feature_setup(
    db: Database,
    kind: InstanceKind,
    name: str,
    state: FeatureSetupState,
    *,
    operation: str,
) -> None:
    """Replace only this domain slice; all other applied keys remain intact."""
    if any(record.component not in _COMPONENTS.get(kind, ()) for record in state.records):
        raise StateError("feature setup component does not belong to its owner")
    db.instance_state.replace_applied_slices(
        kind, name, operation, {AppliedStateKey.FEATURE_SETUP: encode_feature_setup(state)}
    )
