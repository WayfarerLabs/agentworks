"""The ``Feature`` contract: harness-agnostic setup an owner activates per facet.

A feature offers up to three setup facets (``vm``, ``user``, ``workspace``),
each a config model and an operation. Core runs an owner's activated
features in declaration order, after it has prepared the owner's env and
before its harness integrations. See this package's README for the author
contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, get_args

from pydantic import BaseModel, Field

from agentworks.capabilities.base import Capability
from agentworks.env.entry import EnvTable
from agentworks.errors import StateError
from agentworks.schema import AgwModel

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.feature.setup import (
        UserFeatureInvocation,
        UserFeatureRetirement,
        VMFeatureInvocation,
        VMFeatureRetirement,
        WorkspaceFeatureInvocation,
    )

FeatureFacet = Literal["vm", "user", "workspace"]
"""The facets a feature can implement."""

FEATURE_FACETS: tuple[FeatureFacet, ...] = get_args(FeatureFacet)

RETIRED_FEATURE_FACETS: tuple[FeatureFacet, ...] = ("vm", "user")
"""The facets whose owner can drop an activation later and so retire it.

A workspace has no reinit, so nothing ever runs for a dropped workspace
activation.
"""


class FeatureFacetConfig(AgwModel):
    """What every feature facet's config accepts; a facet's own model extends it."""

    env: EnvTable = Field(default_factory=dict)
    """Environment for this facet's execution only, delivered as the
    invocation's ``private_environment``. It is not part of the owner's env:
    sessions, harness integrations, other features and this feature's other
    facets never receive it. A plaintext value is ordinary configuration; a
    secret-backed value is resolved only by operations that run this facet and
    is never stored."""


@dataclass(frozen=True)
class FeatureEmission:
    """What a facet hands back to its own scope: env entries and hints, by name.

    Values are literal and never secret. Core stores ``env`` in the owner's
    record and composes it below the authored env of the same scope, for
    later features, harness integrations, sessions and shells. This release
    does not deliver hints, so core refuses a facet that returns any.
    """

    env: Mapping[str, str] = field(default_factory=dict)
    hints: Mapping[str, str] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not self.env and not self.hints


class Feature(Capability):
    """Capability: one named unit of setup, implemented per facet.

    Overriding a facet's ``*_init`` method is the one signal that the
    feature implements that facet. The base methods refuse, so activating a
    facet a feature does not implement fails before any mutation.

    An init operation is idempotent, and one that fails undoes what that
    attempt added: core keeps the config that last completed in the owner's
    record until a new attempt completes.
    """

    @classmethod
    def config_for(cls, facet: Facet | None = None) -> type[BaseModel] | None:
        """The facet's config model: ``FeatureFacetConfig`` unless the feature extends it.

        Offering config says nothing about support; the ``*_init`` override does.
        """
        return FeatureFacetConfig

    @classmethod
    def overrides(cls, operation: str) -> bool:
        """Whether this feature defines ``operation`` itself, where the base refuses."""
        return getattr(cls, operation) is not getattr(Feature, operation)

    @classmethod
    def implements(cls, facet: FeatureFacet) -> bool:
        """Whether this feature overrides the facet's init operation."""
        return cls.overrides(f"{facet}_init")

    @classmethod
    def require_implementation(cls, facet: FeatureFacet, *, owner_kind: str, owner_name: str) -> None:
        """Refuse an activated facet this feature does not implement, before owning mutations."""
        if not cls.implements(facet):
            raise cls._unimplemented(facet, owner_kind=owner_kind, owner_name=owner_name)

    @classmethod
    def _unimplemented(cls, facet: FeatureFacet, *, owner_kind: str, owner_name: str) -> StateError:
        return StateError(
            f"feature '{cls.name}' does not implement facet '{facet}'",
            entity_kind=owner_kind,
            entity_name=owner_name,
        )

    def secret_names(self) -> tuple[str, ...]:
        """The secrets this activation's config references, those of its private env among them."""
        return tuple(dict.fromkeys(reference.name for reference in self._secret_refs))

    def vm_init(self, invocation: VMFeatureInvocation) -> FeatureEmission:
        """Apply this feature to the VM, idempotently. Refuses unless overridden."""
        raise self._unimplemented("vm", owner_kind=self.owner_kind, owner_name=self.owner_name)

    def user_init(self, invocation: UserFeatureInvocation) -> FeatureEmission:
        """Apply this feature to one user, the admin or an agent, idempotently. Refuses unless overridden."""
        raise self._unimplemented("user", owner_kind=self.owner_kind, owner_name=self.owner_name)

    def workspace_init(self, invocation: WorkspaceFeatureInvocation) -> FeatureEmission:
        """Apply this feature to one workspace at its creation. Refuses unless overridden."""
        raise self._unimplemented("workspace", owner_kind=self.owner_kind, owner_name=self.owner_name)

    def vm_retire(self, invocation: VMFeatureRetirement) -> None:
        """Undo what ``vm_init`` left on the VM once its owner drops the activation.

        A feature that overrides ``vm_init`` must override this, if only to
        state that the facet leaves nothing behind.
        """
        raise self._unimplemented("vm", owner_kind=self.owner_kind, owner_name=self.owner_name)

    def user_retire(self, invocation: UserFeatureRetirement) -> None:
        """Undo what ``user_init`` left for the user once its owner drops the activation.

        A feature that overrides ``user_init`` must override this, if only to
        state that the facet leaves nothing behind.
        """
        raise self._unimplemented("user", owner_kind=self.owner_kind, owner_name=self.owner_name)
