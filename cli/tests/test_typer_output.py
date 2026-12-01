"""Unit tests for the Typer-backed output handler.

Manual reproduction (issue #211, mouse-tracking leak): a genuine live-TTY
repro is not exercisable in an automated suite, since it depends on a real
terminal's mouse-report byte stream. To verify by hand on a real terminal:

1. Enable mouse tracking directly, mimicking whatever earlier interactive
   step (e.g. a TUI session) left it on: ``printf '\\e[?1000;1006h'``.
2. Run a flow that hits ``TyperHandler.confirm`` (any ``[y/N]`` prompt).
3. Click anywhere in the terminal before answering the prompt, then answer
   it. Before this fix, the click's SGR mouse report (``^[[<..M``) leaks
   into the input and reappears in the next line of output. After this
   fix, the DECRST reset (``_MOUSE_TRACKING_DISABLE``) is written before
   the prompt is read, so mouse reporting is off and no report leaks.
"""

from __future__ import annotations

import io
import re
import sys

import click
import pytest
import typer

from agentworks import output
from agentworks.cli._typer_output import TyperHandler
from agentworks.output import Role, StatusStyle, Target

# Strip SGR color escapes so a rendered line can be compared against its
# byte-plain form (mirrors tests/test_session_agent_filter.py:_plain).
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _plain(s: str) -> str:
    return _ANSI_RE.sub("", s)


