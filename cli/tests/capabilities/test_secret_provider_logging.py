"""Native diagnostics stay contained through nesting, exceptions and threads."""

import io
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from agentworks.capabilities.secret_backend.logging import quiet_provider_logging


def test_nested_exception_restores_existing_child_handlers() -> None:
    logger = logging.getLogger("synthetic_provider.child")
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    original, propagate = logger.handlers, logger.propagate
    logger.handlers, logger.propagate = [handler], True
    try:
        with pytest.raises(ValueError), quiet_provider_logging("synthetic_provider"):
            logger.error("outer")
            with quiet_provider_logging("synthetic_provider"):
                logger.error("inner")
            logger.error("restored outer")
            raise ValueError
        assert output.getvalue() == ""
        assert logger.handlers == [handler]
        assert logger.propagate is True
        logger.error("visible")
        assert output.getvalue() == "visible\n"
    finally:
        logger.handlers, logger.propagate = original, propagate


def test_overlapping_threads_do_not_restore_each_others_handlers() -> None:
    logger = logging.getLogger("synthetic_concurrent.child")
    original, propagate = logger.handlers, logger.propagate
    entered, attempted, release, second_entered = Event(), Event(), Event(), Event()

    def first() -> None:
        with quiet_provider_logging("synthetic_concurrent"):
            entered.set()
            assert release.wait(5)

    def second() -> None:
        assert entered.wait(5)
        attempted.set()
        with quiet_provider_logging("synthetic_concurrent"):
            second_entered.set()
            assert not logger.propagate

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(first)
        b = pool.submit(second)
        try:
            assert attempted.wait(5)
            assert not second_entered.wait(0.1)
        finally:
            release.set()
        a.result(timeout=5)
        b.result(timeout=5)
    assert second_entered.is_set()
    assert logger.handlers is original
    assert logger.propagate is propagate
