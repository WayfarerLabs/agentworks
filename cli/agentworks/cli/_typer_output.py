"""Typer-backed implementation of the agentworks.output handler protocol."""

from __future__ import annotations

import contextlib
import os
import sys
import time
from typing import TYPE_CHECKING, TextIO

import click
import typer

from agentworks.errors import UserAbort
from agentworks.output import (
    Role,
    StatusStyle,
    _pad,
    _render_header,
    non_interactive,
    presentation_suppressed,
    tolerating_dead_sink,
)
from agentworks.terminal import MOUSE_TRACKING_DISABLE, ensure_cooked_input

if TYPE_CHECKING:
    from agentworks.output import Progress, Target

# StatusStyle -> click.style fg color. NEUTRAL has no entry: it renders
# unstyled, matching Role.BODY's "no color" treatment.
_STATUS_COLORS: dict[StatusStyle, str] = {
    StatusStyle.GOOD: "green",
    StatusStyle.WARN: "yellow",
    StatusStyle.BAD: "red",
}
_SEVERITY = {
    Role.NOTICE: ("Notice:", "cyan"),
    Role.WARNING: ("Warning:", "yellow"),
    Role.ERROR: ("Error:", "red"),
}
_TARGET_COLORS = ("blue", "magenta", "cyan", "green", "yellow", "red")


def _echo(message: str, *, err: bool = False, nl: bool = True) -> None:
    """``typer.echo`` for an output line, carrying on past a dead stream (see :func:`tolerating_dead_sink`)."""
    with tolerating_dead_sink(sys.stderr if err else sys.stdout):
        typer.echo(message, err=err, nl=nl)


class _TyperProgress:
    # Progress sub-lines render one level deeper than the section body
    # (``pad(level + 1)``), preserving today's 2-space indent at level 0.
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
        _echo("".join(parts))

    def done(self, message: str | None = None) -> None:
        elapsed = time.monotonic() - self._start
        suffix = f" {message}" if message else ""
        _echo(f"{_pad(self._level + 1)}{self._label} done ({elapsed:.0f}s){suffix}")


