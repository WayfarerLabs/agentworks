"""One effective setup declaration supplies validation, secrets, and execution."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from agentworks.artifacts.declarations import ArtifactsConfig
from agentworks.capabilities.config import validate_capability_config
from agentworks.capabilities.harness_integration import ensure_harness_integration_enabled, harness_integration_for
from agentworks.env.compose import compose_env
from agentworks.env.identity import ResourceContext, agentworks_identity_env
from agentworks.schema import RefOwner

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from agentworks.artifacts.state import CapturedArtifacts
    from agentworks.db.instance_state import InstanceKind
    from agentworks.harness_setup.model import SetupComponent, SetupFacet
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig
    from agentworks.secrets.orchestration import SecretTarget
    from agentworks.secrets.resolver import Resolver

_FACET: dict[SetupComponent, SetupFacet] = {
    "vm": "vm",
    "admin": "user",
    "agent": "user",
    "workspace": "workspace",
    "session": "session",
}


@dataclass(frozen=True)
class SetupInputs:
    """Resolved integration activation order and owning-scope env dictionaries."""

    kind: InstanceKind
    name: str
    component: SetupComponent
    activations: Mapping[str, CapabilityConfig]
    target: SecretTarget
    artifacts: ArtifactsConfig = field(default_factory=ArtifactsConfig)
    artifact_snapshot: CapturedArtifacts | None = None

    @property
    def facet(self) -> SetupFacet:
        return _FACET[self.component]

    @property
    def environment_target(self) -> SecretTarget:
        """Project setup's authored inputs before validation or secret use.

        Setup reserves the entire core identity namespace. Keep the original
        scopes on ``target`` for declaration hashes and ancestor ownership.
        """

        from agentworks.secrets.orchestration import SecretTarget

        return SecretTarget(
            vm={key: entry for key, entry in self.target.effective_env().items() if not key.startswith("AGENTWORKS_")},
            label=self.target.label,
        )

    def secret_names(self, registry: Registry) -> tuple[str, ...]:
        """Validate authored setup inputs and collect their source-free footprint."""
        from agentworks.capabilities.activations import activation_references, validate_activations
        from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_ACTIVATIONS
        from agentworks.secrets.orchestration import compute_needed_secrets

        source = (self.kind, self.name)
        validate_activations(
            self.activations, field=HARNESS_INTEGRATION_ACTIVATIONS, facet=self.facet, source=source, provenance={}
        )
        facet = self.facet
        for name in self.activations:
            ensure_harness_integration_enabled(registry, name)
            if facet in ("vm", "user", "workspace"):
                harness_integration_for(name).require_setup_implementation(
                    facet, owner_kind=self.kind, owner_name=self.name
                )
        names = [decl.name for decl in compute_needed_secrets([self.environment_target], registry)]
        for reference in activation_references(
            self.activations, field=HARNESS_INTEGRATION_ACTIVATIONS, facet=self.facet, source=source, provenance={}
        ):
            if reference.kind == "secret":
                names.append(reference.name)
        return tuple(dict.fromkeys(names))

    def register(self, resolver: Resolver, registry: Registry) -> None:
        """Join the operation's eager resolution before mutation or log creation."""
        for name in self.secret_names(registry):
            resolver.register_name(name)

    def environment(self, values: Mapping[str, str], context: ResourceContext) -> dict[str, str]:
        """Render setup's authored winners and supply its complete managed identity."""
        merged = compose_env(values=values, ctx=context, vm=self.environment_target.vm)
        return {
            **{name: value for name, value in merged.items() if not name.startswith("AGENTWORKS_")},
            **agentworks_identity_env(context),
        }

    def declaration(self, name: str, config: CapabilityConfig) -> dict[str, JsonValue]:
        """Capture config, reference names, and freshness hashes without storing env values."""
        model = validate_capability_config(
            kind="harness-integration",
            facet=self.facet,
            config=config.config,
            name=name,
            owner=RefOwner(kind=self.kind, name=self.name),
        )
        # Keep the applied-state comparison carrier stable across the authored
        # map migration; existing workspace setup cannot be rerun in place.
        captured = {"name": name, **(config.config if model is None else model.model_dump(mode="json"))}
        env = {}
        for scope_name, scope in (
            ("vm", self.target.vm),
            ("admin", self.target.admin),
            ("agent", self.target.agent),
            ("workspace", self.target.workspace),
            ("session", self.target.session),
        ):
            if scope is not None:
                env[scope_name] = {
                    key: {"secret": entry.secret}
                    if entry.secret is not None
                    else {"sha256": hashlib.sha256((entry.value or "").encode()).hexdigest()}
                    for key, entry in scope.items()
                }
        return cast("dict[str, JsonValue]", {"config": captured, "env": env})
