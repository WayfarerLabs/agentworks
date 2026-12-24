"""Selection from one completely enumerated Secrets Manager metadata listing."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from agentworks.capabilities.secret_backend import BackendFailed, BackendMissing, FailureReason
from agentworks.plugins.aws.secrets_config import secret_arn

if TYPE_CHECKING:
    from collections.abc import Mapping


def select_tagged(listed: list[object], requested: Mapping[str, str]) -> str | BackendFailed | BackendMissing:
    """Select a unique newest exact match from untrusted provider metadata.

    Missing tags mean no match. Matching metadata must establish a complete
    resource identity and aware item creation time. A duplicate ARN is one
    item, while contradictory copies cannot establish a safe winner.
    """
    candidates: dict[str, datetime] = {}
    observed: dict[str, tuple[object, dict[str, str]]] = {}
    for entry in listed:
        if type(entry) is not dict:
            return BackendFailed(FailureReason.EXTERNAL)
        if "DeletedDate" in entry:
            continue
        raw_tags = entry.get("Tags", [])
        if type(raw_tags) is not list:
            return BackendFailed(FailureReason.EXTERNAL)
        tags: dict[str, str] = {}
        for pair in raw_tags:
            if type(pair) is not dict or type(pair.get("Key")) is not str or type(pair.get("Value")) is not str:
                return BackendFailed(FailureReason.EXTERNAL)
            key, value = pair["Key"], pair["Value"]
            if key in tags and tags[key] != value:
                return BackendFailed(FailureReason.EXTERNAL)
            tags[key] = value
        raw_arn = entry.get("ARN")
        if type(raw_arn) is str:
            metadata = (entry.get("CreatedDate"), tags)
            if raw_arn in observed and observed[raw_arn] != metadata:
                return BackendFailed(FailureReason.EXTERNAL)
            observed[raw_arn] = metadata
        if not requested.items() <= tags.items():
            continue
        arn = entry.get("ARN")
        created = entry.get("CreatedDate")
        if type(arn) is not str or not isinstance(created, datetime) or created.utcoffset() is None:
            return BackendFailed(FailureReason.EXTERNAL)
        try:
            secret_arn(arn)
        except ValueError:
            return BackendFailed(FailureReason.EXTERNAL)
        if arn in candidates and candidates[arn] != created:
            return BackendFailed(FailureReason.EXTERNAL)
        candidates[arn] = created
    if not candidates:
        return BackendMissing()
    newest = max(candidates.values())
    winners = [arn for arn, created in candidates.items() if created == newest]
    if len(winners) != 1:
        return BackendFailed(FailureReason.LOOKUP_REJECTED)
    return winners[0]
