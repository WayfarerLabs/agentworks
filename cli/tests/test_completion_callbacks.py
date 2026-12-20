"""Generated completion callbacks under an invalid network-latency allowance.

A callback is a local read that sends no remote request, so the CLI skips the
allowance's entry validation for it: Tab keeps working when the variable is
wrong, while an ordinary command still fails on it.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from agentworks import network_latency
from agentworks.completions.bash import DYNAMIC_SNIPPETS as BASH_SNIPPETS
from agentworks.completions.powershell import DYNAMIC_SNIPPETS as POWERSHELL_SNIPPETS
from agentworks.completions.spec import COMPLETION_PROBE_OPTION, is_marker_free_completion_callback
from agentworks.completions.zsh import COMPLETER_FUNC_NAMES, DYNAMIC_FUNCTIONS
from tests.conftest import requires_posix_shell
from tests.test_completions import _installed_agw, _isolated_subprocess_env

INVALID = "ten"
_CALLBACK = re.compile(r"agw ([^|)$]*?) 2>(?:/dev/null|\$null)")


def _callbacks(snippet: str) -> list[list[str]]:
    return [match.split() for match in _CALLBACK.findall(snippet)]


@pytest.mark.parametrize(
    ("shell", "snippets"),
    [("bash", BASH_SNIPPETS), ("zsh", DYNAMIC_FUNCTIONS), ("powershell", POWERSHELL_SNIPPETS)],
)
def test_every_generated_callback_is_marked_or_recognized(shell: str, snippets: dict[str, str]) -> None:
    callbacks = [
        argv for completer, snippet in snippets.items() if completer != "files" for argv in _callbacks(snippet)
    ]

    assert len(callbacks) == len(snippets) - 1, shell
    for argv in callbacks:
        assert argv[0] == COMPLETION_PROBE_OPTION or is_marker_free_completion_callback(argv), argv


@pytest.mark.parametrize(
    "argv",
    [
        ["guide", "list", "--agent"],
        ["resource", "list", "--kind", "vm-site"],
        ["resource", "list", "--names-only", "--include-disabled"],
        ["secret", "list", "--names-only", "--output", "json"],
        ["resource", "show", "--names-only"],
        ["guide", "show", "concept-tailscale"],
    ],
)
def test_nearby_operator_invocations_are_not_callbacks(argv: list[str]) -> None:
    assert not is_marker_free_completion_callback(argv)


def _environment(home: Path, allowance: str | None) -> dict[str, str]:
    env = _isolated_subprocess_env(home)
    env["PATH"] = f"{_installed_agw().parent}{os.pathsep}{env.get('PATH', '')}"
    env.pop(network_latency.VARIABLE, None)
    if allowance is not None:
        env[network_latency.VARIABLE] = allowance
    return env


def _run_all(shell: list[str], script: str, env: dict[str, str]) -> str:
    return subprocess.run(shell, input=script, capture_output=True, text=True, check=True, env=env).stdout


@requires_posix_shell
def test_bash_callbacks_return_the_same_candidates_under_an_invalid_allowance(tmp_path: Path) -> None:
    script = "".join(
        f"echo '=== {completer}'\nprintf '%s\\n' {snippet}\n"
        for completer, snippet in BASH_SNIPPETS.items()
        if completer != "files"
    )

    valid = _run_all(["bash"], script, _environment(tmp_path, None))
    invalid = _run_all(["bash"], script, _environment(tmp_path, INVALID))

    assert invalid == valid
    for completer in ("guide_topics", "resource_kinds"):
        section = valid.split(f"=== {completer}\n", 1)[1].split("===", 1)[0]
        assert section.strip(), completer


@pytest.mark.skipif(shutil.which("zsh") is None, reason="requires zsh")
def test_zsh_callbacks_return_the_same_candidates_under_an_invalid_allowance(tmp_path: Path) -> None:
    calls = "".join(
        f"print -r -- '=== {completer}'\n{COMPLETER_FUNC_NAMES[completer]}\n"
        for completer in DYNAMIC_FUNCTIONS
        if completer != "files"
    )
    script = '_describe() { print -rl -- "${(@P)2}" }\n' + "\n".join(DYNAMIC_FUNCTIONS.values()) + "\n" + calls

    valid = _run_all([shutil.which("zsh") or "zsh", "-f"], script, _environment(tmp_path, None))
    invalid = _run_all([shutil.which("zsh") or "zsh", "-f"], script, _environment(tmp_path, INVALID))

    assert invalid == valid
    assert valid.split("=== guide_topics\n", 1)[1].split("===", 1)[0].strip()


@pytest.mark.skipif(os.name != "posix", reason="an interactive stderr uses a POSIX pseudo-terminal")
@pytest.mark.parametrize(
    ("argv", "stderr_on_terminal"),
    [
        (["guide", "list"], True),
        (["resource", "kinds", "--names-only"], True),
        (["vm", "describe", "box"], False),
    ],
    ids=["guide-list-interactive", "resource-kinds-interactive", "ordinary-command-redirected"],
)
def test_an_ordinary_command_still_fails_on_an_invalid_allowance(
    argv: list[str], stderr_on_terminal: bool, tmp_path: Path
) -> None:
    import pty

    master, slave = pty.openpty()
    try:
        completed = subprocess.run(
            [str(_installed_agw()), *argv],
            env=_environment(tmp_path, INVALID),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=slave if stderr_on_terminal else subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    finally:
        os.close(slave)
        os.close(master)

    assert completed.returncode == 1
    assert completed.stdout == b""
