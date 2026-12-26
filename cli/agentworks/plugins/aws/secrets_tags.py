"""Selection from one completely enumerated Secrets Manager metadata listing."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from agentworks.capabilities.secret_backend import BackendFailed, BackendMissing, FailureReason
from agentworks.plugins.aws.secrets_config import secret_arn

if TYPE_CHECKING:
    from collections.abc import Mapping


def select_tagged(listed: list[Any], requested: Mapping[str, str]) -> str | BackendFailed | BackendMissing:
    """Select a unique newest exact match from untrusted provider metadata.

    Missing tags mean no match. Matching metadata must establish a complete
    resource identity and aware item creation time. A duplicate ARN is one
    item; listings are not atomic snapshots.
    """
    candidates: dict[str, datetime] = {}
    for entry in listed:
        if "DeletedDate" in entry:
            continue
        tags = {pair.get("Key"): pair.get("Value") for pair in entry.get("Tags", [])}
        if not requested.items() <= tags.items():
            continue
        arn = entry["ARN"]
        created = entry["CreatedDate"]
        if not isinstance(created, datetime) or created.utcoffset() is None:
            raise ValueError("matching secret lacks an aware creation time")
        candidates[arn] = created
    if not candidates:
        return BackendMissing()
    newest = max(candidates.values())
    winners = [arn for arn, created in candidates.items() if created == newest]
    if len(winners) != 1:
        return BackendFailed(FailureReason.LOOKUP_REJECTED)
    return secret_arn(winners[0])
