"""R10's comparison and pending-change warning: kind-neutral, driven by plain dicts of references."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks import output
from agentworks.applied_set import SetComparison, compare, warn_pending

if TYPE_CHECKING:
    from tests.conftest import CapturedOutput


def test_compare_names_each_added_changed_and_removed_key_sorted() -> None:
    wanted = {"z": (0o600, "secret", "token"), "b": (0o600, "plaintext", "a" * 64), "a": "same"}
    recorded = {"a": "same", "b": (0o600, "plaintext", "b" * 64), "y": "gone", "c": "gone"}
    assert compare(wanted, recorded) == SetComparison(added=("z",), changed=("b",), removed=("c", "y"))


def test_equal_references_compare_as_current() -> None:
    assert compare({"a": (1, "x")}, {"a": (1, "x")}) == SetComparison((), (), ())
    assert compare({}, {}) == SetComparison((), (), ())


def test_an_absent_side_is_the_empty_mapping() -> None:
    assert compare({"a": 1, "b": 2}, {}) == SetComparison(("a", "b"), (), ())
    assert compare({}, {"b": 2, "a": 1}) == SetComparison((), (), ("a", "b"))


def _warn(comparison: SetComparison, *, component: str = "agent", owner: str = "dev") -> None:
    warn_pending("files", "agent", owner, component, comparison, remedy=f"agw agent reinit {owner}")


def test_a_current_scope_does_not_warn(captured_output: CapturedOutput) -> None:
    _warn(compare({"a": 1}, {"a": 1}))
    assert captured_output.warnings == []


def test_a_pending_scope_warns_once_per_request(captured_output: CapturedOutput) -> None:
    pending = compare({"a": 1, "b": 2}, {"a": 0, "c": 3})

    _warn(pending)
    _warn(pending)
    assert len(captured_output.warnings) == 1

    _warn(pending, owner="other")
    _warn(pending, component="admin")
    assert len(captured_output.warnings) == 3

    output.reset_warning_scope()
    _warn(pending)
    assert len(captured_output.warnings) == 4


def test_a_batch_worker_never_warns_and_leaves_the_key_to_its_coordinator(captured_output: CapturedOutput) -> None:
    pending = compare({"a": 1}, {})

    with output.worker():
        _warn(pending)
    assert captured_output.warnings == []

    _warn(pending)
    assert len(captured_output.warnings) == 1


def test_a_shared_scopes_warning_belongs_to_no_batch_target(captured_output: CapturedOutput) -> None:
    first = output.Target(1, 2, "session:first")

    with output.target(first):
        _warn(compare({"a": 1}, {}))

    assert [line.target for line in captured_output.emissions] == [None]
    assert not first.warned.is_set()
