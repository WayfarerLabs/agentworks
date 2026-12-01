"""Batch attribution stays semantic, per-flow, and serialized at emission."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import Context, ContextVar
from threading import Event

import pytest

from agentworks import output
from agentworks.output import Role, Target
from tests.conftest import CapturedLine

A = Target(1, 2, "agent:a")
B = Target(2, 2, "agent:long-b")


def test_multiline_target_output_preserves_roles_and_section_levels(captured_output) -> None:
    with output.batch_selection((A.label, B.label)), output.target_output(A.label), output.section("outer\ninner"):
        output.warn("w1\r\nw2")
        output.detail("d1\nd2")
        output.result("r1\nr2")
        output.error("e1\ne2")
        with output.target_output(B.label):
            output.info("nested")
        output.info("restored")
    output.info("unattributed")
    assert captured_output.emissions == [
        CapturedLine(Role.HEADER, 0, "outer", A, True),
        CapturedLine(Role.HEADER, 0, "inner", A, True),
        CapturedLine(Role.WARNING, 1, "w1", A, True),
        CapturedLine(Role.WARNING, 1, "w2", A, True),
        CapturedLine(Role.DETAIL, 1, "d1", A, True),
        CapturedLine(Role.DETAIL, 1, "d2", A, True),
        CapturedLine(Role.RESULT, 0, "r1", A, True),
        CapturedLine(Role.RESULT, 0, "r2", A, True),
        CapturedLine(Role.ERROR, 0, "e1", A, True),
        CapturedLine(Role.ERROR, 0, "e2", A, True),
        CapturedLine(Role.BODY, 1, "nested", B, True),
        CapturedLine(Role.BODY, 1, "restored", A, True),
        CapturedLine(Role.BODY, 0, "unattributed", None, False),
    ]


def test_explicit_presentation_crosses_fresh_context_without_losing_suppression(captured_output) -> None:
    authority = ContextVar("authority", default=False)
    authority.set(True)
    with output.batch_selection((A.label, B.label)), output.section(), output.suppress_presentation():
        presentation = output.capture_presentation()

    def worker() -> None:
        with output.target(A, presentation=presentation):
            assert not authority.get()
            assert output.selected_target(A.label) is None
            output.info("hidden")
            output.warn("hidden")
            output.result("hidden")
            output.progress("hidden").done()
            output.notice("visible")
            with output.target(None):
                output.notice("control")
        assert not output.presentation_suppressed()
        output.notice("fresh")

    Context().run(worker)
    assert captured_output.emissions == [
        CapturedLine(Role.NOTICE, 1, "visible", A, True),
        CapturedLine(Role.NOTICE, 1, "control", None, True),
        CapturedLine(Role.NOTICE, 0, "fresh", None, False),
    ]
    assert not captured_output.progress_items


def test_multiline_emission_cannot_interleave_between_threads(monkeypatch: pytest.MonkeyPatch, captured_output) -> None:
    first_entered, second_attempted, release = Event(), Event(), Event()
    handler = output.get_handler()
    original = handler.emit

    def emit(role: Role, message: str, level: int, *, target: Target | None = None, batch: bool = False) -> None:
        if not first_entered.is_set():
            first_entered.set()
            assert release.wait(10)
        original(role, message, level, target=target, batch=batch)

    monkeypatch.setattr(handler, "emit", emit)

    def worker(identity: Target) -> None:
        with output.target(identity):
            if identity == B:
                second_attempted.set()
            output.info("one\ntwo")

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(worker, A)
        try:
            assert first_entered.wait(10)
            second = executor.submit(worker, B)
            assert second_attempted.wait(10)
            assert not captured_output.emissions
        finally:
            release.set()
        first.result(timeout=10)
        second.result(timeout=10)
    assert [(line.target, line.message) for line in captured_output.emissions] == [
        (A, "one"),
        (A, "two"),
        (B, "one"),
        (B, "two"),
    ]


def test_progress_attributes_all_continuation_lines_even_after_context_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    rendered: list[str] = []
    monkeypatch.setattr(output, "_handler", output._DefaultHandler())
    monkeypatch.setattr(output, "_print", lambda message, **kwargs: rendered.append(message))
    with output.target(A):
        progress = output.progress("step1\nstep2", total=2)
    progress.update(1, "detail1\r\ndetail2")
    progress.done("done1\rdone2")
    assert len(rendered) == 3
    assert all(A.prefix in line for message in rendered for line in message.splitlines())


def test_nested_batch_and_target_restore_after_handler_failure(
    monkeypatch: pytest.MonkeyPatch, captured_output
) -> None:
    handler = output.get_handler()
    with output.batch_selection((A.label, B.label)), output.target_output(A.label):
        with monkeypatch.context() as patch:

            def broken(*args: object, **kwargs: object) -> None:
                raise OSError

            patch.setattr(handler, "emit", broken)
            with (
                pytest.raises(OSError),
                output.batch_selection([B.label]),
                output.target_output(B.label),
                output.section(),
            ):
                assert output.selected_target(B.label) == Target(1, 1, B.label)
                output.info("lost")
        assert output.selected_target(B.label) == B
        output.info("restored")
    output.info("ordinary")
    assert captured_output.emissions == [
        CapturedLine(Role.BODY, 0, "restored", A, True),
        CapturedLine(Role.BODY, 0, "ordinary", None, False),
    ]
