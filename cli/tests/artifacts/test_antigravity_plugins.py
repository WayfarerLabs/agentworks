"""Native Antigravity package ownership through actual account setup and guarded guest requests."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING

import pytest

from agentworks.artifacts.routing import inspect_owner_artifacts
from agentworks.capabilities.harness_integration.settings import SettingsMapping
from agentworks.errors import ConfigError, UserAbort
from agentworks.execution import cancellation
from agentworks.execution.requests import Bytes, Command, PythonProgram
from agentworks.execution.results import Result, Unknown, UnknownReason
from agentworks.harness_setup.model import NativeClaim, NativeSetupState
from agentworks.harness_setup.state import write_native_setup
from agentworks.package_sources import CaptureLimits
from agentworks.plugins.antigravity.harness_integration import AntigravityIntegration
from agentworks.plugins.antigravity.native_plugins import Guest
from agentworks.plugins.antigravity.plugin_tree import package_tree
from agentworks.plugins.antigravity.setup import AntigravityUserConfig, user_init
from agentworks.schema import CapabilityConfig
from tests.artifacts._fixtures import received
from tests.artifacts.test_antigravity_setup import prior
from tests.artifacts.test_native_mcp import server
from tests.artifacts.test_routing import graph
from tests.native_setup_fixtures import LocalFixtureAccount, invocation

if TYPE_CHECKING:
    from agentworks.capabilities.harness_integration.setup import UserSetupInvocation


_AGY = r"""#!/usr/bin/python3
import json, os, shutil, sys
from pathlib import Path
home = Path(os.environ['HOME'])
config = home / '.gemini/config'
plugins = config / 'plugins'
registry = config / 'import_manifest.json'
settings = config / 'config.json'
def read(path, fallback):
    return json.loads(path.read_bytes()) if path.exists() else fallback
def manifest(path):
    local = path / '.antigravity-plugin/plugin.json'
    return read(local if local.exists() else path / 'plugin.json', {})
rows = read(registry, {'imports': []})['imports'] or []
document = read(settings, {'plugins': {}})
options = document['plugins']
op, arg = sys.argv[2:]
behavior = os.environ.get('NATIVE_TEST', '')
if op == 'validate':
    sys.exit(1 if (Path(arg) / 'invalid-native').exists() else 0)
if op == 'list':
    with (home/'lists').open('a') as log:
        print(op, file=log)
    paths = list(plugins.iterdir()) if plugins.is_dir() else []
    names = {p.name for p in paths}
    present = [r for r in rows if r['name'] in names]
    if present != rows:
        registry.write_text(json.dumps({'imports': present or None}))
    sources = {r['name']: r['source'] for r in present if 'source' in r}
    inventory = []
    for path in paths:
        if path.is_dir():
            item = {'name': path.name, 'path': str(path), 'enabled': options.get(path.name, {}).get('enabled', True)}
            if path.name in sources:
                item['source'] = sources[path.name]
            inventory.append(item)
    print(json.dumps(inventory))
    sys.exit()
with (home/'calls').open('a') as log:
    print(op, arg, file=log)
if op == 'install':
    source = Path(arg)
    name = manifest(source)['name']
    dest = plugins / name
    plugins.mkdir(parents=True, exist_ok=True)
    for directory, _, files in os.walk(source):
        target = dest / Path(directory).relative_to(source)
        target.mkdir(mode=0o755)
        for filename in files:
            shutil.copy2(Path(directory) / filename, target / filename)
    if behavior == 'file-mode':
        resource = dest / 'content'
        resource.chmod(resource.stat().st_mode ^ 0o010)
    if behavior == 'partial':
        (dest / 'content').unlink()
    rows.append({'name': name, 'source': 'antigravity'})
    if behavior in ('disabled', 'enableable'):
        options[name] = {'enabled': False}
elif op == 'enable':
    if behavior == 'disabled':
        sys.exit(1)
    options[arg] = {'enabled': True}
elif op == 'uninstall':
    shutil.rmtree(plugins / arg)
    if behavior != 'keep-import':
        rows = [r for r in rows if r['name'] != arg]
    if behavior != 'keep-config':
        options.pop(arg, None)
