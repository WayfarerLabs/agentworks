"""Opt-in native Antigravity CLI integration and user installer."""

from agentworks.plugins.antigravity.harness_integration import AntigravityIntegration
from agentworks.plugins.base import Plugin

PLUGIN = Plugin(
    name="antigravity",
    description="Antigravity CLI harness integration and installer",
    capabilities={"harness-integration": (AntigravityIntegration,)},
    manifests="agentworks.plugins.antigravity",
)
