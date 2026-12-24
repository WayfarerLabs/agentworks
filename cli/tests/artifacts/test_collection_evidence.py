"""Persisted collection inventory stays bounded independently of normalized winners."""

import pytest

from agentworks.artifacts.codec import encode_inputs
from agentworks.artifacts.collection_evidence import CollectionEvidence
from agentworks.artifacts.model import ArtifactOrigin
from agentworks.artifacts.source_selector import DirectorySource
from agentworks.sources import SourceRefError

pytestmark = pytest.mark.windows
ORIGIN = ArtifactOrigin("agent", "agent", "worker")


def test_persisted_collection_membership_has_one_aggregate_bound(tmp_path):
    from agentworks.artifacts.collection_evidence import CollectionMember
    from agentworks.artifacts.model import ArtifactGroup, ArtifactProvenance
    from agentworks.artifacts.state import CapturedArtifacts, decode_captures, encode_captures
    from agentworks.db import AppliedStateKey, AppliedStateSlice, VersionedPayload
    from agentworks.errors import StateError

    members = tuple(CollectionMember(type="rule", name=f"rule-{index}") for index in range(512))
    records = tuple(
        CollectionEvidence(
            bundle=f"bundle-{index}",
            selector=DirectorySource(format="directory", location=str(tmp_path)),
            collection=ArtifactProvenance(str(tmp_path)),
            discovered=members,
        )
        for index in range(9)
    )
    inputs = ArtifactGroup(ORIGIN.owner)
    snapshot = CapturedArtifacts("a" * 64, inputs, collections=records)
    with pytest.raises(SourceRefError):
        encode_captures({"agent": snapshot})
    value = {
        "components": {
            "agent": {
                "declaration": "a" * 64,
                "content": encode_inputs(inputs),
                "collections": [record.model_dump(mode="json") for record in records],
            }
        }
    }
    persisted = AppliedStateSlice(
        "agent", "worker", AppliedStateKey.ARTIFACT_INPUTS, VersionedPayload(5, value), "fixture", "fixture"
    )
    with pytest.raises(StateError):
        decode_captures(persisted)
