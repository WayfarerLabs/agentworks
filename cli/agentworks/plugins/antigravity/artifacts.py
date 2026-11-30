"""Antigravity's native rule, skill and custom-agent files."""

from __future__ import annotations

from typing import TYPE_CHECKING

import yaml

from agentworks.artifacts.application import ArtifactApplication, ArtifactDeferral
from agentworks.artifacts.model import ArtifactType
from agentworks.artifacts.names import delivery_name
from agentworks.artifacts.native.common import (
    NativeSessionArtifacts,
    artifact_file,
    defer,
    persona_options,
    skill_files,
)
from agentworks.artifacts.native.guidance import guidance_entries
from agentworks.errors import ConfigError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentworks.artifacts.application import SessionArtifactContext
    from agentworks.artifacts.model import ArtifactInputs


_SKILL_METADATA = {"name", "description", "license", "compatibility", "metadata"}
_AGENT_OPTIONS = {"model": str, "tools": list, "mainAgent": bool, "subagent": bool, "commandExecutionPolicy": str}
# Antigravity truncates rule files above this documented byte boundary.
_RULE_BYTES = 24_000


def outer_artifacts(inputs: ArtifactInputs, root: str) -> ArtifactApplication:
    """Render complete native files, deferring activation controls without a native equivalent."""
    files = []
    deferred: list[ArtifactDeferral] = []
    for items in guidance_entries(inputs):
        first = items[0]
        hint = first.content.type is ArtifactType.HINT
        name = delivery_name(inputs, first, base="agentworks-hints" if hint else None)
        body = (
            "\n\n".join(f"## {item.content.name}\n\n{item.content.text}" for item in items)
            if hint
            else first.content.text
        )
        metadata: dict[str, object] = {
            "trigger": "always_on",
            "description": first.content.description or f"Guidance from {name}",
        }
        header = yaml.safe_dump(metadata, sort_keys=False)
        rendered = artifact_file(f"{root}/rules/{name}.md", f"---\n{header}---\n{body}", items, identity=f"rule:{name}")
        if len(rendered.data) > _RULE_BYTES:
            deferred.extend(
                ArtifactDeferral(
                    input_id=item.identity,
                    destination="session",
                    reason="Antigravity truncates rule files above 24,000 bytes; use smaller native rules.",
                )
                for item in items
            )
        else:
            files.append(rendered)
    for item in inputs.items():
        content = item.content
        name = delivery_name(inputs, item)
        if content.type is ArtifactType.SKILL:
            unsupported = content.metadata.keys() - _SKILL_METADATA
            if unsupported:
                deferred.append(
                    ArtifactDeferral(
                        input_id=item.identity,
                        destination="session",
                        reason="Antigravity cannot preserve these skill metadata controls: "
                        + ", ".join(sorted(unsupported)),
                    )
                )
            else:
                files.extend(skill_files(f"{root}/skills", item, name))
        elif content.type is ArtifactType.AGENT:
            try:
                options = persona_options(item, "antigravity", _AGENT_OPTIONS)
            except ConfigError as error:
                deferred.append(ArtifactDeferral(input_id=item.identity, destination="session", reason=str(error)))
                continue
            metadata = {
                "name": name,
                "description": content.description,
                **options,
            }
            header = yaml.safe_dump(metadata, sort_keys=False)
            files.append(
                artifact_file(
                    f"{root}/agents/{name}.md",
                    f"---\n{header}---\n{content.text}",
                    (item,),
                    identity=f"agent:{name}",
                )
            )
    return ArtifactApplication(tuple(files), tuple(deferred))


def session_artifacts(
    context: SessionArtifactContext | None, *, extra_args: Sequence[str] = ()
) -> NativeSessionArtifacts:
    """Session-scoped inputs stay unhandled until an explicit native carrier is supported."""
    if context is None:
        return NativeSessionArtifacts()
    return NativeSessionArtifacts(
        defer(
            context.inputs,
            "session",
            "Antigravity has no supported session-scoped artifact carrier; use user or workspace setup.",
        )
    )
