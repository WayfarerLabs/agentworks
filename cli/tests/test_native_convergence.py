"""Native retry and conflict convergence against isolated native CLI fixtures."""

from __future__ import annotations

import json
import shlex
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from agentworks.capabilities.harness_integration.settings import SettingsMapping, parse_settings, serialize_settings
from agentworks.harness_setup.model import NativeClaim
from agentworks.plugins._harness_native.native_cli import NativeCLI, NativeTool, identity
from agentworks.plugins._harness_native.native_config import NativeUserConfig
from tests.native_setup_fixtures import (
    LocalFixtureAccount,
    ambient_plugins,
    assert_plugin_inventory,
    invocation,
    market_fixture,
    native_cli,
    record,
    setup_fixture_user,
)

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="local execution of Linux guest setup helpers")


@pytest.fixture
def account(tmp_path: Path) -> LocalFixtureAccount:
    root = tmp_path / "native-convergence"
    root.mkdir()
    return LocalFixtureAccount(root)


def copied_market(market: Path, tool: NativeTool, *, name: str = "fixture-market") -> Path:
    destination = market.parent / ("alternate-" + name)
    shutil.copytree(market, destination)
    manifest = destination / (
        ".agents/plugins/marketplace.json" if tool == "codex" else ".claude-plugin/marketplace.json"
    )
    value = json.loads(manifest.read_text())
    value["name"] = name
    manifest.write_text(json.dumps(value))
    return destination


@pytest.mark.parametrize("tool", ["codex", "claude"])
@pytest.mark.parametrize("step", ["marketplace", "plugin"])
def test_retry_adopts_native_mutation_after_its_checkpoint_failed(account, tool, step):
    market = market_fixture(account, tool)
    config = NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"])
    claims: list[tuple[NativeClaim, ...]] = []

    def checkpoint(current):
        if current[-1].role == step:
            raise OSError("fixture lost persistence")
        claims.append(current)

    with pytest.raises(OSError):
        setup_fixture_user(tool, config, replace(invocation(account, claims), checkpoint=checkpoint))
    before = claims[-1] if claims else ()
    settings = account.home / (".codex/config.toml" if tool == "codex" else ".claude/settings.json")
    previous_bytes = settings.read_bytes()
    setup_fixture_user(tool, config, invocation(account, claims, prior=record(before, tool)))
    assert {(item.role, item.identifier) for item in claims[-1]} == {
        ("marketplace", "fixture-market"),
        ("plugin", "one@fixture-market"),
    }
    if step == "plugin":
        assert settings.read_bytes() == previous_bytes
    final = claims[-1]
    setup_fixture_user(tool, None, invocation(account, claims, prior=record(final, tool)))
    assert claims[-1] == ()


@pytest.mark.parametrize("tool", ["codex", "claude"])
@pytest.mark.parametrize("role", ["marketplace", "plugin"])
def test_native_adoption_reports_the_adopted_entry(account, tool, role, monkeypatch):
    market = market_fixture(account, tool)
    config = NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"] if role == "plugin" else [])
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(tool, config, invocation(account, claims))
    prior = record(tuple(item for item in claims[-1] if item.role != role), tool)
    reports: list[str] = []
    monkeypatch.setattr("agentworks.plugins._harness_native.native.output.info", reports.append)
    setup_fixture_user(tool, config, invocation(account, claims, prior=prior))
    identifier = "one@fixture-market" if role == "plugin" else "fixture-market"
    assert len(reports) == 1 and identifier in reports[0]
    assert any(item.role == role and item.identifier == identifier for item in claims[-1])


