"""Operation-local setup failures reported after independent work completes."""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentworks.errors import AgentworksError, ConfigError, ConnectivityError, ExternalError, StateError
from agentworks.secrets.redaction import redaction_patterns
from agentworks.terminal import sanitize_fact_line

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from agentworks.artifacts.state import CapturedArtifacts
    from agentworks.feature_setup.model import FeatureSetupState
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

    The explicit ``redactions`` are redacted, matching their raw and
    normalized representations before truncation, and under the CLI every
    secret the invocation resolved. Render persisted older diagnostics
    through the same boundary without rewriting state.
    """
    patterns = redaction_patterns(redactions)
    for pattern in patterns:
        text = text.replace(pattern, "[REDACTED]")
    text = normalize_setup_diagnostic(text)
    normalized = {normalize_setup_diagnostic(pattern) for pattern in patterns}
    for pattern in sorted(filter(None, normalized), key=len, reverse=True):
        text = text.replace(pattern, "[REDACTED]")
    encoded = text.encode("utf-8")
    if len(encoded) > _DIAGNOSTIC_LIMIT:
        text = encoded[: _DIAGNOSTIC_LIMIT - len(_TRUNCATED)].decode("utf-8", errors="ignore") + _TRUNCATED
    return text


def failure_reason(error: BaseException | str) -> str:
    """What a result line says of ``error``, unsanitized: its message and hint, or its type and message if unexpected.

    A result line is often the only place such an error shows, and its message
    can be empty or mean nothing without the type, as a ``KeyError``'s does.
    """
    if isinstance(error, AgentworksError):
        return f"{error} {error.hint}" if error.hint else str(error)
    if isinstance(error, Exception):
        return f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
    return str(error)


def sanitize_setup_error(error: AgentworksError, *, redactions: Iterable[str] = ()) -> None:
    """Keep the text of ``error`` and its domain causes safe to show, without changing its type or identity."""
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
        # or --debug output after sanitizing only their outer message. A note
        # keeps the type of the cause dropped.
        current.__context__ = None
        current.__suppress_context__ = True
        cause = current.__cause__
        if cause is not None and not isinstance(cause, AgentworksError):
            current.add_note(f"Caused by {type(cause).__name__}")
            current.__cause__ = None
            break
        current = cause


@contextmanager
def redacted_errors(redactions: Iterable[str], *, entity_kind: str, hint: str | None = None) -> Iterator[None]:
    """Sanitize an operation's failures when something other than the CLI prints them, such as a command's own warning.

    An error that only reaches the CLI needs none of this: the CLI redacts
    every error it renders or logs.

    An exception that is not an ``AgentworksError``, such as an integration's own
    bug, leaves as an :class:`ExternalError` naming its type: its message,
    attributes and causes may hold a secret, and only its message can be sanitized
    in general. The traceback keeps the original frames, so the error log that the
    CLI writes for this type, or ``--debug``, still shows where it was raised.
    ``hint`` can name the operation log, which has the original exception and its
    causes, redacted, only if it closes inside this context.
    """
    values = tuple(redactions)
    try:
        try:
            yield
        except AgentworksError:
            raise
        except Exception as error:
            replacement = ExternalError(f"{type(error).__name__}: {error}", entity_kind=entity_kind, hint=hint)
            raise replacement.with_traceback(error.__traceback__) from None
    except AgentworksError as error:
        # This also drops the original exception, which is still the context.
        sanitize_setup_error(error, redactions=values)
        raise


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

    def holds(self, value: str) -> bool:
        """Whether ``value`` is exactly one of these secret values, not merely text that contains one."""
        return value in self._values

    def sanitize(self, text: str) -> str:
        """``text`` bounded as :func:`sanitize_setup_diagnostic` bounds it, with these values redacted."""
        return sanitize_setup_diagnostic(text, redactions=self._values)

    def sanitize_error(self, error: AgentworksError) -> None:
        """Sanitize ``error`` and its domain causes in place, as :func:`sanitize_setup_error` does."""
        sanitize_setup_error(error, redactions=self._values)


@dataclass(frozen=True)
class SetupFailure:
    """One failed setup entry of an owner's facet, with sanitized runtime diagnostics.

    ``kind`` is the entry's capability kind. It and ``entry`` together name
    what failed, since a feature and a harness integration may share a name.
    """

    owner_kind: str
    owner_name: str
    facet: str
    kind: str
    entry: str
    reason: str
    hint: str | None = None

    @property
    def label(self) -> str:
        """The failed entry as ``<kind>/<name>``, the form a resource is named in."""
        return f"{self.kind}/{self.entry}"


def collect_setup_failure(
    failures: list[SetupFailure],
    error: AgentworksError,
    *,
    owner_kind: str,
    owner_name: str,
    facet: str,
    kind: str,
    entry: str,
    repair: str,
    redactor: Redactor,
    record: Callable[[str], None],
    log_warning: Callable[[str], None] | None = None,
) -> None:
    """Collect one entry's recoverable error as a failure, and log it.

    The reason and hint are sanitized with ``redactor``, and ``repair``, the
    sentence naming the owner's repair operation, follows the error's own
    hint. ``record`` persists the reason against the entry first: if that
    raises, the operation aborts with nothing collected.
    """
    reason = redactor.sanitize(str(error)).strip() or type(error).__name__
    hint = redactor.sanitize(f"{error.hint} {repair}" if error.hint else repair)
    record(reason)
    failure = SetupFailure(owner_kind, owner_name, facet, kind, entry, reason, hint)
    failures.append(failure)
    if log_warning is not None:
        log_warning(f"Setup failed for {owner_kind}/{owner_name} facet={facet} {failure.label}: {reason}")


RECOVERABLE_SETUP_ERRORS = (ConfigError, StateError, ExternalError, ConnectivityError)
"""What fails one setup entry without failing the operation, when the entry raises it.

