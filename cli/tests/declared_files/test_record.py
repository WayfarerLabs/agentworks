"""R8's codec: the ``files`` record round-trips, encodes canonically, and refuses malformed payloads.

The decoder is a trust boundary over persisted state, so each refusal is a
``StateError`` that echoes no payload value.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any, cast

import pytest

from agentworks.db import AppliedStateKey, AppliedStateSlice, VersionedPayload
from agentworks.declared_files.record import (
    PlaintextContent,
    RecordedFile,
    SecretContent,
    SourceContent,
    UnsupportedFilesVersionError,
    canonicalize_files,
    decode_files,
    encode_files,
    read_files,
    write_files,
)
from agentworks.errors import StateError
from agentworks.execution.files import FileIdentity

if TYPE_CHECKING:
    from agentworks.db import Database
    from agentworks.db.instance_state import InstanceKind

DIGEST = "a" * 64
OTHER_DIGEST = "b" * 64
SECRET_VALUE = "s3cr3t-value"

VM_RECORD = {
    "vm": {
        "/etc/team/b.conf": RecordedFile(0o644, ("vm-template", "base"), PlaintextContent(DIGEST)),
        "/etc/team/a.conf": RecordedFile(0o644, ("vm", "box"), SourceContent("file::~/team/a.conf", OTHER_DIGEST)),
    },
    "admin": {
        ".kube/config": RecordedFile(
            0o600, ("admin-template", "default"), SecretContent("kubeconfig", FileIdentity(2049, 7, 99))
        ),
    },
}


def _slice(kind: InstanceKind, value: Any, *, version: int = 2) -> AppliedStateSlice:
    return AppliedStateSlice(
        kind, "box", AppliedStateKey.FILES, VersionedPayload(version, value), "vm-reinit", "2026-12-16T00:00:00Z"
    )


def _encoded(kind: InstanceKind, record: Any) -> AppliedStateSlice:
    return _slice(kind, encode_files(record).value)


def _payload(record: Any = VM_RECORD) -> dict[str, Any]:
    """A fresh, freely editable copy of ``record``'s encoded payload."""
    return cast("dict[str, Any]", copy.deepcopy(encode_files(record).value))


def test_a_record_round_trips() -> None:
    assert decode_files(_encoded("vm", VM_RECORD)) == VM_RECORD


def _selecting(selected: str | None) -> dict[str, Any]:
    """An admin component whose secret names what it was read from."""
    content = SecretContent("kubeconfig", FileIdentity(2049, 7, 99), selected)
    return {"admin": {".kube/config": RecordedFile(0o600, ("admin-template", "default"), content)}}


def test_a_selected_identifier_round_trips_and_is_absent_when_not_recorded() -> None:
    record = _selecting("agent--build-bot--20261211")
    assert encode_files(record).payload_version == 2
    assert decode_files(_encoded("vm", record)) == record

    [entry] = _payload(_selecting(None))["components"]["admin"]["entries"]
    assert set(entry["content"]) == {"kind", "name", "identity"}


def test_a_version_1_record_decodes_with_no_selected_identifier_and_canonicalizes_to_version_2() -> None:
    stored = _slice("vm", _payload(), version=1)
    assert decode_files(stored) == VM_RECORD
    assert canonicalize_files(stored) == encode_files(VM_RECORD)


@pytest.mark.parametrize("read", [decode_files, canonicalize_files])
def test_a_version_1_record_with_a_selected_identifier_is_malformed_not_version_skew(read: Any) -> None:
    with pytest.raises(StateError) as raised:
        read(_slice("vm", _payload(_selecting("item-7")), version=1))
    assert not isinstance(raised.value, UnsupportedFilesVersionError)


@pytest.mark.parametrize("unsafe", ["", "item\x1b[2J", "item\u202e", None, 5])
def test_decode_refuses_an_unsafe_selected_identifier(unsafe: object) -> None:
    payload = _payload(_selecting("item-7"))
    payload["components"]["admin"]["entries"][0]["content"]["selected_identifier"] = unsafe
    with pytest.raises(StateError):
        decode_files(_slice("vm", payload))