registry.write_text(json.dumps({'imports': rows or None}))
settings.write_text(json.dumps(document))
sys.exit(1 if behavior in ('failed-install','partial') else 0)
"""


@pytest.fixture
def guest(tmp_path, db):
    if sys.platform != "linux":
        pytest.skip("Linux guest programs")
    account = LocalFixtureAccount(tmp_path / "account")
    # Exercise native directory creation under the managed account umask.
    with (account.home / ".profile").open("a") as profile:
        profile.write("umask 027\n")
    if "system.posix_acl_default" in os.listxattr(account.home):
        os.removexattr(account.home, "system.posix_acl_default")
    agy = account.home / ".local/bin/agy"
    agy.parent.mkdir(parents=True)
    agy.write_text(_AGY)
    agy.chmod(0o755)
    claims: list[tuple[NativeClaim, ...]] = []
    reports: list[str] = []
    vm = db.insert_vm("vm", "site", "vm", template="fixture")
    call = replace(invocation(account, claims), vm=vm, report_incomplete=reports.append)
    return account, call, claims, reports


def package(location: Path, name: str = "sample", *, nested: bool = False) -> Path:
    location.mkdir(parents=True)
    (location / "plugin.json").write_text(json.dumps({"name": "other" if nested else name, "version": "1"}))
    if nested:
        (location / ".antigravity-plugin").mkdir()
        (location / ".antigravity-plugin").chmod(0o755)
        (location / ".antigravity-plugin/plugin.json").write_text(json.dumps({"name": name, "version": "1"}))
    (location / "content").write_text("payload")
    return location


def setup(call: UserSetupInvocation, *sources: str) -> None:
    user_init(call, config=AntigravityUserConfig(plugins=list(sources)))


def test_idempotence_composition_and_cleanup(guest):
    account, call, history, reports = guest
    source = package(account.home / "source", nested=True)
    empty = source / "empty"
    empty.mkdir()
    empty.chmod(0o701)
    (source / "content").chmod(0o651)
    config = AntigravityUserConfig(plugins=["./source"])
    user_init(replace(call, artifacts=received(server())), config=config)
    assert not reports
    assert [c.role for c in history[-1]] == ["plugin", "artifact-mcp-server"]
    claim, mcp = history[-1]
    assert claim.identifier == "sample" and Path(claim.destination, "content").read_text() == "payload"
    installed = Path(claim.destination)
    assert stat.S_IMODE((installed / ".antigravity-plugin").stat().st_mode) == 0o750
    assert stat.S_IMODE((installed / "empty").stat().st_mode) == 0o750
    assert (installed / "content").stat().st_mode & 0o111 == 0o011
    limits = asdict(CaptureLimits())
    recorded = package_tree(installed, limits)
    original = package_tree(source, limits)
    assert recorded.raw == claim.sha256 and recorded.raw != original.raw and recorded.package == original.package
    source.rename(account.home / "inaccessible")
    user_init(replace(call, artifacts=received(server()), prior=prior(claims=history[-1])), config=config)
    assert not reports and len((account.home / "calls").read_text().splitlines()) == 1
    user_init(replace(call, prior=prior(claims=history[-1])), config=config, retiring=True)
    assert history[-2:] == [(mcp,), ()]
    assert not Path(claim.destination).exists() and not reports
    assert json.loads((installed.parent.parent / "import_manifest.json").read_bytes())["imports"] is None
    assert "sample" not in json.loads((installed.parent.parent / "config.json").read_bytes())["plugins"]


@pytest.mark.parametrize("mode", ["partial", "file-mode", "failed-install", "disabled", "enableable"])
def test_failed_command_owns_only_complete_package_and_stops_before_enable_on_failed_checkpoint(guest, mode):
    account, call, history, reports = guest
    package(account.home / "source", nested=True)
    setup(replace(call, environment={"NATIVE_TEST": mode}), "~/source")
    assert bool(reports) == (mode != "enableable")
    assert bool(history) == (mode not in ("partial", "file-mode"))
    operations = [line.split()[0] for line in (account.home / "calls").read_text().splitlines()]
    assert operations == (["install", "enable"] if mode in ("disabled", "enableable") else ["install"])
    if mode == "enableable":
        settings = account.home / ".gemini/config/config.json"
        assert json.loads(settings.read_bytes())["plugins"]["sample"]["enabled"]
    if mode == "disabled":
        reports.clear()
        setup(replace(call, prior=prior(claims=history[-1])), "~/source")
        assert not reports and len(history) == 1


def test_checkpoint_exception_stops_every_following_native_write(guest):
    account, call, _, reports = guest
    for name in ("one", "two"):
        package(account.home / name, name)

    def fail(claims):
        raise OSError("checkpoint failure")

    with pytest.raises(OSError):
        setup(replace(call, checkpoint=fail, environment={"NATIVE_TEST": "disabled"}), "./one", "./two")
    assert (account.home / "calls").read_text().count("\n") == 1 and not reports


@pytest.mark.parametrize("matching", [True, False])
def test_unacknowledged_install_and_unowned_adoption_require_raw_match(guest, matching):
    account, call, history, reports = guest
    src = package(account.home / "tools", nested=True)
    (src / ".antigravity-plugin").chmod(0o750 if matching else 0o755)
    access = account.access()

    def answer(command):
        result = account.answer(command)
        req = command.request
        if (
            isinstance(req, PythonProgram)
            and isinstance(req.stdin, Bytes)
            and json.loads(req.stdin.data).get("op") == "install"
        ):
            assert result is not None and result.stdout.strip() == b"AGW_PLUGIN=0"
            return Result(Unknown(UnknownReason.CONNECTION))
        return result

    access.answer = answer
    setup(replace(call, access=access, files=access.files()), "./tools")
    assert reports and bool(history) == matching
    reports.clear()
    history.clear()
    setup(call, "./tools")
    assert bool(history) == matching and bool(reports) != matching
    setup(replace(call, prior=prior(claims=history[-1] if history else ())))
    installed = account.home / ".gemini/config/plugins/sample"
    assert installed.exists() != matching
    assert (account.home / "calls").read_text().count("\n") == (2 if matching else 1)


@pytest.mark.parametrize("registered", [False, True])
def test_neighbor_without_source_preserves_owned_operations(guest, registered):
    account, call, history, reports = guest
    package(account.home / "source")
    setup(call, "./source")
    (owned,) = history[-1]
    neighbor = package(Path(owned.destination).parent / "neighbor", "neighbor")
    registry = neighbor.parent.parent / "import_manifest.json"
    rows = [{"name": "neighbor"}] if registered else []
    imports = json.loads(registry.read_bytes())
    imports["imports"].extend(rows)
    registry.write_text(json.dumps(imports))
    settings = neighbor.parent.parent / "config.json"
    settings.write_text('{"plugins":{"neighbor":{"variable":"keep"}}}')
    before = registry.read_bytes(), settings.read_bytes()
    retry = replace(call, prior=prior(claims=(owned,)))
    setup(retry, "./source")
    assert not reports and history == [(owned,)] and (registry.read_bytes(), settings.read_bytes()) == before
    if not registered:
        setup(retry)
        assert not reports and history == [(owned,), ()] and not Path(owned.destination).exists()
        assert json.loads(registry.read_bytes())["imports"] is None
    assert (neighbor / "content").read_bytes() == b"payload"
    assert json.loads(settings.read_bytes())["plugins"] == {"neighbor": {"variable": "keep"}}


@pytest.mark.parametrize("source", [None, "claude-code"])
def test_unverifiable_target_source_retains_ownership(guest, source):
    account, call, history, reports = guest
    package(account.home / "source")
    setup(call, "./source")
    (owned,) = history[-1]
    installed = Path(owned.destination)
    registry = installed.parent.parent / "import_manifest.json"
    row = {"name": "sample"} if source is None else {"name": "sample", "source": source}
    saved = json.dumps({"imports": [row]}).encode()
    registry.write_bytes(saved)
    setup(replace(call, prior=prior(claims=(owned,))))
    assert reports and history == [(owned,)] and registry.read_bytes() == saved
    assert (installed / "content").read_bytes() == b"payload"
    assert (account.home / "calls").read_text().count("\n") == 1


@pytest.mark.parametrize("redirected", [False, True])
def test_unverifiable_neighbor_directory_blocks_inventory_until_restored(guest, redirected):
    account, call, history, reports = guest
    package(account.home / "source")
    setup(call, "./source")
    (owned,) = history[-1]
    installed = Path(owned.destination)
    config = installed.parent.parent
    registry = config / "import_manifest.json"
    data = json.loads(registry.read_bytes())
    row = {"name": "neighbor", "source": "antigravity"}
    data["imports"].append(row)
    registry.write_text(json.dumps(data))
    settings = config / "config.json"
    settings.write_text('{"plugins":{"neighbor":{"enabled":false,"variable":"keep"}}}')
    documents = (registry.read_bytes(), settings.read_bytes())
    lists = account.home / "lists"
    before = lists.read_bytes()
    neighbor = installed.parent / "neighbor"
    saved = package(account.home / "saved-neighbor", "neighbor")
    if redirected:
        neighbor.symlink_to(saved, target_is_directory=True)
    retry = replace(call, prior=prior(claims=(owned,)))
    setup(retry, "./source")
    setup(retry)
    assert len(reports) == 2 and history == [(owned,)] and lists.read_bytes() == before
    assert (registry.read_bytes(), settings.read_bytes()) == documents
    assert (installed / "content").read_bytes() == (saved / "content").read_bytes() == b"payload"
    assert (account.home / "calls").read_text().count("\n") == 1
    if redirected:
        neighbor.unlink()
    saved.rename(neighbor)
    reports.clear()
    setup(retry, "./source")
    setup(retry)
    assert not reports and history == [(owned,), ()] and not installed.exists()
    assert json.loads(registry.read_bytes())["imports"] == [row]
    assert json.loads(settings.read_bytes()) == json.loads(documents[1])
    assert (neighbor / "content").read_bytes() == b"payload"


def test_withdrawal_rechecks_neighbor_before_native_inventory(guest, monkeypatch):
    account, call, history, reports = guest
    package(account.home / "source")
    setup(call, "./source")
    (owned,) = history[-1]
    installed = Path(owned.destination)
    neighbor = package(installed.parent / "neighbor", "neighbor")
    registry = installed.parent.parent / "import_manifest.json"
    imports = json.loads(registry.read_bytes())
    imports["imports"].append({"name": "neighbor", "source": "antigravity"})
    saved = json.dumps(imports).encode()
    registry.write_bytes(saved)
    run = Guest.run

    def move_before_uninstall(self, operation, **params):
        if operation == "uninstall":
            neighbor.rename(account.home / "moved")
            before = (account.home / "lists").read_bytes()
            result = run(self, operation, **params)
            assert (account.home / "lists").read_bytes() == before
            return result
        return run(self, operation, **params)

    monkeypatch.setattr(Guest, "run", move_before_uninstall)
    setup(replace(call, prior=prior(claims=(owned,))))
    assert reports and history == [(owned,)] and installed.is_dir() and not neighbor.exists()
    assert registry.read_bytes() == saved and (account.home / "calls").read_text().count("\n") == 1


def test_owned_directory_mode_drift_blocks_repeat_and_withdrawal(guest):
    account, call, history, reports = guest
    package(account.home / "tools", nested=True)
    setup(call, "./tools")
    (owned,) = history[-1]
    installed = Path(owned.destination)
    directory = installed / ".antigravity-plugin"
    directory.chmod(directory.stat().st_mode ^ 0o001)
    retry = replace(call, prior=prior(claims=(owned,)))
    setup(retry, "./tools")
    setup(retry)
    assert history == [(owned,)] and len(reports) == 2
    assert installed.is_dir() and (account.home / "calls").read_text().count("\n") == 1


def test_changed_source_with_same_manifest_withdraws_old_variables_before_install(guest):
    account, call, history, reports = guest
    package(account.home / "one")
    package(account.home / "two")
    setup(call, "./one")
    settings = account.home / ".gemini/config/config.json"
    settings.write_text(json.dumps({"plugins": {"sample": {"variable": "secret-test"}, "other": {"enabled": False}}}))
    setup(replace(call, prior=prior(claims=history[-1])), "./two")
    assert not reports and history[-2] == () and history[-1][0].identifier == "sample"
    assert json.loads(settings.read_bytes()) == {"plugins": {"other": {"enabled": False}}}
    assert all("secret-test" not in value for value in account.logged_output)


@pytest.mark.parametrize("mode", ["keep-import", "keep-config"])
def test_incomplete_metadata_cleanup_survives_retry(guest, mode):
    account, call, history, reports = guest
    package(account.home / "source")
    setup(call, "./source")
    settings = account.home / ".gemini/config/config.json"
    settings.write_text('{"plugins":{"sample":{"enabled":true}}}')
    request = replace(call, prior=prior(claims=history[-1]), environment={"NATIVE_TEST": mode})
    setup(request)
    setup(request)
    assert len(history) == 1 and len(reports) == 2
    assert len((account.home / "calls").read_text().splitlines()) == 2


def test_protected_drift_and_missing_owned_renamed_source_collision(guest):
    account, call, history, reports = guest
    source = package(account.home / "source")
    setup(call, "./source")
    owned = history[-1]
    installed = Path(owned[0].destination)
    extra = installed / "external"
    extra.touch()
    setup(replace(call, prior=prior(claims=owned)))
    assert extra.exists() and len(history) == 1 and reports
    shutil.rmtree(installed)
    (account.home / ".gemini/config/import_manifest.json").write_text('{"imports":null}')
    (source / "plugin.json").write_text('{"name":"moved"}')
    package(account.home / "other", "moved")
    setup(replace(call, prior=prior(claims=owned)), "./source", "./other")
    assert len(reports) == 2 and len(history) == 1 and not (installed.parent / "moved").exists()
    setup(replace(call, prior=prior(claims=owned)), "./source")
    assert history[-2:] == [(), (history[-1][0],)] and history[-1][0].identifier == "moved"


def test_generation_release_requires_fresh_adoption_and_protects_next_withdrawal(guest, monkeypatch):
    account, call, history, reports = guest
    source = package(account.home / "source")
    setup(call, "./source")
    owned = history[-1]
    installed = Path(owned[0].destination)
    (source / "content").write_text("different package")
    recreated = replace(call, vm=replace(call.vm, created_at="different generation"), secrets={"fixture": "sample"})
    notices: list[tuple[str, tuple[NativeClaim, ...]]] = []
    monkeypatch.setattr("agentworks.output.info", lambda message: notices.append((message, history[-1])))
    setup(replace(recreated, prior=prior(claims=owned)), "./source")
    assert history[-1] == () and reports and installed.exists()
    ((message, checkpoint),) = notices
    assert checkpoint == () and "sample" not in message
    setup(replace(recreated, prior=prior(claims=history[-1])))
    assert installed.exists() and (account.home / "calls").read_text().count("\n") == 1
    (source / "content").write_text("payload")
    setup(recreated, "./source")
    assert history[-1][0].source != owned[0].source
    assert history[-1][0].sha256 == owned[0].sha256 and (account.home / "calls").read_text().count("\n") == 1


def test_legacy_empty_user_declaration_is_current_in_artifact_routing(db):
    fixture = graph(db, active=("agent",), counts={"vm": 0, "agent": 0})
    record = fixture.save("agent")
    owner = replace(fixture.owners["agent"], activations={"antigravity": CapabilityConfig()})
    old = record.model_copy(
        update={
            "integration": "antigravity",
            "declaration": {"config": {"name": "antigravity", "settings": None}, "env": record.declaration["env"]},
        }
    )
    write_native_setup(db, "agent", "agent", NativeSetupState(records=(old,)), operation="fixture")
    assert inspect_owner_artifacts(db, fixture.registry, owner, "antigravity").status == "current"
    cleared = replace(owner, activations={"antigravity": CapabilityConfig.model_validate({"plugins": None})})
    assert inspect_owner_artifacts(db, fixture.registry, cleared, "antigravity").status == "stale"


_GIT_URL = "https://github.com/Fixture/Plugin.git"


def git_checkout_call(account: LocalFixtureAccount, call: UserSetupInvocation, repo: Path) -> UserSetupInvocation:
    env = {**account.environment, "GIT_CONFIG_GLOBAL": str(account.home / "synthetic-gitconfig")}
    for args in (
        ["init", "--quiet"],
        ["add", "."],
        ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"],
        ["config", "--global", f"url.{repo.as_uri()}.insteadOf", _GIT_URL],
    ):
        subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)
    git = account.home / ".local/bin/git"
    git.write_text(
        '#!/bin/sh\n[ "$GIT_ASKPASS" = /bin/false ] && [ "$SSH_ASKPASS" = /bin/false ] || exit 9\n'
        'exec /usr/bin/git "$@"\n'
    )
    git.chmod(0o755)
    return replace(
        call,
        environment={
            "GIT_CONFIG_GLOBAL": env["GIT_CONFIG_GLOBAL"],
            "GIT_ASKPASS": "fixture-ui",
            "GIT_ALLOW_PROTOCOL": "file",
        },
    )


def test_git_checkout_uses_account_config_and_keeps_one_installation_across_case_edits(guest):
    account, call, history, reports = guest
    call = git_checkout_call(account, call, package(account.home / "repository"))
    integration = AntigravityIntegration.for_setup(
        owner_kind="agent",
        owner_name="fixture",
        facet="user",
        config={"plugins": [_GIT_URL, "https://github.com/FIXTURE/plugin"]},
    )
    integration.user_init(call)
    (owned,) = history[-1]
    path = Path(owned.destination)
    inode = path.stat().st_ino
    assert (path / "content").read_text() == "payload" and not (path / ".git").exists()
    metadata = path.parent.parent
    imports = (metadata / "import_manifest.json").read_bytes()
    saved = b'{"plugins":{"sample":{"variable":"keep"}}}'
    (metadata / "config.json").write_bytes(saved)
    # Claims written before GitHub identities were normalized can retain case.
    origin = json.loads(owned.source)
    assert origin["request"] == "https://github.com/fixture/plugin"
    origin["request"] = "https://github.com/FIXTURE/PlugiN"
    legacy = owned.model_copy(update={"source": json.dumps(origin)})
    setup(replace(call, prior=prior(claims=(legacy,))), "https://github.com/fixture/PLUGIN.git")
    integration.user_init(replace(call, prior=prior(claims=history[-1])))
    assert history == [(owned,), (owned,)] and not reports
    assert path.stat().st_ino == inode and (metadata / "import_manifest.json").read_bytes() == imports
    assert (metadata / "config.json").read_bytes() == saved and (account.home / "calls").read_text().count("\n") == 1
    # A missing owned installation must acquire the declared transport again.
    shutil.rmtree(path)
    (metadata / "config.json").write_text('{"plugins":{}}')
    (metadata / "import_manifest.json").write_text('{"imports":null}')
    integration.user_init(replace(call, prior=prior(claims=history[-1])))
    assert not reports and history[-1] == (owned,) and (path / "content").read_text() == "payload"
    assert (account.home / "calls").read_text().count("\n") == 2


@pytest.mark.parametrize("path", ["~/.gemini", "~/.gemini/config/plugins/source", "linked", "fifo"])
def test_unsafe_sources_fail_before_native_mutation(guest, path):
    account, call, history, reports = guest
    if path == "linked":
        base = package(account.home / "source")
        (base / "link").symlink_to(account.home / ".profile")
        path = "./source"
    elif path == "fifo":
        base = package(account.home / "source")
        os.mkfifo(base / "pipe")
        path = "./source"
    else:
        package(account.home / path.removeprefix("~/"))
    setup(call, path)
    assert reports and not history and not (account.home / "calls").exists()


@pytest.mark.parametrize("filename", ["config.json", "import_manifest.json", "plugins"])
def test_redirected_mutation_roles_preserve_external_content(guest, filename):
    account, call, history, reports = guest
    package(account.home / "source")
    config = account.home / ".gemini/config"
    config.mkdir(parents=True)
    outside = account.root / "outside"
    if filename == "plugins":
        outside.mkdir()
    else:
        outside.write_text("{}")
    (config / filename).symlink_to(outside)
    setup(call, "./source")
    assert reports and not history and not (account.home / "calls").exists()
    assert list(outside.iterdir()) == [] if outside.is_dir() else outside.read_text() == "{}"


@pytest.mark.parametrize("change", ["missing-version", "unknown-version", "invalid-generation"])
def test_unverifiable_persisted_origin_retains_pending_evidence(guest, change):
    account, call, history, reports = guest
    package(account.home / "source")
    setup(call, "./source")
    owned = history[-1][0]
    origin = json.loads(owned.source)
    if change == "invalid-generation":
        origin["destination_id"] = "unknown"
    elif change == "missing-version":
        del origin["version"]
    else:
        origin["version"] = True
    corrupted = owned.model_copy(update={"source": json.dumps(origin)})
    setup(replace(call, prior=prior(claims=(corrupted,))))
    assert reports and len(history) == 1 and Path(owned.destination).is_dir()


def test_disabled_unowned_install_is_preserved_and_remains_unowned(guest):
    account, call, history, reports = guest
    package(account.home / "source")
    setup(call, "./source")
    installed = Path(history[-1][0].destination)
    (account.home / ".gemini/config/config.json").write_text('{"plugins":{"sample":{"enabled":false}}}')
    history.clear()
    setup(call, "./source")
    assert reports and not history and installed.is_dir()
    assert (account.home / "calls").read_text().count("\n") == 1


def test_install_uses_captured_bytes_when_original_directory_changes(guest, monkeypatch):
    account, call, history, reports = guest
    source = package(account.home / "source")
    capture = Guest.capture

    def change_after_capture(self, request, slot):
        captured = capture(self, request, slot)
        (source / "plugin.json").write_text('{"name":"different"}')
        (source / "content").write_text("later bytes")
        return captured

    monkeypatch.setattr(Guest, "capture", change_after_capture)
    setup(call, "./source")
    assert not reports and history[-1][0].identifier == "sample"
    assert Path(history[-1][0].destination, "content").read_text() == "payload"


def test_local_alias_changes_preserve_native_variables_and_canonical_ownership(guest):
    account, call, history, reports = guest
    source = package(account.home / "tools")
    setup(call, "./tools")
    settings = account.home / ".gemini/config/config.json"
    saved = b'{"plugins":{"sample":{"variable":"private"}}}'
    settings.write_bytes(saved)
    setup(replace(call, prior=prior(claims=history[-1])), "~/tools", "~///tools", str(source), "./tools/")
    assert not reports and len(history) == 1
    assert json.loads(history[0][0].source)["request"] == str(source)
    assert (account.home / "calls").read_text().count("\n") == 1 and settings.read_bytes() == saved


@pytest.mark.parametrize("parents", [1, 2])
def test_leading_parent_directory_is_relative_to_the_guest_home(guest, parents):
    account, call, history, reports = guest
    source = package(account.home.parents[parents - 1] / "shared-tools")
    setup(call, "../" * parents + "shared-tools")
    assert not reports and json.loads(history[-1][0].source)["request"] == str(source)
    assert Path(history[-1][0].destination, "content").read_bytes() == (source / "content").read_bytes()


@pytest.mark.parametrize(
    "invalid", ["native", "git-lfs-lf", "lfs-crlf", "preferences", "missing-parent", "linked-parent"]
)
def test_invalid_replacement_preserves_package_claim_and_variables(guest, invalid):
    account, call, history, reports = guest
    package(account.home / "tools")
    replacement = package(account.home / "other")
    setup(call, "./tools")
    old = history[-1][0]
    settings = account.home / ".gemini/config/config.json"
    before = b'{"plugins":{"sample":{"variable":"keep"}}}'
    settings.write_bytes(before)
    retry = replace(call, prior=prior(claims=(old,)))
    if invalid in ("native", "git-lfs-lf", "lfs-crlf"):
        if invalid == "native":
            (replacement / "invalid-native").touch()
        else:
            header = (
                b"version http://git-media.io/v/2"
                if invalid == "git-lfs-lf"
                else b"version https://hawser.github.com/spec/v1"
            )
            newline = b"\n" if invalid == "git-lfs-lf" else b"\r\n"
            pointer = newline.join([header, b"oid sha256:" + b"a" * 64, b"size 7", b""])
            (replacement / "content").write_bytes("\u2003\n\t".encode() + pointer + b" ")
        if invalid == "git-lfs-lf":
            setup(git_checkout_call(account, retry, replacement), _GIT_URL)
        else:
            setup(retry, "./other")
        assert reports
    elif invalid == "preferences":
        source = account.root / "mapping.json"
        source.write_text("{}")
        dest = account.home / ".gemini/antigravity-cli/settings.json"
        dest.parent.mkdir(parents=True)
        dest.write_text("broken")
        mapping = SettingsMapping(source=str(source), strategy="merge-preserve")
        with pytest.raises(ConfigError):
            user_init(retry, config=AntigravityUserConfig(plugins=["./other"], settings=mapping))
    else:
        candidate = "./intermediate/../other"
        if invalid == "linked-parent":
            different = account.root / "different"
            package(different / "other", "external")
            (different / "child").mkdir()
            (account.home / "intermediate").symlink_to(different / "child", target_is_directory=True)
            assert json.loads((account.home / candidate / "plugin.json").read_bytes())["name"] == "external"
        else:
            assert not (account.home / candidate).exists()
        with pytest.raises(ConfigError):
            integration = AntigravityIntegration.for_setup(
                owner_kind="agent", owner_name="fixture", facet="user", config={"plugins": [candidate]}
            )
            integration.user_init(retry)
    assert (
        history == [(old,)]
        and settings.read_bytes() == before
        and Path(old.destination, "content").read_bytes() == b"payload"
    )
    assert len((account.home / "calls").read_text().splitlines()) == 1


@pytest.mark.parametrize("kind", ["directory", "pointer"])
def test_local_checkout_omits_root_git_transport_and_installed_git_is_drift(guest, kind):
    account, call, history, reports = guest
    src = package(account.home / "tools")
    entry = src / ".git"
    if kind == "directory":
        entry.mkdir()
        (entry / "config").write_text("private transport metadata")
    else:
        entry.write_text("gitdir: /another/checkout")
    setup(call, "./tools")
    assert not reports
    installed = Path(history[-1][0].destination)
    assert not (installed / ".git").exists()
    (installed / ".git").touch()
    setup(replace(call, prior=prior(claims=history[-1])))
    assert reports and installed.exists() and len(history) == 1


@pytest.mark.parametrize("phase", ["generation", "root", "start", "observe", "install"])
def test_cancelled_plugin_setup_stops_independent_roles_and_cleans_confirmed_staging(guest, phase):
    account, call, history, reports = guest
    package(account.home / "tools")
    source = account.root / "settings.json"
    source.write_text("{}")
    mapping = SettingsMapping(source=str(source), strategy="replace")
    event = Event()
    stages: list[Path] = []
    access = account.access()

    def answer(command):
        req = command.request
        if phase == "generation" and isinstance(req, Command) and req.argv == ("cat", "/etc/machine-id"):
            event.set()
            return Result(Unknown(UnknownReason.CONNECTION))
        if isinstance(req, PythonProgram):
            if phase == "root" and req.args and req.args[0] == "stat":
                raise UserAbort("cancelled")
            if isinstance(req.stdin, Bytes):
                params = json.loads(req.stdin.data)
                op = params.get("op")
                if op == "start":
                    stages.append(Path(params["scratch"]))
                if op == phase:
                    result = account.answer(command)
                    event.set()
                    if phase in ("observe", "install"):
                        return Result(Unknown(UnknownReason.CONNECTION))
                    return result
        return account.answer(command)

    access.answer = answer
    with cancellation.bind(event), pytest.raises(UserAbort):
        user_init(
            replace(call, access=access, files=access.files(), artifacts=received(server())),
            config=AntigravityUserConfig(plugins=["./tools"], settings=mapping),
        )
    assert not history and not reports and all(not path.exists() for path in stages)
    assert not (account.home / ".gemini/config/mcp_config.json").exists()
    assert not (account.home / ".gemini/antigravity-cli/settings.json").exists()
    assert (account.home / "calls").exists() == (phase == "install")


@pytest.mark.parametrize(
    ("op", "failure"),
    [
        ("install", None),
        ("uninstall", None),
        ("enable", None),
        ("install", "observation"),
        ("install", "checkpoint"),
    ],
)
def test_acknowledged_mutation_reconciles_before_cancellation(guest, op, failure):
    account, call, history, reports = guest
    package(account.home / "tools", nested=True)
    package(account.home / "replacement")
    package(account.home / "later", "later")
    package_dir = account.home / ".gemini/config/plugins/sample"
    config = package_dir.parent.parent
    settings = config / "config.json"
    if op != "install":
        setup(call, "./tools")
        call = replace(call, prior=prior(claims=history[-1]))
        settings.write_text('{"plugins":{"sample":{"enabled":false}}}')
    sources = ["./replacement" if op == "uninstall" else "./tools", "./later"]
    mapping_source = account.root / "mapping.json"
    mapping_source.write_text("{}")
    mapping = SettingsMapping(source=str(mapping_source), strategy="replace")
    env = {"NATIVE_TEST": "disabled"} if op == "install" else {}
    event = Event()
    after_receipt = []
    access = account.access()

    def answer(command):
        req = command.request
        if isinstance(req, PythonProgram) and isinstance(req.stdin, Bytes):
            operation = json.loads(req.stdin.data).get("op")
            if event.is_set():
                after_receipt.append(operation)
                if operation == "observe" and failure == "observation":
                    return Result(Unknown(UnknownReason.CONNECTION))
            if operation == op:
                result = account.answer(command)
                assert result is not None and result.stdout.strip() == b"AGW_PLUGIN=0"
                event.set()
                return result
        return account.answer(command)

    persist_error = OSError("checkpoint failure")

    def checkpoint(claims):
        assert event.is_set()
        cancellation.checkpoint()
        if failure == "checkpoint":
            raise persist_error
        call.checkpoint(claims)

    access.answer = answer
    with cancellation.bind(event), pytest.raises(OSError if failure == "checkpoint" else UserAbort) as raised:
        user_init(
            replace(
                call,
                access=access,
                files=access.files(),
                checkpoint=checkpoint,
                environment=env,
                artifacts=received(server()),
            ),
            config=AntigravityUserConfig(plugins=sources, settings=mapping),
        )
    assert after_receipt == ["observe", "finish"] and not reports
    assert not (config / "mcp_config.json").exists()
    assert not (account.home / ".gemini/antigravity-cli/settings.json").exists()
    assert not (package_dir.parent / "later").exists()
    operations = [line.split()[0] for line in (account.home / "calls").read_text().splitlines()]
    assert operations == (["install"] if op == "install" else ["install", op])
    assert package_dir.is_dir() == (op != "uninstall")
    options = json.loads(settings.read_bytes())["plugins"]
    if failure:
        if failure == "checkpoint":
            assert raised.value is persist_error
        assert not history and options["sample"]["enabled"] is False
        setup(call, "./tools")
        assert reports and not history and (account.home / "calls").read_text().count("\n") == 1
        return
    if op == "uninstall":
        assert history[-1] == () and "sample" not in options
        assert json.loads((config / "import_manifest.json").read_bytes())["imports"] is None
    else:
        assert len(history) == 1 and Path(history[-1][0].destination) == package_dir
        assert options["sample"]["enabled"] == (op == "enable")
    setup(replace(call, prior=prior(claims=history[-1])), sources[0])
    operations = [line.split()[0] for line in (account.home / "calls").read_text().splitlines()]
    assert operations == (["install", "uninstall", "install"] if op == "uninstall" else ["install", "enable"])
    assert not reports and Path(history[-1][0].destination, "content").read_bytes() == b"payload"


@pytest.mark.parametrize("op", ["install", "staging-changed", "staging-chmod", "uninstall", "enable"])
def test_guest_mutation_refuses_intervening_changes(guest, monkeypatch, op):
    account, call, history, reports = guest
    package(account.home / "tools")
    path = account.home / ".gemini/config/plugins/sample"
    expected = "install" if op.startswith("staging-") else op
    if expected != "install":
        setup(call, "./tools")
        call = replace(call, prior=prior(claims=history[-1]))
        if op == "enable":
            (path.parent.parent / "config.json").write_text('{"plugins":{"sample":{"enabled":false}}}')
    run = Guest.run

    def changed(self, operation, **params):
        if operation == expected:
            if op == "staging-changed":
                (Path(self.scratch) / str(params["slot"]) / "content").write_text("external")
            elif op == "staging-chmod":
                slot = Path(self.scratch) / str(params["slot"])
                slot.chmod(slot.stat().st_mode ^ 0o001)
            elif op == "install":
                package(path)
            else:
                (path / "content").write_text("external")
        return run(self, operation, **params)

    monkeypatch.setattr(Guest, "run", changed)
    setup(call, *([] if op == "uninstall" else ["./tools"]))
    assert reports and len(history) == (expected != "install")
    if expected == "install":
        assert not (account.home / "calls").exists()
    else:
        assert path.is_dir() and (account.home / "calls").read_text().count("\n") == 1
