"""Publish captured plugin MCP packages with an argv-preserving launch adapter."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from agentworks.artifacts.application import ArtifactFile
from agentworks.errors import ConfigError

if TYPE_CHECKING:
    from agentworks.artifacts.application import SessionArtifactContext
    from agentworks.artifacts.model import ArtifactInput
    from agentworks.capabilities.harness_integration.setup import UserSetupInvocation, WorkspaceSetupInvocation


@dataclass(frozen=True)
class MCPPackageLayout:
    """Receiving-scope roots for managed files and separately retained runtime data."""

    root: str
    data_root: str | None = None

    def directory(self, item: ArtifactInput) -> str:
        return f"{self.root}/{item.origin_identity}"

    def launcher(self, item: ArtifactInput) -> str:
        return f"{self.directory(item)}/launch.sh"

    def package(self, item: ArtifactInput) -> str:
        return f"{self.directory(item)}/package"

    def data(self, item: ArtifactInput) -> str:
        return f"{self.data_root}/{item.origin_identity}" if self.data_root else f"{self.directory(item)}/data"


def setup_mcp_packages(tool: str, invocation: UserSetupInvocation | WorkspaceSetupInvocation) -> MCPPackageLayout:
    from agentworks.capabilities.harness_integration.setup import UserSetupInvocation

    root = (
        f"{invocation.home}/.agentworks-artifacts/user"
        if isinstance(invocation, UserSetupInvocation)
        else f"{invocation.root}/.agentworks-artifacts"
    )
    return MCPPackageLayout(f"{root}/{tool}/mcp")


def session_mcp_packages(tool: str, context: SessionArtifactContext) -> MCPPackageLayout:
    return MCPPackageLayout(
        f"{context.directory}/mcp/{tool}",
        f"{context.home}/.agentworks-artifacts/session/{context.session_uuid}/data/{tool}",
    )


def plugin_mcp_files(item: ArtifactInput, layout: MCPPackageLayout) -> tuple[ArtifactFile, ...]:
    """Render validated immutable members and a launcher; never run package content."""
    if "plugin" not in item.content.metadata:
        return ()
    metadata = item.content.metadata
    plugin = cast("dict[str, str]", metadata["plugin"])
    package, data = layout.package(item), layout.data(item)

    def expand(value: str) -> str:
        paths = {"${PLUGIN_ROOT}": package, "${PLUGIN_DATA}": data}
        return re.sub(r"\$\{PLUGIN_(?:ROOT|DATA)\}", lambda match: paths[match[0]], value)

    command = cast("str", metadata["command"])
    relative_command = command.startswith("./")
    if relative_command:
        command = package + command[1:]
    if "=" in command:
        raise ConfigError("Plugin MCP command cannot be represented safely at this package location")
    cwd = expand(plugin["cwd"])
    if cwd.startswith("./"):
        cwd = package + cwd[1:]
    environment = cast("dict[str, str]", metadata["env"])
    values = {
        **{name: expand(value) for name, value in environment.items()},
        "PLUGIN_ROOT": package,
        "PLUGIN_DATA": data,
    }
    chosen_root = "data_root" if plugin["cwd"].startswith("${PLUGIN_DATA}") else "package_root"
    refusal = "echo 'Plugin MCP path is outside its permitted root.' >&2; exit 1"
    unsupported = "echo 'Plugin MCP executable spelling is unsupported.' >&2; exit 1"
    lines = [
        "#!/bin/sh",
        "set -eu",
        f"package_root=$(/usr/bin/realpath -m -- {shlex.quote(package)})",
        f"data_root=$(/usr/bin/realpath -m -- {shlex.quote(data)})",
        f"cwd=$(/usr/bin/realpath -m -- {shlex.quote(cwd)})",
        f'case "$cwd" in "${chosen_root}"|"${chosen_root}"/*) ;; *) {refusal} ;; esac',
    ]
    if relative_command:
        lines.extend(
            (
                f"command=$(/usr/bin/realpath -m -- {shlex.quote(command)})",
                f'case "$command" in "$package_root"/*) ;; *) {refusal} ;; esac',
            )
        )
    else:
        lines.append(f"command={shlex.quote(command)}")
    lines.extend(
        (
            f'case "$command" in *"="*) {unsupported} ;; esac',
            '/usr/bin/mkdir -p -- "$data_root" "$cwd"',
            'cd "$cwd"',
        )
    )
    # Apply the server's environment only after path preparation, preserving literal PWD and PPID.
    prefix = ["/usr/bin/env", "--", *(f"{name}={value}" for name, value in sorted(values.items()))]
    arguments = [expand(value) for value in cast("list[str]", metadata["args"])]
    lines.append("exec " + shlex.join(prefix) + ' "$command"' + (" " + shlex.join(arguments) if arguments else ""))
    root = layout.directory(item)

    def file(path: str, content: bytes, executable: bool = False) -> ArtifactFile:
        return ArtifactFile(
            path,
            content,
            (item.origin_identity,),
            executable=executable,
            native_identity=f"mcp-package:{item.origin_identity}",
            package_root=root,
        )

    return (
        *(file(f"{package}/{member.path}", member.data, member.executable) for member in item.content.members),
        file(layout.launcher(item), ("\n".join(lines) + "\n").encode(), True),
    )
