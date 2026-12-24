"""Conservative native preflights against actual isolated harness commands."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from agentworks.capabilities.harness_integration.settings import SettingsMapping, parse_settings, serialize_settings
from agentworks.errors import ConfigError, ExternalError
from agentworks.harness_setup.model import NativeClaim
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
from tests.test_native_convergence import copied_market, git_market

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="local execution of Linux guest setup helpers")


@pytest.fixture
def account(tmp_path: Path) -> LocalFixtureAccount:
    root = tmp_path / "native-preflights"
    root.mkdir()
    return LocalFixtureAccount(root)


@pytest.mark.parametrize(
    "tool,declaration",
    [
        ("codex", None),
        ("claude", None),
        ("claude", {}),
        ("claude", {"autoUpdate": False}),
        ("claude", False),
        ("claude", {"source": {"source": "git", "url": "file:///missing-stale-market"}}),
    ],
)
@pytest.mark.parametrize("option", ["ref", "sparse"])
def test_incomplete_or_differing_git_source_survives_mapping(account, tool, declaration, option):
    market, source = git_market(account, tool)
    independent = copied_market(market, tool, name="independent")
    root = account.home / (".codex" if tool == "codex" else ".claude")
    root.mkdir()
    destination = root / ("config.toml" if tool == "codex" else "settings.json")
    format = "toml" if tool == "codex" else "json"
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
        if tool == "claude":
            args += ["--scope", "user"]
        cli.command(args)
        cli.install("one@fixture-market")
        if tool == "claude":
            # Fixture evidence only: native list cannot expose the sparse paths.
            registered_source = json.loads((root / "plugins/known_marketplaces.json").read_bytes())["fixture-market"][
                "source"
            ]
            assert ("ref" if option == "ref" else "sparsePaths") in registered_source
            document = parse_settings(destination.read_bytes(), format=format)
            declarations = document["extraKnownMarketplaces"]
            assert isinstance(declarations, dict)
            declarations.pop("fixture-market")
            if declaration is not None:
                declarations["fixture-market"] = declaration
            destination.write_bytes(serialize_settings(document, format=format))
        before = cli.markets()
        assert (before[0].source is None) == (tool == "claude")
    mapping = account.root / "mapping"
    mapping.write_bytes(serialize_settings({"mapped": True}, format=format))
    incomplete: list[str] = []
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(
            marketplaces=[source, str(independent)],
            plugins=["one@fixture-market", "two@independent"],
            settings=SettingsMapping(source=str(mapping), strategy="replace"),
        ),
        replace(invocation(account, claims), report_incomplete=incomplete.append),
    )
    assert incomplete
    expected = set() if tool == "claude" else {("marketplace", "independent"), ("plugin", "two@independent")}
    assert {(item.role, item.identifier) for item in (claims[-1] if claims else ())} == expected
    document = parse_settings(destination.read_bytes(), format=format)
    assert document["mapped"] is True
    if tool == "claude":
        declarations = document.get("extraKnownMarketplaces", {})
        enabled = document["enabledPlugins"]
        assert isinstance(declarations, dict) and isinstance(enabled, dict)
        # Hold native rewrites instead of reconstructing this user declaration.
        assert declarations.get("fixture-market") in (None, declaration)
        assert enabled["one@fixture-market"] is True
        assert (
            json.loads((root / "plugins/known_marketplaces.json").read_bytes())["fixture-market"]["source"]
            == registered_source
        )
    with native_cli(account, tool, root) as cli:
        observed = cli.markets()
        assert next(item for item in observed if item.name == "fixture-market") == before[0]
        extras = (("two@independent", "user"),) if tool == "codex" else ()
        assert_plugin_inventory(
            cli.plugins(observed), ambient_plugins(account, tool), ("one@fixture-market", "user"), *extras
        )


@pytest.mark.parametrize("source_kind", ["local", "git"])
@pytest.mark.parametrize("action", ["retire", "replace"])
@pytest.mark.parametrize("declaration", [None, {}, {"autoUpdate": False}])
@pytest.mark.parametrize("dependent", [False, True])
def test_claude_missing_user_declaration_blocks_removal_before_dependent_uninstall(
    account, source_kind, action, declaration, dependent
):
    if source_kind == "git":
        market, source = git_market(account, "claude")
    else:
        market = market_fixture(account, "claude")
        source = str(market)
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        "claude",
        NativeUserConfig(marketplaces=[source], plugins=["one@fixture-market"] if dependent else []),
        invocation(account, claims),
    )
    previous = claims[-1]
    independent = copied_market(market, "claude", name="independent")
    destination = account.home / ".claude/settings.json"
    document = json.loads(destination.read_bytes())
    document["extraKnownMarketplaces"].pop("fixture-market")
    if declaration is not None:
        document["extraKnownMarketplaces"]["fixture-market"] = declaration
    destination.write_text(json.dumps(document))
    mapping = account.root / "mapping.json"
    mapping.write_text('{"mapped": true}')
    config = NativeUserConfig(
        marketplaces=[str(independent)] + ([str(copied_market(market, "claude"))] if action == "replace" else []),
        plugins=["two@independent"] + (["one@fixture-market"] if action == "replace" else []),
        settings=SettingsMapping(source=str(mapping), strategy="replace"),
    )
    incomplete: list[str] = []
    setup_fixture_user(
        "claude",
        config,
        replace(invocation(account, claims, prior=record(previous, "claude")), report_incomplete=incomplete.append),
    )
    assert incomplete
    assert claims[-1] == previous
    document = json.loads(destination.read_bytes())
    assert document["mapped"] is True
    assert document.get("extraKnownMarketplaces", {}).get("fixture-market") in (None, declaration)
    if dependent:
        assert document["enabledPlugins"]["one@fixture-market"] is True
    else:
        assert "one@fixture-market" not in document.get("enabledPlugins", {})
    with native_cli(account, "claude", destination.parent) as cli:
        markets = cli.markets()
        assert {item.name for item in markets} == {"fixture-market"}
        extras = (("one@fixture-market", "user"),) if dependent else ()
        assert_plugin_inventory(cli.plugins(markets), ambient_plugins(account, "claude"), *extras)


@pytest.mark.parametrize("tool", ["codex", "claude"])
@pytest.mark.parametrize("replace_source", [False, True])
def test_ambiguous_plugin_preserves_claims_and_mapping_while_unique_selection_continues(account, tool, replace_source):
    market = market_fixture(account, tool)
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"]),
        invocation(account, claims),
    )
    previous = claims[-1]
    root = account.home / (".codex" if tool == "codex" else ".claude")
    with native_cli(account, tool, root) as cli:
        cli.add_market(str(copied_market(market, tool, name="operator-market")))
    format = "toml" if tool == "codex" else "json"
    mapping = account.root / "mapping"
    mapping.write_bytes(serialize_settings({"mapped": True}, format=format))
    config = NativeUserConfig(
        marketplaces=[str(copied_market(market, tool))] if replace_source else [],
        plugins=["one", "two@operator-market"],
        settings=SettingsMapping(source=str(mapping), strategy="replace"),
    )
    incomplete: list[str] = []
    setup_fixture_user(
        tool,
        config,
        replace(invocation(account, claims, prior=record(previous, tool)), report_incomplete=incomplete.append),
    )
    assert incomplete
    assert set(previous) <= set(claims[-1])
    with native_cli(account, tool, root) as cli:
        observed = cli.markets()
        assert {item.name for item in observed} == {"fixture-market", "operator-market"}
        assert_plugin_inventory(
            cli.plugins(observed),
            ambient_plugins(account, tool),
            ("one@fixture-market", "user"),
            ("two@operator-market", "user"),
        )
    qualified = NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"])
    incomplete.clear()
    setup_fixture_user(
        tool,
        qualified,
        replace(invocation(account, claims, prior=record(claims[-1], tool)), report_incomplete=incomplete.append),
    )
    assert not incomplete
    before = (root / ("config.toml" if tool == "codex" else "settings.json")).read_bytes()
    missing = "fixture-missing-selector"
    with pytest.raises(ConfigError) as caught:
        setup_fixture_user(tool, NativeUserConfig(plugins=[missing]), invocation(account, []))
    assert missing in str(caught.value)
    assert (root / ("config.toml" if tool == "codex" else "settings.json")).read_bytes() == before


@pytest.mark.parametrize("tool", ["codex", "claude"])
@pytest.mark.parametrize("malformed", ["not-json", "[1]"])
def test_malformed_persisted_plugin_source_retains_on_retirement_and_heals_desired_adoption(account, tool, malformed):
    market = market_fixture(account, tool)
    config = NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"])
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(tool, config, invocation(account, claims))
    previous = tuple(
        item.model_copy(update={"source": malformed}) if item.role == "plugin" else item for item in claims[-1]
    )
    incomplete: list[str] = []
    count = len(claims)
    setup_fixture_user(
        tool,
        None,
        replace(invocation(account, claims, prior=record(previous, tool)), report_incomplete=incomplete.append),
    )
    assert incomplete and len(claims) == count
    setup_fixture_user(tool, config, invocation(account, claims, prior=record(previous, tool)))
    assert all(item.source != malformed for item in claims[-1])
    assert {item.role for item in claims[-1]} == {"marketplace", "plugin"}
    setup_fixture_user(tool, None, invocation(account, claims, prior=record(claims[-1], tool)))
    assert claims[-1] == ()


@pytest.mark.parametrize("tool", ["codex", "claude"])
def test_ambiguous_selection_retains_both_previously_owned_marketplaces(account, tool):
    market = market_fixture(account, tool)
    second = copied_market(market, tool, name="second-market")
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(tool, NativeUserConfig(marketplaces=[str(market), str(second)]), invocation(account, claims))
    previous = claims[-1]
    incomplete: list[str] = []
    setup_fixture_user(
        tool,
        NativeUserConfig(plugins=["one"]),
        replace(invocation(account, claims, prior=record(previous, tool)), report_incomplete=incomplete.append),
    )
    assert len(incomplete) == 1
    assert claims[-1] == previous
    root = account.home / (".codex" if tool == "codex" else ".claude")
    with native_cli(account, tool, root) as cli:
        markets = cli.markets()
        assert {item.name for item in markets} == {"fixture-market", "second-market"}
        assert_plugin_inventory(cli.plugins(markets), ambient_plugins(account, tool))


@pytest.mark.parametrize("declaration", [False, {"source": {"source": "directory", "path": "/missing-stale-market"}}])
@pytest.mark.parametrize("owned", [False, True])
@pytest.mark.parametrize("mapped", [False, True])
def test_claude_invalid_named_declaration_holds_unsafe_native_writes_but_not_other_integrations(
    account, declaration, owned, mapped
):
    market = market_fixture(account, "claude")
    claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        "claude",
        NativeUserConfig(marketplaces=[str(market)], plugins=["one@fixture-market"]),
        invocation(account, claims),
    )
    previous = claims[-1] if owned else ()
    root = account.home / ".claude"
    destination = root / "settings.json"
    document = json.loads(destination.read_bytes())
    document["extraKnownMarketplaces"]["fixture-market"] = declaration
    destination.write_text(json.dumps(document))
    registry_path = root / "plugins/known_marketplaces.json"
    registered = json.loads(registry_path.read_bytes())["fixture-market"]
    independent = copied_market(market, "claude", name="independent")
    mapping = account.root / "settings-source.json"
    mapping.write_text('{"mapped": true}')
    incomplete: list[str] = []
    before_checkpoints = len(claims)
    setup_fixture_user(
        "claude",
        NativeUserConfig(
            marketplaces=[str(market), str(independent)],
            plugins=["one@fixture-market", "two@independent"],
            settings=SettingsMapping(source=str(mapping), strategy="replace") if mapped else None,
        ),
        replace(invocation(account, claims, prior=record(previous, "claude")), report_incomplete=incomplete.append),
    )
    assert incomplete and any("fixture-market" in item for item in incomplete)
    codex_market = market_fixture(account, "codex")
    codex_claims: list[tuple[NativeClaim, ...]] = []
    setup_fixture_user(
        "codex",
        NativeUserConfig(marketplaces=[str(codex_market)], plugins=["one@fixture-market"]),
        invocation(account, codex_claims),
    )
    assert {item.role for item in codex_claims[-1]} == {"marketplace", "plugin"}
    assert (claims[-1] if len(claims) > before_checkpoints else previous) == previous
    assert json.loads(registry_path.read_bytes())["fixture-market"] == registered
    final_document = json.loads(destination.read_bytes())
    assert final_document["extraKnownMarketplaces"]["fixture-market"] == declaration
    if mapped:
        assert final_document["mapped"] is True
    with native_cli(account, "claude", root) as cli:
        markets = {item.name: item for item in cli.markets()}
        assert markets["fixture-market"].source is None
        assert markets["fixture-market"].unavailable_reason is not None
        assert set(markets) == {"fixture-market"}
        installed = cli.plugins(tuple(markets.values()))
        assert_plugin_inventory(installed, ambient_plugins(account, "claude"), ("one@fixture-market", "user"))
        (fixture_plugin,) = (
            item for item in installed if item.identifier == "one@fixture-market" and item.scope == "user"
        )
        assert fixture_plugin.source is None


@pytest.mark.parametrize(
    "payload,declarations",
    [
        ({}, {}),
        ([{"source": "directory", "path": "/one"}], {}),
        ([{"name": "one", "source": "directory", "path": "/one"}], []),
        ([{"name": "one", "source": "directory", "path": "/one"}] * 2, {}),
    ],
)
def test_invalid_broad_marketplace_inventory_still_refuses(account, monkeypatch, payload, declarations):
    root = account.home / ".claude"
    root.mkdir()
    (root / "settings.json").write_text(json.dumps({"extraKnownMarketplaces": declarations}))
    with native_cli(account, "claude", root) as cli:
        monkeypatch.setattr(cli, "command", lambda *a, **k: payload)
        with pytest.raises(ExternalError):
            cli.markets()


@pytest.mark.parametrize(
    "args,selector",
    [
        (
            [
                "plugin",
                "marketplace",
                "add",
                "https://fixture-secret@example.invalid/market.git?token=fixture-query#v1",
            ],
            "example.invalid/market.git",
        ),
        (["plugin", "marketplace", "remove", "fixture-market"], "fixture-market"),
        (["plugin", "install", "one@fixture-market"], "one@fixture-market"),
        (["plugin", "uninstall", "one@fixture-market"], "one@fixture-market"),
    ],
)
def test_native_operation_failure_identifies_request_without_provider_output_or_url_credentials(
    account, args, selector
):
    with native_cli(account, "claude", account.home / ".claude") as cli:
        cli._resolved = ("/bin/false", "/usr/bin:/bin")
        with pytest.raises(ExternalError) as caught:
            cli.command(args)
    diagnostic = str(caught.value)
    assert selector in diagnostic
    assert all(operation in diagnostic for operation in args[:2])
    assert "fixture-secret" not in diagnostic
    assert "fixture-query" not in diagnostic
    assert not any(ord(character) < 32 for character in diagnostic)


@pytest.mark.parametrize("declaration", [False, {"source": {"source": "directory", "path": "/missing-unrelated"}}])
def test_conflicting_foreign_settings_hold_native_rewrites_without_losing_the_entry(account, declaration):
    market = market_fixture(account, "claude")
    setup_fixture_user("claude", NativeUserConfig(marketplaces=[str(market)]), invocation(account, []))
    destination = account.home / ".claude/settings.json"
    document = json.loads(destination.read_bytes())
    document["extraKnownMarketplaces"]["fixture-market"] = declaration
    destination.write_text(json.dumps(document))
    independent = copied_market(market, "claude", name="independent")
    claims: list[tuple[NativeClaim, ...]] = []
    incomplete: list[str] = []
    setup_fixture_user(
        "claude",
        NativeUserConfig(marketplaces=[str(independent)], plugins=["two@independent"]),
        replace(invocation(account, claims), report_incomplete=incomplete.append),
    )
    assert any("fixture-market" in reason for reason in incomplete)
    assert json.loads(destination.read_bytes())["extraKnownMarketplaces"]["fixture-market"] == declaration
    assert not claims