@pytest.mark.parametrize("tool", ["codex", "claude"])
@pytest.mark.parametrize("strategy", ["replace", "merge-overwrite", "merge-preserve", "skip-existing"])
def test_mapping_policy_controls_a_skipped_plugin_while_an_independent_plugin_converges(account, tool, strategy):
    market = market_fixture(account, tool)
    setup_fixture_user(
        tool,
        NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"]),
        invocation(account, []),
    )
    settings = account.home / (".codex/config.toml" if tool == "codex" else ".claude/settings.json")
    format = "toml" if tool == "codex" else "json"
    document = parse_settings(settings.read_bytes(), format=format)
    plugin_key = "plugins" if tool == "codex" else "enabledPlugins"
    table = document[plugin_key]
    assert isinstance(table, dict)
    table["one@fixture-market"] = {"enabled": False} if tool == "codex" else False
    settings.write_bytes(serialize_settings(document, format=format))
    source = account.root / "source"
    source.write_bytes(
        serialize_settings(
            {
                plugin_key: {"one@fixture-market": {"enabled": True} if tool == "codex" else True},
                "model_reasoning_effort" if tool == "codex" else "alwaysThinkingEnabled": "low"
                if tool == "codex"
                else False,
            },
            format=format,
        )
    )
    incomplete: list[str] = []
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(
            marketplaces=[str(market)],
            plugins=["one@fixture-market", "two@fixture-market"],
            settings=SettingsMapping(source=str(source), strategy=strategy),
        ),
        replace(invocation(account, claims), report_incomplete=incomplete.append),
    )
    assert incomplete
    assert {(item.role, item.identifier) for item in claims[-1]} == {
        ("marketplace", "fixture-market"),
        ("plugin", "two@fixture-market"),
    }
    document = parse_settings(settings.read_bytes(), format=format)
    if strategy != "skip-existing":
        assert document["model_reasoning_effort" if tool == "codex" else "alwaysThinkingEnabled"] == (
            "low" if tool == "codex" else False
        )
    table = document[plugin_key]
    assert isinstance(table, dict)
    enabled = strategy in ("replace", "merge-overwrite")
    assert table["one@fixture-market"] == ({"enabled": enabled} if tool == "codex" else enabled)
    with native_cli(account, tool, settings.parent) as cli:
        installed = {item.identifier: item for item in cli.plugins(cli.markets())}
        assert installed["one@fixture-market"].enabled is enabled
        assert installed["two@fixture-market"].enabled


@pytest.mark.parametrize("tool", ["codex", "claude"])
def test_unowned_market_source_conflict_does_not_block_independent_market(account, tool):
    market = market_fixture(account, tool)
    setup_fixture_user(tool, NativeUserConfig(marketplaces=[str(market)]), invocation(account, []))
    alternate = copied_market(market, tool)
    independent = copied_market(market, tool, name="independent")
    incomplete: list[str] = []
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(
            marketplaces=[str(alternate), str(independent)], plugins=["one@fixture-market", "two@independent"]
        ),
        replace(invocation(account, claims), report_incomplete=incomplete.append),
    )
    assert incomplete
    assert {(item.role, item.identifier) for item in claims[-1]} == {
        ("marketplace", "independent"),
        ("plugin", "two@independent"),
    }
    root = account.home / (".codex" if tool == "codex" else ".claude")
    with native_cli(account, tool, root) as cli:
        current = {item.name: item for item in cli.markets()}
        observed_source = current["fixture-market"].source
        assert observed_source is not None
        assert str(market) in observed_source
        assert str(alternate) not in observed_source
        assert_plugin_inventory(
            cli.plugins(tuple(current.values())), ambient_plugins(account, tool), ("two@independent", "user")
        )


@pytest.mark.parametrize("tool", ["codex", "claude"])
def test_owned_marketplace_source_change_reinstalls_its_requested_plugin(account, tool, monkeypatch):
    market = market_fixture(account, tool)
    initial: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"]),
        invocation(account, initial),
    )
    previous = initial[-1]
    alternate = copied_market(market, tool)
    reports: list[str] = []
    monkeypatch.setattr("agentworks.plugins._harness_native.native.output.info", reports.append)
    incomplete: list[str] = []
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(marketplaces=[str(alternate)], plugins=["one@fixture-market"]),
        replace(invocation(account, claims, prior=record(previous, tool)), report_incomplete=incomplete.append),
    )
    assert not incomplete
    assert len(reports) == 4
    for report, identifier in zip(
        reports, ["one@fixture-market", "fixture-market", "fixture-market", "one@fixture-market"], strict=True
    ):
        assert identifier in report and tool in report
        assert str(market) not in report and str(alternate) not in report
    assert {item.role for item in claims[-1]} == {"marketplace", "plugin"}
    assert {item.source for item in claims[-1]} != {item.source for item in previous}
    assert all(item.source is not None and str(alternate) in item.source for item in claims[-1])
    setup_fixture_user(tool, None, invocation(account, claims, prior=record(claims[-1], tool)))
    assert claims[-1] == ()


@pytest.mark.parametrize("tool", ["codex", "claude"])
@pytest.mark.parametrize("strategy", ["replace", "merge-overwrite"])
def test_mapping_policy_controls_skipped_marketplace_settings(account, tool, strategy):
    market = market_fixture(account, tool)
    setup_fixture_user(
        tool,
        NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"]),
        invocation(account, []),
    )
    settings = account.home / (".codex/config.toml" if tool == "codex" else ".claude/settings.json")
    format = "toml" if tool == "codex" else "json"
    before = parse_settings(settings.read_bytes(), format=format)
    source = account.root / "source"
    field = "model_reasoning_effort" if tool == "codex" else "alwaysThinkingEnabled"
    value = "low" if tool == "codex" else False
    source.write_bytes(serialize_settings({field: value}, format=format))
    incomplete: list[str] = []
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(
            marketplaces=[str(copied_market(market, tool))],
            settings=SettingsMapping(source=str(source), strategy=strategy),
        ),
        replace(invocation(account, claims), report_incomplete=incomplete.append),
    )
    after = parse_settings(settings.read_bytes(), format=format)
    assert incomplete and not any(claims)
    assert after[field] == value
    for key in ("marketplaces", "plugins") if tool == "codex" else ("extraKnownMarketplaces", "enabledPlugins"):
        assert after[key] == before[key]


