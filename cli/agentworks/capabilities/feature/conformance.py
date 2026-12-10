"""Registration conformance specific to the feature contract."""

from __future__ import annotations

from agentworks.capabilities.feature.base import FEATURE_FACETS, RETIRED_FEATURE_FACETS, Feature


def feature_conformance_error(impl: type[Feature]) -> str | None:
    """Why ``impl`` breaks the feature contract beyond the generic checks, or ``None``.

    Boundary: a feature class arriving through ``plugins.register_plugin``.
    """
    from agentworks.capabilities.config import offered_model

    for facet in FEATURE_FACETS:
        try:
            model = offered_model(impl, facet=facet)
        except Exception:
            # The generic conformance pass reports a config_for that raises.
            return None
        if model is None:
            return (
                f"its config_for({facet!r}) offers no model; every feature facet offers FeatureFacetConfig "
                "or a model extending it, so the facet's private env slot always exists"
            )
    for facet in RETIRED_FEATURE_FACETS:
        if impl.implements(facet) and not _overrides(impl, f"{facet}_retire"):
            return (
                f"it overrides {facet}_init without overriding {facet}_retire; a feature states what "
                f"dropping its {facet} activation undoes, even when that is nothing"
            )
    return None


def _overrides(impl: type[Feature], method: str) -> bool:
    return getattr(impl, method) is not getattr(Feature, method)
