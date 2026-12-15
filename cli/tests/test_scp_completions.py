"""Endpoint and local-file completion uses only the read-only inventory callbacks."""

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


@pytest.mark.parametrize("kind,completer", [("vm", "scp_vms"), ("agent", "scp_agents")])
def test_copy_spec_has_two_required_operands_and_workspace(kind, completer):
    command = build_spec(app).subcommands[kind].subcommands["scp"]
    params = {param.name: param for param in command.params}
    for name in ("source", "destination"):
        assert params[name].is_argument and params[name].required
        assert params[name].dynamic_completer == completer
    assert params["workspace"].dynamic_completer == "workspaces"
    assert params["recursive"].is_flag


@requires_posix_shell
@pytest.mark.parametrize("kind", ["vm", "agent"])
def test_bash_combines_local_files_and_endpoint_prefixes_and_workspace(tmp_path, kind):
    (tmp_path / "local space").write_text("fixture")
    script = generate("bash")

    def complete(arguments: list[str]) -> list[str]:
        words = ["agw", kind, "scp", *arguments]
        source = f"""{script}
agw() {{
    case "$*" in
        '--completion-probe vm list --names-only') printf '%s\\n' box other ;;
        '--completion-probe agent list --names-only') printf '%s\\n' worker other ;;
        '--completion-probe workspace list --names-only') printf '%s\\n' project ;;
        *) exit 99 ;;
    esac
}}
COMP_WORDS=({shlex.join(words)})
COMP_CWORD={len(words) - 1}
_agentworks
printf '%s\\n' "${{COMPREPLY[@]}}"
"""
        result = subprocess.run(["bash"], input=source, text=True, capture_output=True, check=True, cwd=tmp_path)
        return result.stdout.splitlines()

    endpoint = "box:" if kind == "vm" else "worker:"
    for arguments in ([""], ["./first", ""], ["-r", "--workspace", "project", "./first", ""]):
        assert set(complete(arguments)) == {"local space", endpoint, "other:"}
    assert complete([endpoint[0]]) == [endpoint]
    assert complete([endpoint + "remote"]) == [""]
    assert complete(["--workspace", ""]) == ["project"]
    assert complete(["local"]) == ["local space"]


