"""One effective setup declaration supplies validation, secrets, and execution."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from agentworks.artifacts.declarations import ArtifactsConfig
from agentworks.capabilities.config import validate_capability_config
from agentworks.capabilities.harness_integration import ensure_harness_integration_enabled, harness_integration_for
from agentworks.env.record import env_reference
from agentworks.owner_setup.scope_env import setup_environment, setup_environment_target
from agentworks.schema import RefOwner

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from agentworks.artifacts.state import CapturedArtifacts
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.identity import ResourceContext
    from agentworks.feature_setup.model import EmittedByComponent
    from agentworks.harness_setup.model import SetupComponent, SetupFacet
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig
    from agentworks.secrets.base import SecretDecl
    from agentworks.secrets.orchestration import SecretTarget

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

        return setup_environment_target(self.target)

    def secret_declarations(self, registry: Registry) -> tuple[SecretDecl, ...]:
        """Validate authored setup inputs and collect their source-free footprint, which may repeat a secret.

        An ancestor's applied ``env`` may name a secret the config no longer
        declares, which still resolves by name.
        """
        from agentworks.capabilities.activations import activation_references, validate_activations
        from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_ACTIVATIONS
        from agentworks.orchestration.secrets import secret_declarations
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
        scope = compute_needed_secrets([self.environment_target], registry, allow_transient_auto_declare=True)
        references = activation_references(
            self.activations, field=HARNESS_INTEGRATION_ACTIVATIONS, facet=self.facet, source=source, provenance={}
        )
        own = [reference.name for reference in references if reference.kind == "secret"]
        return (*scope, *secret_declarations(own, registry))

    def environment(
        self, values: Mapping[str, str], context: ResourceContext, emitted: EmittedByComponent
    ) -> dict[str, str]:
        """Render setup's winners and supply its complete managed identity.

        ``emitted`` is what features emitted at these scopes. It joins the
        rendered values only: every hash is built from what the operator
        authored.
        """
        return setup_environment(self.target, values, context, emitted)

    def declaration(self, name: str, config: CapabilityConfig) -> dict[str, JsonValue]:
        """Capture config and each env entry's reference, as the ``env`` record's comparison projects it."""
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
                env[scope_name] = {key: env_reference(entry).data() for key, entry in scope.items()}
        return cast("dict[str, JsonValue]", {"config": captured, "env": env})
