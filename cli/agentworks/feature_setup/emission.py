"""What core accepts of a facet's emission before it stores any of it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from agentworks.capabilities.feature import FeatureEmission
from agentworks.env.identity import LAUNCH_IDENTITY_ENV
from agentworks.errors import StateError, ValidationError
from agentworks.execution.envelope import checked_env

if TYPE_CHECKING:
    from agentworks.owner_setup.outcomes import Redactor


def accepted_env(emission: object, own_secrets: Redactor) -> dict[str, str]:
    """The env a facet returned, once every entry is one core can store and deliver.

    Boundary: a value returned by a feature, which may be a plugin's. A
    name must be a shell name outside the names core manages, an entry must
    fit a request, and neither a name nor a value may be one of
    ``own_secrets``, the values this activation was given. That last check
    is exact equality: it catches a secret handed straight back and cannot
    see a credential the feature's tool minted, which stays the author's
    contract. The operation's other secrets are not compared: an operator
    may keep as a secret something a feature legitimately emits, such as a
    tenant ID. Hints are refused until a release delivers them.
    """
    if not isinstance(emission, FeatureEmission):
        raise StateError(f"feature returned invalid result type '{type(emission).__name__}' from its facet operation")
    if emission.hints:
        raise StateError(
            "feature emitted hints, which this release does not deliver",
            hint="Use a release that delivers feature hints, or a feature version that emits none.",
        )
    env = emission.env
    if not isinstance(env, Mapping) or not all(
        isinstance(name, str) and isinstance(value, str) for name, value in env.items()
    ):
        raise StateError("feature emitted env that is not a map of names to text values")
    for name, value in env.items():
        if name.startswith("AGENTWORKS_") or name in LAUNCH_IDENTITY_ENV:
            raise StateError(f"feature emitted env '{name}', a name Agentworks manages")
        if own_secrets.holds(name):
            raise StateError(
                "feature emitted env under a name that is one of its own secrets",
                hint="Emitted env is stored and displayed. A feature never hands a secret back.",
            )
        if own_secrets.holds(value):
            raise StateError(
                f"feature emitted env '{name}' with the value of one of its own secrets",
                hint="Emitted env is stored and displayed. A feature never hands a secret back.",
            )
    try:
        return checked_env(env)
    except ValidationError as error:
        raise StateError(f"feature emitted env that cannot be delivered: {error}") from None