class TyperHandler:
    def _color_enabled(self, stream: TextIO) -> bool:
        """True iff color should be applied to output on ``stream``.

        Color is emitted only when ``NO_COLOR`` is absent and the target
        stream is a real terminal. ``stream.isatty()`` is checked against the
        actual output stream (stdout for BODY/DETAIL/HEADER/RESULT,
        stderr for NOTICE/WARNING/ERROR) rather than stdin, because color
        depends on where the bytes land; see output-model-lld.md sec 9.
        When this is false, the emit branches below bypass ``click.style``
        entirely so output is byte-identical to the no-color rendering.
        """
        return os.environ.get("NO_COLOR") is None and stream.isatty()

    def emit(self, role: Role, message: str, level: int, *, target: Target | None = None, batch: bool = False) -> None:
        # Only the styling is gated on _color_enabled; indentation,
        # decoration, and stream are identical to the plain handlers.
        err = role in _SEVERITY
        if target is not None and not message:
            _echo("", err=err)
            return
        styled_role = err or role in (Role.HEADER, Role.DETAIL, Role.RESULT)
        color = (target is not None or (styled_role and not batch)) and self._color_enabled(
            sys.stderr if err else sys.stdout
        )
        prefix = ""
        if target is not None:
            accent = _TARGET_COLORS[(target.ordinal - 1) % len(_TARGET_COLORS)]
            prefix = (click.style(target.prefix, fg=accent) if color else target.prefix) + " "
        if err:
            severity, foreground = _SEVERITY[role]
            severity = click.style(severity, fg=foreground) if color else severity
            body = f"{_pad(level)}{severity} {message}"
        elif role is Role.HEADER:
            if level in (0, 1):
                _echo("")
            header = _render_header(message, level)
            body = f"{_pad(level)}{click.style(header, bold=True) if color else header}"
        elif role is Role.DETAIL:
            body = f"{_pad(level + 1)}{click.style(message, dim=True) if color else message}"
        elif role is Role.RESULT:
            body = click.style(message, fg="green", dim=True) if color else message
        else:
            body = f"{_pad(level)}{message}"
        _echo(f"{prefix}{body}", err=err)

    def phase_fragment(self, text: str) -> None:
        _echo(text, nl=False)

    def style_status(self, text: str, style: StatusStyle) -> str:
        # Gated on stdout, matching every other body-stream role above
        # (doctor, the STATUS role's one caller so far, echoes to
        # stdout); when color is disabled this returns text untouched.
        color = _STATUS_COLORS.get(style)
        if color is None or not self._color_enabled(sys.stdout):
            return text
        return click.style(text, fg=color)

    def confirm(self, message: str, level: int, default: bool = False) -> bool:
        # Re-cook the console input mode before this line read: a hard-killed
        # ssh -t attach can leave the console raw (no line input / echo / Ctrl-C),
        # which hangs the read. See agentworks.terminal.ensure_cooked_input.
        ensure_cooked_input()
        # stdout is the stream typer.confirm() prompts and reads on (its
        # default err=False), so that is the stream that must be a real
        # terminal for the reset to make sense; stream.isatty() is used
        # rather than output.is_interactive() because that helper
        # inspects stdin, not the stream the escape is written to (see
        # the color gate in output-model-lld.md sec 9 for the same
        # reasoning). ``--non-interactive`` suppresses this interaction
        # preparation escape even when the presentation stream is a TTY.
        # Guards against issue #211: a prior interactive step can leave
        # xterm mouse tracking enabled, so this prompt's plain input read
        # picks up a stray mouse-event byte sequence (the SGR/1006 form)
        # that leaks into the next line of output. The escape itself
        # lives in ``agentworks.terminal`` alongside the post-attach
        # sanitize payload that supersets it, so "mouse reporting off"
        # has one definition.
        prompt_on_stderr = presentation_suppressed()
        prompt_stream = sys.stderr if prompt_on_stderr else sys.stdout
        if prompt_stream.isatty() and not non_interactive():
            typer.echo(MOUSE_TRACKING_DISABLE, nl=False, err=prompt_on_stderr)
        try:
            if prompt_on_stderr:
                # click.confirm(err=True) echoes the prompt text to stderr, but
                # its input()-side prompt suffix still reaches stdout on Windows
                # (a stray space), which would violate machine-output stdout
                # purity. Redirect stdout to stderr for the read so the whole
                # prompt stays off the machine stream.
                with contextlib.redirect_stdout(sys.stderr):
                    return click.confirm(f"{_pad(level)}{message}", default=default, err=True)
            return typer.confirm(f"{_pad(level)}{message}", default=default, err=False)
        except (click.exceptions.Abort, typer.Abort):
            # typer.confirm/typer.prompt raise typer's vendored Abort (a
            # different class from the top-level click's), so catching only
            # click.exceptions.Abort misses a Ctrl-C at those prompts.
            # Catching typer.Abort too covers both, and is robust if a
            # site's underlying click (vendored vs real) ever changes.
            raise UserAbort("interrupted") from None

    def choose(self, message: str, options: list[str], level: int) -> int:
        ensure_cooked_input()  # see confirm(): recover a raw console before the line read
        prompt_on_stderr = presentation_suppressed()
        typer.echo(f"{_pad(level)}{message}", err=prompt_on_stderr)
        for i, option in enumerate(options, 1):
            typer.echo(f"{_pad(level + 1)}{i}) {option}", err=prompt_on_stderr)
        while True:
            try:
                prompt = click.prompt if prompt_on_stderr else typer.prompt
                choice = int(
                    prompt(
                        f"{_pad(level)}Choice",
                        type=int,
                        err=prompt_on_stderr,
                    )
                )
                if 1 <= choice <= len(options):
                    return choice - 1
            except (click.exceptions.Abort, typer.Abort):
                raise UserAbort("interrupted") from None
            except ValueError:
                pass
            typer.echo(
                f"{_pad(level)}Invalid choice. Enter 1-{len(options)}.",
                err=prompt_on_stderr,
            )

    def pause(self, message: str, level: int) -> None:
        ensure_cooked_input()  # see confirm(): recover a raw console before the line read
        try:
            click.prompt(
                f"{_pad(level)}{message}",
                default="",
                show_default=False,
                prompt_suffix="",
                err=presentation_suppressed(),
            )
        except (click.exceptions.Abort, typer.Abort):
            raise UserAbort("interrupted") from None

    def prompt(self, label: str, level: int, default: str | None = None) -> str:
        ensure_cooked_input()  # see confirm(): recover a raw console before the line read
        try:
            # An empty default is a valid answer (e.g. declining the
            # system slug) but "[]" as a rendered default suffix is
            # noise, so suppress it.
            prompt = click.prompt if presentation_suppressed() else typer.prompt
            return str(
                prompt(
                    f"{_pad(level)}{label}",
                    default=default or "",
                    show_default=bool(default),
                    err=presentation_suppressed(),
                )
            )
        except (click.exceptions.Abort, typer.Abort):
            raise UserAbort("interrupted") from None

    def prompt_secret(self, label: str, level: int, hint: str | None = None) -> str:
        try:
            if hint:
                # Hint renders one level deeper than the label so today's
                # 2-space indent is preserved at level 0.
                typer.echo(f"{_pad(level + 1)}{hint}", err=True)
            while True:
                # The empty default is load-bearing: without it click
                # re-prompts silently in its own loop and the retry below
                # never runs. The rendered "[]" suffix is pure noise, so
                # hide it (as ``prompt`` does above).
                value = str(
                    click.prompt(
                        f"{_pad(level)}{label}",
                        err=True,
                        default="",
                        show_default=False,
                        hide_input=True,
                    )
                )
                if value.strip():
                    return value
                typer.echo("(empty, try again)", err=True)
        except (click.exceptions.Abort, typer.Abort):
            pass
        raise UserAbort("interrupted") from None

    def progress(self, label: str, level: int, total: int | None = None) -> Progress:
        _echo(f"{_pad(level + 1)}{label}...")
        return _TyperProgress(label, level, total)