@pytest.mark.parametrize("tool", ["codex", "claude"])
def test_market_replacement_retains_ownership_when_dependent_cannot_retire(account, tool, monkeypatch):
    market = market_fixture(account, tool)
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"]),
        invocation(account, claims),
    )
    previous = claims[-1]
    plugins = NativeCLI.plugins
    observed = 0

    def changing_inventory(cli, markets):
        nonlocal observed
        result = plugins(cli, markets)
        if not cli.isolated:
            observed += 1
            if observed == 1:
                return tuple(replace(plugin, source=None) for plugin in result)
        return result

    monkeypatch.setattr(NativeCLI, "plugins", changing_inventory)
    incomplete: list[str] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(marketplaces=[str(copied_market(market, tool))], plugins=["one@fixture-market"]),
        replace(invocation(account, claims, prior=record(previous, tool)), report_incomplete=incomplete.append),
    )
    assert incomplete and claims[-1] == previous
    root = account.home / (".codex" if tool == "codex" else ".claude")
    with native_cli(account, tool, root) as cli:
        current = cli.markets()
        assert current[0].source == next(item.source for item in previous if item.role == "marketplace")
        assert_plugin_inventory(cli.plugins(current), ambient_plugins(account, tool), ("one@fixture-market", "user"))


def git_market(account: LocalFixtureAccount, tool: NativeTool) -> tuple[Path, str]:
    """Keep native Git parsing real while redirecting every fetch to fixture files."""
    market = market_fixture(account, tool)
    for args in (
        ["init", "-b", "main"],
        ["add", "."],
        ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m", "fixture"],
        ["tag", "v1"],
    ):
        assert account.shell(shlex.join(["git", "-C", str(market), *args])).returncode == 0
    source = "https://native-fixture.invalid/market.git"
    account.environment.update(
        {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{market.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_0": source,
            "GIT_ALLOW_PROTOCOL": "file:https",
        }
    )
    return market, source


@pytest.mark.parametrize("tool", ["codex", "claude"])
@pytest.mark.parametrize("option", ["ref", "sparse"])
def test_unowned_git_market_optional_identity_is_not_adopted_for_bare_url(account, tool, option):
    _market, source = git_market(account, tool)
    root = account.home / (".codex" if tool == "codex" else ".claude")
    root.mkdir()
    with native_cli(account, tool, root) as cli:
        args = ["plugin", "marketplace", "add", source]
        if option == "ref":
            if tool == "codex":
                args += ["--ref", "v1"]
            else:
                args[-1] += "#v1"
        elif tool == "codex":
            args += ["--sparse", ".agents/plugins", "--sparse", "plugins"]
        else:
            args += ["--sparse", ".claude-plugin", "plugins"]
        cli.command(args)
        cli.install("one@fixture-market")
        before = cli.markets()
        assert before[0].source is not None
        fields = json.loads(before[0].source)
        native_source = fields if tool == "codex" else fields["source"]
        key = "ref" if option == "ref" else "sparse_paths" if tool == "codex" else "sparsePaths"
        assert key in native_source
    incomplete: list[str] = []
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(marketplaces=[source]),
        replace(invocation(account, claims), report_incomplete=incomplete.append),
    )
    assert len(incomplete) == 1
    assert not claims
    setup_fixture_user(tool, None, invocation(account, claims, prior=record((), tool)))
    with native_cli(account, tool, root) as cli:
        assert cli.markets() == before
        assert_plugin_inventory(cli.plugins(before), ambient_plugins(account, tool), ("one@fixture-market", "user"))


