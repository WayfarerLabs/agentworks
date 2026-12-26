"""Agent reinit completion follows variadic operands and valued filter options."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from agentworks.cli import app
from agentworks.completions import generate
from agentworks.completions.spec import build_spec
from tests.conftest import requires_posix_shell


def test_actual_app_exposes_repeatable_names_and_filter_candidates() -> None:
    command = build_spec(app).subcommands["agent"].subcommands["reinit"]
    parameters = {parameter.name: parameter for parameter in command.params}
    names = parameters["names"]
    assert names.is_argument and names.multiple and not names.required
    assert names.dynamic_completer == "agents"
    for name, completer in (
        ("vm", "vms"),
        ("template", "agent_templates"),
        ("inherits_from_template", "agent_templates"),
        ("update_template", "agent_templates"),
    ):
        parameter = parameters[name]
        assert not parameter.is_flag and not parameter.is_argument
        assert parameter.dynamic_completer == completer
    assert not parameters["jobs"].is_flag
    assert parameters["yes"].is_flag and "-y" in parameters["yes"].opts
    assert parameters["all_agents"].is_flag
    assert parameters["spec"].dynamic_completer is None


@requires_posix_shell
def test_bash_completes_names_after_operands_flags_and_filter_values(bash_completion: tuple[str, Path]) -> None:
    shell, loader = bash_completion
    script = f"source {shlex.quote(str(loader))}\n" + generate("bash")

    def complete(arguments: list[str]) -> list[str]:
        words = ["agw", "agent", "reinit", *arguments]
        invocation = f"""{script}
agw() {{
    case "$*" in
        *'agent list'*) printf '%s\\n' build review ;;
        *'vm list'*) printf '%s\\n' vm-one vm-two ;;
        *'resource list --kind agent-template'*) printf '%s\\n' agent-template/base agent-template/dev ;;
    esac
}}
COMP_WORDS=({shlex.join(words)})
COMP_CWORD={len(words) - 1}
COMP_LINE={shlex.quote(" ".join(words))}
COMP_POINT=${{#COMP_LINE}}
_agentworks
printf '%s\\n' "${{COMPREPLY[@]}}"
"""
        completed = subprocess.run([shell], input=invocation, text=True, capture_output=True, check=True)
        return completed.stdout.splitlines()

    for arguments in (
        [""],
        ["build", ""],
        ["build", "--jobs", "2", ""],
        ["--jobs=2", "build", "-y", ""],
        ["--all", "--vm", "vm-one,vm-two", "--template", "base,dev", ""],
        ["--all", "--inherits-from-template", "base,dev", ""],
    ):
        assert complete(arguments) == ["build", "review"]
    assert complete(["build", "--jobs", ""]) == [""]
    assert complete(["build", "--spec", ""]) == [""]
    assert complete(["--all", "--vm", ""]) == ["vm-one", "vm-two"]
    for option in ("--template", "--inherits-from-template", "--update-template"):
        assert complete([option, ""]) == ["base", "dev"]
    assert {"--all", "--jobs", "--yes", "-y", "--inherits-from-template"} <= set(complete(["build", "-"]))


@pytest.mark.skipif(os.name != "posix" or shutil.which("zsh") is None, reason="requires POSIX and Zsh")
def test_zsh_completes_names_and_filter_value_slots(tmp_path: Path) -> None:
    import pty
    import select

    script = generate("zsh").replace('\n_agentworks "$@"\n', "\ncompdef _agentworks agw agentworks\n")
    script_path = tmp_path / "_agentworks"
    script_path.write_text(script, encoding="utf-8")

    def complete(line: str) -> list[str]:
        capture = tmp_path / "candidates"
        capture.unlink(missing_ok=True)
        master, slave = pty.openpty()
        process = subprocess.Popen(
            [shutil.which("zsh") or "zsh", "-f"],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
        os.close(slave)
        quoted_capture = shlex.quote(str(capture))
        setup = f"""
autoload -Uz compinit && compinit -u -D
source {shlex.quote(str(script_path))}
agw() {{
    case "$*" in
        *'agent list'*) print -rl build review ;;
        *'vm list'*) print -rl vm-one vm-two ;;
        *'resource list --kind agent-template'*) print -rl agent-template/base agent-template/dev ;;
    esac
}}
_describe() {{
    local array_name=$2
    print -rl -- "${{(@P)array_name}}" > {quoted_capture}
}}
_capture_complete() {{
    _main_complete
    [[ -e {quoted_capture} ]] || print -r -- > {quoted_capture}
}}
zle -C capture-complete complete-word _capture_complete
bindkey '^I' capture-complete
print -r -- __READY__
"""
        try:
            os.write(master, setup.encode())
            output = b""
            deadline = time.monotonic() + 5
            while b"__READY__" not in output and time.monotonic() < deadline:
                ready, _, _ = select.select([master], [], [], 0.1)
                if ready:
                    output += os.read(master, 65536)
            assert b"__READY__" in output
            os.write(master, f"agw agent reinit {line}".encode() + b"\t")
            deadline = time.monotonic() + 5
            while not capture.exists() and time.monotonic() < deadline:
                ready, _, _ = select.select([master], [], [], 0.02)
                if ready:
                    os.read(master, 65536)
            assert capture.exists(), f"completion did not finish for {line!r}"
        finally:
            os.write(master, b"\x03exit\n")
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1)
            os.close(master)
        return capture.read_text(encoding="utf-8").splitlines()

    for suffix in (
        "",
        "build ",
        "build --jobs 2 ",
        "--jobs=2 build --yes ",
        "--all --vm vm-one,vm-two --template base,dev ",
        "--all --inherits-from-template base,dev ",
    ):
        assert complete(suffix) == ["build", "review"]
    for option in ("--template", "--inherits-from-template", "--update-template"):
        assert complete(f"{option} ") == ["base", "dev"]
    assert complete("--all --vm ") == ["vm-one", "vm-two"]
    assert complete("build --jobs ") == [""]
    assert complete("build --spec ") == [""]


@pytest.mark.windows
@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell is not installed")
def test_powershell_completes_names_and_filter_value_slots(tmp_path: Path) -> None:
    script_path = tmp_path / "agentworks-completion.ps1"
    script_path.write_text(generate("powershell"), encoding="utf-8")
    quoted_path = str(script_path).replace("'", "''")
    command = f"""