def test_equal_records_encode_identically_whatever_their_order() -> None:
    reordered = {
        "admin": VM_RECORD["admin"],
        "vm": dict(reversed(list(VM_RECORD["vm"].items()))),
    }
    assert encode_files(reordered) == encode_files(VM_RECORD)
    keys = [entry["key"] for entry in _payload()["components"]["vm"]["entries"]]
    assert keys == sorted(keys)


def test_an_empty_component_encodes_as_an_absent_one() -> None:
    assert encode_files({"vm": VM_RECORD["vm"], "admin": {}}) == encode_files({"vm": VM_RECORD["vm"]})
    assert decode_files(_encoded("agent", {})) == {}


def test_canonicalize_rewrites_a_known_record_canonically_and_keeps_a_future_version() -> None:
    payload = _payload()
    payload["components"]["vm"]["entries"].reverse()
    assert canonicalize_files(_slice("vm", payload)) == encode_files(VM_RECORD)
    future = _slice("vm", {"anything": True}, version=3)
    assert canonicalize_files(future) == future.payload


def test_a_future_version_is_version_skew_not_malformation() -> None:
    with pytest.raises(UnsupportedFilesVersionError):
        decode_files(_slice("vm", encode_files(VM_RECORD).value, version=3))


def _entry(component: str = "vm", index: int = 0) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = _payload()
    return payload, payload["components"][component]["entries"][index]


def _damaged(change: Any) -> dict[str, Any]:
    payload, entry = _entry()
    change(payload, entry)
    return payload


@pytest.mark.parametrize(
    "change",
    [
        # Keys: the scope's form, each component's own.
        lambda _payload, entry: entry.update(key="etc/team/a.conf"),
        lambda _payload, entry: entry.update(key="/etc/../shadow"),
        lambda _payload, entry: entry.update(key="/etc/team/"),
        lambda _payload, entry: entry.update(key="/etc\\team"),
        lambda _payload, entry: entry.update(key="/etc/te\nam"),
        lambda _payload, entry: entry.update(key="/etc/" + "x" * 256),
        lambda _payload, entry: entry.update(key="/etc" + "/x" * 2046),
        lambda payload, _entry: payload["components"]["admin"]["entries"][0].update(key="/root/.kube/config"),
        lambda payload, entry: payload["components"]["vm"]["entries"].append(copy.deepcopy(entry)),
        # Content kinds and their references.
        lambda _payload, entry: entry["content"].update(kind="cleartext"),
        lambda _payload, entry: entry["content"].update(sha256=DIGEST.upper()),
        lambda _payload, entry: entry["content"].update(sha256=DIGEST[:-1]),
        lambda _payload, entry: entry["content"].update(value=SECRET_VALUE),
        lambda payload, _entry: payload["components"]["admin"]["entries"][0]["content"].update(identity=[1, 2]),
        lambda payload, _entry: payload["components"]["admin"]["entries"][0]["content"].update(identity=[1, 2, -3]),
        lambda payload, _entry: payload["components"]["admin"]["entries"][0]["content"].update(identity=[1, 2, True]),
        lambda payload, _entry: payload["components"]["admin"]["entries"][0]["content"].update(name=""),
        # Modes and declarers.
        lambda _payload, entry: entry.update(mode="0644"),
        lambda _payload, entry: entry.update(mode=0o10000),
        lambda _payload, entry: entry.update(mode=True),
        lambda _payload, entry: entry.update(declared_by={"kind": "vm-template"}),
        # Components.
        lambda payload, _entry: payload["components"].update(agent=payload["components"]["admin"]),
        lambda payload, _entry: payload["components"].update(vm=[]),
        lambda payload, _entry: payload.update(extra=SECRET_VALUE),
        lambda payload, _entry: payload.pop("components"),
    ],
    ids=[
        "relative-vm-key",
        "dotdot-key",
        "trailing-slash-key",
        "backslash-key",
        "unprintable-key",
        "long-component-key",
        "long-key",
        "absolute-admin-key",
        "duplicate-key",
        "unknown-content-kind",
        "uppercase-digest",
        "short-digest",
        "extra-content-field",
        "short-identity",
        "negative-identity",
        "boolean-identity",
        "blank-secret-name",
        "string-mode",
        "oversized-mode",
        "boolean-mode",
        "partial-declarer",
        "foreign-component",
        "non-table-component",
        "extra-field",
        "missing-components",
    ],
)
def test_decode_refuses_a_malformed_vm_record_without_echoing_it(change: Any) -> None:
    with pytest.raises(StateError) as raised:
        decode_files(_slice("vm", _damaged(change)))
    assert SECRET_VALUE not in str(raised.value)
    assert "shadow" not in str(raised.value)


