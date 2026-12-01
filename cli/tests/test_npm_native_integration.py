"""Exercise the native npm resolver and executables against a local registry."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import tarfile
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

from agentworks.execution.access import VMAccess
from agentworks.execution.requests import Command, RunRequest
from agentworks.execution.results import Completed, Result
from agentworks.vms.initializer.npm import run_npm_install
from tests.conftest import seed_vm_trust
from tests.phase_b_support import StepLog
from tests.vm_access_support import account_shell, local_vm_access

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "posix", reason="Linux guest npm flow")]


def _tarball(name: str, version: str, *, dependency: bool = False) -> bytes:
    manifest: dict[str, object] = {"name": name, "version": version}
    if name == "agw-npm-incompatible":
        manifest["engines"] = {"node": ">=999.0.0"}
    files = {}
    if name == "npm":
        manifest["bin"] = {"npm": "cli.js"}
        files["cli.js"] = (
            "#!/usr/bin/env node\n"
            f"if (process.argv[2] === '--version') console.log('{version}'); else process.exit(86);\n"
        )
    if dependency:
        manifest["dependencies"] = {"agw-npm-dep": "*"}
        manifest["bin"] = {"agw-npm-probe": "cli.js"}
        files["cli.js"] = (
            "#!/usr/bin/env node\n"
            "console.log(require('./package.json').version + ':' + require('agw-npm-dep/package.json').version);\n"
        )
    files["package.json"] = json.dumps(manifest)
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for path, content in files.items():
            data = content.encode()
            entry = tarfile.TarInfo(f"package/{path}")
            entry.size = len(data)
            entry.mode = 0o755 if path == "cli.js" else 0o644
            archive.addfile(entry, io.BytesIO(data))
    return output.getvalue()


@pytest.fixture
def registry():
    tarballs = {
        (name, version): _tarball(name, version, dependency=name == "agw-npm-tool")
        for name in ("agw-npm-tool", "agw-npm-dep", "npm", "agw-npm-incompatible")
        for version in ("1.0.0", "2.0.0")
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            path = unquote(urlsplit(self.path).path).strip("/")
            name = path.split("/", 1)[0]
            if name not in {"agw-npm-tool", "agw-npm-dep", "npm", "agw-npm-incompatible"}:
                self.send_error(404)
                return
            if "/-/" in path:
                version = path.rsplit("-", 1)[-1].removesuffix(".tgz")
                body = tarballs[(name, version)]
                content_type = "application/octet-stream"
            else:
                versions = {}
                for version in ("1.0.0", "2.0.0"):
                    archive = tarballs[(name, version)]
                    metadata: dict[str, object] = {
                        "name": name,
                        "version": version,
                        "dist": {
                            "tarball": f"http://127.0.0.1:{server.server_port}/{name}/-/{name}-{version}.tgz",
                            "integrity": "sha512-" + base64.b64encode(hashlib.sha512(archive).digest()).decode(),
                        },
                    }
                    if name == "agw-npm-tool":
                        metadata["dependencies"] = {"agw-npm-dep": "*"}
                        metadata["bin"] = {"agw-npm-probe": "cli.js"}
                    elif name == "npm":
                        metadata["bin"] = {"npm": "cli.js"}
                    elif name == "agw-npm-incompatible":
                        metadata["engines"] = {"node": ">=999.0.0"}
                    versions[version] = metadata
                body = json.dumps(
                    {
                        "name": name,
                        "dist-tags": {"latest": "2.0.0"},
                        "versions": versions,
                        "time": {
                            "1.0.0": "2000-01-01T00:00:00.000Z",
                            "2.0.0": datetime.now(UTC).isoformat(),
                        },
                    }
                ).encode()
                content_type = "application/json"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@dataclass
class NativeTarget:
    """Real request access and observed results for an isolated npm installation."""

    access: VMAccess
    home: Path
    npm_version: tuple[int, ...]
    log: StepLog
    results: list[tuple[RunRequest, Result]] = field(default_factory=list)

    def install(self, packages: list[str], age: int = 7) -> None:
        run_npm_install(self.access, packages, "sh", str(self.home), age, self.log)

    def probe(self, argv: list[str]) -> bytes:
        return self.access.run(Command(("sh", "-lc", shlex.join(argv)), deadline=30), check=True).stdout.strip()

    def installs(self) -> list[Result]:
        return [
            result
            for request, result in self.results
            if isinstance(request, Command) and shlex.split(request.argv[2])[:2] == ["npm", "install"]
        ]


@pytest.fixture
def native_target(tmp_path: Path, registry: str, monkeypatch: pytest.MonkeyPatch):
    npm = shutil.which("npm")
    node = shutil.which("node")
    if npm is None or node is None:
        pytest.skip("native npm and Node.js are required")
    version = subprocess.run([npm, "--version"], capture_output=True, text=True, check=True).stdout.strip()
    npm_version = tuple(int(part) for part in version.split("."))
    if npm_version < (11, 10, 0):
        pytest.skip("minimum release age requires npm >= 11.10.0")
    provisioned = tmp_path / "runtime"
    provisioned.mkdir()
    # Resolve host runtime-manager shims and shell wrappers before isolating HOME.
    # The request then runs the actual CLI without host configuration or shims.
    node_binary = subprocess.run(
        [node, "-p", "process.execPath"], capture_output=True, text=True, check=True
    ).stdout.strip()
    npm_script = Path(npm).resolve()
    if npm_script.suffix != ".js":
        global_root = subprocess.run(
            [npm, "root", "--global"], capture_output=True, text=True, check=True
        ).stdout.strip()
        npm_script = Path(global_root) / "npm/bin/npm-cli.js"
    assert npm_script.is_file(), f"cannot resolve the selected npm CLI: {npm_script}"
    (provisioned / "npm").symlink_to(npm_script)
    (provisioned / "node").symlink_to(node_binary)
    npmrc = tmp_path / ".npmrc"
    npmrc.write_text(f"registry={registry}\ncache={tmp_path / 'cache'}\naudit=false\nfund=false\n")
    (tmp_path / ".profile").write_text(
        f'export PATH={shlex.quote(str(tmp_path / ".local/bin"))}:{shlex.quote(str(provisioned))}:"$PATH"\n'
        f"export NPM_CONFIG_USERCONFIG={shlex.quote(str(npmrc))}\n"
    )
    log = StepLog()
    results: list[tuple[RunRequest, Result]] = []
    seed_vm_trust("local")
    access = local_vm_access(
        monkeypatch,
        home=tmp_path,
        shell=account_shell(tmp_path),
        log=lambda request, result: results.append((request, result)),
    )
    target = NativeTarget(access, tmp_path, npm_version, log, results)
    # Fail on broken runtime prerequisites before any negative resolver assertion.
    assert target.probe(["npm", "--version"]) == version.encode()
    assert target.probe(["npm", "config", "get", "registry"]) == registry.encode()
    assert target.probe(["node", "-p", "process.execPath"]) == node_binary.encode()
    return target


def test_native_npm_filters_direct_and_transitive_releases_and_reinitializes(native_target: NativeTarget) -> None:
    for _ in range(2):
        native_target.install(["agw-npm-tool@latest"])
        assert native_target.probe([str(native_target.home / ".local/bin/agw-npm-probe")]) == b"1.0.0:1.0.0"
    assert not native_target.log.has_warnings


def test_native_npm_refuses_new_explicit_pin(native_target: NativeTarget) -> None:
    native_target.install(["agw-npm-tool@2.0.0"])
    assert len(native_target.log.warned) == 1
    [result] = native_target.installs()
    assert isinstance(result.completion, Completed) and result.completion.status != 0
    assert b"ETARGET" in result.stderr
    assert not (native_target.home / ".local/bin/agw-npm-probe").exists()


def test_native_npm_zero_age_allows_current_release(native_target: NativeTarget) -> None:
    native_target.install(["agw-npm-tool@2.0.0"], age=0)
    assert native_target.probe([str(native_target.home / ".local/bin/agw-npm-probe")]) == b"2.0.0:2.0.0"
    assert not native_target.log.has_warnings


def test_native_npm_reinit_with_stricter_age_reconciles_existing_install(native_target: NativeTarget) -> None:
    native_target.install(["agw-npm-tool@latest"], age=0)
    native_target.install(["agw-npm-tool@latest"])
    assert native_target.probe([str(native_target.home / ".local/bin/agw-npm-probe")]) == b"1.0.0:1.0.0"
    assert not native_target.log.has_warnings


def test_native_npm_age_limit_overrides_inherited_exclusions(native_target: NativeTarget) -> None:
    if native_target.npm_version < (11, 17, 0):
        pytest.skip("this npm does not support age exclusions")
    with (native_target.home / ".npmrc").open("a") as stream:
        stream.write("min-release-age-exclude[]=*\nbefore=2999-01-01\n")
    native_target.install(["agw-npm-tool@latest"])
    assert native_target.probe([str(native_target.home / ".local/bin/agw-npm-probe")]) == b"1.0.0:1.0.0"
    assert not native_target.log.has_warnings


def test_native_npm_replacement_without_age_support_stops_remaining_installs(native_target: NativeTarget) -> None:
    native_target.install(["npm@1.0.0", "agw-npm-tool@latest"])
    assert native_target.probe(["npm", "--version"]) == b"1.0.0"
    assert not (native_target.home / ".local/bin/agw-npm-probe").exists()
    assert len(native_target.log.warned) == 1
    assert len(native_target.installs()) == 1


def test_native_npm_rejects_incompatible_node_even_with_user_force_enabled(native_target: NativeTarget) -> None:
    with (native_target.home / ".npmrc").open("a") as stream:
        stream.write("force=true\nengine-strict=false\n")
    native_target.install(["agw-npm-incompatible@1.0.0"])
    assert len(native_target.log.warned) == 1
    [result] = native_target.installs()
    assert b"EBADENGINE" in result.stderr
    assert not (native_target.home / ".local/lib/node_modules/agw-npm-incompatible").exists()
