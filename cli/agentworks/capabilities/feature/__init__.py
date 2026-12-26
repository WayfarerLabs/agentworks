"""The ``feature`` capability: harness-agnostic setup activated per owner.

Each feature is a ``Capability`` (see ``capabilities/README.md``) that
templates activate by name under ``features``. Core ships no built-in
feature; system plugins seat theirs into ``FEATURE_REGISTRY`` at import.
The setup engine that runs them is ``agentworks.feature_setup``.
"""

from __future__ import annotations

from agentworks.capabilities.feature.base import (
    FEATURE_FACETS,
    Feature,
    FeatureEmission,
    FeatureFacet,
    FeatureFacetConfig,
)

__all__ = [
    "FEATURE_FACETS",
    "FEATURE_REGISTRY",
    "Feature",
    "FeatureEmission",
    "FeatureFacet",
    "FeatureFacetConfig",
    "feature_for",
]

FEATURE_REGISTRY: dict[str, type[Feature]] = {}
"""The capability registry: feature name to implementation class."""


def feature_for(name: str) -> type[Feature]:
    """The feature class registered under ``name``.

    Unknown names are normally caught earlier, as a dangling reference at
    finalize; this raises a ``ConfigError`` as defense in depth.
    """
    from agentworks.errors import ConfigError

    try:
        return FEATURE_REGISTRY[name]
    except KeyError:
        known = ", ".join(sorted(FEATURE_REGISTRY)) or "(none)"
        raise ConfigError(f"unknown feature {name!r}; known features: {known}") from None