An engine records such an error against the entry and goes on to the next;
anything else propagates and aborts the operation. The same types raised by
core's own work inside an entry (persisting state, reporting a warning) are
not the entry's failure, so an engine wraps those in
:class:`SetupInfrastructureFailure` to keep them out of this check.
"""


class SetupInfrastructureFailure(Exception):
    """Carries an error from core's own work inside an entry past the entry's recovery boundary.

    An engine raises this from the callbacks it hands an entry, catches it
    ahead of :data:`RECOVERABLE_SETUP_ERRORS`, and re-raises ``original``.
    """

    def __init__(self, original: Exception) -> None:
        self.original = original
        super().__init__()


def setup_repair_hint(component: str, owner_name: str) -> str:
    """The operation that reruns one owner component's setup, as a sentence."""
    if component == "workspace":
        return (
            f"Inspect workspace '{owner_name}' before deciding whether to recreate it; "
            "no workspace reinit is available."
        )
    return f"Run 'agw {'agent' if component == 'agent' else 'vm'} reinit {owner_name}'."


@dataclass(frozen=True)
class AppliedSetup:
    """The records an owner's setup produced; a part is absent when its engine did not run."""

    features: FeatureSetupState | None = None
    harness: NativeSetupState | None = None
    capture: CapturedArtifacts | None = None
    """The artifact capture harness setup routed from: the declared capture plus the hints features
    emitted. An existing owner's setup has already persisted it. On the buffered path nothing has,
    and the caller persists it with the owner row."""


def setup_completion_suffix(applied: AppliedSetup | None) -> str:
    """Distinguish a usable core owner from unfinished setup, naming each engine with unfinished records."""
    if applied is None:
        return ""
    parts = (("feature", applied.features), ("harness", applied.harness))
    return "".join(
        f"; {label} setup incomplete"
        for label, state in parts
        if state is not None and any(not item.complete for item in state.records)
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
            f"{sanitize_setup_diagnostic(failure.label)}: "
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
