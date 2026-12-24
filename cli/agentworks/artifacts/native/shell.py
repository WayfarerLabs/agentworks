"""Discoverable filesystem publication grouped by original owning scope."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import TYPE_CHECKING

from agentworks.artifacts.application import ArtifactApplication, ArtifactFile
from agentworks.artifacts.model import ArtifactType
from agentworks.artifacts.names import delivery_name
from agentworks.artifacts.native.common import artifact_file, json_text, skill_files
from agentworks.artifacts.native.mcp import render_mcp
from agentworks.artifacts.native.plugin_mcp import MCPPackageLayout, plugin_mcp_files

if TYPE_CHECKING:
    from agentworks.artifacts.model import ArtifactInputs


def filesystem_artifacts(
    inputs: ArtifactInputs, root: str, *, session: bool = False, aggregate_hints: bool = False
) -> ArtifactApplication:
    files: list[ArtifactFile] = []
    groups = []
    for group in inputs.groups():
        if not group:
            continue
        maps: dict[str, dict[str, object]] = {kind.map_name: {} for kind in ArtifactType}
        group_root = f"{root}/scopes/{group.owner.component}/{group.owner.resource_name}"
        hints = tuple(group.hints.values())
        hint_file = None
        if aggregate_hints and hints:
            hint_file = artifact_file(
                f"{group_root}/hints/{delivery_name(inputs, hints[0], base='agentworks-hints')}.md",
                "\n\n".join(f"## {item.content.name}\n\n{item.content.text}" for item in hints),
                hints,
            )
            files.append(hint_file)
        for item in group.items():
            content = item.content
            name = delivery_name(inputs, item)
            directory = f"{group_root}/{content.type.map_name}"
            publication: tuple[ArtifactFile, ...]
            required: tuple[ArtifactFile, ...] = ()
            if content.type is ArtifactType.HINT and hint_file is not None:
                publication = (hint_file,)
            elif content.type is ArtifactType.SKILL:
                publication = skill_files(directory, item, name, namespace=None)
            else:
                body = content.text
                if content.type is ArtifactType.AGENT:
                    body = json_text(
                        {
                            "name": content.name,
                            "description": content.description,
                            "instructions": content.text,
                            "native_options": content.native_options,
                        }
                    )
                elif content.type is ArtifactType.MCP_SERVER:
                    layout = MCPPackageLayout(f"{directory}/packages")
                    required = plugin_mcp_files(item, layout)
                    body = json_text(render_mcp(item, "claude", packages=layout) if required else content.metadata)
                suffix = "json" if content.type in (ArtifactType.AGENT, ArtifactType.MCP_SERVER) else "md"
                publication = (*required, artifact_file(f"{directory}/{name}.{suffix}", body, (item,)))
            if content.type is not ArtifactType.HINT or hint_file is None:
                files.extend(publication)
            maps[content.type.map_name][content.name] = {
                "files": [file.path.removeprefix(root + "/") for file in publication],
                "origin": asdict(item.origin),
                "description": content.description,
                "commit": item.provenance.commit,
            }
        groups.append({"owner": asdict(group.owner), **maps})
    if inputs:
        files.append(
            artifact_file(
                f"{root}/index.json",
                json.dumps({"groups": groups}, ensure_ascii=False, indent=2) + "\n",
                tuple(inputs.items()),
            )
        )
    return ArtifactApplication(tuple(files), artifacts_dir=root if session and inputs else None)
