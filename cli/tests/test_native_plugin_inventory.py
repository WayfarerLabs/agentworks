"""Native observations preserve identities without adopting unrelated entries."""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast
from unittest.mock import MagicMock

import pytest

from agentworks.capabilities.harness_integration.setup import UserSetupInvocation
from agentworks.db import VMRow
from agentworks.execution.access import VMAccess
from agentworks.execution.files import Directory, Files
from agentworks.execution.results import Completed, Result
from agentworks.harness_setup.model import NativeClaim
from agentworks.plugins._harness_native.native import setup_user
from agentworks.plugins._harness_native.native_cli import NativeCLI, NativeMarket, NativePlugin, identity
from agentworks.plugins._harness_native.native_config import NativeUserConfig
from tests.native_setup_fixtures import record


class InventoryFiles:
    def read(self, path: str) -> bytes:
        return b'[marketplaces.local]\nsource_type="local"\nsource="/market"\nref="release"\n'


def reading(files: InventoryFiles) -> UserSetupInvocation:
    """The parts of a user setup an inventory reads: the home, and the settings file through ``files``."""
    return cast(UserSetupInvocation, SimpleNamespace(home="/user", files=files))


def test_codex_inventory_preserves_unknown_sources_and_complete_registered_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cli = NativeCLI("codex", reading(InventoryFiles()), config_root="/user/.codex")
    markets = {
        "marketplaces": [
            {"name": "builtin"},
            {
                "name": "local",
                "marketplaceSource": {"sourceType": "local", "source": "/market"},
            },
        ]
    }
    plugins = {
        "installed": [
            {"pluginId": "remote@cloud", "enabled": True},
            {"pluginId": "bundled@builtin", "enabled": True},
            {"pluginId": "one@local", "version": "3", "enabled": False},
        ]
    }
    monkeypatch.setattr(cli, "command", lambda args, **kwargs: markets if "marketplace" in args else plugins)
    observed = cli.markets()
    assert observed[0].source is None
    registered = identity({"source_type": "local", "source": "/market", "ref": "release"})
    assert observed[1].source == registered
    installed = cli.plugins(observed)
    assert [item.source for item in installed] == [
        None,
        None,
        identity({"marketplace": registered}),
    ]
    assert [item.identifier for item in installed] == ["remote@cloud", "bundled@builtin", "one@local"]
    assert installed[-1].enabled is False

    plugins["installed"][-1]["version"] = "4"
    assert cli.plugins(observed)[-1].source == installed[-1].source


def test_claude_inventory_preserves_source_less_user_rows_and_project_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    cli = NativeCLI("claude", reading(InventoryFiles()), config_root="/user/.claude")
    payload = [
        {"id": "bundled@builtin", "scope": "user", "enabled": True},
        {"id": "one@unobservable", "scope": "user", "enabled": False},
        {"id": "one@fixture-market", "scope": "project", "enabled": True},
    ]
    monkeypatch.setattr(cli, "command", lambda args, **kwargs: payload)
    source = identity({"source": {"source": "directory", "path": "/market"}})
    markets = (NativeMarket("fixture-market", source), NativeMarket("unobservable", None))
    assert cli.plugins(markets) == (
        NativePlugin("bundled@builtin", "user", True, None),
        NativePlugin("one@unobservable", "user", False, None),
        NativePlugin("one@fixture-market", "project", True, identity({"marketplace": source})),
    )


@pytest.mark.parametrize("retiring", [False, True])
def test_claude_source_less_builtin_is_not_adopted_or_removed(monkeypatch: pytest.MonkeyPatch, retiring: bool) -> None:
    identifier = "bundled@builtin"
    root = "/user/.claude"
    replies = {
        ("plugin", "marketplace", "list", "--json"): [],
        ("plugin", "list", "--json"): [{"id": identifier, "scope": "user", "enabled": True}],
        ("plugin", "list", "--available", "--json"): {"available": []},
    }
    monkeypatch.setattr(NativeCLI, "__enter__", lambda cli: cli)
    monkeypatch.setattr(NativeCLI, "command", lambda cli, args, **kwargs: replies[tuple(args)])
    files = MagicMock(spec=Files)
    files.read.return_value = None
    files.stat.return_value = Directory()
    access = MagicMock(spec=VMAccess)
    access.vm_name = "fixture"
    access.run.return_value = Result(Completed(0), identity(["/user", root]).encode())
    claim = NativeClaim(
        role="plugin",
        identifier=identifier,
        destination=root,
        source=identity({"marketplace": identity({"source": {"source": "directory", "path": "/market"}})}),
    )
    checkpoints: list[tuple[NativeClaim, ...]] = []
    incomplete: list[str] = []
    setup_user(
        "claude",
        None if retiring else NativeUserConfig(plugins=[identifier]),
        UserSetupInvocation(
            vm=cast(VMRow, object()),
            access=access,
            files=files,
            prior=record((claim,), "claude") if retiring else None,
            checkpoint=checkpoints.append,
            report_incomplete=incomplete.append,
            username="fixture",
            home="/user",
        ),
        native_root=root,
        skip_mcp=True,
    )
    assert len(incomplete) == 1
    assert checkpoints == []


@pytest.mark.parametrize(
    "source",
    [{"source": "git", "url": "https://fixture.invalid/market.git"}, {"source": "github", "repo": "fixture/market"}],
)
@pytest.mark.parametrize("declaration", [None, {}, {"autoUpdate": False}])
def test_claude_list_without_user_declaration_cannot_prove_complete_git_identity(source, declaration, monkeypatch):
    files = InventoryFiles()
    settings = {} if declaration is None else {"extraKnownMarketplaces": {"market": declaration}}
    monkeypatch.setattr(files, "read", lambda path: identity(settings).encode())
    cli = NativeCLI("claude", reading(files), config_root="/user/.claude")
    monkeypatch.setattr(cli, "command", lambda args, **kwargs: [{"name": "market", **source, "ref": "release"}])
    observed = cli.markets()
    assert len(observed) == 1 and observed[0].name == "market"
    assert observed[0].source is None
