"""Output contract between business logic and the presentation layer.

Business logic describes *what* it is saying; the handler decides *how* it
looks. Every line carries a semantic **role**, never baked-in presentation:

- ``info`` -> body (a normal step/status line)
- ``detail`` -> de-emphasized / secondary body (a supporting aside)
- ``notice`` -> mandatory operation notice on stderr, even during suppression
- ``warn`` / ``error`` -> a warning / a failed-outcome line (both on stderr)
- ``result`` -> a command's terminal outcome line
- ``section(title)`` -> a header that groups the lines emitted inside its
  ``with`` block

See :class:`Role` for the full vocabulary. Business logic never formats
output: it puts no indentation, no ``=== ... ===`` decoration, and no ANSI
color into a message string, and it must not import typer or call sys.exit.
Errors are signalled by raising from the exception hierarchy below; the CLI
entry point catches them and renders them through the ERROR role.

A caller that has already composed a formatted line and just needs one
*token* inside it colored (a status label like `agw doctor`'s ``[ok]``/
``[warn]``, not a whole line) calls :func:`style_status` with a
:class:`StatusStyle` instead of going through a :class:`Role`; it is a
narrower, string-in-string-out sibling of :func:`emit`.

**Section level is ambient.** ``section()`` opens a section whose header
renders at the current depth and whose body renders one level deeper; the
depth is carried in a ``contextvars`` variable, so a callee emitting output
while a caller holds an open section nests automatically, with no output
handle threaded through the call tree. The level is per-flow (each thread /
task reads its own); the active handler is a module global. ``result()``
always renders at level 0 so a command's closing line stays flush-left even
inside nested sections.

**The handler owns all presentation.** Indentation, header decoration, and
color are the handler's job, so the same output stream renders as a colored,
indented terminal transcript (``TyperHandler``), as plain text
(``_DefaultHandler``), as structured test capture (the test handler), or, in
future, as web markup, with the business logic unchanged. Set the handler
once at the entry point via :func:`set_handler`. Color lives only in the
terminal handler and only on an interactive TTY (suppressed under
``NO_COLOR`` and on a pipe or redirect).

**Batch attribution is presentation, not authority.** A target scope binds
an index from the complete selection, even when its work runs in a separate
dispatch lane. The handler places its prefix before the role's decoration.
Coordinator output carries no identity or color. Joined phase reporters
hold only a display handle; ordinary emissions and prompts end its open
append-only dot run before writing anything else.

**A dead stream never fails the caller.** Once nothing reads a stream (the
program on the other end of a pipe exited, or the terminal hung up), a write
to it fails, and a status line must not be what decides a command's outcome:
a rollback that dies on its first line leaves a VM running with no row. The
handlers write their lines through :func:`tolerating_dead_sink`, which points
the stream's descriptor at the null device on the first such failure, so the
command carries on, silently on that stream. Prompts are not guarded: they
read an answer, which a dead stream cannot give either.
"""

from __future__ import annotations

import contextlib
import errno
import os
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import Enum, auto
from threading import Event, RLock
from typing import IO, TYPE_CHECKING, Any, Literal, Protocol

from agentworks._output_phase import DotLine, DotPhase

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence

# Re-export the kind-based exception hierarchy from agentworks.errors so existing
# `from agentworks.output import X` users keep working. New code should prefer
# importing from agentworks.errors directly. The __all__ below marks these
# names as explicit re-exports for mypy strict (no_implicit_reexport).
from agentworks.errors import (
    AgentworksError,
    AlreadyExistsError,
    AuthorizationError,
    BackupError,
    BrokenStateError,
    ConfigError,
    ConnectivityError,
    ExternalError,
    NotFoundError,
    ProvisioningError,
    SecretUnavailableError,
    StateError,
    UserAbort,
    ValidationError,
)

__all__ = [
    "AgentworksError",
    "AlreadyExistsError",
    "AuthorizationError",
    "BackupError",
    "BrokenStateError",
    "ConfigError",
    "ConnectivityError",
    "ExternalError",
    "NotFoundError",
    "ProvisioningError",
    "SecretUnavailableError",
    "StateError",
    "UserAbort",
    "ValidationError",
]