def _tty(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the color gate on so these tests exercise the palette.

    Stating the condition rather than faking a terminal: patching
    ``isatty`` binds to whichever object ``sys.stdout`` names at patch
    time, while the gate reads the stream at emit time and pytest's
    capture replaces it, so the two can disagree (issue #495). The gate's
    own logic is covered by TestColorGate at the bottom of this file.
    """
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(TyperHandler, "_color_enabled", lambda self, stream: True)
    # The echo implementation strips ANSI when it decides the destination
    # is not a terminal, so the handler's gate is only half the condition.
    # Patch the module typer.echo actually resolves (typer vendors click).
    monkeypatch.setattr(sys.modules[typer.echo.__module__], "resolve_color_default", lambda color=None: True)


# --- Color on a TTY: each colorable role carries its palette entry --------


def test_header_role_is_bold_on_a_tty(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _tty(monkeypatch)
    TyperHandler().emit(Role.HEADER, "Preflight", 0)
    out = capsys.readouterr().out
    # The `=== t ===` rule text is preserved; bold is the only TTY add.
    assert click.style("=== Preflight ===", bold=True) in out
    assert _plain(out) == "\n=== Preflight ===\n"


def test_warning_role_prefix_is_yellow_on_a_tty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tty(monkeypatch)
    TyperHandler().emit(Role.WARNING, "careful now", 0)
    err = capsys.readouterr().err
    # Only the prefix is colored; the message stays default.
    assert err == f"{click.style('Warning:', fg='yellow')} careful now\n"
    assert _plain(err) == "Warning: careful now\n"


def test_error_role_prefix_is_red_on_a_tty(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _tty(monkeypatch)
    TyperHandler().emit(Role.ERROR, "it broke", 0)
    err = capsys.readouterr().err
    assert err == f"{click.style('Error:', fg='red')} it broke\n"
    assert _plain(err) == "Error: it broke\n"


def test_result_role_is_dim_green_on_a_tty(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _tty(monkeypatch)
    TyperHandler().emit(Role.RESULT, "VM 'box' deleted", 0)
    out = capsys.readouterr().out
    assert out == f"{click.style("VM 'box' deleted", fg='green', dim=True)}\n"
    assert _plain(out) == "VM 'box' deleted\n"


def test_detail_role_is_dim_on_a_tty(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _tty(monkeypatch)
    TyperHandler().emit(Role.DETAIL, "OK: acl package", 0)
    out = capsys.readouterr().out
    # DETAIL renders one level deeper than a sibling BODY line.
    assert out == f"  {click.style('OK: acl package', dim=True)}\n"
    assert _plain(out) == "  OK: acl package\n"


def test_body_role_is_never_colored_on_a_tty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tty(monkeypatch)
    TyperHandler().emit(Role.BODY, "Creating workspace", 0)
    out = capsys.readouterr().out
    assert out == "Creating workspace\n"
    assert _ANSI_RE.search(out) is None


@pytest.mark.parametrize("total", [10, 100])
@pytest.mark.parametrize("handler", [output._DefaultHandler, TyperHandler])
def test_only_the_selected_ordinal_is_padded_and_every_text_line_leads_with_its_prefix(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], total: int, handler: type
) -> None:
    monkeypatch.setattr(output, "_handler", handler())
    labels = ["agent:short", "agent:considerably-longer", *(f"agent:item-{i}" for i in range(3, total + 1))]
    with output.batch_selection(labels):
        with output.target_output(labels[0]), output.section("section-sentinel"):
            output.info("first-line\n\nsecond-line")
        with output.target_output(labels[1]):
            output.info("third-line")
        with output.target_output(labels[-1]):
            output.result("last-line")

    prefix = f"[{(' ' if total == 10 else '  ')}1/{total} agent:short]"
    second = f"[{(' ' if total == 10 else '  ')}2/{total} agent:considerably-longer]"
    assert capsys.readouterr().out.splitlines() == [
        "",
        f"{prefix} === section-sentinel ===",
        f"{prefix}   first-line",
        "",
        f"{prefix}   second-line",
        f"{second} third-line",
        f"[{total}/{total} {labels[-1]}] last-line",
    ]


@pytest.mark.parametrize("stdout_tty, stderr_tty", [(True, True), (True, False), (False, True)])
@pytest.mark.parametrize("no_color", [False, True])
def test_target_foreground_resets_before_independent_role_styling_on_its_destination(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stdout_tty: bool,
    stderr_tty: bool,
    no_color: bool,
) -> None:
    if no_color:
        monkeypatch.setenv("NO_COLOR", "")
    else:
        monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: stdout_tty)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: stderr_tty)
    monkeypatch.setattr(sys.modules[typer.echo.__module__], "resolve_color_default", lambda color=None: True)
    handler = TyperHandler()
    target = Target(2, 10, "agent:sentinel")
    peer = Target(1, 10, "agent:peer")
    handler.emit(Role.BODY, "body-sentinel", 0, target=target, batch=True)
    handler.emit(Role.BODY, "peer-sentinel", 0, target=peer, batch=True)
    handler.emit(Role.WARNING, "same-body", 1, target=target, batch=True)
    handler.emit(Role.ERROR, "control-sentinel", 0, batch=True)
    handler.emit(Role.WARNING, "same-body", 1)
    stdout, stderr = capsys.readouterr()
    body, other = stdout.splitlines()
    warning, control, ordinary = stderr.splitlines()
    assert _plain(body) == f"{target.prefix} body-sentinel"
    assert _plain(other) == f"{peer.prefix} peer-sentinel"
    assert _plain(warning) == f"{target.prefix} {_plain(ordinary)}"
    assert control.endswith("control-sentinel") and not _ANSI_RE.search(control)

    color_prefix = rf"(\x1b\[3[0-7]m){re.escape(target.prefix)}\x1b\[0m "
    first = re.fullmatch(color_prefix + "body-sentinel", body)
    if stdout_tty and not no_color:
        assert first is not None
        assert not other.startswith(first[1])
    else:
        assert not _ANSI_RE.search(stdout)
    if stderr_tty and not no_color:
        match = re.fullmatch(color_prefix + re.escape(ordinary), warning)
        assert match is not None and _ANSI_RE.search(ordinary)
        if stdout_tty:
            assert first is not None and match[1] == first[1]
    else:
        assert not _ANSI_RE.search(stderr)


def test_entrypoint_renders_batch_failure_without_color_then_resets_for_the_next_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from agentworks import cli
    from agentworks.cli._entry import main
    from agentworks.errors import StateError

    _tty(monkeypatch)
    monkeypatch.setattr(output, "_handler", output.get_handler())

    def batch_app(**kwargs: bool) -> None:
        with output.batch_selection(["session:sentinel"]), output.target_output("session:sentinel"):
            output.result("receipt-sentinel")
            raise StateError("batch-error-sentinel")

    monkeypatch.setattr(cli, "app", batch_app)
    with pytest.raises(SystemExit) as batch_exit:
        main()
    assert batch_exit.value.code == 1
    first = capsys.readouterr()
    assert _plain(first.out) == "[1/1 session:sentinel] receipt-sentinel\n"
    assert first.err.endswith("batch-error-sentinel\n") and not _ANSI_RE.search(first.err)
    assert "session:sentinel" not in first.err

    def ordinary_app(**kwargs: bool) -> None:
        output.result("ordinary-result-sentinel")
        raise StateError("ordinary-error-sentinel")

    monkeypatch.setattr(cli, "app", ordinary_app)
    with pytest.raises(SystemExit) as ordinary_exit:
        main()
    assert ordinary_exit.value.code == 1
    second = capsys.readouterr()
    assert _plain(second.out) == "ordinary-result-sentinel\n" and _ANSI_RE.search(second.out)
    assert _plain(second.err).endswith("ordinary-error-sentinel\n") and _ANSI_RE.search(second.err)


@pytest.mark.parametrize(
    "command", [("agent", "reinit"), ("session", "start"), ("session", "restart"), ("session", "stop")]
)
@pytest.mark.parametrize("selection", ["explicit-jobs", "multiple", "filtered-all"])
def test_parsed_cli_batch_marks_config_and_selection_output_before_an_identity_exists(
    monkeypatch, capsys, db, make_config, command, selection
) -> None:
    from agentworks.cli._entry import main
    from agentworks.cli.commands import agent, session

    config = make_config("\n[terminal]\nconfig_color_probe = true\n")
    monkeypatch.setattr("agentworks.config.CONFIG_PATH", config.source_path)
    monkeypatch.setattr(agent if command[0] == "agent" else session, "get_db", lambda: db)
    monkeypatch.setattr(output, "_handler", output.get_handler())
    _tty(monkeypatch)

    missing = "missing-color-probe"
    requests = {
        "explicit-jobs": [missing, "--jobs", "1"],
        "multiple": [missing, "second-missing"],
        "filtered-all": ["--all", "--vm", missing],
    }

    def invoke(args: list[str]) -> tuple[str, str]:
        monkeypatch.setattr(sys, "argv", ["agw", *command, *args])
        with pytest.raises(SystemExit) as caught:
            main()
        assert caught.value.code == 1
        lines = capsys.readouterr().err.splitlines()
        [config_warning] = [line for line in lines if "config_color_probe" in line]
        [selection_error] = [line for line in lines if missing in line]
        return config_warning, selection_error

    batch_lines = invoke(requests[selection])
    ordinary_lines = invoke([missing])
    assert all(not _ANSI_RE.search(line) and not line.startswith("[") for line in batch_lines)
    assert all(_ANSI_RE.search(line) for line in ordinary_lines)


@pytest.mark.parametrize("resource", ["agent", "session"])
def test_service_batch_marks_its_early_selection_failure_for_command_rendering(
    db, make_config, captured_output, resource
) -> None:
    from agentworks.agents.manager import reinit_agents
    from agentworks.errors import NotFoundError
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.sessions.manager import start_sessions

    invoke = reinit_agents if resource == "agent" else start_sessions
    with output.command_presentation():
        with pytest.raises(NotFoundError) as caught:
            invoke(db, make_config(), names=["missing-color-probe"], jobs=1, interaction=TtyInteractionPolicy.REFUSE)
        output.error(str(caught.value))
    output.error("ordinary-sentinel")
    batch, ordinary = captured_output.emissions
    assert "missing-color-probe" in batch.message and batch.batch and batch.target is None
    assert ordinary.message == "ordinary-sentinel" and not ordinary.batch and ordinary.target is None


# --- style_status: token styling (the STATUS role's realized form) -------


def test_style_status_good_is_green_on_a_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    _tty(monkeypatch)
    assert TyperHandler().style_status("[ok]", StatusStyle.GOOD) == click.style("[ok]", fg="green")


def test_style_status_warn_is_yellow_on_a_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    _tty(monkeypatch)
    assert TyperHandler().style_status("[warn]", StatusStyle.WARN) == click.style("[warn]", fg="yellow")


def test_style_status_bad_is_red_on_a_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    _tty(monkeypatch)
    assert TyperHandler().style_status("[FAIL]", StatusStyle.BAD) == click.style("[FAIL]", fg="red")


def test_style_status_neutral_is_unstyled_on_a_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    _tty(monkeypatch)
    text = TyperHandler().style_status("[info]", StatusStyle.NEUTRAL)
    assert text == "[info]"
    assert _ANSI_RE.search(text) is None


def test_style_status_returns_plain_text_off_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    assert TyperHandler().style_status("[ok]", StatusStyle.GOOD) == "[ok]"


def test_style_status_returns_plain_text_under_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setenv("NO_COLOR", "")
    assert TyperHandler().style_status("[ok]", StatusStyle.GOOD) == "[ok]"


def test_style_status_keeps_color_under_non_interactive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.delenv("NO_COLOR", raising=False)
    output.set_non_interactive(True)
    try:
        assert TyperHandler().style_status("[ok]", StatusStyle.GOOD) == click.style("[ok]", fg="green")
    finally:
        output.set_non_interactive(False)


# --- Plain fallbacks: NO_COLOR and non-TTY --------------------------------


def _assert_all_roles_byte_plain(capsys: pytest.CaptureFixture[str]) -> None:
    handler = TyperHandler()
    handler.emit(Role.HEADER, "Preflight", 0)
    handler.emit(Role.RESULT, "done", 0)
    handler.emit(Role.DETAIL, "note", 0)
    handler.emit(Role.BODY, "step", 0)
    handler.emit(Role.WARNING, "careful", 0)
    handler.emit(Role.ERROR, "broke", 0)
    captured = capsys.readouterr()
    assert captured.out == "\n=== Preflight ===\ndone\n  note\nstep\n"
    assert captured.err == "Warning: careful\nError: broke\n"
    assert _ANSI_RE.search(captured.out) is None
    assert _ANSI_RE.search(captured.err) is None


@pytest.mark.windows
def test_no_color_env_forces_byte_plain_even_on_a_tty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    # NO_COLOR is honored by presence, any value (here the empty string).
    monkeypatch.setenv("NO_COLOR", "")
    _assert_all_roles_byte_plain(capsys)


@pytest.mark.windows
def test_non_tty_stream_is_byte_plain(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: False)
    _assert_all_roles_byte_plain(capsys)


def test_non_interactive_does_not_change_tty_presentation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tty(monkeypatch)
    output.set_non_interactive(True)
    try:
        TyperHandler().emit(Role.RESULT, "done", 0)
    finally:
        output.set_non_interactive(False)
    assert click.style("done", fg="green", dim=True) in capsys.readouterr().out


def test_confirm_resets_mouse_tracking_before_prompting_on_a_tty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(typer, "confirm", lambda *a, **k: True)

    handler = TyperHandler()
    assert handler.confirm("Proceed?", level=0) is True

    # Exact bytes: only the DECRST reset, nothing else (the stubbed
    # typer.confirm never touches stdout, so any other byte here would
    # mean the reset picked up extra content).
    assert capsys.readouterr().out == "\x1b[?1000;1002;1003;1006;1015l"


def test_confirm_emits_no_escape_when_stream_is_not_a_tty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(typer, "confirm", lambda *a, **k: True)

    handler = TyperHandler()
    assert handler.confirm("Proceed?", level=0) is True

    assert capsys.readouterr().out == ""


def test_confirm_emits_no_escape_under_non_interactive_even_on_a_tty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A stray mouse report can only reach the confirm read if a real
    # terminal is on the other end, but --non-interactive should still
    # suppress the reset: it signals no prompt should meaningfully occur,
    # and output must stay byte-plain regardless of what stdout is
    # attached to.
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(typer, "confirm", lambda *a, **k: True)
    output.set_non_interactive(True)
    try:
        handler = TyperHandler()
        assert handler.confirm("Proceed?", level=0) is True
        assert capsys.readouterr().out == ""
    finally:
        output.set_non_interactive(False)


# ---------------------------------------------------------------------------
# line prompts re-cook a raw console (a killed ssh -t attach can leave it raw)
# ---------------------------------------------------------------------------


def test_confirm_recooks_the_console_before_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    monkeypatch.setattr("agentworks.cli._typer_output.ensure_cooked_input", lambda: order.append("cook"))
    monkeypatch.setattr(typer, "confirm", lambda *a, **k: order.append("read") or True)
    assert TyperHandler().confirm("Proceed?", level=0) is True
    assert order == ["cook", "read"]


def test_choose_recooks_the_console_before_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    monkeypatch.setattr("agentworks.cli._typer_output.ensure_cooked_input", lambda: order.append("cook"))
    monkeypatch.setattr(typer, "prompt", lambda *a, **k: order.append("read") or "1")
    assert TyperHandler().choose("Pick", ["a"], level=0) == 0
    assert order == ["cook", "read"]


def test_pause_recooks_the_console_before_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    monkeypatch.setattr("agentworks.cli._typer_output.ensure_cooked_input", lambda: order.append("cook"))
    monkeypatch.setattr(click, "prompt", lambda *a, **k: order.append("read") or "")
    TyperHandler().pause("Press Enter", level=0)
    assert order == ["cook", "read"]


def test_prompt_recooks_the_console_before_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    monkeypatch.setattr("agentworks.cli._typer_output.ensure_cooked_input", lambda: order.append("cook"))
    monkeypatch.setattr(typer, "prompt", lambda *a, **k: order.append("read") or "x")
    assert TyperHandler().prompt("Name", level=0) == "x"
    assert order == ["cook", "read"]


def test_prompt_secret_does_not_recook_the_console(monkeypatch: pytest.MonkeyPatch) -> None:
    """The hidden secret prompt reads char by char (works in raw mode) and must
    not turn echo on, so it is deliberately left out of the re-cook."""
    cooked: list[str] = []
    monkeypatch.setattr("agentworks.cli._typer_output.ensure_cooked_input", lambda: cooked.append("cook"))
    monkeypatch.setattr(click, "prompt", lambda *a, **k: "tok")
    assert TyperHandler().prompt_secret("Token", level=0) == "tok"
    assert cooked == []


class TestColorGate:
    """`TyperHandler._color_enabled` decides colorization; test it directly
    rather than through captured output, so the decision is not entangled
    with pytest's stream replacement.

    Every patch targets `agentworks.cli._typer_output`, not `agentworks.output`:
    the module imported `non_interactive` into its own binding, so patching the
    definition site leaves the gate reading the real ambient value."""

    @staticmethod
    def _stream(*, is_a_tty: bool) -> io.StringIO:
        stream = io.StringIO()
        stream.isatty = lambda: is_a_tty  # type: ignore[method-assign]
        return stream

    def test_color_is_enabled_on_a_terminal(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setattr("agentworks.cli._typer_output.non_interactive", lambda: False)
        assert TyperHandler()._color_enabled(self._stream(is_a_tty=True)) is True

    def test_color_is_disabled_off_a_terminal(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setattr("agentworks.cli._typer_output.non_interactive", lambda: False)
        assert TyperHandler()._color_enabled(self._stream(is_a_tty=False)) is False

    @pytest.mark.parametrize("value", ["1", "", "anything"])
    def test_no_color_disables_color_by_presence(self, monkeypatch: pytest.MonkeyPatch, value: str) -> None:
        monkeypatch.setenv("NO_COLOR", value)
        monkeypatch.setattr("agentworks.cli._typer_output.non_interactive", lambda: False)
        assert TyperHandler()._color_enabled(self._stream(is_a_tty=True)) is False

    def test_non_interactive_does_not_disable_color(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setattr("agentworks.cli._typer_output.non_interactive", lambda: True)
        assert TyperHandler()._color_enabled(self._stream(is_a_tty=True)) is True


def test_prompt_secret_hides_empty_default_suffix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts: list[str] = []
    monkeypatch.setattr("click.termui.hidden_prompt_func", lambda text: prompts.append(text) or "token")

    assert TyperHandler().prompt_secret("Secret", 0) == "token"

    assert "[]" not in prompts[0]
