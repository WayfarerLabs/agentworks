"""Unsupported loads report failure and preserve completion state."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentworks.cli import app


@pytest.mark.skipif(os.name != "posix" or shutil.which("bash") is None, reason="requires POSIX Bash")
@pytest.mark.parametrize("alias", ["agw", "agentworks"])
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("missing", ["compopt", "loader"])
@pytest.mark.parametrize(
    "entrypoint,errexit",
    [("source", False), ("eval", False), ("eval", True)],
    ids=["source-default", "eval-default", "conditional-eval-errexit"],
)
def test_unsupported_bash_load_preserves_completions_and_caller_options(
    tmp_path, monkeypatch, alias, entrypoint, existing, errexit, missing
):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    installed = CliRunner().invoke(app, ["completion", "install", "--shell", "bash"])
    assert installed.exit_code == 0
    script = tmp_path / ".local/share/bash-completion/completions" / alias
    diagnostic = tmp_path / "refusal"
    shell = shutil.which("bash")
    assert shell is not None
    environment = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "TERM": "xterm", "LC_ALL": "C.UTF-8"}
    capability = subprocess.run(
        [shell, "--noprofile", "--norc", "-c", "type compopt"], env=environment, capture_output=True, check=False
    )
    if missing == "loader" and capability.returncode:
        pytest.skip("requires compopt to isolate missing-loader refusal")
    loader = next(
        (p for p in (Path("/usr/share/bash-completion/bash_completion"), Path("/etc/bash_completion")) if p.is_file()),
        None,
    )
    if missing == "compopt" and capability.returncode == 0 and loader is None:
        pytest.skip("requires the standard loader to isolate missing-compopt refusal")
    if missing == "compopt" and capability.returncode == 0:
        initialization = subprocess.run(
            [shell, "--noprofile", "--norc", "-c", 'source "$1" && declare -F _init_completion', "bash", str(loader)],
            env=environment,
            capture_output=True,
            check=False,
        )
        if initialization.returncode:
            pytest.skip("requires compatible bash-completion to isolate missing-compopt refusal")
    driver = """
if [[ $6 == compopt ]]; then
    if type compopt &>/dev/null; then source "$7" || exit 14; fi
    enable -n compopt 2>/dev/null || :
else
    unset -f _init_completion
fi
if [[ $4 == True ]]; then
    _agentworks() { printf 'existing'; }
    complete -F _agentworks agw agentworks
fi
before=$(complete -p agw agentworks 2>/dev/null)
function_before=$(declare -f _agentworks)
if [[ $5 == True ]]; then
    set -e
    options=$-
    if eval "$(<"$2")" 2>"$3"; then status=0; else status=$?; fi
else
    options=$-
    if [[ $1 == source ]]; then
        source "$2" 2>"$3"
    else
        eval "$(<"$2")" 2>"$3"
    fi
    status=$?
fi
[[ $- == "$options" ]] || exit 13
[[ $(complete -p agw agentworks 2>/dev/null) == "$before" ]] || exit 11
[[ $(declare -f _agentworks) == "$function_before" ]] || exit 12
printf '%s\\n' "$status"
"""
    result = subprocess.run(
        [
            shell,
            "--noprofile",
            "--norc",
            "-ic",
            driver,
            "bash",
            entrypoint,
            str(script),
            str(diagnostic),
            str(existing),
            str(errexit),
            missing,
            str(loader or ""),
        ],
        env=environment,
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"
    assert diagnostic.read_text().strip()