# ---------------------------------------------------------------------------
# Dead streams
# ---------------------------------------------------------------------------


def consumer_left(error: OSError) -> bool:
    """Whether a failed write or flush means nothing reads the stream any more.

    That is ``BrokenPipeError`` or ``ConnectionResetError`` (``| head`` exited,
    or ``| tee`` went with its terminal), ``EIO`` (the terminal itself hung
    up), and on Windows ``EINVAL``, which is how CPython reports a pipe whose
    reader closed there. Any other failure, a full disk under ``> file`` for
    one, still means the output is wanted and was lost.
    """
    if isinstance(error, (BrokenPipeError, ConnectionResetError)) or error.errno == errno.EIO:
        return True
    return sys.platform == "win32" and error.errno == errno.EINVAL


def point_at_null_device(stream: IO[Any]) -> None:
    """Point ``stream``'s descriptor at the null device, best effort.

    What the stream still buffers, every later write through any object on
    that descriptor, a child process that inherits it, and the interpreter's
    flush at exit then all succeed. A stream with no descriptor, or no null
    device to open, is left as it is.
    """
    with contextlib.suppress(OSError, ValueError):
        null = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(null, stream.fileno())
        finally:
            os.close(null)


@contextmanager
def tolerating_dead_sink(stream: IO[Any]) -> Iterator[None]:
    """Carry on past a write or flush to ``stream`` that fails because :func:`consumer_left` holds.

    The first such failure points the stream at the null device
    (:func:`point_at_null_device`), so the rest of the process writes nowhere
    on it rather than failing again. Any other error propagates.
    """
    try:
        yield
    except OSError as error:
        if not consumer_left(error):
            raise
        point_at_null_device(stream)


# ---------------------------------------------------------------------------
# Roles and rendering helpers
# ---------------------------------------------------------------------------


class Role(Enum):
    """The semantic intent of a one-shot output line.

    The handler maps role + section level to concrete indentation and
    decoration (the free functions never pre-render either). ERROR is
    emitted by :func:`error`.
    STATUS is realized for inline status-token styling via
    :func:`style_status` (e.g. the ``[ok]``/``[warn]`` labels in `agw
    doctor`); it has no public whole-line ``emit`` free function of its
    own; a caller that ever needs to emit a whole line under this role
    can add one without disturbing the token styler.
    """

    BODY = auto()  # info(): a normal body line / step
    DETAIL = auto()  # detail(): de-emphasized / secondary body
    NOTICE = auto()  # notice(): mandatory operation notice, stderr
    WARNING = auto()  # warn(): non-fatal warning, stderr
    ERROR = auto()  # error(): failed terminal outcome, stderr
    HEADER = auto()  # section() header
    RESULT = auto()  # result(): terminal outcome line, always level 0
    STATUS = auto()  # realized via style_status(); no whole-line emit yet


_INDENT_UNIT = "  "


def _pad(level: int) -> str:
    """Indentation prefix for a section ``level`` (2 spaces per level)."""
    return _INDENT_UNIT * level


def _render_header(title: str, level: int) -> str:
    """Decorate a section header by depth: ``=== t ===`` at level 0,
    ``--- t ---`` at level 1, plain ``t`` at level 2+.

    The rule characters are literal text (not ANSI), so they survive a
    pipe. This helper is shared by
    the terminal handlers so their decoration cannot drift apart.
    """
    if level == 0:
        return f"=== {title} ==="
    if level == 1:
        return f"--- {title} ---"
    return title


class StatusStyle(Enum):
    """The semantic color of a status token: the realized form of the
    STATUS role, which has no whole-line ``emit`` rendering of its own.

    A *token* styler: it colors a short label (e.g. the ``[ok]`` in
    ``agw doctor``'s ``  [ok]   name: message``) that the caller has
    already composed into a formatted line, as opposed to :func:`Role`
    values, which each map to a whole rendered line. Kept business-logic
    neutral (GOOD/NEUTRAL/WARN/BAD rather than OK/INFO/WARN/FAIL) so it
    can style any status vocabulary, not just doctor's.
    """

    GOOD = auto()
    NEUTRAL = auto()
    WARN = auto()
    BAD = auto()


