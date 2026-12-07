"""Native Antigravity package ownership through actual account setup and guarded guest requests."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from agentworks.artifacts.routing import inspect_owner_artifacts
from agentworks.harness_setup.model import NativeClaim, NativeSetupState
from agentworks.harness_setup.state import write_native_setup
from agentworks.plugins.antigravity.native_plugins import Guest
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
if op == 'list':
    print(json.dumps([{'name': p.name, 'path': str(p), 'source': 'antigravity',
                       'enabled': options.get(p.name, {}).get('enabled', True)}
                      for p in (plugins.iterdir() if plugins.exists() else [])]))
    sys.exit()
with (home/'calls').open('a') as log:
    print(op, arg, file=log)
if op == 'install':
    source = Path(arg)
    name = manifest(source)['name']
    dest = plugins / name
    plugins.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, dest)
    if behavior == 'partial':
        (dest / 'content').unlink()
    rows.append({'name': name, 'source': 'antigravity'})
    if behavior == 'disabled':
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
        (location / ".antigravity-plugin/plugin.json").write_text(json.dumps({"name": name, "version": "1"}))
    (location / "content").write_text("payload")
    return location


def setup(call: UserSetupInvocation, *sources: str) -> None:
    user_init(call, config=AntigravityUserConfig(plugins=list(sources)))


def test_idempotence_composition_and_cleanup(guest):
    account, call, history, reports = guest
    source = package(account.home / "source", nested=True)
    config = AntigravityUserConfig(plugins=["./source"])
    user_init(replace(call, artifacts=received(server())), config=config)
    assert not reports
    assert [c.role for c in history[-1]] == ["plugin", "artifact-mcp-server"]
    claim, mcp = history[-1]
    assert claim.identifier == "sample" and Path(claim.destination, "content").read_text() == "payload"
    source.rename(account.home / "inaccessible")
    user_init(replace(call, artifacts=received(server()), prior=prior(claims=history[-1])), config=config)
    assert not reports and len((account.home / "calls").read_text().splitlines()) == 1
    user_init(replace(call, prior=prior(claims=history[-1])), config=config, retiring=True)
    assert history[-2:] == [(mcp,), ()]
    assert not Path(claim.destination).exists() and not reports


@pytest.mark.parametrize("mode", ["partial", "failed-install", "disabled"])
def test_failed_command_owns_only_complete_package_and_stops_before_enable_on_failed_checkpoint(guest, mode):
    account, call, history, reports = guest
    package(account.home / "source")
    setup(replace(call, environment={"NATIVE_TEST": mode}), "~/source")
    assert reports and bool(history) == (mode != "partial")
    operations = [line.split()[0] for line in (account.home / "calls").read_text().splitlines()]
    assert operations == (["install", "enable"] if mode == "disabled" else ["install"])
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


def test_generation_release_requires_fresh_adoption_and_protects_next_withdrawal(guest):
    account, call, history, reports = guest
    source = package(account.home / "source")
    setup(call, "./source")
    owned = history[-1]
    installed = Path(owned[0].destination)
    (source / "content").write_text("different package")
    recreated = replace(call, vm=replace(call.vm, created_at="different generation"))
    setup(replace(recreated, prior=prior(claims=owned)), "./source")
    assert history[-1] == () and reports and installed.exists()
    setup(replace(recreated, prior=prior(claims=history[-1])))
    assert installed.exists() and (account.home / "calls").read_text().count("\n") == 1
    (source / "content").write_text("payload")
    setup(recreated, "./source")
    assert history[-1][0].source != owned[0].source
    assert history[-1][0].sha256 == owned[0].sha256 and (account.home / "calls").read_text().count("\n") == 1


@pytest.mark.parametrize(
    "entry",
    [
        "https://token:private-value@github.com/owner/repo",
        "https://github.com/owner/repo?token=private-value",
        "https://github.com/owner/repo#private-value",
        "https://github.com:443/owner/repo",
        "git@github.com:owner/repo",
        "http://github.com/owner/repo",
        "--flag",
        "name\n",
        "thing@elsewhere",
        "//host/path",
    ],
)
def test_invalid_declarations_never_echo_source(entry):
    with pytest.raises(ValidationError) as exc:
        AntigravityUserConfig(plugins=[entry])
    assert "private-value" not in str(exc.value)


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


def test_git_checkout_uses_account_config_and_excludes_transport_metadata(guest):
    account, call, history, reports = guest
    repo = package(account.home / "repository")
    env = {**account.environment, "GIT_CONFIG_GLOBAL": str(account.home / "synthetic-gitconfig")}
    for args in (
        ["init", "--quiet"],
        ["add", "."],
        ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"],
        ["config", "--global", f"url.{repo.as_uri()}.insteadOf", "https://github.com/fixture/plugin"],
    ):
        subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)
    setup(
        replace(call, environment={"GIT_CONFIG_GLOBAL": env["GIT_CONFIG_GLOBAL"]}),
        "https://github.com/fixture/plugin.git",
    )
    assert not reports
    path = Path(history[-1][0].destination)
    assert (path / "content").read_text() == "payload" and not (path / ".git").exists()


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
