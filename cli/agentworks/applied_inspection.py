"""How describe reports an owner's applied record: what it holds or why it is unavailable, and how it compares.

``env`` and ``files`` each supply their decoder, their listing and the
references their entries compare by, so this module knows nothing of either.
"""

from __future__ import annotations

from dataclasses import replace
from enum import Enum, auto
from typing import TYPE_CHECKING, Protocol

from agentworks.applied_set import compare
from agentworks.errors import StateError
from agentworks.instance_description import (
    ComparisonDifference,
    InstanceComparison,
    InstanceStateIssue,
    InstanceStateIssueCode,
    LifecycleEvidence,
    UnconsumedRecord,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from agentworks.db import AppliedStateKey, AppliedStateSlice, InstanceStateInspection
    from agentworks.instance_description import InstanceStateDescription
    from agentworks.machine_output import JsonObject


class NoRecord(Enum):
    """Why an owner has no record to compare with."""

    ABSENT = auto()
    """None was ever stored."""
    UNAVAILABLE = auto()
    """One is stored, and this release cannot read it."""


class Reference(Protocol):
    """What an entry compares by, and how describe shows it."""

    def __hash__(self) -> int: ...

    def data(self) -> JsonObject: ...


def include_applied_record[R](
    state: InstanceStateDescription,
    inspection: InstanceStateInspection,
    key: AppliedStateKey,
    *,
    decode: Callable[[AppliedStateSlice], R],
    unsupported: type[StateError],
    listed: Callable[[R], JsonObject],
) -> tuple[R | NoRecord, InstanceStateDescription]:
    """The owner's ``key`` record, and ``state`` with that record as lifecycle evidence.

    ``decode`` raises ``unsupported`` for a record another release wrote,
    which is listed as unconsumed, and any other ``StateError`` for a
    malformed one. ``listed`` is the evidence's value. An absent record adds
    nothing.
    """

    def with_evidence(evidence: LifecycleEvidence) -> InstanceStateDescription:
        return replace(state, lifecycle_evidence=(*state.lifecycle_evidence, evidence))

    unavailable = LifecycleEvidence(key.value, "unavailable")
    stored = next((item.record for item in inspection.applied_slices if item.record.key is key), None)
    if stored is None:
        damaged = any(
            item.metadata.record_type == "applied-state" and item.metadata.record_key == key.value
            for item in inspection.malformed_records
        )
        # The metadata projection already reports a damaged record's issue.
        return (NoRecord.UNAVAILABLE, with_evidence(unavailable)) if damaged else (NoRecord.ABSENT, state)
    try:
        record = decode(stored)
    except StateError as error:
        unconsumed = (
            (UnconsumedRecord("applied-state", key.value, stored.payload.payload_version, stored.recorded_at),)
            if isinstance(error, unsupported)
            else ()
        )
        return NoRecord.UNAVAILABLE, replace(
            with_evidence(unavailable),
            unconsumed_records=(*state.unconsumed_records, *unconsumed),
            issues=(*state.issues, record_issue(key, error, unsupported)),
        )
    evidence = LifecycleEvidence(key.value, "recorded", stored.recorded_at, stored.operation, listed(record))
    return record, with_evidence(evidence)


def record_issue(
    key: AppliedStateKey, error: StateError, unsupported: type[StateError], *, slot: str | None = None
) -> InstanceStateIssue:
    """The issue for a ``key`` record that did not decode, under the ``slot`` of the owner it belongs to, if another."""
    code = (
        InstanceStateIssueCode.APPLIED_RECORD_UNSUPPORTED
        if isinstance(error, unsupported)
        else InstanceStateIssueCode.APPLIED_RECORD_MALFORMED
    )
    return InstanceStateIssue(code, slot=slot, record_key=key.value)


def compared(
    key: str, current: Mapping[str, Reference], recorded: Mapping[str, Reference], *, remedy: str
) -> InstanceComparison:
    """``match``, or ``drift`` naming each entry that differs and the ``remedy`` that applies them."""
    changes = compare(current, recorded)
    if changes.current:
        return InstanceComparison(key, "match")

    def side(entries: Mapping[str, Reference], entry: str) -> JsonObject | None:
        return None if (reference := entries.get(entry)) is None else reference.data()

    differences = tuple(
        ComparisonDifference(entry, side(recorded, entry), side(current, entry))
        for entry in sorted((*changes.added, *changes.changed, *changes.removed))
    )
    return InstanceComparison(key, "drift", differences, remedy=remedy)
