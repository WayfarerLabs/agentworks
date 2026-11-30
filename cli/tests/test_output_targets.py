"""Target attribution stays semantic, per-flow, and serialized at emission."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import Context
from threading import Event

import pytest

from agentworks import output
from agentworks.output import Role


def test_multiline_target_output_preserves_roles_and_section_levels(captured_output) -> None:
    with output.target("a"), output.section("outer\ninner"):
        output.warn("w1\r\nw2")
        output.detail("d1\nd2")
        output.result("r1\nr2")
        output.error("e1\ne2")
        with output.target("b"):
            output.info("nested")
        output.info("restored")
    output.info("unattributed")
    assert captured_output.lines == [
        (Role.HEADER, 0, "[a] outer"),
        (Role.HEADER, 0, "[a] inner"),
        (Role.WARNING, 1, "[a] w1"),
        (Role.WARNING, 1, "[a] w2"),
        (Role.DETAIL, 1, "[a] d1"),
        (Role.DETAIL, 1, "[a] d2"),
        (Role.RESULT, 0, "[a] r1"),
        (Role.RESULT, 0, "[a] r2"),
        (Role.ERROR, 0, "[a] e1"),
        (Role.ERROR, 0, "[a] e2"),
        (Role.BODY, 1, "[b] nested"),
        (Role.BODY, 1, "[a] restored"),
        (Role.BODY, 0, "unattributed"),
    ]


def test_explicit_presentation_crosses_fresh_context_without_losing_suppression(captured_output) -> None:
    with output.section(), output.suppress_presentation():
        presentation = output.capture_presentation()

    def worker() -> None:
        with output.target("a", presentation=presentation):
            output.info("hidden")
            output.warn("hidden")
            output.result("hidden")
            output.progress("hidden").done()
            output.notice("visible")
        assert not output.presentation_suppressed()
        assert output._current_level() == 0

    Context().run(worker)
    assert captured_output.lines == [(Role.NOTICE, 1, "[a] visible")]
    assert not captured_output.progress_items


def test_multiline_emission_cannot_interleave_between_threads(monkeypatch: pytest.MonkeyPatch, captured_output) -> None:
    first_entered, second_attempted, release = Event(), Event(), Event()
    handler = output.get_handler()
    original = handler.emit

    def emit(role: Role, message: str, level: int) -> None:
        if not first_entered.is_set():
            first_entered.set()
            assert release.wait(10)
        original(role, message, level)

    monkeypatch.setattr(handler, "emit", emit)

    def worker(name: str) -> None:
        with output.target(name):
            if name == "b":
                second_attempted.set()
            output.info("one\ntwo")

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(worker, "a")
        try:
            assert first_entered.wait(10)
            second = executor.submit(worker, "b")
            assert second_attempted.wait(10)
            assert not captured_output.lines
        finally:
            release.set()
        first.result(timeout=10)
        second.result(timeout=10)
    assert captured_output.info == ["[a] one", "[a] two", "[b] one", "[b] two"]


def test_progress_attributes_all_continuation_lines_even_after_context_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    rendered: list[str] = []
    monkeypatch.setattr(output, "_handler", output._DefaultHandler())
    monkeypatch.setattr(output, "_print", lambda message, **kwargs: rendered.append(message))
    with output.target("a"):
        progress = output.progress("step1\nstep2", total=2)
    progress.update(1, "detail1\r\ndetail2")
    progress.done("done1\rdone2")
    assert len(rendered) == 3
    assert all("[a]" in line for message in rendered for line in message.splitlines())


def test_target_context_restores_after_handler_failure(monkeypatch: pytest.MonkeyPatch, captured_output) -> None:
    handler = output.get_handler()
    original = handler.emit

    def broken(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(handler, "emit", broken)
    with pytest.raises(OSError), output.target("a"), output.section():
        output.info("lost")
    monkeypatch.setattr(handler, "emit", original)
    output.info("restored")
    assert captured_output.lines == [(Role.BODY, 0, "restored")]
