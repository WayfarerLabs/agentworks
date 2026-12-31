"""The opt-in Google bundle: Compute Engine, Secret Manager and guest gcloud.

Service implementations retain their existing capability contracts; the bundle
owns only Google-specific composition and enablement.
"""

from __future__ import annotations

from agentworks.plugins.base import Plugin
from agentworks.plugins.gcp.platform import GCEPlatform
from agentworks.plugins.gcp.secrets import GcpSecretManagerBackend

PLUGIN = Plugin(
    name="gcp",
    description="Google Compute Engine, Secret Manager and optional gcloud CLI",
    capabilities={"vm-platform": (GCEPlatform,), "secret-backend": (GcpSecretManagerBackend,)},
    manifests="agentworks.plugins.gcp",
)
