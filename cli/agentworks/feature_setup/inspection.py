"""Read-only feature setup summaries on existing instance inspection surfaces."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks.db import AppliedStateKey
from agentworks.errors import StateError
from agentworks.feature_setup.state import UnsupportedFeatureSetupVersionError, decode_feature_setup
from agentworks.instance_description import (
    InstanceStateDescription,
    InstanceStateIssue,
    InstanceStateIssueCode,
    LifecycleEvidence,
    UnconsumedRecord,
)
from agentworks.resources.render import sanitize_fact_line

if TYPE_CHECKING:
    from agentworks.db import InstanceStateInspection
    from agentworks.machine_output import JsonValue


def include_feature_setup(
    state: InstanceStateDescription, inspection: InstanceStateInspection
) -> InstanceStateDescription:
    """Expose each feature's completion without its config, reasons, or any I/O."""
    selected = next(
        (item.record for item in inspection.applied_slices if item.record.key is AppliedStateKey.FEATURE_SETUP),
        None,
    )
    if selected is None:
        return state
    key = selected.key.value
    try:
        features = decode_feature_setup(selected)
    except UnsupportedFeatureSetupVersionError:
        return replace(
            state,
            lifecycle_evidence=(*state.lifecycle_evidence, LifecycleEvidence(key, "unavailable")),
            unconsumed_records=(
                *state.unconsumed_records,
                UnconsumedRecord("applied-state", key, selected.payload.payload_version, selected.recorded_at),
            ),
            issues=(
                *state.issues,
                InstanceStateIssue(InstanceStateIssueCode.APPLIED_RECORD_UNSUPPORTED, record_key=key),
            ),
        )
    except StateError:
        return replace(
            state,
            lifecycle_evidence=(*state.lifecycle_evidence, LifecycleEvidence(key, "unavailable")),
            issues=(*state.issues, InstanceStateIssue(InstanceStateIssueCode.APPLIED_RECORD_MALFORMED, record_key=key)),
        )
    summaries: list[JsonValue] = [
        {
            "feature": sanitize_fact_line(record.feature)[:128],
            "component": record.component,
            "complete": record.complete,
            "pending_retirement": record.pending_retirement,
            "incomplete_reason_count": len(record.incomplete_reasons),
        }
        for record in features.records
    ]
    return replace(
        state,
        lifecycle_evidence=(
            *state.lifecycle_evidence,
            LifecycleEvidence(key, "recorded", selected.recorded_at, selected.operation, {"features": summaries}),
        ),
    )
