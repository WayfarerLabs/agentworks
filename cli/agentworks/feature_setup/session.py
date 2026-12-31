"""Session features: bound when the session's node is built, run before each launch, never recorded.

A session facet has no applied record and no retirement, so nothing here
reads or writes persisted state. What a facet emits is used for the one
launch it ran before.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.env.render import render_plaintext
from agentworks.errors import AgentworksError, StateError, UserAbort
from agentworks.feature_setup.emission import accepted_emission
from agentworks.feature_setup.inputs import bind_activations, private_env, render_private_environment
from agentworks.feature_setup.private_files import private_files_on_vm

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from agentworks.capabilities.feature import Feature
    from agentworks.capabilities.feature.setup import SessionFeatureInvocation
    from agentworks.env.identity import ResourceContext
    from agentworks.execution.files import Files
    from agentworks.resources.registry import Registry
    from agentworks.schema import CapabilityConfig


def bind_session_features(
    registry: Registry, session_name: str, activations: Mapping[str, CapabilityConfig]
) -> tuple[Feature, ...]:
    """Validate each of a session's activations and bind it to its feature, in declaration order.

    Refuses what :func:`bind_activations` refuses, a feature that keeps scope
    files among it. It mutates nothing and resolves no secret, so it runs
    before the launch's secret boundary.
    """
    bound = bind_activations(registry, activations, facet="session", owner_kind="session", owner_name=session_name)
    return tuple(bound.values())


def validate_session_feature_context(features: tuple[Feature, ...], values: Mapping[str, str]) -> None:
    """Check each activation's authored plaintext private env before any secret resolves."""
    for feature in features:
        render_plaintext(private_env(feature), values, field=_private_env_field(feature))


@dataclass(frozen=True)
class SessionEmission:
    """What a launch's session features produced, for that launch alone."""

    environment: dict[str, str] = field(repr=False)
    """The launch env: the composed session env, resolved secrets included, with what the features emitted."""

    names: frozenset[str]
    """The env names whose value in :attr:`environment` a feature emitted, in place of any composed one."""

    hints: tuple[tuple[str, Mapping[str, str]], ...] = field(repr=False)
    """Each feature's emitted hints, in declaration order, for the session's artifact capture."""


def run_session_features(
    features: tuple[Feature, ...],
    invocation: SessionFeatureInvocation,
    *,
    admin_files: Files,
    values: Mapping[str, str],
    context: ResourceContext,
    authored: Collection[str],
) -> SessionEmission:
    """Run a session's features in declaration order before its launch, and return what they emitted.

    ``invocation`` carries the launch's execution, identity, redactor and
    the composed session env. ``admin_files`` is the VM admin's access, which
    only creates the directory private files go in. Each feature receives a
    copy with its own private env and files, its own secrets from ``values``,
    and an environment that holds what the features before it emitted. An
    emitted name replaces the composed value unless the session's own template authors it
    (``authored``). When two features emit one name the later wins, with a
    warning at every launch: a session facet keeps no record to compare a
    collision against.

    A feature that fails refuses the launch: its error keeps its type and
    gains the feature and the session, and nothing of the launch exists
    yet. Unlike owner setup there is no independent work to protect, and a
    session that starts without what it activated would be silent
    degradation. A reason a feature reports through ``report_incomplete``
    is a warning only, since a session facet has no record to hold it.
    """
    session = invocation.session_name
    # Before any feature runs: the launch resolved what the session's node declared, so a gap
    # here is a caller's error and nothing should have happened on the VM when it surfaces.
    for feature in features:
        if any(name not in values for name in feature.secret_names()):
            raise StateError(
                f"feature '{feature.name}' of session '{session}' received an unresolved config secret",
                entity_kind="session",
                entity_name=session,
            )
    environment = dict(invocation.environment)
    hints: list[tuple[str, Mapping[str, str]]] = []
    emitter: dict[str, str] = {}
    for feature in features:
        call = replace(
            invocation,
            environment=dict(environment),
            report_incomplete=_reporter(feature, invocation),
            secrets={name: values[name] for name in feature.secret_names()},
            private_environment=render_private_environment(feature, values, context, field=_private_env_field(feature)),
        )
        try:
            with private_files_on_vm(feature, call, admin_files=admin_files) as paths:
                emission: object = feature.session_init(replace(call, private_files=paths))
            emitted = accepted_emission(emission, call.secrets.values(), nameable=feature.shareable_secret_names())
        except UserAbort:
            # The operator stopped it; no feature refused anything.
            raise
        except AgentworksError as error:
            # The error keeps its type, for whatever its caller decides by it. It is sanitized in
            # place and then says which feature refused which session's launch.
            invocation.redactor.sanitize_error(error)
            error.args = (f"feature '{feature.name}' refused the launch of session '{session}': {error}",)
            if error.entity_kind is None and error.entity_name is None:
                # An entity the feature named stays: the type and the entity are read together.
                error.entity_kind, error.entity_name = "session", session
            raise
        for name in emitted.env:
            if name in emitter and name not in authored:
                output.warn(
                    f"Features {emitter[name]} and {feature.name} for session {session} both emit env {name}. "
                    f"{feature.name} is declared later, so its value is used"
                )
            emitter[name] = feature.name
        environment.update(
            {
                name: value if isinstance(value, str) else values[value.secret]
                for name, value in emitted.env.items()
                if name not in authored
            }
        )
        if emitted.hints:
            hints.append((feature.name, emitted.hints))
    return SessionEmission(environment, frozenset(emitter).difference(authored), tuple(hints))


def _reporter(feature: Feature, invocation: SessionFeatureInvocation) -> Callable[[str], None]:
    def report_incomplete(reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise StateError("feature returned an invalid incomplete-setup reason")
        text = invocation.redactor.sanitize(reason).rstrip(".") or "Feature reported incomplete setup"
        output.warn(f"Feature {feature.name} for session {invocation.session_name}: {text}")

    return report_incomplete


def _private_env_field(feature: Feature) -> str:
    return f"session/{feature.owner_name}.features.{feature.name}.env"
