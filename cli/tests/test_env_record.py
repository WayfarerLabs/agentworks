"""The ``env`` record's codec: canonical, value-free in its errors, and strict about what it reads back.

The decoder is a trust boundary over persisted state that every launch
composes from, so each refusal is a ``StateError`` that echoes no payload value.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any, cast

import pytest

from agentworks.applied_set import SetComparison, apply_remedy, compare
from agentworks.db import AppliedStateKey, AppliedStateSlice, VersionedPayload
from agentworks.env import EnvEntry
from agentworks.env.record import (
    EmittedVar,
    EnvRecord,
    UnsupportedEnvVersionError,
    canonicalize_env,
    decode_env,
    encode_env,
    env_reference,
    launch_reference,
    read_env,
    write_env,
)
from agentworks.errors import StateError
from tests.env_support import recorded

if TYPE_CHECKING:
    from agentworks.db import Database
    from agentworks.db.instance_state import InstanceKind

SENTINEL = "s3nt1nel-value"

VM_RECORD = EnvRecord(
    {
        "vm": {
            "TOOL_HOME": recorded("vm", "box", "${agw:user_home_dir}/.tool"),
            "EMPTY": recorded("vm-template", "base", ""),
            "TOKEN": recorded("vm-template", "base", {"secret": "team-token"}),
        },
        "admin": {},
    }
)
SESSION_RECORD = EnvRecord(
    {"session": {"NPM_TOKEN": recorded("session-template", "dev", {"secret": "npm-token"})}},
    {
        "EDITOR": ("vm", recorded("vm-template", "default", "vim")),
        "CARGO_HOME": ("agent", recorded("agent", "builder", "/srv/cargo")),
        "REGION": ("vm", EmittedVar("cloud", "${agw:vm_name}")),
    },
    frozenset({"SESSION_ONLY"}),
)


def _slice(kind: InstanceKind, value: Any, *, version: int = 1) -> AppliedStateSlice:
    return AppliedStateSlice(
        kind, "box", AppliedStateKey.ENV, VersionedPayload(version, value), "vm-reinit", "2026-12-24T00:00:00Z"
    )


def _payload(kind: InstanceKind, record: EnvRecord) -> dict[str, Any]:
    """A fresh, freely editable copy of ``record``'s encoded payload."""
    return cast("dict[str, Any]", copy.deepcopy(encode_env(kind, record).value))


@pytest.mark.parametrize(("kind", "record"), [("vm", VM_RECORD), ("session", SESSION_RECORD)])
def test_a_record_round_trips_with_its_empty_component(kind: InstanceKind, record: EnvRecord) -> None:
    assert decode_env(_slice(kind, _payload(kind, record))) == record


def test_the_payload_holds_authored_text_and_a_secret_s_name_alone() -> None:
    assert encode_env("session", SESSION_RECORD) == VersionedPayload(
        1,
        {
            "components": {
                "session": {
                    "entries": [
                        {
                            "key": "NPM_TOKEN",
                            "declared_by": {"kind": "session-template", "name": "dev"},
                            "content": {"secret": "npm-token"},
                        }
                    ]
                }
            },
            "ancestors": [
                {
                    "key": "CARGO_HOME",
                    "scope": "agent",
                    "declared_by": {"kind": "agent", "name": "builder"},
                    "content": {"plaintext": "/srv/cargo"},
                },
                {
                    "key": "EDITOR",
                    "scope": "vm",
                    "declared_by": {"kind": "vm-template", "name": "default"},
                    "content": {"plaintext": "vim"},
                },
                {
                    "key": "REGION",
                    "scope": "vm",
                    "emitted_by": "cloud",
                    "content": {"plaintext": "${agw:vm_name}"},
                },
            ],
            "launch_only": ["SESSION_ONLY"],
        },
    )


def test_canonicalizing_sorts_entries_and_keeps_a_future_version_as_it_is() -> None:
    shuffled = _payload("vm", VM_RECORD)
    shuffled["components"]["vm"]["entries"].reverse()
    assert canonicalize_env(_slice("vm", shuffled)) == encode_env("vm", VM_RECORD)

    future = _slice("vm", {"anything": True}, version=2)
    assert canonicalize_env(future) == future.payload


def test_a_future_version_is_version_skew_not_malformation() -> None:
    with pytest.raises(UnsupportedEnvVersionError):
        decode_env(_slice("vm", _payload("vm", VM_RECORD), version=2))


def _vm_entry(payload: dict[str, Any]) -> dict[str, Any]:
    return cast("dict[str, Any]", payload["components"]["vm"]["entries"][0])


