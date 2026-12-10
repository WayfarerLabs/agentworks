"""What core accepts of a facet's emission before it stores any of it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentworks.artifacts.capture import normalize_text
from agentworks.artifacts.names import is_artifact_name
from agentworks.capabilities.feature import FeatureEmission
from agentworks.env.identity import LAUNCH_IDENTITY_ENV
from agentworks.errors import StateError, ValidationError
from agentworks.execution.envelope import checked_env
from agentworks.sources import SourceRefError

if TYPE_CHECKING:
    from agentworks.owner_setup.outcomes import Redactor


MAX_HINT_BYTES = 16 * 1024
"""The most text one emitted hint may hold, encoded as UTF-8."""


@dataclass(frozen=True)
class AcceptedEmission:
    """A facet's emission after validation: what core stores in the feature's record."""

    env: dict[str, str]
    hints: dict[str, str]


def accepted_emission(emission: object, redactor: Redactor) -> AcceptedEmission:
    """What a facet returned, once every entry is one core can store and deliver.

    Boundary: a value returned by a feature, which may be a plugin's. An
    env name must be a shell name outside the names core manages, an env
    entry must fit a request, and neither an env name nor an env value may
    be a secret the operation resolved or its log redacts. That last check
    is exact equality: it catches a secret handed straight back and cannot
    see a credential the feature's tool minted, which stays the author's
    contract. A hint has an artifact name and bounded, non-blank text. Hint
    text is not compared with secrets: matching inside prose would refuse
    legitimate text, so that too is the author's contract.
    """
    if not isinstance(emission, FeatureEmission):
        raise StateError(f"feature returned invalid result type '{type(emission).__name__}' from its facet operation")
    return AcceptedEmission(_accepted_env(emission.env, redactor), _accepted_hints(emission.hints))


def _accepted_hints(hints: object) -> dict[str, str]:
    if not isinstance(hints, Mapping) or not all(
        isinstance(name, str) and isinstance(text, str) for name, text in hints.items()
    ):
        raise StateError("feature emitted hints that are not a map of names to text")
    accepted: dict[str, str] = {}
    for name, text in hints.items():
        if not is_artifact_name(name):
            raise StateError("feature emitted a hint whose name is not a valid artifact name")
        try:
            encoded = text.encode("utf-8")
            # Stored as a declared hint's text is captured, so the two compare alike.
            accepted[name] = normalize_text(encoded)
        except (UnicodeError, SourceRefError):
            raise StateError(f"feature emitted hint '{name}' whose text is not valid UTF-8 text") from None
        if not text.strip():
            raise StateError(f"feature emitted hint '{name}' with no text")
        if len(encoded) > MAX_HINT_BYTES:
            raise StateError(f"feature emitted hint '{name}' with more than {MAX_HINT_BYTES} bytes of text")
    return accepted


def _accepted_env(env: object, redactor: Redactor) -> dict[str, str]:
    if not isinstance(env, Mapping) or not all(
        isinstance(name, str) and isinstance(value, str) for name, value in env.items()
    ):
        raise StateError("feature emitted env that is not a map of names to text values")
    for name, value in env.items():
        if name.startswith("AGENTWORKS_") or name in LAUNCH_IDENTITY_ENV:
            raise StateError(f"feature emitted env '{name}', a name Agentworks manages")
        if redactor.holds(name):
            raise StateError(
                "feature emitted env under a name that is a secret this operation resolved",
                hint="Emitted env is stored and displayed. A feature never hands a secret back.",
            )
        if redactor.holds(value):
            raise StateError(
                f"feature emitted env '{name}' with the value of a secret this operation resolved",
                hint="Emitted env is stored and displayed. A feature never hands a secret back.",
            )
    try:
        return checked_env(env)
    except ValidationError as error:
        raise StateError(f"feature emitted env that cannot be delivered: {error}") from None
