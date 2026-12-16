"""Unsupported completion loads refuse safely in the shell that executes them."""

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
@pytest.mark.parametrize("entrypoint", ["source", "eval"])
@pytest.mark.parametrize("existing", [False, True])
def test_unsupported_bash_refuses_without_closing_shell_or_replacing_completions(
    tmp_path, monkeypatch, alias, entrypoint, existing
):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    installed = CliRunner().invoke(app, ["completion", "install", "--shell", "bash"])
    assert installed.exit_code == 0
    script = tmp_path / ".local/share/bash-completion/completions" / alias
    diagnostic = tmp_path / "refusal"
    driver = """
enable -n compopt 2>/dev/null || :
if [[ $4 == True ]]; then
    _agentworks() { printf 'existing'; }
    complete -F _agentworks agw agentworks
fi
before=$(complete -p agw agentworks 2>/dev/null)
function_before=$(declare -f _agentworks)
if [[ $1 == source ]]; then
    source "$2" 2>"$3"
else
    eval "$(<"$2")" 2>"$3"
fi
status=$?
[[ $(complete -p agw agentworks 2>/dev/null) == "$before" ]] || exit 11
[[ $(declare -f _agentworks) == "$function_before" ]] || exit 12
printf '%s\\n' "$status"
"""
    result = subprocess.run(
        [
            "bash",
            "--noprofile",
            "--norc",
            "-ic",
            driver,
            "bash",
            entrypoint,
            str(script),
            str(diagnostic),
            str(existing),
        ],
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "TERM": "xterm", "LC_ALL": "C.UTF-8"},
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"
    assert diagnostic.read_text().strip()
