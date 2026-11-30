"""Both accounts publish package paths before installers and custom commands."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.execution.requests import Bytes, Command, PythonProgram
from agentworks.vms.admin import AdminConfig
from agentworks.vms.initializer.npm import run_npm_install as native_npm_install
from tests.agents.test_agent_home_permissions import HOME as AGENT_HOME
from tests.agents.test_agent_home_permissions import _run_create_on_vm
from tests.orchestrated_fixtures import proxmox_site, write_operator_config
from tests.phase_b_support import requires_file_program
from tests.vms.test_phase_b_driver import HOME as ADMIN_HOME
from tests.vms.test_phase_b_driver import Guest, run_section  # noqa: F401

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.db import Database
    from tests.vm_access_support import Call

pytestmark = requires_file_program


@pytest.mark.parametrize("role", ["admin", "agent"])
@pytest.mark.parametrize("mise_enabled", [True, False])
@pytest.mark.parametrize("npm_enabled", [True, False])
@pytest.mark.parametrize("packages", [["probe@1.0.0"], []])
def test_first_init_custom_commands_see_enabled_package_tools(
    db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    run_section: Callable[..., None],  # noqa: F811
    role: str,
    mise_enabled: bool,
    npm_enabled: bool,
    packages: list[str],
) -> None:
    events: list[str] = []
    profile = ""
    rc = ""
    home = AGENT_HOME if role == "agent" else ADMIN_HOME

    def tool(relative: str, name: str) -> None:
        directory = tmp_path / relative
        directory.mkdir(parents=True, exist_ok=True)
        executable = directory / name
        executable.write_text("#!/bin/sh\nexit 0\n")
        executable.chmod(0o755)

    def mise(*args: Any, **kwargs: Any) -> None:
        events.append("mise")
        tool(".local/share/mise/shims", "mise-probe")

    def npm(*args: Any, **kwargs: Any) -> None:
        assert len(args) == 6
        assert args[1:5] == (packages, "bash", home, 7)
        if not packages:
            access = args[0]
            before = access.requests()
            native_npm_install(*args)
            assert access.requests() == before
            events.append("npm-empty")
            return
        events.append("npm")
        tool(".local/bin", "npm-probe")

    for module in ("agentworks.agents.initializer", "agentworks.vms.initializer.driver"):
        monkeypatch.setattr(f"{module}.install_mise", mise)
        monkeypatch.setattr(f"{module}.run_npm_install", npm)

    def observe(call: Call) -> None:
        nonlocal profile, rc
        request = call.request
        if (
            isinstance(request, PythonProgram)
            and request.args[0] == "write"
            and json.loads(request.args[1])["path"] == f"{home}/.agentworks-profile.sh"
        ):
            assert isinstance(request.stdin, Bytes)
            profile = request.stdin.data.partition(b"\n")[2].decode().replace(home, str(tmp_path))
        if (
            isinstance(request, PythonProgram)
            and request.args[0] == "write"
            and json.loads(request.args[1])["path"] == f"{home}/.agentworks-rc.sh"
        ):
            assert isinstance(request.stdin, Bytes)
            rc = request.stdin.data.partition(b"\n")[2].decode()
        if isinstance(request, Command) and request.argv[-1] in ("install-tool", "install-user-tool"):
            events.append("custom")
            checks = [
                ("" if enabled else "! ") + f"command -v {name} >/dev/null"
                for name, enabled in (("mise-probe", mise_enabled), ("npm-probe", npm_enabled and bool(packages)))
            ]
            result = subprocess.run(
                ["/bin/sh", "-c", profile + "\n" + " && ".join(checks) + ' && printf "%s" "$PATH"'],
                env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
                check=True,
                capture_output=True,
                text=True,
            )
            activation = subprocess.run(
                ["bash", "-c", "mise() { printf activated >&2; };\n" + rc],
                capture_output=True,
                check=True,
                text=True,
            )
            assert activation.stderr == ("activated" if mise_enabled else "")
            paths = result.stdout.split(":")
            assert paths.count(str(tmp_path / ".local/bin")) <= 1

    if role == "agent":
        from tests.agents.test_agent_home_permissions import TOOL

        config = write_operator_config(tmp_path, manifests=[proxmox_site(), TOOL])

        def instrument(recorder: Any) -> None:
            answer = recorder.answer

            def reply(call: Call):  # noqa: ANN202
                observe(call)
                return answer(call)

            recorder.answer = reply

        _run_create_on_vm(
            db,
            config,
            monkeypatch,
            user_exists=True,
            user_install_commands=["tool"],
            before_create=instrument,
            mise_enabled=mise_enabled,
            npm_enabled=npm_enabled,
            npm_packages=packages,
        )
    else:
        guest = Guest()
        answer = guest.access.answer

        def reply(call: Call):  # noqa: ANN202
            observe(call)
            assert answer is not None
            return answer(call)

        guest.access.answer = reply
        run_section(
            guest,
            AdminConfig(npm_enabled=npm_enabled, npm_packages=packages, user_install_commands=["user-tool"]),
            mise_enabled=mise_enabled,
        )

    expected_npm = [("npm" if packages else "npm-empty")] if npm_enabled else []
    assert events == (["mise"] if mise_enabled else []) + expected_npm + ["custom"]
