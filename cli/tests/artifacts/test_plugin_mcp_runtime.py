"""Launch-time package paths retain the portable physical-containment contract."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from agentworks.artifacts.native.plugin_mcp import MCPPackageLayout, plugin_mcp_files
from tests.artifacts.test_plugin_mcp_delivery import publish_local, server
from tests.native_setup_fixtures import LocalFixtureAccount

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="POSIX package path resolution")


@pytest.mark.parametrize("escaping", [False, True])
def test_runtime_data_cwd_symlink_is_checked_before_directory_creation(tmp_path, escaping):
    target = LocalFixtureAccount(tmp_path / "guest")
    item = server(cwd="${PLUGIN_DATA}/link/new-directory")
    layout = MCPPackageLayout(str(target.home / "packages"))
    publish_local(target, plugin_mcp_files(item, layout))
    data = Path(layout.data(item))
    data.mkdir()
    destination = target.home / "outside" if escaping else data / "inside"
    destination.mkdir()
    (data / "link").symlink_to(destination, target_is_directory=True)
    result = subprocess.run([layout.launcher(item)], env={}, capture_output=True, check=False, timeout=10)
    assert (result.returncode != 0) is escaping
    assert (destination / "new-directory").exists() is not escaping
    assert (data / "marker").exists() is not escaping
    if not escaping:
        assert result.stdout.splitlines()[0].decode() == str(destination / "new-directory")


@pytest.mark.parametrize("target_type", ["contained", "outside", "equals"])
def test_runtime_relative_command_target_is_contained_and_unambiguous_before_exec(tmp_path, target_type):
    target = LocalFixtureAccount(tmp_path / "guest")
    item = server()
    layout = MCPPackageLayout(str(target.home / "packages"))
    publish_local(target, plugin_mcp_files(item, layout))
    executable = Path(layout.package(item)) / "bin/server"
    body = executable.read_bytes()
    replacement = {
        "contained": executable.with_name("other-server"),
        "outside": target.home / "outside-server",
        "equals": executable.with_name("server=unsupported"),
    }[target_type]
    replacement.write_bytes(body)
    replacement.chmod(0o700)
    executable.unlink()
    executable.symlink_to(replacement)
    # An empty inherited environment makes an accidental env-only launch harmless to inspect.
    result = subprocess.run([layout.launcher(item)], env={}, capture_output=True, check=False, timeout=10)
    if target_type == "contained":
        assert result.returncode == 0 and (Path(layout.data(item)) / "marker").exists()
    else:
        assert result.returncode != 0 and result.stdout == b""
        assert not Path(layout.data(item)).exists()
