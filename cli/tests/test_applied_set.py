"""R10's comparison: kind-neutral, driven by plain dicts of references."""

from __future__ import annotations

from agentworks.applied_set import SetComparison, compare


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
