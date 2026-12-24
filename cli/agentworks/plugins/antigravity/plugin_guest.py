"""Native Antigravity plugin operations executed by the selected account's Python."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from types import FrameType

# The guest launcher loads these two standard-library modules into its globals.
if __package__:
    from .plugin_catalog import catalog_capture
    from .plugin_tree import checked_name, document, manifest, opened, package_tree, unique


def storage(root: Path, limits: dict[str, int]) -> int:
    """Watch the whole operation's staging area, including Git's transport files."""
    total = count = 0
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    count += 1
                    if count > limits["members"] * 3 + 128:
                        raise ValueError("staging directory entry limit reached")
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(Path(entry.path))
                    else:
                        total += info.st_size
                        if total > limits["storage_bytes"]:
                            raise ValueError("staging storage limit reached")
        except FileNotFoundError:
            # Git renames transient locks and packs during acquisition.
            continue
    return total


def bounded_output(argv: list[str], cwd: Path, directory: Path, limit: int, env: dict[str, str] | None = None) -> bytes:
    with tempfile.TemporaryFile(dir=directory) as stream:
        # Bound the temporary file while the command writes its output.
        import resource

        def limit_output() -> None:
            resource.setrlimit(resource.RLIMIT_FSIZE, (limit + 1, limit + 1))

        subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.DEVNULL,
            check=True,
            cwd=cwd,
            env=env,
            preexec_fn=limit_output,
        )
        stream.seek(0)
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("command output exceeded its bound")
    return data


def checkout(url: str, package: Path, scratch: Path, limits: dict[str, int]) -> None:
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "/bin/false",
        "SSH_ASKPASS": "/bin/false",
        "GCM_INTERACTIVE": "Never",
    }
    for key in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
    ):
        env.pop(key, None)
    args = [
        "git",
        "-c",
        "core.hooksPath=/dev/null",
        "clone",
        "--depth=1",
        "--single-branch",
        "--no-tags",
        "--no-recurse-submodules",
        "--template=",
        "--",
        url,
        str(package),
    ]
    with subprocess.Popen(
        args,
        cwd=scratch,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as proc:
        try:
            while proc.poll() is None:
                storage(scratch, limits)
                time.sleep(0.05)
            if proc.returncode:
                raise ValueError("Git acquisition failed")
            storage(scratch, limits)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
    # A shallow clone intentionally omits submodule checkouts. Do not install
    # such a tree as though it contained the complete declared package.
    index_limit = min(limits["member_bytes"], limits["storage_bytes"] - storage(scratch, limits))
    index = bounded_output(["git", "ls-files", "--stage", "-z"], package, scratch, index_limit, env)
    if index.count(b"\0") > limits["members"] or any(row.startswith(b"160000 ") for row in index.split(b"\0")):
        raise ValueError("unsupported Git package index")
    shutil.rmtree(package / ".git")


def capture(source: str, slot: Path, home: Path, scratch: Path, limits: dict[str, int]) -> dict[str, str]:
    remaining = {**limits, "storage_bytes": limits["storage_bytes"] - storage(scratch, limits)}
    expected = None
    if source.startswith("https://"):
        checkout(source, slot, scratch, limits)
    elif source.startswith("/"):
        local = Path(source)
        for boundary in (home / ".gemini/config/plugins", scratch):
            if local.is_relative_to(boundary) or boundary.is_relative_to(local):
                raise ValueError("source overlaps managed paths")
        manifest(local, limits["member_bytes"])
        slot.mkdir(mode=0o755)
        package_tree(local, remaining, slot)
    else:
        slot.mkdir(mode=0o755)
        expected = catalog_capture(source, slot, remaining)
    name, version = manifest(slot, limits["member_bytes"])
    if expected is not None and (name, version) != expected:
        raise ValueError("catalog manifest mismatch")
    digest, package_digest = package_tree(slot, remaining, reject_lfs_pointers=True)
    storage(scratch, limits)
    return {"name": name, "digest": digest, "package_digest": package_digest}


def metadata(config: Path, name: str, limits: dict[str, int]) -> tuple[bool, bool]:
    try:
        imports = document(config / "import_manifest.json", limits["member_bytes"], shared=True)
    except FileNotFoundError:
        imports = {"imports": None}
    try:
        settings = document(config / "config.json", limits["member_bytes"], shared=True)
    except FileNotFoundError:
        settings = {}
    rows = imports["imports"]
    if rows is None:
        rows = []
    if not isinstance(rows, list) or len(rows) > limits["members"]:
        raise ValueError("invalid imports")
    names: set[str] = set()
    for row in rows:
        registered = checked_name(row["name"])
        if registered in names or ("source" in row and not isinstance(row["source"], str)):
            raise ValueError("ambiguous imports")
        if registered == name and row.get("source") != "antigravity":
            raise ValueError("foreign import")
        # Native list prunes imports when their personal package directory is missing.
        with opened(config / "plugins" / registered, directory=True):
            pass
        names.add(registered)
    plugins = settings.get("plugins", {})
    if not isinstance(plugins, dict) or any(not isinstance(v, dict) for v in plugins.values()):
        raise ValueError("invalid plugin settings")
    return name in names, name in plugins


def observe(name: str, config: Path, scratch: Path, limits: dict[str, int]) -> dict[str, Any]:
    path = config / "plugins" / name
    imports, settings = metadata(config, name, limits)
    enabled = None
    data = bounded_output(["agy", "plugin", "list", "--json"], scratch, scratch, limits["member_bytes"])
    rows = json.loads(data, object_pairs_hook=unique)
    if not isinstance(rows, list) or len(rows) > limits["members"]:
        raise ValueError("invalid inventory")
    seen: set[str] = set()
    for row in rows:
        item = checked_name(row["name"])
        if item in seen:
            raise ValueError("ambiguous inventory")
        if row["path"] != str(config / "plugins" / item) or not isinstance(row["enabled"], bool):
            raise ValueError("invalid inventory entry")
        seen.add(item)
        if item == name:
            if row.get("source") != "antigravity":
                raise ValueError("unverifiable inventory entry")
            enabled = row["enabled"]
    try:
        with opened(path, directory=True):
            pass
    except FileNotFoundError:
        digest = package_digest = None
    else:
        digest, package_digest = package_tree(path, limits)
        if manifest(path, limits["member_bytes"])[0] != name:
            raise ValueError("installed manifest mismatch")
    return {
        "enabled": enabled,
        "digest": digest,
        "package_digest": package_digest,
        "imported": imports,
        "configured": settings,
    }


def mutate(request: dict[str, Any], config: Path, scratch: Path, limits: dict[str, int]) -> int | None:
    """Refuse stale preconditions inside the process about to invoke the native command."""
    name, op, expected = request["name"], request["op"], request["digest"]
    operand = name
    try:
        if op == "install":
            slot = scratch / str(request["slot"])
            if manifest(slot, limits["member_bytes"])[0] != name or package_tree(slot, limits).raw != expected:
                return None
            operand = str(slot)
        current = observe(name, config, scratch, limits)
        if op == "install":
            if current != {
                "enabled": None,
                "digest": None,
                "package_digest": None,
                "imported": False,
                "configured": False,
            }:
                return None
        elif current["digest"] != expected or not current["imported"] or current["enabled"] is None:
            return None
        elif op == "enable" and current["enabled"]:
            return 0
    except Exception:
        # No command was invoked. Keep this distinct from an unknown command outcome.
        return None
    return subprocess.run(
        ["agy", "plugin", op, operand],
        cwd=scratch,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode


def expired(signum: int, frame: FrameType | None) -> None:
    raise TimeoutError("guest operation deadline expired")


def main() -> None:
    request = json.load(sys.stdin)
    limits, op = request["limits"], request["op"]
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, limits["seconds"])
    os.environ.update(request["environment"])
    home, scratch = Path(request["home"]), Path(request["scratch"])
    if Path(os.environ["HOME"]) != home or not re.fullmatch(r"/tmp/agw-antigravity-[a-f0-9]{32}", str(scratch)):
        raise ValueError("unverified account")
    result: object = None
    if op == "start":
        scratch.mkdir(mode=0o700)
    else:
        info = scratch.lstat()
        if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.geteuid():
            raise ValueError("unsafe staging directory")
        if op == "finish":
            shutil.rmtree(scratch)
        elif op == "capture":
            slot = scratch / str(request["slot"])
            result = capture(request["source"], slot, home, scratch, limits)
            subprocess.run(
                ["agy", "plugin", "validate", str(slot)],
                cwd=scratch,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
        elif op == "observe":
            result = observe(request["name"], home / ".gemini/config", scratch, limits)
        elif op in ("install", "enable", "uninstall"):
            result = mutate(request, home / ".gemini/config", scratch, limits)
        else:
            raise ValueError("unknown guest operation")
    print("\nAGW_PLUGIN=" + json.dumps(result))
