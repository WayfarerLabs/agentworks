"""What core accepts of a facet's emission before it stores any of it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentworks.artifacts.capture import normalize_text
from agentworks.artifacts.names import is_artifact_name
from agentworks.capabilities.feature import FeatureEmission
from agentworks.env.entry import SecretEnvEntry
from agentworks.env.identity import LAUNCH_IDENTITY_ENV
from agentworks.errors import StateError, ValidationError
from agentworks.execution.envelope import checked_env
from agentworks.feature_setup.model import MAX_EMITTED_HINTS, MAX_HINT_BYTES
from agentworks.sources import SourceRefError

if TYPE_CHECKING:
    from collections.abc import Collection

    from agentworks.env.merge import EmittedValue
    from agentworks.owner_setup.outcomes import Redactor


@dataclass(frozen=True)
class AcceptedEmission:
    """A facet's emission after validation: what core stores in the feature's record."""

    env: dict[str, EmittedValue]
    hints: dict[str, str]


def accepted_emission(emission: object, own_secrets: Redactor, *, nameable: Collection[str]) -> AcceptedEmission:
    """What a facet returned, once every entry is one core can store and deliver.

    Boundary: a value returned by a feature, which may be a plugin's. An
    env name must be a shell name outside the names core manages, an env
    entry must fit a request, and neither an env name nor an env value may
    be one of ``own_secrets``, the values this activation was given. That
    last check is exact equality: it catches a secret handed straight back
    and cannot see a credential the feature's tool minted, which stays the
    author's contract. The operation's other secrets are not compared: an
    operator may keep as a secret something a feature legitimately emits,
    such as a tenant ID. An env entry may instead name a secret, one of ``nameable``:
    those the operator gave this activation, or none for a facet whose
    emission nothing could later replace. A hint has an artifact name and bounded, non-blank text, and
    one emission holds a bounded number of them. A hint whose name or whole
    text equals such a secret is refused the same way. Hint text is not
    otherwise scanned: matching inside prose would refuse legitimate text,
    so that too is the author's contract.
    """
    if not isinstance(emission, FeatureEmission):
        raise StateError(f"feature returned invalid result type '{type(emission).__name__}' from its facet operation")
    return AcceptedEmission(
        _accepted_env(emission.env, own_secrets, nameable), _accepted_hints(emission.hints, own_secrets)
    )


def _accepted_hints(hints: object, own_secrets: Redactor) -> dict[str, str]:
    if not isinstance(hints, Mapping) or not all(
        isinstance(name, str) and isinstance(text, str) for name, text in hints.items()
    ):
        raise StateError("feature emitted hints that are not a map of names to text")
    if len(hints) > MAX_EMITTED_HINTS:
        raise StateError(f"feature emitted more than {MAX_EMITTED_HINTS} hints")
    accepted: dict[str, str] = {}
    for name, text in hints.items():
        if own_secrets.holds(name):
            raise StateError(
                "feature emitted a hint under a name that is one of its own secrets",
                hint="Emitted hints are stored and delivered to agents. A feature never hands a secret back.",
            )
        if not is_artifact_name(name):
            raise StateError("feature emitted a hint whose name is not a valid artifact name")
        if own_secrets.holds(text):
            raise StateError(
                f"feature emitted hint '{name}' whose text is one of its own secrets",
                hint="Emitted hints are stored and delivered to agents. A feature never hands a secret back.",
            )
        try:
            encoded = text.encode("utf-8")
            # Stored as a declared hint's text is captured, so the two compare alike.
            accepted[name] = normalize_text(encoded)
        except (UnicodeError, SourceRefError):
            raise StateError(
                f"feature emitted hint '{name}' whose text cannot be encoded as UTF-8 or contains a NUL"
            ) from None
        if not text.strip():
            raise StateError(f"feature emitted hint '{name}' with no text")
        if len(encoded) > MAX_HINT_BYTES:
            raise StateError(f"feature emitted hint '{name}' with more than {MAX_HINT_BYTES} bytes of text")
    return accepted


def _accepted_env(env: object, own_secrets: Redactor, nameable: Collection[str]) -> dict[str, EmittedValue]:
    if not isinstance(env, Mapping) or not all(
        isinstance(name, str) and isinstance(value, (str, SecretEnvEntry)) for name, value in env.items()
    ):
        raise StateError("feature emitted env that is not a map of names to text values or secret entries")
    for name, value in env.items():
        if name.startswith("AGENTWORKS_") or name in LAUNCH_IDENTITY_ENV:
            raise StateError(f"feature emitted env '{name}', a name Agentworks manages")
        if own_secrets.holds(name):
            raise StateError(
                "feature emitted env under a name that is one of its own secrets",
                hint="Emitted env is stored and displayed. A feature never hands a secret back.",
            )
        if isinstance(value, SecretEnvEntry):
            # The refused name is not quoted: a feature may have put the secret's value there.
            if value.secret not in nameable:
                raise StateError(
                    f"feature emitted env '{name}' naming a secret it cannot hand on",
                    hint=(
                        "A vm, user or session facet may name a secret that a config field outside "
                        "its private env and files names. "
                        "A workspace facet may name none, since nothing runs it again."
                    ),
                )
        elif own_secrets.holds(value):
            raise StateError(
                f"feature emitted env '{name}' with the value of one of its own secrets",
                hint="Emitted env is stored and displayed. Emit the secret's name (SecretEnvEntry), not its value.",
            )
    try:
        # A secret entry's value is not known here, so only its variable's name is checked.
        checked_env({name: value if isinstance(value, str) else "" for name, value in env.items()})
        return dict(env)
    except ValidationError as error:
        raise StateError(f"feature emitted env that cannot be delivered: {error}") from None
