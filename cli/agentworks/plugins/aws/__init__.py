"""Opt-in AWS capabilities: EC2 VM platforms and Secrets Manager secrets."""

from __future__ import annotations

from agentworks.plugins.aws.platform import EC2Platform
from agentworks.plugins.aws.secrets import AwsSecretsManagerBackend
from agentworks.plugins.base import Plugin

PLUGIN = Plugin(
    name="aws",
    description="Amazon EC2 VM platform and Secrets Manager backend",
    capabilities={"vm-platform": (EC2Platform,), "secret-backend": (AwsSecretsManagerBackend,)},
)
