"""Session features: bound when the session's node is built, run before each launch, never recorded.

A session facet has no applied record and no retirement, so nothing here
reads or writes persisted state. What a facet emits is used for the one
launch it ran before.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.capabilities.feature import feature_for
from agentworks.env.render import render_plaintext
from agentworks.errors import StateError
from agentworks.feature_setup.emission import accepted_emission
from agentworks.feature_setup.inputs import private_env, render_private_environment, without_reserved_env
from agentworks.owner_setup.outcomes import RECOVERABLE_SETUP_ERRORS

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from agentworks.capabilities.feature import Feature
    from agentworks.capabilities.feature.setup import SessionFeatureInvocation
    from agentworks.env.identity import ResourceContext
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig


def ensure_session_features_enabled(registry: Registry, activations: Mapping[str, CapabilityConfig]) -> None:
    """Refuse a session that activates a feature whose plugin is disabled, before its node is built."""
    from agentworks.capabilities.feature.kinds import FEATURE_ACTIVATIONS
    from agentworks.resources.access import ensure_reference_enabled

    for name in activations:
        ensure_reference_enabled(registry, FEATURE_ACTIVATIONS.kind, name)


def bind_session_features(session_name: str, activations: Mapping[str, CapabilityConfig]) -> tuple[Feature, ...]:
    """Validate each of a session's activations and bind it to its feature, in declaration order.

    Refuses an invalid config and a feature that does not implement the
    session facet. It mutates nothing and resolves no secret, so it runs
    before the launch's secret boundary.
    """
    bound = []
    for name, selected in activations.items():
        implementation = feature_for(name)
        implementation.require_implementation("session", owner_kind="session", owner_name=session_name)
        bound.append(
            implementation(session_name, without_reserved_env(selected.config), facet="session", owner_kind="session")
        )
    return tuple(bound)


def validate_session_feature_context(features: tuple[Feature, ...], values: Mapping[str, str]) -> None:
    """Check each activation's authored plaintext private env before any secret resolves."""
    for feature in features:
        render_plaintext(private_env(feature), values, field=_private_env_field(feature))


@dataclass(frozen=True)
class SessionEmission:
    """What a launch's session features produced, for that launch alone."""

    environment: dict[str, str]
    """The launch env: the composed session env with what the features emitted."""

    hints: tuple[tuple[str, Mapping[str, str]], ...] = ()
    """Each feature's emitted hints, in declaration order, for the session's artifact capture."""


def run_session_features(
    features: tuple[Feature, ...],
    invocation: SessionFeatureInvocation,
    *,
    values: Mapping[str, str],
    context: ResourceContext,
    authored: Collection[str],
) -> SessionEmission:
    """Run a session's features in declaration order before its launch, and return what they emitted.

    ``invocation`` carries the launch's execution, identity, redactor and
    the composed session env. Each feature receives a copy with its own
    private env, its own secrets from ``values``, and an environment that
    holds what the features before it emitted. An emitted name replaces the
    composed value unless the session's own template authors it
    (``authored``).

    A feature that fails refuses the launch: the error names the feature
    and the session, and nothing of the launch exists yet. Unlike owner
    setup there is no independent work to protect, and a session that
    starts without what it activated would be silent degradation. A reason
    a feature reports through ``report_incomplete`` is a warning only,
    since a session facet has no record to hold it.
    """
    session = invocation.session_name
    environment = dict(invocation.environment)
    hints: list[tuple[str, Mapping[str, str]]] = []
    for feature in features:
        if any(name not in values for name in feature.secret_names()):
            raise StateError(
                f"feature '{feature.name}' of session '{session}' received an unresolved config secret",
                entity_kind="session",
                entity_name=session,
            )
        call = replace(
            invocation,
            environment=dict(environment),
            report_incomplete=_reporter(feature, invocation),
            secrets={name: values[name] for name in feature.secret_names()},
            private_environment=render_private_environment(feature, values, context, field=_private_env_field(feature)),
        )
        try:
            emitted = accepted_emission(feature.session_init(call), invocation.redactor)
        except RECOVERABLE_SETUP_ERRORS as error:
            reason = invocation.redactor.sanitize(str(error)).rstrip(".")
            hint = invocation.redactor.sanitize(error.hint) if error.hint else None
            raise StateError(
                f"feature '{feature.name}' refused the launch of session '{session}': {reason}",
                entity_kind="session",
                entity_name=session,
                hint=hint,
            ) from None
        environment.update({name: value for name, value in emitted.env.items() if name not in authored})
        if emitted.hints:
            hints.append((feature.name, emitted.hints))
    return SessionEmission(environment, tuple(hints))


def _reporter(feature: Feature, invocation: SessionFeatureInvocation) -> Callable[[str], None]:
    def report_incomplete(reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise StateError("feature returned an invalid incomplete-setup reason")
        text = invocation.redactor.sanitize(reason).rstrip(".") or "Feature reported incomplete setup"
        output.warn(f"Feature {feature.name} for session {invocation.session_name}: {text}")

    return report_incomplete


def _private_env_field(feature: Feature) -> str:
    return f"session/{feature.owner_name}.features.{feature.name}.env"