VM_DAMAGE: dict[str, Any] = {
    "value-field": lambda p: _vm_entry(p).update(value=SENTINEL),
    "value-content": lambda p: _vm_entry(p).update(content={"value": SENTINEL}),
    "both-arms": lambda p: _vm_entry(p).update(content={"plaintext": SENTINEL, "secret": SENTINEL}),
    "no-arm": lambda p: _vm_entry(p).update(content={}),
    "scalar-content": lambda p: _vm_entry(p).update(content=SENTINEL),
    "non-string-plaintext": lambda p: _vm_entry(p).update(content={"plaintext": 5}),
    "empty-secret-name": lambda p: _vm_entry(p).update(content={"secret": ""}),
    "non-string-secret": lambda p: _vm_entry(p).update(content={"secret": [SENTINEL]}),
    "invalid-key": lambda p: _vm_entry(p).update(key=f"{SENTINEL} "),
    "non-string-key": lambda p: _vm_entry(p).update(key=None),
    "duplicate-key": lambda p: p["components"]["vm"]["entries"].append(copy.deepcopy(_vm_entry(p))),
    "missing-declarer": lambda p: _vm_entry(p).pop("declared_by"),
    "partial-declarer": lambda p: _vm_entry(p).update(declared_by={"kind": SENTINEL}),
    "extra-declarer-field": lambda p: _vm_entry(p)["declared_by"].update(extra=SENTINEL),
    "blank-declarer": lambda p: _vm_entry(p).update(declared_by={"kind": SENTINEL, "name": ""}),
    "non-table-entry": lambda p: p["components"]["vm"]["entries"].append(SENTINEL),
    "non-list-entries": lambda p: p["components"]["vm"].update(entries={SENTINEL: 1}),
    "extra-component-field": lambda p: p["components"]["vm"].update(extra=SENTINEL),
    "missing-component": lambda p: p["components"].pop("admin"),
    "foreign-component": lambda p: p["components"].update(agent={"entries": []}),
    "non-table-components": lambda p: p.update(components=[SENTINEL]),
    "missing-components": lambda p: p.pop("components"),
    "extra-field": lambda p: p.update(extra=SENTINEL),
    "ancestors-off-a-session": lambda p: p.update(ancestors=[]),
}

SESSION_DAMAGE: dict[str, Any] = {
    "missing-ancestors": lambda p: p.pop("ancestors"),
    "non-list-ancestors": lambda p: p.update(ancestors={}),
    "session-ancestor": lambda p: p["ancestors"][0].update(scope="session"),
    "unknown-scope": lambda p: p["ancestors"][0].update(scope=SENTINEL),
    "non-string-scope": lambda p: p["ancestors"][0].update(scope=[SENTINEL]),
    "missing-scope": lambda p: p["ancestors"][0].pop("scope"),
    "scope-in-a-component": lambda p: p["components"]["session"]["entries"][0].update(scope="session"),
    "extra-ancestor-field": lambda p: p["ancestors"][0].update(extra=SENTINEL),
    "duplicate-ancestor": lambda p: p["ancestors"].append(copy.deepcopy(p["ancestors"][0])),
    "both-user-scopes": lambda p: p["ancestors"][1].update(scope="admin"),
    "key-in-both-parts": lambda p: p["ancestors"][0].update(key="NPM_TOKEN"),
    "both-producers": lambda p: p["ancestors"][2].update(declared_by={"kind": SENTINEL, "name": "x"}),
    "emitted-secret": lambda p: p["ancestors"][2].update(content={"secret": SENTINEL}),
    "emitted-non-string": lambda p: p["ancestors"][2].update(content={"plaintext": [SENTINEL]}),
    "emitted-extra-content": lambda p: p["ancestors"][2]["content"].update(extra=SENTINEL),
    "blank-emitter": lambda p: p["ancestors"][2].update(emitted_by=""),
    "emitted-in-a-component": lambda p: p["components"]["session"]["entries"].append(
        {"key": "OTHER", "emitted_by": SENTINEL, "content": {"plaintext": "x"}}
    ),
    "missing-launch-only": lambda p: p.pop("launch_only"),
    "non-list-launch-only": lambda p: p.update(launch_only=SENTINEL),
    "invalid-launch-only": lambda p: p.update(launch_only=[f"{SENTINEL} "]),
    "duplicate-launch-only": lambda p: p.update(launch_only=["TWICE", "TWICE"]),
    "launch-only-ancestor": lambda p: p.update(launch_only=["EDITOR"]),
    "launch-only-own": lambda p: p.update(launch_only=["NPM_TOKEN"]),
}