@pytest.mark.parametrize("tool", ["codex", "claude"])
@pytest.mark.parametrize("legacy", [False, True])
def test_native_plugin_update_keeps_ownership_for_repeat_and_retirement(account, tool, legacy, monkeypatch):
    market, source = git_market(account, tool)
    config = NativeUserConfig(marketplaces=[source], plugins=["one@fixture-market"])
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(tool, config, invocation(account, claims))
    previous = claims[-1]
    if legacy:
        previous = tuple(
            item.model_copy(update={"source": identity({**json.loads(item.source), "version": "1.0.0"})})
            if item.role == "plugin"
            else item
            for item in previous
        )
    plugin = market / "plugins/one" / (".codex-plugin" if tool == "codex" else ".claude-plugin") / "plugin.json"
    plugin.write_text(json.dumps({"name": "one", "version": "2.0.0"}))
    for args in (
        ["add", "."],
        ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m", "update"],
    ):
        assert account.shell(shlex.join(["git", "-C", str(market), *args])).returncode == 0
    root = account.home / (".codex" if tool == "codex" else ".claude")
    with native_cli(account, tool, root) as cli:
        cli.command(["plugin", "marketplace", "upgrade" if tool == "codex" else "update", "fixture-market"])
        if tool == "codex":
            cli.install("one@fixture-market")
        else:
            cli.command(["plugin", "update", "one@fixture-market", "--scope", "user"])
        payload = cli.command(["plugin", "list", "--json"], structured=True)
        if tool == "codex":
            assert isinstance(payload, dict)
            payload = payload["installed"]
        assert isinstance(payload, list)
        (updated,) = (
            item
            for item in payload
            if item["pluginId" if tool == "codex" else "id"] == "one@fixture-market"
            and (tool == "codex" or item["scope"] == "user")
        )
        assert updated["version"] == "2.0.0"
    reports: list[str] = []
    incomplete: list[str] = []
    monkeypatch.setattr("agentworks.plugins._harness_native.native.output.info", reports.append)
    setup_fixture_user(
        tool,
        config,
        replace(invocation(account, claims, prior=record(previous, tool)), report_incomplete=incomplete.append),
    )
    assert not incomplete
    assert not reports
    # Retire against the old claim too, including its historical version metadata.
    setup_fixture_user(
        tool,
        None,
        replace(invocation(account, claims, prior=record(previous, tool)), report_incomplete=incomplete.append),
    )
    assert not incomplete
    assert claims[-1] == ()
    assert len(reports) == 2
    with native_cli(account, tool, root) as cli:
        assert cli.markets() == ()
        assert_plugin_inventory(cli.plugins(()), ambient_plugins(account, tool))


@pytest.mark.parametrize("missing", ["extraKnownMarketplaces", "enabledPlugins"])
def test_claude_missing_native_settings_table_does_not_abort_mapping(account, missing):
    market = market_fixture(account, "claude")
    setup_fixture_user(
        "claude",
        NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"]),
        invocation(account, []),
    )
    settings = account.home / ".claude/settings.json"
    document = json.loads(settings.read_bytes())
    document.pop(missing)
    settings.write_text(json.dumps(document))
    source = account.root / "mapping.json"
    source.write_text(json.dumps({"mapped": True, "enabledPlugins": {"one@fixture-market": True}}))
    incomplete: list[str] = []
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        "claude",
        NativeUserConfig(
            marketplaces=[str(market)],
            plugins=["one@fixture-market"],
            settings=SettingsMapping(source=str(source), strategy="replace"),
        ),
        replace(invocation(account, claims), report_incomplete=incomplete.append),
    )
    result = json.loads(settings.read_bytes())
    assert result["mapped"] is True
    if missing == "enabledPlugins":
        assert "fixture-market" in result["extraKnownMarketplaces"]
        assert len(incomplete) == 1
        assert result["enabledPlugins"]["one@fixture-market"] is True
        assert {item.role for item in claims[-1]} == {"marketplace"}
    else:
        assert any("fixture-market" in reason for reason in incomplete)
        assert not result.get("extraKnownMarketplaces", {})
        assert result["enabledPlugins"]["one@fixture-market"] is True
        assert not claims


@pytest.mark.parametrize("tool", ["codex", "claude"])
def test_legacy_plugin_ownership_still_protects_the_full_parent_source(account, tool):
    _market, source = git_market(account, tool)
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(marketplaces=[source], plugins=["one@fixture-market"]),
        invocation(account, claims),
    )
    market_claim = next(item for item in claims[-1] if item.role == "marketplace")
    fields = json.loads(market_claim.source)
    native_source = fields if tool == "codex" else fields["source"]
    native_source["ref"] = "v1"
    recorded_parent = identity(fields)
    previous = tuple(
        item.model_copy(
            update={
                "source": recorded_parent
                if item.role == "marketplace"
                else identity({"marketplace": recorded_parent, "version": "1.0.0"})
            }
        )
        for item in claims[-1]
    )
    incomplete: list[str] = []
    count = len(claims)
    setup_fixture_user(
        tool,
        None,
        replace(invocation(account, claims, prior=record(previous, tool)), report_incomplete=incomplete.append),
    )
    assert len(incomplete) == 2
    assert len(claims) == count
    root = account.home / (".codex" if tool == "codex" else ".claude")
    with native_cli(account, tool, root) as cli:
        markets = cli.markets()
        assert markets[0].source == market_claim.source
        assert_plugin_inventory(cli.plugins(markets), ambient_plugins(account, tool), ("one@fixture-market", "user"))
