"""Opt-in Antigravity discovery and bundled-resource composition."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks.bootstrap import build_registry
from agentworks.capabilities.harness_integration import ensure_harness_integration_enabled
from agentworks.config import load_config
from agentworks.errors import StateError
from agentworks.resources.access import ensure_recipe_enabled
from agentworks.resources.graph import Enablement
from agentworks.resources.inspect import list_resources

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.config import Config


def _config(tmp_path: Path, *, enabled: bool) -> Config:
    private = tmp_path / "key"
    public = tmp_path / "key.pub"
    private.write_text("private")
    public.write_text("public")
    config = tmp_path / "config.toml"
    config.write_text(
        f'[operator]\nssh_public_key = "{public.as_posix()}"\nssh_private_key = "{private.as_posix()}"\n'
        + ('[plugins]\nsystem = ["antigravity"]\n' if enabled else "")
    )
    return load_config(config, warn_issues=False)


@pytest.mark.parametrize("enabled", [False, True])
def test_plugin_discovery_and_template_enablement(tmp_path: Path, enabled: bool) -> None:
    registry = build_registry(_config(tmp_path, enabled=enabled))
    expected = Enablement.enabled if enabled else Enablement.disabled
    resources = [
        ("harness-integration", "antigravity"),
        ("user-install-command", "antigravity"),
        ("agent-template", "example-antigravity"),
        ("session-template", "example-antigravity-default"),
        ("session-template", "example-antigravity-auto"),
        ("session-template", "example-antigravity-yolo"),
    ]
    visible = {(row.kind, row.name) for row in list_resources(registry).rows}
    for kind, name in resources:
        row = registry.lookup(kind, name)
        assert row.origin.plugin == "antigravity"
        assert registry.graph.enablement_of(kind, name) is expected
        assert ((kind, name) in visible) is enabled
    if enabled:
        ensure_harness_integration_enabled(registry, "antigravity")
        ensure_recipe_enabled(registry, "agent-template", "example-antigravity")
    else:
        with pytest.raises(StateError):
            ensure_harness_integration_enabled(registry, "antigravity")
        with pytest.raises(StateError):
            ensure_recipe_enabled(registry, "agent-template", "example-antigravity")


def test_enabling_antigravity_does_not_enable_other_native_plugins(tmp_path: Path) -> None:
    registry = build_registry(_config(tmp_path, enabled=True))
    for name in ("claude-code", "codex", "grok-build"):
        assert registry.graph.enablement_of("harness-integration", name) is Enablement.disabled