def style_status(text: str, style: StatusStyle) -> str:
    """Style a status token per ``style``, via the current handler.

    Returns ``text`` unchanged when color is disabled (or the handler
    doesn't colorize, e.g. in tests). Distinct from :func:`emit`: this
    colors a token composed into a caller-formatted line rather than
    rendering a whole line itself.
    """
    return _handler.style_status(text, style)


@dataclass(frozen=True)
class Target:
    """Display identity frozen from the complete, ordered batch selection.

    A batch's coordinator and workers share one object per target, so
    ``warned`` is set by any warning shown under this identity and the
    target's summary line can say so.
    """

    ordinal: int
    total: int
    label: str
    warned: Event = field(default_factory=Event, compare=False, repr=False)

    @property
    def prefix(self) -> str:
        return f"[{self.ordinal:>{len(str(self.total))}}/{self.total} {self.label}]"


# ---------------------------------------------------------------------------
# Progress handle
# ---------------------------------------------------------------------------


class Progress(Protocol):
    """Handle returned by OutputHandler.progress() for tracking a long operation."""

    def update(self, current: int | None = None, message: str | None = None) -> None:
        """Report progress. current is meaningful when total was provided."""
        ...

    def done(self, message: str | None = None) -> None:
        """Mark the operation as complete."""
        ...


# ---------------------------------------------------------------------------
# Handler protocol
# ---------------------------------------------------------------------------


class OutputHandler(Protocol):
    """Contract for all user-facing output from business logic.

    Implementations decide rendering: terminal, web, test capture, etc.
    A single :meth:`emit` carries every one-shot line, tagged with its
    :class:`Role`; the interactive and progress methods keep distinct
    signatures. Every method receives the ambient section ``level`` so
    the handler owns all indentation and decoration.
    """

    def emit(self, role: Role, message: str, level: int, *, target: Target | None = None, batch: bool = False) -> None:
        """Render a one-shot line for ``role`` at section ``level``."""
        ...

    def phase_fragment(self, text: str) -> None:
        """Write and flush a coordinator progress fragment to stdout without adding a newline."""
        ...

    def style_status(self, text: str, style: StatusStyle) -> str:
        """Style a status token per ``style``. Returns ``text`` unchanged
        when the handler doesn't colorize (or color is disabled)."""
        ...

    def confirm(self, message: str, level: int, default: bool = False) -> bool:
        """Present a yes/no question. Returns True for yes, False for no."""
        ...

    def choose(self, message: str, options: list[str], level: int) -> int:
        """Present a list of options. Returns the index of the selected option."""
        ...

    def pause(self, message: str, level: int) -> None:
        """Wait for user acknowledgment (press Enter)."""
        ...

    def prompt(self, label: str, level: int, default: str | None = None) -> str:
        """Collect a string value. If default is provided and user enters nothing, returns default."""
        ...

    def prompt_secret(self, label: str, level: int, hint: str | None = None) -> str:
        """Collect a secret value with masked input. Rejects empty values."""
        ...

    def progress(self, label: str, level: int, total: int | None = None) -> Progress:
        """Start a tracked operation. Returns a Progress handle.

        If total is provided, the operation is determinate (percentage-based).
        Otherwise it is indeterminate (elapsed time only).
        """
        ...


# ---------------------------------------------------------------------------
# Default handler (plain print, no terminal magic)
# ---------------------------------------------------------------------------