function Register-ArgumentCompleter {{
    param([switch]$Native, [string[]]$CommandName, [scriptblock]$ScriptBlock)
    $script:completion = $ScriptBlock
}}
. '{quoted_path}'
function agw {{
    if (($args -join ' ') -like '*agent list*') {{ 'build'; 'review' }}
    elseif (($args -join ' ') -like '*vm list*') {{ 'vm-one'; 'vm-two' }}
    elseif (($args -join ' ') -like '*resource list --kind agent-template*') {{
        'agent-template/base'; 'agent-template/dev'
    }}
}}
function Complete([string]$suffix) {{
    $line = 'agw agent reinit ' + $suffix
    $parsedTokens = $null
    $parseErrors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseInput(
        $line, [ref]$parsedTokens, [ref]$parseErrors)
    $commandAst = $ast.EndBlock.Statements[0].PipelineElements[0]
    $word = if ($line.EndsWith(' ')) {{ '' }} else {{ ($line -split '\\s+')[-1] }}
    @(& $script:completion $word $commandAst $line.Length | ForEach-Object {{
        if ($_ -is [System.Management.Automation.CompletionResult]) {{ $_.CompletionText }}
        else {{ [string]$_ }}
    }})
}}
[pscustomobject]@{{
    first = @(Complete '')
    repeated = @(Complete 'build ')
    jobs = @(Complete 'build --jobs 2 ')
    assigned = @(Complete '--jobs=2 build --yes ')
    csv = @(Complete '--all --vm vm-one,vm-two --template base,dev ')
    inherited = @(Complete '--all --inherits-from-template base,dev ')
    bound = @(Complete 'build --jobs ')
    vm = @(Complete '--all --vm ')
    template = @(Complete '--all --template ')
    inherits = @(Complete '--all --inherits-from-template ')
    update = @(Complete 'build --update-template ')
    flags = @(Complete 'build -')
}} | ConvertTo-Json -Depth 3 -Compress
"""
    completed = subprocess.run(
        [shutil.which("pwsh") or "pwsh", "-NoProfile", "-NonInteractive", "-Command", command],
        text=True,
        capture_output=True,
        check=True,
    )
    result = json.loads(completed.stdout)
    for key in ("first", "repeated", "jobs", "assigned", "csv", "inherited"):
        assert result[key] == ["build", "review"]
    assert not {"build", "review"} & set(result["bound"])
    assert result["vm"] == ["vm-one", "vm-two"]
    for key in ("template", "inherits", "update"):
        assert result[key] == ["base", "dev"]
    assert {"--all", "--jobs", "--yes", "-y"} <= set(result["flags"])