@pytest.mark.skipif(os.name != "posix", reason="Bash Tab completion requires a POSIX pseudo-terminal")
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("upload", [True, False])
@pytest.mark.parametrize("compopt", [True, False], ids=["native-compopt", "without-compopt"])
@pytest.mark.parametrize("directory", [False, True], ids=["file", "directory-continuation"])
def test_bash_tab_keeps_space_and_unicode_filename_in_one_argv_operand(tmp_path, kind, upload, compopt, directory):
    import pty
    import select

    filename = "Client café.txt" if kind == "vm" else "Input binary.bin"
    if directory:
        (tmp_path / filename).mkdir()
        (tmp_path / filename / "child").write_bytes(b"owned fixture")
    else:
        (tmp_path / filename).write_bytes(b"owned fixture")
    capture = tmp_path / "argv"
    startup = tmp_path / "bashrc"
    startup.write_text(
        generate("bash")
        + f"""
{"enable -n compopt" if not compopt else ""}
PS1='__AGW_PROMPT__ '
agw() {{
    case "$*" in
        '--completion-probe vm list --names-only') printf '%s\\n' box ;;
        '--completion-probe agent list --names-only') printf '%s\\n' worker ;;
        '--completion-probe workspace list --names-only') printf '%s\\n' project ;;
        *) printf '%s\\0' "$@" > {shlex.quote(str(capture))}; printf '__AGW_CAPTURED__\\n' ;;
    esac
}}
""",
        encoding="utf-8",
    )
    endpoint = "box:copy" if kind == "vm" else "worker:copy"
    prefix = [kind, "scp", "--workspace", "project"]
    first_word = filename.partition(" ")[0]
    before_tab = shlex.join(["agw", *prefix]) + " "
    if not upload:
        before_tab += f"'{endpoint}' "
    before_tab += first_word
    after_tab = ("child" if directory else "") + (f" {endpoint}\n" if upload else "\n")
    filename += "/child" if directory else ""
    expected = [*prefix, filename, endpoint] if upload else [*prefix, endpoint, filename]
    master, slave = pty.openpty()
    process = subprocess.Popen(
        ["bash", "--noprofile", "--rcfile", str(startup), "-i"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        cwd=tmp_path,
        close_fds=True,
    )
    os.close(slave)
    output = bytearray()
    try:
        deadline = time.monotonic() + 10
        while b"__AGW_PROMPT__" not in output and time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                output.extend(os.read(master, 65536))
        assert b"__AGW_PROMPT__" in output, output.decode(errors="replace")
        os.write(master, (before_tab + "\t" + after_tab).encode())
        deadline = time.monotonic() + 10
        while b"__AGW_CAPTURED__" not in output and time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                output.extend(os.read(master, 65536))
        assert b"__AGW_CAPTURED__" in output, output.decode(errors="replace")
        assert capture.read_bytes().split(b"\0") == [arg.encode() for arg in expected] + [b""]
    finally:
        os.write(master, b"exit\n")
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
        os.close(master)


@pytest.mark.skipif(os.name != "posix" or shutil.which("zsh") is None, reason="requires Zsh")
@pytest.mark.parametrize("kind,completer", [("vm", "scp_vms"), ("agent", "scp_agents")])
def test_zsh_endpoint_callback_executes_and_combines_files(tmp_path, kind, completer):
    script = generate("zsh").replace('\n_agentworks "$@"\n', "\n")
    source = f"""{script}
agw() {{
    [[ "$*" == '--completion-probe {kind} list --names-only' ]] || exit 99
    print -rl box other
}}
_files() {{ print -r 'local space' }}
compadd() {{
    local array_name=${{argv[-1]}}
    print -rl -- "${{(@P)array_name}}"
}}
_agentworks_{completer}
"""
    result = subprocess.run(["zsh", "-f"], input=source, text=True, capture_output=True, cwd=tmp_path, check=True)
    assert result.stdout.splitlines() == ["local space", "box:", "other:"]


@pytest.mark.windows
@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell is not installed")
@pytest.mark.parametrize("kind", ["vm", "agent"])
def test_powershell_combines_local_files_and_managed_prefixes(tmp_path: Path, kind):
    (tmp_path / "local-file").write_text("fixture")
    path = tmp_path / "completion.ps1"
    path.write_text(generate("powershell"), encoding="utf-8")
    escaped = str(path).replace("'", "''")
    command = f"""
function Register-ArgumentCompleter {{
    param([switch]$Native, [string[]]$CommandName, [scriptblock]$ScriptBlock)
    $script:completion = $ScriptBlock
}}
. '{escaped}'
function agw {{
    if (($args -join ' ') -eq '--completion-probe {kind} list --names-only') {{ 'box'; 'other' }}
    elseif (($args -join ' ') -eq '--completion-probe workspace list --names-only') {{ 'project' }}
    else {{ throw 'unexpected inventory callback' }}
}}
function Complete([string]$suffix) {{
    $line = 'agw {kind} scp ' + $suffix
    $tokens = $null; $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($line, [ref]$tokens, [ref]$errors)
    $commandAst = $ast.EndBlock.Statements[0].PipelineElements[0]
    $word = if ($line.EndsWith(' ')) {{ '' }} else {{ ($line -split '\\s+')[-1] }}
    @(& $script:completion $word $commandAst $line.Length | ForEach-Object {{
        if ($_ -is [System.Management.Automation.CompletionResult]) {{ $_.CompletionText }} else {{ [string]$_ }}
    }})
}}
[pscustomobject]@{{
 first = @(Complete ''); second = @(Complete './first ')
 flags = @(Complete '-r --workspace project ./first ')
 workspace = @(Complete '--workspace '); prefix = @(Complete 'bo')
}} | ConvertTo-Json -Depth 3 -Compress
"""
    result = subprocess.run(
        [shutil.which("pwsh") or "pwsh", "-NoProfile", "-NonInteractive", "-Command", command],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=True,
    )
    data = json.loads(result.stdout)
    for key in ("first", "second", "flags"):
        assert {"box:", "other:"} <= set(data[key])
        assert any("local-file" in value for value in data[key])
    assert data["workspace"] == ["project"]
    assert data["prefix"] == ["box:"]