def _print(message: str, *, err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    with tolerating_dead_sink(stream):
        print(message, file=stream)


class _DefaultProgress:
    # Progress sub-lines render one level deeper than the section body
    # (``pad(level + 1)``), which preserves today's hardcoded 2-space
    # indent at level 0 (byte-identical) while tracking section depth.
    def __init__(self, label: str, level: int, total: int | None = None) -> None:
        self._label = label
        self._level = level
        self._total = total
        self._start = time.monotonic()

    def update(self, current: int | None = None, message: str | None = None) -> None:
        parts = [f"{_pad(self._level + 1)}{self._label}..."]
        if current is not None and self._total is not None and self._total > 0:
            pct = current / self._total * 100
            parts.append(f" {pct:.0f}% ({current}/{self._total})")
        if message:
            parts.append(f" {message}")
        _print("".join(parts))

    def done(self, message: str | None = None) -> None:
        elapsed = time.monotonic() - self._start
        suffix = f" {message}" if message else ""
        _print(f"{_pad(self._level + 1)}{self._label} done ({elapsed:.0f}s){suffix}")


class _SilentProgress:
    def update(self, current: int | None = None, message: str | None = None) -> None:
        del current, message

    def done(self, message: str | None = None) -> None:
        del message


class _DefaultHandler:
    def emit(self, role: Role, message: str, level: int, *, target: Target | None = None, batch: bool = False) -> None:
        err = role in (Role.NOTICE, Role.WARNING, Role.ERROR)
        if target is not None and not message:
            _print("", err=err)
            return
        prefix = f"{target.prefix} " if target is not None else ""
        if role is Role.NOTICE:
            body = f"{_pad(level)}Notice: {message}"
        elif role is Role.WARNING:
            body = f"{_pad(level)}Warning: {message}"
        elif role is Role.ERROR:
            body = f"{_pad(level)}Error: {message}"
        elif role is Role.HEADER:
            if level in (0, 1):
                _print("")
            body = f"{_pad(level)}{_render_header(message, level)}"
        elif role is Role.DETAIL:
            body = f"{_pad(level + 1)}{message}"
        elif role is Role.RESULT:
            body = message
        else:
            body = f"{_pad(level)}{message}"
        _print(f"{prefix}{body}", err=err)

    def phase_fragment(self, text: str) -> None:
        stream = sys.stdout
        with tolerating_dead_sink(stream):
            stream.write(text)
            stream.flush()

    def style_status(self, text: str, style: StatusStyle) -> str:
        return text

    def confirm(self, message: str, level: int, default: bool = False) -> bool:
        try:
            suffix = " [Y/n]" if default else " [y/N]"
            response = input(f"{_pad(level)}{message}{suffix} ").strip().lower()
            if not response:
                return default
            return response in ("y", "yes")
        except (EOFError, KeyboardInterrupt):
            raise UserAbort("interrupted") from None

    def choose(self, message: str, options: list[str], level: int) -> int:
        try:
            print(f"{_pad(level)}{message}")
            for i, option in enumerate(options, 1):
                print(f"{_pad(level + 1)}{i}) {option}")
            while True:
                try:
                    choice = int(input(f"{_pad(level)}Choice: "))
                    if 1 <= choice <= len(options):
                        return choice - 1
                except ValueError:
                    pass
                print(f"{_pad(level)}Invalid choice. Enter 1-{len(options)}.")
        except (EOFError, KeyboardInterrupt):
            raise UserAbort("interrupted") from None

    def pause(self, message: str, level: int) -> None:
        try:
            input(f"{_pad(level)}{message}")
        except (EOFError, KeyboardInterrupt):
            raise UserAbort("interrupted") from None

    def prompt(self, label: str, level: int, default: str | None = None) -> str:
        try:
            suffix = f" [{default}]" if default else ""
            value = input(f"{_pad(level)}{label}{suffix}: ").strip()
            return value if value else (default or "")
        except (EOFError, KeyboardInterrupt):
            raise UserAbort("interrupted") from None

    def prompt_secret(self, label: str, level: int, hint: str | None = None) -> str:
        import getpass

        try:
            if hint:
                # Hint renders one level deeper than the label so today's
                # 2-space indent is preserved at level 0.
                print(f"{_pad(level + 1)}{hint}", file=sys.stderr)
            while True:
                value = getpass.getpass(f"{_pad(level)}{label}: ")
                if value.strip():
                    return value
                print("(empty, try again)", file=sys.stderr)
        except (EOFError, KeyboardInterrupt):
            pass
        raise UserAbort("interrupted") from None

    def progress(self, label: str, level: int, total: int | None = None) -> Progress:
        _print(f"{_pad(level + 1)}{label}...")
        return _DefaultProgress(label, level, total)


# ---------------------------------------------------------------------------
# Module API
# ---------------------------------------------------------------------------

# Request presentation state is per-flow; the handler stays a module global
# so output emitted from an existing worker thread still sees the installed
# handler. See output-model-lld.md sec 1 for the rationale.
_level: ContextVar[int] = ContextVar("_output_level", default=0)
_presentation_suppressed: ContextVar[bool] = ContextVar("_presentation_suppressed", default=False)
_target: ContextVar[Target | None] = ContextVar("_output_target", default=None)
_selection: ContextVar[dict[str, Target] | None] = ContextVar("_output_selection", default=None)
_emission_lock = RLock()
_dots = DotLine(_emission_lock)
_handler: OutputHandler = _DefaultHandler()


@dataclass
class _CommandMode:
    batch: bool = False


_mode: ContextVar[_CommandMode | bool] = ContextVar("_output_mode", default=False)


def _batch_enabled() -> bool:
    mode = _mode.get()
    return mode.batch if isinstance(mode, _CommandMode) else mode


@contextmanager
def command_presentation() -> Iterator[None]:
    """Give one CLI invocation, including its error catch, a fresh mode."""
    token = _mode.set(_CommandMode())
    try:
        yield
    finally:
        _mode.reset(token)


@contextmanager
def batch_presentation(enabled: bool) -> Iterator[None]:
    """Present a batch request's control output, even before targets are known."""
    if not enabled:
        yield
        return
    mode = _mode.get()
    if isinstance(mode, _CommandMode):
        mode.batch = True
    mode_token = _mode.set(mode if isinstance(mode, _CommandMode) else True)
    try:
        with target(None):
            yield
    finally:
        _mode.reset(mode_token)


@contextmanager
def batch_selection(labels: Iterable[str]) -> Iterator[None]:
    """Freeze identities from the complete selection, independently of dispatch lanes."""
    labels = tuple(labels)
    token = _selection.set(
        {label: Target(ordinal, len(labels), label) for ordinal, label in enumerate(labels, start=1)}
    )
    try:
        with batch_presentation(True):
            yield
    finally:
        _selection.reset(token)


def selected_target(label: str) -> Target | None:
    """Look up display identity in the current selection, not in a worker lane."""
    selection = _selection.get()
    return selection.get(label) if selection is not None else None


def target_output(label: str) -> contextlib.AbstractContextManager[None]:
    """Attribute output to a selected label; outside a batch leave it unindexed."""
    return target(selected_target(label))


type TargetStatus = Literal["success", "failed", "blocked", "skipped", "canceled"]
"""How one target of a batch ended."""


def summarize_target(
    kind: str, name: str, status: TargetStatus, detail: str, *, cleanup_errors: tuple[str, ...] = ()
) -> None:
    """Emit a batch target's one summary line, in the role its outcome calls for, then its cleanup errors.

    A success counts as one with warnings when its cleanup failed or when
    anything warned under the target's identity while the batch ran.
    """
    selected = selected_target(f"{kind}:{name}")
    warned = bool(cleanup_errors) or (selected is not None and selected.warned.is_set())
    if status in ("failed", "blocked"):
        emit = error
    elif status != "success" or warned:
        emit = warn
    else:
        emit = result
    shown = "success with warnings" if status == "success" and warned else status
    with target(selected):
        emit(f"{kind} '{name}': {shown}{detail}")
        for diagnostic in cleanup_errors:
            warn(f"{kind} '{name}' cleanup: {diagnostic}")


@dataclass(frozen=True)
class Presentation:
    """Presentation state safe to carry into a fresh worker context."""

    level: int
    suppressed: bool
    batch: bool


def capture_presentation() -> Presentation:
    """Capture presentation only, without copying native or secret authority."""
    return Presentation(_current_level(), presentation_suppressed(), _batch_enabled())


@contextmanager
def target(identity: Target | None, *, presentation: Presentation | None = None) -> Iterator[None]:
    """Bind an identity, or clear it for coordinator-owned output."""
    target_token = _target.set(identity)
    try:
        if presentation is None:
            yield
        else:
            level_token = _level.set(presentation.level)
            suppressed_token = _presentation_suppressed.set(presentation.suppressed)
            mode_token = _mode.set(presentation.batch)
            try:
                yield
            finally:
                _mode.reset(mode_token)
                _presentation_suppressed.reset(suppressed_token)
                _level.reset(level_token)
    finally:
        _target.reset(target_token)


def _emit(role: Role, message: str, level: int) -> None:
    """Serialize one semantic emission, attributing every target-owned line."""
    identity = _target.get()
    batch = _batch_enabled()
    lines = (message,) if identity is None else message.splitlines() or [""]
    with _emission_lock:
        _dots.close_run()
        for line in lines:
            _handler.emit(role, line, level, target=identity, batch=batch)


def _current_level() -> int:
    """The ambient section level for the current flow (0 = top level)."""
    return _level.get()


@contextmanager
def suppress_presentation() -> Iterator[None]:
    """Temporarily suppress ordinary service presentation for machine output.

    Prompts retain their handler path and interactivity; this only prevents
    service status, progress, and resolver narration from corrupting stdout.
    """
    token = _presentation_suppressed.set(True)
    try:
        yield
    finally:
        _presentation_suppressed.reset(token)


def presentation_suppressed() -> bool:
    """Return whether ordinary presentation is suppressed for this request.

    The per-flow context preserves nesting semantics. Callers that dispatch
    work to a thread carry only its presentation state into a fresh context.
    """
    return _presentation_suppressed.get()


@contextmanager
def section(title: str | None = None) -> Iterator[None]:
    """Open a section: emit an optional header at the current level, then
    render the body one level deeper until the block exits.

    Pass ``title`` for a ``=== / --- / plain`` header (decorated by
    depth); pass ``None`` (or omit it) for a headerless indented
    sub-block. The level is restored on exit, including when the body
    raises, so a section can never strand the ambient level.
    """
    level = _current_level()
    if title is not None and not presentation_suppressed():
        _emit(Role.HEADER, title, level)
    token = _level.set(level + 1)
    try:
        yield
    finally:
        _level.reset(token)


def count(n: int, noun: str, plural: str | None = None) -> str:
    """Format a count with a correctly pluralized noun.

    ``count(1, "package") -> "1 package"``; ``count(3, "package") ->
    "3 packages"``. Pass ``plural`` for irregular nouns. Keeps operator
    strings grammatical without the ``(s)`` shortcut.
    """
    word = noun if n == 1 else (plural or f"{noun}s")
    return f"{n} {word}"


def render_table(
    headers: list[str],
    rows: Sequence[Sequence[str]],
    *,
    max_col_width: int = 20,
    max_col_widths: Mapping[int, int] | None = None,
) -> list[str]:
    """Render a left-justified table into a list of lines.

    Returns the header row, a dashed rule line matching its width, then
    one line per row. Columns are separated by two spaces. Each column
    sizes to its widest cell (header included) but is capped at
    ``max_col_width``; a cell longer than the cap is truncated to
    ``cell[: max_col_width - 3] + "..."`` (so a 21-char cell becomes 20
    chars), while a cell of exactly the cap is left intact. Columns whose
    content all fits under the cap keep their natural, narrower width.
    ``max_col_widths`` can override the cap for selected zero-based column
    indexes without changing the default for the remaining columns.

    The caller emits each returned line via :func:`info`.
    """
    columns = list(zip(headers, *rows, strict=True))
    column_caps = max_col_widths if max_col_widths is not None else {}
    widths = [
        min(column_caps.get(index, max_col_width), max(len(cell) for cell in column))
        for index, column in enumerate(columns)
    ]

    def _line(cells: Sequence[str]) -> str:
        rendered = (truncate(cell, width).ljust(width) for cell, width in zip(cells, widths, strict=True))
        return "  ".join(rendered).rstrip()

    header_line = _line(headers)
    lines = [header_line, "-" * len(header_line)]
    lines.extend(_line(row) for row in rows)
    return lines


def truncate(text: str, width: int) -> str:
    """Truncate ``text`` to ``width`` with a trailing ``...`` when it
    overflows; leave text that already fits untouched. When ``width`` is
    too small to fit the ellipsis (<= 3), hard-truncate to ``width`` so the
    result never exceeds it.

    The shared cell-truncation helper: used by :func:`render_table` and by
    bespoke table renderers (e.g. the secret list view) that cap their own
    columns."""
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."


def info(message: str) -> None:
    """Emit a top-level status message."""
    if not presentation_suppressed():
        _emit(Role.BODY, message, _current_level())


def detail(message: str) -> None:
    """Emit a de-emphasized detail / secondary body line.

    The ``DETAIL`` role renders one notch deeper than a sibling
    :func:`info` line at the ambient section level. To nest a group of
    detail lines further (the old ``indent=`` argument's job), wrap them
    in a :func:`section` block; a headerless ``section()`` pushes a level
    with no header line.
    """
    if not presentation_suppressed():
        _emit(Role.DETAIL, message, _current_level())


def warn(message: str) -> None:
    """Emit a non-fatal warning, noting it on the target it is about."""
    identity = _target.get()
    if identity is not None:
        identity.warned.set()
    if not presentation_suppressed():
        _emit(Role.WARNING, message, _current_level())


def notice(message: str) -> None:
    """Emit a mandatory stderr notice, including during presentation suppression."""
    _emit(Role.NOTICE, message, _current_level())


def result(message: str) -> None:
    """Emit a terminal outcome line for the command.

    Always renders at level 0, regardless of the ambient section, so the
    closing line of a command stays flush-left even inside nested
    sections.
    """
    if not presentation_suppressed():
        _emit(Role.RESULT, message, 0)


def error(message: str) -> None:
    """Emit an error line: a command's failed terminal outcome.

    Always renders at level 0 on stderr. The handler owns the ``Error:``
    prefix (colored red on a TTY), so callers pass the message text
    without it, exactly mirroring how :func:`warn` owns ``Warning:``.
    Emitted from the CLI entry-point catch (``cli/_entry.py``) and, for a
    batch, once per failed or blocked target in its summary.
    """
    _emit(Role.ERROR, message, 0)


def _before_prompt() -> None:
    """Check the native locks this invocation holds before any prompt.

    Shows the notice of a set acquired to prompt, and raises ``StateError``
    under any other held set (``native_locks.prompt_notice``).
    """
    from agentworks import native_locks

    native_locks.prompt_notice()


def confirm(message: str, default: bool = False) -> bool:
    """Present a yes/no question. Returns True for yes, False for no.

    A non-interactive invocation answers no without asking, so it shows no
    held-lock notice and is not refused under a held set.
    """
    if non_interactive():
        return False
    _before_prompt()
    with _dots.pause_for_input():
        return _handler.confirm(message, _current_level(), default)


def choose(message: str, options: list[str]) -> int:
    """Present a list of options. Returns the index of the selected option."""
    _before_prompt()
    with _dots.pause_for_input():
        return _handler.choose(message, options, _current_level())


def pause(message: str) -> None:
    """Wait for user acknowledgment (press Enter)."""
    _before_prompt()
    with _dots.pause_for_input():
        _handler.pause(message, _current_level())


def prompt(label: str, default: str | None = None) -> str:
    """Collect a string value. Returns default if user enters nothing."""
    _before_prompt()
    with _dots.pause_for_input():
        return _handler.prompt(label, _current_level(), default)


def prompt_secret(label: str, hint: str | None = None) -> str:
    """Collect a secret value with masked input. Rejects empty values."""
    _before_prompt()
    with _dots.pause_for_input():
        return _handler.prompt_secret(label, _current_level(), hint)


def phase_progress(label: str) -> DotPhase:
    """Capture the writer for a joined coordinator phase."""
    write = None if presentation_suppressed() else _handler.phase_fragment
    return DotPhase(_dots, f"{_pad(_current_level())}{label}...", write)


def progress(label: str, total: int | None = None) -> Progress:
    """Start a tracked operation. Returns a Progress handle."""
    if presentation_suppressed():
        return _SilentProgress()
    identity = _target.get()
    with _emission_lock:
        _dots.close_run()
        if identity is None:
            return _handler.progress(label, _current_level(), total)
        attributed = "\n".join(f"{identity.prefix} {line}" for line in label.splitlines() or [""])
        handle = _handler.progress(attributed, _current_level(), total)
    return _SynchronizedProgress(handle, identity)


class _SynchronizedProgress:
    """Keep indexed progress serialized, including after its target scope exits."""

    def __init__(self, handle: Progress, identity: Target) -> None:
        self._handle = handle
        self._identity = identity

    def _message(self, message: str | None) -> str | None:
        if message is None:
            return message
        # The progress handle already owns an attributed label on the first
        # line. Continuation lines need the same attribution of their own.
        lines = message.splitlines() or [""]
        prefix = self._identity.prefix
        return "\n".join((lines[0], *(f"{prefix} {line}" for line in lines[1:])))

    def update(self, current: int | None = None, message: str | None = None) -> None:
        with _emission_lock:
            _dots.close_run()
            self._handle.update(current, self._message(message))

    def done(self, message: str | None = None) -> None:
        with _emission_lock:
            _dots.close_run()
            self._handle.done(self._message(message))


def set_handler(handler: OutputHandler) -> None:
    """Replace the global output handler.

    Call from the application entrypoint to route output through the appropriate
    mechanism (typer.echo for CLI, websocket for web, list collector for tests).
    """
    global _handler
    _handler = handler


def get_handler() -> OutputHandler:
    """Return the current output handler."""
    return _handler


# ---------------------------------------------------------------------------
# Interactivity gate
# ---------------------------------------------------------------------------

_non_interactive: bool = False


def set_non_interactive(value: bool) -> None:
    """Seed the --non-interactive flag for this CLI invocation.

    Called once from the Typer global-options callback at CLI entry. It disables
    TTY interaction only; it does not change output presentation.
    """
    global _non_interactive  # noqa: PLW0603
    _non_interactive = value


def is_interactive() -> bool:
    """True iff stdin is a TTY and --non-interactive was not passed.

    Service-layer helpers (e.g. the prompt secret provider) consult
    this rather than the cli/_app module to stay Typer-isolated.
    """
    if _non_interactive:
        return False
    try:
        return sys.stdin.isatty()
    except (AttributeError, OSError, ValueError):
        return False


def non_interactive() -> bool:
    """True iff --non-interactive disabled TTY use for this invocation."""
    return _non_interactive


_suppress_deprecations: bool = False
_warned_keys: ContextVar[frozenset[str]] = ContextVar("warned_keys", default=frozenset())
_worker: ContextVar[bool] = ContextVar("_output_worker", default=False)


def reset_warning_scope() -> None:
    """Begin a fresh request's keyed warning aggregation."""
    _warned_keys.set(frozenset())


def warn_once(message: str, *, key: str) -> None:
    """Emit a warning once per request for ``key``; later calls with the same key are silent."""
    warned = _warned_keys.get()
    if key in warned:
        return
    _warned_keys.set(warned | {key})
    warn(message)


@contextmanager
def worker() -> Iterator[None]:
    """Mark the enclosed flow as a batch worker, whose coordinator owns the batch's request-wide warnings."""
    token = _worker.set(True)
    try:
        yield
    finally:
        _worker.reset(token)


def in_worker() -> bool:
    """True inside :func:`worker`."""
    return _worker.get()


def set_suppress_deprecations(value: bool) -> None:
    """Seed the --no-deprecations flag for this CLI invocation.

    Same pattern as ``set_non_interactive``: set once from the Typer
    global-options callback; service-layer code reads via
    ``deprecations_suppressed()``.
    """
    global _suppress_deprecations  # noqa: PLW0603
    _suppress_deprecations = value


def deprecations_suppressed() -> bool:
    """True iff --no-deprecations was passed for this invocation."""
    return _suppress_deprecations


def deprecation(message: str, *, key: str | None = None) -> None:
    """Emit a suppressible compatibility warning, once per request if keyed."""
    if deprecations_suppressed():
        return
    if key is None:
        warn(message)
    else:
        warn_once(message, key=key)