@pytest.mark.parametrize(
    ("kind", "record", "damage"),
    [
        *(pytest.param("vm", VM_RECORD, damage, id=name) for name, damage in VM_DAMAGE.items()),
        *(pytest.param("session", SESSION_RECORD, damage, id=name) for name, damage in SESSION_DAMAGE.items()),
    ],
)
def test_decode_refuses_a_malformed_record_without_echoing_it(
    kind: InstanceKind, record: EnvRecord, damage: Any
) -> None:
    payload = _payload(kind, record)
    damage(payload)
    with pytest.raises(StateError) as raised:
        decode_env(_slice(kind, payload))
    assert not isinstance(raised.value, UnsupportedEnvVersionError)
    assert SENTINEL not in f"{raised.value} {raised.value.hint}"


@pytest.mark.parametrize("kind", ["vm", "agent", "workspace", "session"])
def test_a_malformed_record_names_the_command_that_replaces_it(kind: InstanceKind) -> None:
    with pytest.raises(StateError) as raised:
        decode_env(_slice(kind, {}))
    assert apply_remedy(kind, "box") in (raised.value.hint or "")


@pytest.mark.parametrize(
    ("kind", "record"),
    [
        ("vm", EnvRecord({"vm": {}})),
        ("agent", EnvRecord({"agent": {}, "vm": {}})),
        ("workspace", EnvRecord({"agent": {}})),
        ("agent", EnvRecord({"agent": {}}, {})),
        ("agent", EnvRecord({"agent": {}}, launch_only=frozenset({"X"}))),
        ("session", EnvRecord({"session": {}})),
    ],
    ids=[
        "missing-component",
        "extra-component",
        "foreign-component",
        "ancestors-off-a-session",
        "launch-only-off-a-session",
        "no-ancestors",
    ],
)
def test_a_record_without_its_owner_s_shape_is_never_stored(
    db: Database, kind: InstanceKind, record: EnvRecord
) -> None:
    with pytest.raises(StateError):
        write_env(db, kind, "box", record, operation="fixture")
    assert read_env(db, kind, "box") is None


def test_an_absent_record_is_told_apart_from_an_empty_one(db: Database) -> None:
    assert read_env(db, "agent", "builder") is None
    empty = EnvRecord({"agent": {}})
    write_env(db, "agent", "builder", empty, operation="agent-create")
    assert read_env(db, "agent", "builder") == empty


def test_writing_replaces_a_malformed_record_and_keeps_other_slices(db: Database) -> None:
    db.instance_state.replace_applied_slices(
        "vm",
        "box",
        "fixture",
        {
            AppliedStateKey.ENV: VersionedPayload(1, {"components": []}),
            AppliedStateKey.HARDWARE_PROVENANCE: VersionedPayload(1, {}),
        },
    )
    write_env(db, "vm", "box", VM_RECORD, operation="vm-reinit")
    assert read_env(db, "vm", "box") == VM_RECORD
    assert [(item.key, item.operation) for item in db.instance_state.get_applied_slices("vm", "box")] == [
        (AppliedStateKey.ENV, "vm-reinit"),
        (AppliedStateKey.HARDWARE_PROVENANCE, "fixture"),
    ]


def test_each_change_to_what_a_scope_asks_for_moves_its_reference() -> None:
    """R4: text, secret name and arm each move a reference, even when a text spells the secret's name."""
    before = {
        "SAME": "vim",
        "EDITED": "one",
        "RENAMED": {"secret": "old"},
        "ARM": {"secret": "npm-token"},
        "REMOVED": "x",
    }
    after = {"SAME": {"value": "vim"}, "EDITED": "two", "RENAMED": {"secret": "new"}, "ARM": "npm-token", "ADDED": ""}

    def references(table: dict[str, Any]) -> dict[str, Any]:
        return {key: env_reference(EnvEntry.model_validate(entry)) for key, entry in table.items()}

    assert compare(references(after), references(before)) == SetComparison(
        added=("ADDED",), changed=("ARM", "EDITED", "RENAMED"), removed=("REMOVED",)
    )


def test_an_emitted_value_and_the_same_text_authored_are_different_entries() -> None:
    """The authored text renders its placeholder where the emitted value does not."""
    authored = recorded("vm-template", "base", "${agw:vm_name}")
    emitted = EmittedVar("cloud", "${agw:vm_name}")
    assert launch_reference(authored) == env_reference(authored.entry) != launch_reference(emitted)
    # What carries the value is its text, whichever feature emits it.
    assert launch_reference(emitted) == launch_reference(EmittedVar("other", "${agw:vm_name}"))
