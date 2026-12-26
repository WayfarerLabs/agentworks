"""Operation-local setup failures reported after independent work completes."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentworks.errors import AgentworksError, ConfigError, ConnectivityError, ExternalError, StateError
from agentworks.secrets.redaction import secret_redaction_forms
from agentworks.terminal import sanitize_fact_line

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agentworks.harness_setup.model import NativeSetupState

# Remove complete terminal strings and escape sequences before the shared scalar
# boundary strips remaining controls, including truncated or malformed sequences.
_TERMINAL_SEQUENCES = re.compile(
    r"(?:\x1b[\]PX^_]|[\x90\x98\x9d-\x9f]).*?(?:\x07|\x1b\\|\x9c|$)"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*(?:[@-~]|$)|\x1b[ -/]*[@-~]",
    re.DOTALL,
)
_DIAGNOSTIC_LIMIT = 2048
_TRUNCATED = "... [truncated]"


def normalize_setup_diagnostic(text: str, *, preserve_lines: bool = False) -> str:
    """Normalize diagnostic text and secret patterns without truncating either."""
    text = _TERMINAL_SEQUENCES.sub("", text).replace("\ufffd", "")
    if preserve_lines:
        return "\n".join(sanitize_fact_line(" ".join(line.split())) for line in text.splitlines())
    return sanitize_fact_line(" ".join(text.split()))


def sanitize_setup_diagnostic(text: str, *, redactions: Iterable[str] = ()) -> str:
    """Bound a setup diagnostic to one terminal-safe line and 2 KiB of UTF-8.

    Only the explicit ``redactions`` are redacted, matching their raw and
    normalized representations before truncation. Render persisted older
    diagnostics through the same boundary without rewriting state.
    """
    patterns = {form for value in redactions for form in secret_redaction_forms(value)}
    for pattern in sorted(patterns, key=len, reverse=True):
        text = text.replace(pattern, "[REDACTED]")
    text = normalize_setup_diagnostic(text)
    normalized = {normalize_setup_diagnostic(pattern) for pattern in patterns}
    for pattern in sorted(filter(None, normalized), key=len, reverse=True):
        text = text.replace(pattern, "[REDACTED]")
    encoded = text.encode("utf-8")
    if len(encoded) > _DIAGNOSTIC_LIMIT:
        text = encoded[: _DIAGNOSTIC_LIMIT - len(_TRUNCATED)].decode("utf-8", errors="ignore") + _TRUNCATED
    return text


def sanitize_setup_error(error: AgentworksError, *, redactions: Iterable[str] = ()) -> None:
    """Keep guest-derived error text safe without changing its type or identity."""
    values = tuple(redactions)
    seen: set[int] = set()
    current: BaseException | None = error
    while isinstance(current, AgentworksError) and id(current) not in seen:
        seen.add(id(current))
        current.args = (sanitize_setup_diagnostic(str(current), redactions=values),)
        if current.hint:
            current.hint = sanitize_setup_diagnostic(current.hint, redactions=values)
        # A traceback prints an exception's notes under its message.
        if notes := getattr(current, "__notes__", None):
            current.__notes__ = [sanitize_setup_diagnostic(str(note), redactions=values) for note in notes]
        # Provider exception attributes can embed SSH argv and resolved values.
        # Keep safe domain causes, but do not expose raw provider chains in logs
        # or --debug output after sanitizing only their outer message.
        current.__context__ = None
        current.__suppress_context__ = True
        cause = current.__cause__
        if not isinstance(cause, AgentworksError):
            current.__cause__ = None
            break
        current = cause


class Redactor:
    """Sanitizes text against a fixed set of secret values that are not part of its interface.

    Core builds one from every secret an operation resolved or its log
    registered. It sanitizes the errors its own warnings quote, and gives one
    to integrations, which sanitize the guest text an error or warning
    quotes without receiving those values themselves.
    Integrations are trusted Python, so this scopes what core delivers; it
    is not an isolation boundary. :meth:`including` returns a new one rather
    than changing this one. Equality is identity, so a dataclass that holds
    one leaves it out of its comparison.
    """

    __slots__ = ("_values",)

    def __init__(self, values: Iterable[str] = ()) -> None:
        self._values = tuple(dict.fromkeys(value for value in values if value))

    def __repr__(self) -> str:
        return "Redactor(...)"

    def including(self, values: Iterable[str]) -> Redactor:
        """A redactor that also redacts ``values``."""
        return Redactor((*self._values, *values))

    def sanitize(self, text: str) -> str:
        """``text`` bounded as :func:`sanitize_setup_diagnostic` bounds it, with these values redacted."""
        return sanitize_setup_diagnostic(text, redactions=self._values)

    def sanitize_error(self, error: AgentworksError) -> None:
        """Sanitize ``error`` and its domain causes in place, as :func:`sanitize_setup_error` does."""
        sanitize_setup_error(error, redactions=self._values)


@dataclass(frozen=True)
class SetupFailure:
    """One failed setup entry of an owner's facet, with sanitized runtime diagnostics."""

    owner_kind: str
    owner_name: str
    facet: str
    entry: str
    reason: str
    hint: str | None = None


RECOVERABLE_SETUP_ERRORS = (ConfigError, StateError, ExternalError, ConnectivityError)
"""What fails one setup entry without failing the operation, when the entry raises it.

An engine records such an error against the entry and goes on to the next;
anything else propagates and aborts the operation. The same types raised by
core's own work inside an entry (persisting state, reporting a warning) are
not the entry's failure, so an engine keeps those out of this check.
"""


def setup_completion_suffix(state: NativeSetupState | None) -> str:
    """Distinguish a usable core owner from unfinished native application."""
    return (
        "; harness setup incomplete" if state is not None and any(not item.complete for item in state.records) else ""
    )


def describe_setup_failures(failures: list[SetupFailure]) -> str:
    """Describe ordered failures for terminal errors or prerequisite repair hints."""
    if not failures:
        return ""
    details = []
    for failure in failures:
        scope = " scope=admin" if failure.owner_kind == "vm" and failure.facet == "user" else ""
        detail = (
            f"{sanitize_setup_diagnostic(failure.owner_kind)}/{sanitize_setup_diagnostic(failure.owner_name)} "
            f"facet={sanitize_setup_diagnostic(failure.facet)}{scope} "
            f"integration={sanitize_setup_diagnostic(failure.entry)}: "
            f"{sanitize_setup_diagnostic(failure.reason)}"
        )
        if failure.hint:
            detail += f" Repair: {sanitize_setup_diagnostic(failure.hint)}"
        details.append(detail)
    return "Setup failed:\n" + "\n".join(details)


def raise_setup_failures(failures: list[SetupFailure]) -> None:
    """Fail the command once its independent setup work and state commits finish."""
    if failures:
        raise StateError(describe_setup_failures(failures))