def test_a_workspace_component_holds_no_secret() -> None:
    entry = {
        "key": ".env.local",
        "mode": 0o660,
        "declared_by": {"kind": "workspace-template", "name": "team"},
        "content": {"kind": "secret", "name": "token", "identity": [1, 2, 3]},
    }
    with pytest.raises(StateError):
        decode_files(_slice("workspace", {"components": {"workspace": {"entries": [entry]}}}))
    entry["content"] = {"kind": "plaintext", "sha256": DIGEST}
    assert decode_files(_slice("workspace", {"components": {"workspace": {"entries": [entry]}}}))


@pytest.mark.parametrize(("kind", "component"), [("agent", "vm"), ("workspace", "agent"), ("vm", "workspace")])
def test_decode_refuses_a_component_its_owner_kind_does_not_have(kind: InstanceKind, component: str) -> None:
    entries = {"a": RecordedFile(0o600, ("agent-template", "dev"), PlaintextContent(DIGEST))}
    if component == "vm":
        entries = {"/a": entries["a"]}
    with pytest.raises(StateError):
        decode_files(_encoded(kind, {component: entries}))


def test_a_key_a_later_release_reserves_still_decodes() -> None:
    """Only the key's form is checked, never the reserved lists, so a release never makes a record undecodable."""
    reserved = {"/etc/fstab": RecordedFile(0o644, ("vm-template", "base"), PlaintextContent(DIGEST))}
    assert decode_files(_encoded("vm", {"vm": reserved})) == {"vm": reserved}


def test_write_replaces_one_component_and_keeps_the_other(db: Database) -> None:
    write_files(db, "vm", "box", "vm", VM_RECORD["vm"], operation="vm-create")
    write_files(db, "vm", "box", "admin", VM_RECORD["admin"], operation="vm-create")
    assert read_files(db, "vm", "box") == VM_RECORD
    write_files(db, "vm", "box", "vm", {}, operation="vm-reinit")
    assert read_files(db, "vm", "box") == {"admin": VM_RECORD["admin"]}


def test_writing_one_component_of_a_version_1_record_keeps_the_other(db: Database) -> None:
    db.instance_state.replace_applied_slices(
        "vm", "box", "vm-create", {AppliedStateKey.FILES: VersionedPayload(1, _payload())}
    )
    selected = _selecting("item-7")["admin"]
    write_files(db, "vm", "box", "admin", selected, operation="vm-reinit")
    assert read_files(db, "vm", "box") == {"vm": VM_RECORD["vm"], "admin": selected}


def test_deleting_an_owner_leaves_no_files_record(db: Database) -> None:
    """R6: a VM's delete takes its record and its agents' and workspaces'; an agent's or workspace's, its own."""
    agent_file = {".config/tool": RecordedFile(0o600, ("agent-template", "default"), PlaintextContent(DIGEST))}
    workspace_file = {".env.local": RecordedFile(0o660, ("workspace-template", "default"), PlaintextContent(DIGEST))}
    db.insert_vm("box", site="proxmox", hostname="box")
    for agent in ("a1", "a2"):
        db.insert_agent(agent, "box", f"agt-{agent}")
        write_files(db, "agent", agent, "agent", agent_file, operation="agent-create")
    for workspace in ("w1", "w2"):
        db.insert_workspace(workspace, f"/srv/workspaces/{workspace}", "box", f"ws-{workspace}")
        write_files(db, "workspace", workspace, "workspace", workspace_file, operation="workspace-create")
    for component in ("vm", "admin"):
        write_files(db, "vm", "box", component, VM_RECORD[component], operation="vm-create")

    db.delete_agent("a1")
    db.delete_workspace("w1")
    assert (read_files(db, "agent", "a1"), read_files(db, "workspace", "w1")) == ({}, {})
    db.delete_vm("box")

    assert (read_files(db, "vm", "box"), read_files(db, "agent", "a2"), read_files(db, "workspace", "w2")) == (
        {},
        {},
        {},
    )
