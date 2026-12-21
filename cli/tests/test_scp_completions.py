"""Endpoint and local-file completion uses only the read-only inventory callbacks."""

from __future__ import annotations

import contextlib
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
from tests.conftest import requires_posix_shell, requires_symlinks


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
def test_bash_combines_local_files_and_endpoint_prefixes_and_workspace(tmp_path, kind, bash_completion):
    (tmp_path / "local space").write_text("fixture")
    shell, loader = bash_completion
    script = f"source {shlex.quote(str(loader))}\n" + generate("bash")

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
COMP_LINE={shlex.quote(" ".join(words))}
COMP_POINT=${{#COMP_LINE}}
_agentworks
printf '%s\\n' "${{COMPREPLY[@]}}"
"""
        result = subprocess.run([shell], input=source, text=True, capture_output=True, check=True, cwd=tmp_path)
        return result.stdout.splitlines()

    endpoint = "box:" if kind == "vm" else "worker:"
    for arguments in ([""], ["./first", ""], ["-r", "--workspace", "project", "./first", ""]):
        assert set(complete(arguments)) == {"local space", endpoint, "other:"}
    assert complete([endpoint[0]]) == [endpoint]
    assert complete([endpoint + "remote"]) == [""]
    assert complete(["--workspace", ""]) == ["project"]
    assert complete(["local"]) == ["local space"]


@requires_posix_shell
@pytest.mark.parametrize("kind", ["vm", "agent"])
def test_bash_empty_inventory_keeps_only_local_candidates(tmp_path, kind, bash_completion):
    (tmp_path / "local space").write_bytes(b"fixture")
    shell, loader = bash_completion
    script = f"source {shlex.quote(str(loader))}\n" + generate("bash")
    script += f"""
agw() {{ return 0; }}
COMP_WORDS=(agw {kind} scp '')
COMP_CWORD=3
COMP_LINE='agw {kind} scp '
COMP_POINT=${{#COMP_LINE}}
_agentworks
printf '%s\\n' "${{COMPREPLY[@]}}"
"""
    result = subprocess.run([shell], input=script, text=True, capture_output=True, check=True, cwd=tmp_path)
    assert result.stdout.splitlines() == ["local space"]


def _bash_tab_argv(tmp_path: Path, line: str, completion: tuple[str, Path]) -> list[bytes]:
    """Run a real Readline completion and capture the command's parsed operands."""
    import pty
    import select

    environment = {"PATH": os.environ["PATH"], "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "xterm"}
    for name, leaf in (
        ("HOME", "home"),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_STATE_HOME", "state"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_CACHE_HOME", "cache"),
        ("TMPDIR", "tmp"),
    ):
        path = tmp_path / leaf
        path.mkdir(mode=0o700)
        environment[name] = str(path)
    shell, loader = completion
    capture = tmp_path / "argv"
    startup = tmp_path / "bashrc"
    startup.write_text(
        f"source {shlex.quote(str(loader))}\n"
        + generate("bash")
        + f"""
PS1='__AGW_PROMPT__ '
agw() {{
    case "$*" in
        '--completion-probe vm list --names-only') printf '%s\\n' box ;;
        '--completion-probe agent list --names-only') printf '%s\\n' worker ;;
        '--completion-probe workspace list --names-only') printf '%s\\n' project ;;
        *) printf '%s\\0' "$@" > {shlex.quote(str(capture))}; printf '__AGW_CAPTURED__\\n' ;;
    esac
}}
agentworks() {{ agw "$@"; }}
""",
        encoding="utf-8",
    )
    master, slave = pty.openpty()
    process = subprocess.Popen(
        [shell, "--noprofile", "--rcfile", str(startup), "-i"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        cwd=tmp_path,
        env=environment,
        close_fds=True,
    )
    os.close(slave)
    output = bytearray()
    actual = []
    try:
        deadline = time.monotonic() + 10
        while b"__AGW_PROMPT__" not in output and time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                output.extend(os.read(master, 65536))
        assert b"__AGW_PROMPT__" in output, output.decode(errors="replace")
        os.write(master, line.encode())
        deadline = time.monotonic() + 10
        while b"__AGW_CAPTURED__" not in output and time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                output.extend(os.read(master, 65536))
        assert b"__AGW_CAPTURED__" in output, output.decode(errors="replace")
        actual = capture.read_bytes().split(b"\0")[:-1]
        return actual
    finally:
        with contextlib.suppress(OSError):
            os.write(master, b"exit\n")
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
        os.close(master)
        (tmp_path / "pty-evidence.json").write_text(
            json.dumps(
                {
                    "shell": shell,
                    "loader": str(loader),
                    "line": line,
                    "actual_argv": [arg.decode() for arg in actual],
                    "child_exit": process.returncode,
                    "transcript": output.decode(errors="replace"),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )


@pytest.mark.skipif(os.name != "posix", reason="Bash Tab completion requires a POSIX pseudo-terminal")
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("upload", [True, False])
@pytest.mark.parametrize("alias", ["agw", "agentworks"])
@pytest.mark.parametrize("directory", [False, True], ids=["file", "directory-continuation"])
def test_bash_tab_keeps_space_and_unicode_filename_in_one_argv_operand(
    tmp_path, kind, upload, alias, directory, bash_completion
):
    filename = "Client café.txt" if kind == "vm" else "Input binary.bin"
    if directory:
        (tmp_path / filename).mkdir()
        (tmp_path / filename / "child").write_bytes(b"owned fixture")
    else:
        (tmp_path / filename).write_bytes(b"owned fixture")
    endpoint = "box:copy" if kind == "vm" else "worker:copy"
    prefix = [kind, "scp", "--workspace", "project"]
    before_tab = shlex.join([alias, *prefix]) + " "
    if not upload:
        before_tab += f"{endpoint} "
    before_tab += filename.partition(" ")[0]
    after_tab = ("child" if directory else "") + (f" {endpoint}\n" if upload else "\n")
    filename += "/child" if directory else ""
    expected = [*prefix, filename, endpoint] if upload else [*prefix, endpoint, filename]
    assert _bash_tab_argv(tmp_path, before_tab + "\t" + after_tab, bash_completion) == [
        arg.encode() for arg in expected
    ]


@pytest.mark.skipif(os.name != "posix", reason="Bash Tab completion requires a POSIX pseudo-terminal")
@pytest.mark.parametrize("alias", ["agw", "agentworks"])
@pytest.mark.parametrize("kind", ["vm", "agent"])
@pytest.mark.parametrize("directory", [False, True], ids=["file", "directory-continuation"])
@pytest.mark.parametrize("remote_path", ["remote", ""], ids=["remote-path", "empty-remote-path"])
def test_bash_tab_completes_local_download_after_unquoted_remote_path(
    tmp_path, alias, kind, directory, remote_path, bash_completion
):
    filename = "Client café.txt"
    if directory:
        (tmp_path / filename).mkdir()
        (tmp_path / filename / "child").write_bytes(b"fixture")
        filename += "/child"
    else:
        (tmp_path / filename).write_bytes(b"fixture")
    remote = ("box:" if kind == "vm" else "worker:") + remote_path
    line = f"{alias} {kind} scp {remote} Client\t" + ("child" if directory else "") + "\n"
    expected = [kind, "scp", remote, filename]
    assert _bash_tab_argv(tmp_path, line, bash_completion) == [arg.encode() for arg in expected]


@pytest.mark.skipif(os.name != "posix", reason="Bash Tab completion requires a POSIX pseudo-terminal")
@pytest.mark.parametrize("alias", ["agw", "agentworks"])
@pytest.mark.parametrize(
    "loader",
    [Path("/usr/share/bash-completion/bash_completion"), Path("/etc/bash_completion")],
    ids=["shared-loader", "system-loader"],
)
@pytest.mark.parametrize(
    "case,line,expected",
    [
        (
            "workspace",
            "vm scp --workspace pro\t ./file box:copy\n",
            ["vm", "scp", "--workspace", "project", "./file", "box:copy"],
        ),
        ("entity", "vm start bo\t\n", ["vm", "start", "box"]),
        ("subcommand", "vm sc\t ./file box:copy\n", ["vm", "scp", "./file", "box:copy"]),
        ("restore", "database restore Client\t\n", ["database", "restore", "Client café.txt"]),
        (
            "known-hosts",
            "vm import-host-keys --known-hosts Client\t\n",
            ["vm", "import-host-keys", "--known-hosts", "Client café.txt"],
        ),
        ("ambiguous", "vm scp Sha\t\tone\t box:copy\n", ["vm", "scp", "Shared one.txt", "box:copy"]),
        ("single-quote", "vm scp 'Client\t box:copy\n", ["vm", "scp", "Client café.txt", "box:copy"]),
        ("double-quote", 'vm scp "Client\t box:copy\n', ["vm", "scp", "Client café.txt", "box:copy"]),
        ("trailing-separator", "vm scp Plain/ki\t box:copy\n", ["vm", "scp", "Plain/kid.txt", "box:copy"]),
    ],
)
def test_bash_tab_preserves_other_completion_consumers(tmp_path, alias, loader, case, line, expected, bash_completion):
    if not loader.is_file():
        pytest.skip("standard loader entry point is not installed")
    for name in ("project", "box", "scp", "Plain"):
        (tmp_path / name).mkdir()
    for name in ("Client café.txt", "Shared one.txt", "Shared two.txt", "Plain/kid.txt"):
        (tmp_path / name).write_bytes(b"owned fixture")
    assert _bash_tab_argv(tmp_path, alias + " " + line, (bash_completion[0], loader)) == [
        arg.encode() for arg in expected
    ]


@requires_posix_shell
@requires_symlinks
@pytest.mark.parametrize("alias", ["agw", "agentworks"])
def test_bash_tab_continues_directory_symlinks(tmp_path, alias, bash_completion):
    target = tmp_path / "target"
    target.mkdir()
    (target / "child").write_bytes(b"owned fixture")
    (tmp_path / "Alias dir").symlink_to(target, target_is_directory=True)
    # Default Readline leaves directory symlinks without a slash; the user supplies it.
    assert _bash_tab_argv(tmp_path, alias + " vm scp Alias\t/child box:copy\n", bash_completion) == [
        b"vm",
        b"scp",
        b"Alias dir/child",
        b"box:copy",
    ]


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
    if (($args -join ' ') -eq '--completion-probe {kind} list --names-only') {{ 'box'; 'other'; 'a'; 'Z'; '7' }}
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
        assert {"box:", "other:", "7:"} <= set(data[key])
        for endpoint in ("a:", "Z:"):
            assert (endpoint in data[key]) == (os.name != "nt")
        assert any("local-file" in value for value in data[key])
    assert data["workspace"] == ["project"]
    assert data["prefix"] == ["box:"]
