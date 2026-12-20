"""Generated completion callbacks under an invalid network-latency allowance.

A callback is a local read that sends no remote request, so the CLI skips the
allowance's entry validation for it: Tab keeps working when the variable is
wrong, while an ordinary command still fails on it.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentworks import network_latency
from agentworks.cli import app
from agentworks.completions.bash import DYNAMIC_SNIPPETS as BASH_SNIPPETS
from agentworks.completions.powershell import DYNAMIC_SNIPPETS as POWERSHELL_SNIPPETS
from agentworks.completions.spec import COMPLETION_PROBE_OPTION, is_marker_free_completion_callback
from agentworks.completions.zsh import DYNAMIC_FUNCTIONS
from agentworks.errors import ValidationError
from tests.conftest import requires_posix_shell
from tests.test_completions import _installed_agw, _isolated_subprocess_env

INVALID = "ten"
_CALLBACK = re.compile(r"agw ([^|)$]*?) 2>(?:/dev/null|\$null)")
# One completer for each marker-free callback shape.
_MARKER_FREE_COMPLETERS = ("resource_refs", "resource_kinds", "secrets", "guide_topics")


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
        ["vm", "list", "--names-only"],
    ],
)
def test_nearby_invocations_are_not_marker_free_callbacks(argv: list[str]) -> None:
    assert not is_marker_free_completion_callback(argv)


@pytest.mark.parametrize(
    ("argv", "stderr_on_terminal", "skipped"),
    [
        (["guide", "list"], False, True),
        (["resource", "kinds", "--names-only"], False, True),
        (["guide", "list"], True, False),
        (["version"], False, False),
    ],
    ids=["callback", "names-only-callback", "callback-shape-on-a-terminal", "ordinary-command"],
)
def test_the_entry_skips_validation_only_for_a_callback_whose_stderr_is_not_a_terminal(
    argv: list[str], stderr_on_terminal: bool, skipped: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.argv", ["agw", *argv])
    monkeypatch.setattr("agentworks.terminal.stderr_is_terminal", lambda: stderr_on_terminal)

    result = CliRunner().invoke(app, argv, env={network_latency.VARIABLE: INVALID})

    if skipped:
        assert result.exit_code == 0, result.output
        assert result.stdout
    else:
        assert isinstance(result.exception, ValidationError)


def _environment(home: Path, allowance: str | None) -> dict[str, str]:
    env = _isolated_subprocess_env(home)
    env["PATH"] = f"{_installed_agw().parent}{os.pathsep}{env.get('PATH', '')}"
    env.pop(network_latency.VARIABLE, None)
    if allowance is not None:
        env[network_latency.VARIABLE] = allowance
    return env


@requires_posix_shell
def test_bash_callbacks_return_the_same_candidates_under_an_invalid_allowance(tmp_path: Path) -> None:
    script = "".join(
        f"echo '=== {completer}'\nprintf '%s\\n' {BASH_SNIPPETS[completer]}\n" for completer in _MARKER_FREE_COMPLETERS
    )

    def run(allowance: str | None) -> str:
        env = _environment(tmp_path, allowance)
        return subprocess.run(["bash"], input=script, capture_output=True, text=True, check=True, env=env).stdout

    valid = run(None)

    assert run(INVALID) == valid
    for completer in ("guide_topics", "resource_kinds"):
        section = valid.split(f"=== {completer}\n", 1)[1].split("===", 1)[0]
        assert section.strip(), completer


def test_an_ordinary_command_with_stderr_redirected_still_validates(tmp_path: Path) -> None:
    """Stderr that is not a terminal alone does not skip validation: only a callback's shape with it does."""

    def run(allowance: str | None) -> int:
        return subprocess.run(
            [str(_installed_agw()), "vm", "list"],
            env=_environment(tmp_path, allowance),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=False,
        ).returncode

    assert run(None) == 0
    assert run(INVALID) == 1


@pytest.mark.windows
@pytest.mark.parametrize("argv", [["guide", "list"], ["resource", "kinds", "--names-only"]])
@pytest.mark.parametrize("stderr", [subprocess.DEVNULL, subprocess.PIPE], ids=["null-device", "pipe"])
def test_a_callback_runs_under_an_invalid_allowance_with_stderr_redirected(
    argv: list[str], stderr: int, tmp_path: Path
) -> None:
    """``2>$null`` and ``2>/dev/null`` (``NUL`` on Windows, a character device ``isatty`` accepts) alike."""
    completed = subprocess.run(
        [str(_installed_agw()), *argv],
        env=_environment(tmp_path, INVALID),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=stderr,
        timeout=60,
        check=False,
    )

    assert completed.returncode == 0
    assert completed.stdout.strip()
