"""Session lifecycle operands keep completing across batch options and names."""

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


@pytest.mark.parametrize("operation", ["start", "restart", "stop"])
def test_actual_app_exposes_variadic_names_and_batch_options(operation: str) -> None:
    command = build_spec(app).subcommands["session"].subcommands[operation]
    names = next(parameter for parameter in command.params if parameter.is_argument)
    assert names.name == "names"
    assert names.multiple
    assert not names.required
    assert names.dynamic_completer == "sessions"
    jobs = next(parameter for parameter in command.params if "--jobs" in parameter.opts)
    assert not jobs.is_flag
    yes = next(parameter for parameter in command.params if "--yes" in parameter.opts)
    assert yes.is_flag
    assert "-y" in yes.opts


@requires_posix_shell
@pytest.mark.parametrize("operation", ["start", "restart", "stop"])
def test_generated_bash_completes_repeated_names_and_post_option_slots(
    operation: str, bash_completion: tuple[str, Path]
) -> None:
    shell, loader = bash_completion
    script = f"source {shlex.quote(str(loader))}\n" + generate("bash")

    def complete(arguments: list[str]) -> list[str]:
        words = ["agw", "session", operation, *arguments]
        invocation = f"""{script}
agw() {{
    case "$*" in
        *'session list'*) printf '%s\\n' build review ;;
        *'vm list'*) printf '%s\\n' vm-one vm-two ;;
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
        ["--jobs=2", "build", "--yes", ""],
        ["--all", "--vm", "vm-one", ""],
    ):
        assert complete(arguments) == ["build", "review"]
    assert complete(["build", "--jobs", ""]) == [""]
    assert complete(["--all", "--vm", ""]) == ["vm-one", "vm-two"]
    assert {"--jobs", "--yes", "-y"} <= set(complete(["build", "-"]))


@pytest.mark.skipif(
    os.name != "posix" or shutil.which("zsh") is None,
    reason="Zsh completion requires a POSIX host with Zsh installed",
)
def test_generated_zsh_completes_repeated_names_and_post_option_slots(tmp_path: Path) -> None:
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
        setup = f"""
autoload -Uz compinit && compinit -u -D
source {shlex.quote(str(script_path))}
agw() {{
    case "$*" in
        *'session list'*) print -rl build review ;;
        *'vm list'*) print -rl vm-one vm-two ;;
    esac
}}
_describe() {{
    local array_name=$2
    print -rl -- "${{(@P)array_name}}" > {shlex.quote(str(capture))}
}}
_capture_complete() {{
    _main_complete
    [[ -e {shlex.quote(str(capture))} ]] || print -r -- > {shlex.quote(str(capture))}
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
            os.write(master, line.encode() + b"\t")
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

    for operation in ("start", "restart", "stop"):
        for suffix in ("", "build ", "build --jobs 2 ", "--jobs=2 build --yes "):
            assert complete(f"agw session {operation} {suffix}") == ["build", "review"]
        assert complete(f"agw session {operation} build --jobs ") == [""]
        assert complete(f"agw session {operation} --all --vm ") == ["vm-one", "vm-two"]


@pytest.mark.windows
@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell is not installed")
@pytest.mark.parametrize("operation", ["start", "restart", "stop"])
def test_generated_powershell_completes_repeated_names_and_post_option_slots(operation: str, tmp_path: Path) -> None:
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
    if (($args -join ' ') -like '*session list*') {{ 'build'; 'review' }}
    elseif (($args -join ' ') -like '*vm list*') {{ 'vm-one'; 'vm-two' }}
}}
function Complete([string]$line) {{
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
    first = @(Complete 'agw session {operation} ')
    repeated = @(Complete 'agw session {operation} build ')
    jobs = @(Complete 'agw session {operation} build --jobs 2 ')
    assigned = @(Complete 'agw session {operation} --jobs=2 build --yes ')
    bound = @(Complete 'agw session {operation} build --jobs ')
    vm = @(Complete 'agw session {operation} --all --vm ')
}} | ConvertTo-Json -Depth 3 -Compress
"""
    completed = subprocess.run(
        [shutil.which("pwsh") or "pwsh", "-NoProfile", "-NonInteractive", "-Command", command],
        text=True,
        capture_output=True,
        check=True,
    )
    result = json.loads(completed.stdout)
    for key in ("first", "repeated", "jobs", "assigned"):
        assert result[key] == ["build", "review"]
    assert not {"build", "review"} & set(result["bound"])
    assert result["vm"] == ["vm-one", "vm-two"]
