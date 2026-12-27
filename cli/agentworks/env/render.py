"""Render winning plaintext env entries without resolving secret-backed entries."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.entry import PlaintextEnvEntry
from agentworks.errors import ValidationError
from agentworks.interpolation_fields import render_scalar_field

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.env.entry import EnvEntry


def render_plaintext(
    entries: Mapping[str, EnvEntry],
    values: Mapping[str, str],
    *,
    field: str = "env",
) -> dict[str, str]:
    """Render the plaintext part of an already-merged env map.

    Authored env values are template input. Secret names and contents do not
    enter this renderer. Callers may use it before any secret resolution to
    validate an invocation, and use the same result at display or execution.
    """
    rendered: dict[str, str] = {}
    for key, entry in entries.items():
        if entry.value is None:
            continue
        location = f"{field}.{key}"
        value = render_scalar_field(
            PlaintextEnvEntry,
            "value",
            entry.value,
            values,
            location=location,
        )
        # Line breaks travel in the request intact; no exec'd environment can hold a NUL.
        if "\0" in value:
            raise ValidationError(
                f"{location}: environment value contains a NUL byte",
                entity_kind="template",
                entity_name=location,
            )
        rendered[key] = value
    return rendered
