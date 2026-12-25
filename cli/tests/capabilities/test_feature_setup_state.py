"""The feature setup slice: its owners, its codec, and what a stored record may hold."""

from __future__ import annotations

import pytest
from pydantic import JsonValue, ValidationError

from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.env.entry import SecretEnvEntry
from agentworks.errors import StateError
from agentworks.feature_setup.model import MAX_HINT_BYTES, FeatureRecord, FeatureSetupState
from agentworks.feature_setup.state import (
    UnsupportedFeatureSetupVersionError,
    encode_feature_setup,
    read_feature_setup,
    write_feature_setup,
)


def _state(*components: str) -> FeatureSetupState:
    return FeatureSetupState(
        records=tuple(
            FeatureRecord(component=component, feature="double", config={"label": component}, complete=True)  # type: ignore[arg-type]
            for component in components
        )
    )


@pytest.mark.parametrize(
    ("kind", "components"), [("vm", ("vm", "admin")), ("agent", ("agent",)), ("workspace", ("workspace",))]
)
def test_each_owner_round_trips_its_own_components(db, kind, components) -> None:
    assert read_feature_setup(db, kind, "owner") == FeatureSetupState()
    write_feature_setup(db, kind, "owner", _state(*components), operation="fixture")
    assert read_feature_setup(db, kind, "owner") == _state(*components)


@pytest.mark.parametrize(("kind", "component"), [("vm", "agent"), ("agent", "admin"), ("workspace", "vm")])
def test_a_component_of_another_owner_is_refused_on_write_and_on_read(db, kind, component) -> None:
    with pytest.raises(StateError):
        write_feature_setup(db, kind, "owner", _state(component), operation="fixture")
    db.instance_state.replace_applied_slices(
        kind, "owner", "fixture", {AppliedStateKey.FEATURE_SETUP: encode_feature_setup(_state(component))}
    )
    with pytest.raises(StateError):
        read_feature_setup(db, kind, "owner")


def test_a_session_owns_no_feature_setup_slice(db) -> None:
    with pytest.raises((StateError, ValueError, TypeError)):
        write_feature_setup(db, "session", "s", FeatureSetupState(), operation="fixture")


@pytest.mark.parametrize("version", [1, 2, 3])
def test_a_record_written_before_emission_reads_as_one_that_emitted_nothing(db, version) -> None:
    record: dict[str, JsonValue] = {"component": "agent", "feature": "double", "complete": True, "config": {}}
    if version >= 2:
        record["emitted_env"] = {}
    if version >= 3:
        record["emitted_hints"] = {}
    older = VersionedPayload(version, {"records": [record]})
    db.instance_state.replace_applied_slices("agent", "owner", "fixture", {AppliedStateKey.FEATURE_SETUP: older})
    state = read_feature_setup(db, "agent", "owner")
    assert state.records[0].emitted_env == {} and state.emitted_env("agent") == {}
    assert state.records[0].emitted_hints == {}
    # The next write stores the current version, which an older release refuses instead of misreading.
    write_feature_setup(db, "agent", "owner", state, operation="fixture")
    (stored,) = db.instance_state.get_applied_slices("agent", "owner")
    assert stored.payload.payload_version > older.payload_version


def test_a_stored_hint_its_capture_could_not_hold_reads_as_malformed_evidence_naming_the_owner(db) -> None:
    record: dict[str, JsonValue] = {"component": "agent", "feature": "double", "config": {}}
    record["emitted_hints"] = {"note": "   "}
    payload = VersionedPayload(3, {"records": [record]})
    db.instance_state.replace_applied_slices("agent", "owner", "fixture", {AppliedStateKey.FEATURE_SETUP: payload})
    with pytest.raises(StateError) as malformed:
        read_feature_setup(db, "agent", "owner")
    assert (malformed.value.entity_kind, malformed.value.entity_name) == ("agent", "owner") and malformed.value.hint


def test_emitted_env_round_trips_and_a_later_record_wins_a_shared_name(db) -> None:
    records = tuple(
        FeatureRecord(component="agent", feature=feature, config={}, complete=True, emitted_env=env)
        for feature, env in (("first", {"SHARED": "one", "A": "a"}), ("second", {"SHARED": "two"}))
    )
    write_feature_setup(db, "agent", "owner", FeatureSetupState(records=records), operation="fixture")
    state = read_feature_setup(db, "agent", "owner")
    assert state.emitted_env("agent") == {"SHARED": "two", "A": "a"}
    assert {name: record.feature for name, record in state.emitters("agent").items()} == {
        "SHARED": "second",
        "A": "first",
    }


def test_an_entry_that_names_a_secret_round_trips_beside_a_literal_and_every_earlier_version_reads(db) -> None:
    env = {"LITERAL": "x", "TOKEN": SecretEnvEntry(secret="handed-on")}
    record = FeatureRecord(component="agent", feature="double", config={}, complete=True, emitted_env=env)
    write_feature_setup(db, "agent", "owner", FeatureSetupState(records=(record,)), operation="fixture")
    assert read_feature_setup(db, "agent", "owner").emitted_env("agent") == env
    (stored,) = db.instance_state.get_applied_slices("agent", "owner")

    literal: dict[str, JsonValue] = {"component": "agent", "feature": "double", "config": {}}
    literal["emitted_env"] = {"LITERAL": "x"}
    for version in range(1, stored.payload.payload_version):
        older = VersionedPayload(version, {"records": [literal]})
        db.instance_state.replace_applied_slices("agent", "owner", "fixture", {AppliedStateKey.FEATURE_SETUP: older})
        assert read_feature_setup(db, "agent", "owner").emitted_env("agent") == {"LITERAL": "x"}


def test_a_newer_payload_is_retained_and_refused(db) -> None:
    newer = VersionedPayload(99, {"records": []})
    db.instance_state.replace_applied_slices("agent", "owner", "fixture", {AppliedStateKey.FEATURE_SETUP: newer})
    with pytest.raises(UnsupportedFeatureSetupVersionError):
        read_feature_setup(db, "agent", "owner")
    (stored,) = db.instance_state.get_applied_slices("agent", "owner")
    assert stored.payload == newer


@pytest.mark.parametrize(
    "fields",
    [
        {"complete": True, "pending_retirement": True},
        {"complete": True, "incomplete_reasons": ("left over",)},
        {"config": {"env": {"A": "x"}}},
        {"config": {"files": {"key": {"secret": "s"}}}},
        {"pending_retirement": True, "emitted_env": {"A": "x"}},
        {"pending_retirement": True, "emitted_hints": {"note": "x"}},
        {"emitted_hints": {"Not A Name": "x"}},
        {"emitted_hints": {"note": " \n"}},
        {"emitted_hints": {"note": "x" * (MAX_HINT_BYTES + 1)}},
        {"emitted_env": {"NOT A NAME": "x"}},
        {"emitted_env": {"NAME": {"secret": ""}}},
        {"pending_retirement": True, "emitted_env": {"A": {"secret": "handed-on"}}},
    ],
)
def test_contradictory_or_private_evidence_cannot_be_recorded(fields) -> None:
    with pytest.raises(ValidationError):
        FeatureRecord(**{"component": "agent", "feature": "double", "config": {}, **fields})


def test_one_component_holds_a_feature_once() -> None:
    record = FeatureRecord(component="agent", feature="double", config={})
    with pytest.raises(ValidationError):
        FeatureSetupState(records=(record, record))
