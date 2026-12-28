"""R3 and R6 at each scope's place: what a key may not reach, the agent's dotfiles guard, and the Git warning.

Each place is built from rows, config and rendered values as a command reads
them, then applied on :class:`ModeledGuest`, so a refusal is shown to write
nothing.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from agentworks.apt import AptSourceEntry
from agentworks.declared_files.apply import (
    Blocker,
    DeclaredFileRefused,
    apply_files,
    buffered_checkpoint,
    warn_unignored,
)
from agentworks.declared_files.places import (
    account_place,
    check_agent_dotfiles_destination,
    vm_place,
    workspace_place,
)
from agentworks.declared_files.prepare import FilesPlan, PreparedFiles
from agentworks.declared_files.record import PlaintextContent, RecordedFile, write_files
from agentworks.errors import ConfigError, ConnectivityError, StateError, ValidationError
from agentworks.execution.requests import Bytes, Command
from agentworks.execution.results import Completed, Result
from tests.declared_files._apply_support import (
    ADMIN_UID,
    DECLARER,
    WORKSPACE_GID,
    ModeledGuest,
    digest,
    plan,
)
from tests.vm_access_support import Admin, Agent, Call, RecordingVMAccess

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.db import Database, VMRow
    from agentworks.declared_files.places import FilesPlace
    from agentworks.declared_files.record import ComponentFiles
    from tests.conftest import CapturedOutput

APT_SOURCE = AptSourceEntry(
    name="team",
    description="Team apt source",
    key_url="https://example.com/key.gpg",
    key_path="/etc/apt/keyrings/team.gpg",
    source="deb [arch={arch}] https://example.com stable main",
    source_file="team.list",
)


@pytest.fixture
def vm(db: Database) -> VMRow:
    row = db.insert_vm("box", site="proxmox", hostname="box", admin_username="admin")
    db.insert_agent("a1", "box", "agt-a1")
    db.insert_workspace("team", "/srv/team/workspaces/team", "box", "ws-team")
    db.insert_workspace("rehomed", "/data/rehomed", "box", "ws-rehomed")
    return row


def _vm_place(db: Database, vm: VMRow, *, admin_dotfiles: str | None = None) -> FilesPlace:
    return vm_place(
        vm,
        db.list_agents(vm_name="box"),
        db.list_workspaces(vm_name="box"),
        vm_workspaces="/srv/team/workspaces",
        apt_sources=[APT_SOURCE],
        admin_dotfiles_destination=admin_dotfiles,
    )


def _apply(
    guest: ModeledGuest, place: FilesPlace, files: FilesPlan, recorded: ComponentFiles | None = None
) -> list[str]:
    applied = apply_files(
        guest.files(),
        guest.files(),
        place,
        PreparedFiles(files, {}),
        {},
        recorded or {},
        buffered_checkpoint,
    )
    return list(applied.written)


def _record(text: bytes, mode: int = 0o644) -> RecordedFile:
    return RecordedFile(mode, DECLARER, PlaintextContent(digest(text)))


# -- The VM's forbidden places (R3) ---------------------------------------------------------


@pytest.mark.parametrize(
    "key",
    [
        "/etc/sudoers.d/admin",
        "/etc/apt/sources.list.d/team.list",
        "/srv/team",
        "/data/rehomed/notes.md",
        "/srv/dotfiles/vimrc",
        "/srv",
        "/opt/agentworks/tool.conf",
        "/run/lock/agentworks-files.lock",
    ],
    ids=["sudoers-grant", "apt-list", "workspaces-root-parent", "workspace", "admin-dotfiles", "holds", "tree", "lock"],
)
def test_a_vm_key_at_a_forbidden_place_is_refused_by_spelling_with_no_write(db: Database, vm: VMRow, key: str) -> None:
    guest = ModeledGuest()
    place = _vm_place(db, vm, admin_dotfiles="/srv/dotfiles")

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(guest, place, plan("vm", {key: {"text": "x\n"}}))

    assert (refused.value.path, refused.value.blocker) == (key, Blocker.FORBIDDEN)
    assert guest.operations("write_if") == []


def test_the_operators_own_sudoers_fragment_and_an_admin_checkout_in_the_home_stay_declarable(
    db: Database, vm: VMRow
) -> None:
    guest = ModeledGuest()
    place = _vm_place(db, vm, admin_dotfiles="~/dotfiles")

    written = _apply(
        guest, place, plan("vm", {"/etc/sudoers.d/team": {"text": "x\n"}, "/srv/dotfiles": {"text": "x\n"}})
    )

    assert written == ["/etc/sudoers.d/team", "/srv/dotfiles"]


def test_an_undeclared_recorded_key_holding_the_missing_workspaces_root_is_removed(db: Database, vm: VMRow) -> None:
    guest = ModeledGuest()
    guest.file("/srv/team", b"left\n", mode=0o644)

    applied = apply_files(
        guest.files(),
        guest.files(),
        _vm_place(db, vm),
        PreparedFiles(plan("vm", {}), {}),
        {},
        {"/srv/team": _record(b"left\n")},
        buffered_checkpoint,
    )

    assert applied.removed == ("/srv/team",)
    assert "/srv/team" not in guest.states


@pytest.mark.parametrize("stored", ["~/workspaces/team", "/srv/team/../elsewhere"], ids=["tilde", "dot-dot"])
def test_a_workspace_path_the_file_operations_cannot_address_is_refused_naming_the_workspace(
    db: Database, vm: VMRow, stored: str
) -> None:
    db.insert_workspace("legacy", stored, "box", "ws-legacy")

    with pytest.raises(ValidationError) as refused:
        _vm_place(db, vm)

    assert (refused.value.entity_kind, refused.value.entity_name) == ("workspace", "legacy")


def test_each_account_home_is_a_vm_forbidden_place_so_a_home_bind_mounted_elsewhere_is_caught(
    db: Database, vm: VMRow
) -> None:
    place = _vm_place(db, vm)
    guest = ModeledGuest()
    guest.reaches["/srv/alias/notes"] = ["/home/agt-a1"]

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(guest, place, plan("vm", {"/srv/alias/notes": {"text": "n\n"}}))

    assert {"/home/admin", "/home/agt-a1"} <= set(place.forbidden)
    assert refused.value.blocker is Blocker.FORBIDDEN


# -- An account's dotfiles checkout and setup-written files (R3) ----------------------------


@pytest.mark.parametrize("key", ["dots", "dots/vimrc", "dots/nested/x"], ids=["is", "inside", "deeper"])
@pytest.mark.parametrize("destination", ["~/dots", "dots"], ids=["tilde", "relative"])
def test_an_account_key_in_its_dotfiles_checkout_is_refused_even_before_the_checkout_exists(
    key: str, destination: str
) -> None:
    # The checkout's source kind does not enter: a local sync replaces it whole, a Git one brings it to its ref.
    guest = ModeledGuest()
    place = account_place("agent", "agt-a1", dotfiles_destination=destination)

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(guest, place, plan("agent", {key: {"text": "x\n"}}))

    assert refused.value.blocker is Blocker.FORBIDDEN
    assert guest.operations("write_if") == []


def test_an_account_key_holding_its_dotfiles_checkout_is_refused() -> None:
    place = account_place("admin", "admin", dotfiles_destination="~/src/dots")

    with pytest.raises(DeclaredFileRefused):
        _apply(ModeledGuest(), place, plan("admin", {"src": {"text": "x\n"}}))


@pytest.mark.parametrize("primary", [1001, 2000], ids=["private-group", "other-primary-group"])
def test_an_account_writes_as_itself_into_its_home_in_its_primary_group_with_private_parents(primary: int) -> None:
    guest = ModeledGuest(primary_groups={"root": 0, "admin": ADMIN_UID, "agt-a1": primary})
    place = account_place("agent", "agt-a1", dotfiles_destination=None)

    applied = apply_files(
        guest.files(Agent("a1", "agt-a1")),
        guest.files(),
        place,
        PreparedFiles(plan("agent", {".config/tool": {"text": "x\n"}}), {}),
        {},
        {},
        buffered_checkpoint,
    )

    [(_, observe), (_, write)] = guest.operations("observe", "write_if")
    assert (observe["owner"], observe["group"]) == ("agt-a1", None)
    assert (write["path"], write["mode"], write["group"], write["parent_mode"]) == (
        "/home/agt-a1/.config/tool",
        0o600,
        primary,
        0o700,
    )
    assert guest.states["/home/agt-a1/.config/tool"]["gid"] == primary
    assert applied.written == (".config/tool",)


def test_an_account_file_in_another_group_is_rewritten_into_the_accounts_own() -> None:
    guest = ModeledGuest()
    guest.file("/home/agt-a1/notes", b"x\n", mode=0o600, uid=1001, gid=0)

    applied = apply_files(
        guest.files(Agent("a1", "agt-a1")),
        guest.files(),
        account_place("agent", "agt-a1", dotfiles_destination=None),
        PreparedFiles(plan("agent", {"notes": {"text": "x\n"}}), {}),
        {},
        {"notes": _record(b"x\n", 0o600)},
        buffered_checkpoint,
    )

    assert applied.written == ("notes",)
    assert guest.states["/home/agt-a1/notes"]["gid"] == 1001


def test_a_recorded_account_key_setup_now_writes_is_dropped_and_left(captured_output: CapturedOutput) -> None:
    guest = ModeledGuest()
    guest.file("/home/agt-a1/.gitconfig", b"[user]\n", mode=0o600, uid=1001)

    applied = apply_files(
        guest.files(),
        guest.files(),
        account_place("agent", "agt-a1", dotfiles_destination=None),
        PreparedFiles(plan("agent", {}), {}),
        {},
        {".gitconfig": _record(b"[user]\n", 0o600)},
        buffered_checkpoint,
    )

    assert (applied.dropped, guest.operations("remove_if")) == ((".gitconfig",), [])
    assert len(captured_output.warnings) == 1


def test_an_account_place_is_only_the_admins_or_an_agents() -> None:
    with pytest.raises(ValueError):
        account_place("workspace", "admin", dotfiles_destination=None)


# -- The agent's dotfiles guard (R6) --------------------------------------------------------


@pytest.mark.parametrize(
    "recorded_key", ["/srv/agent-dots", "/srv/agent-dots/vimrc", "/srv"], ids=["is", "inside", "missing-parent"]
)
def test_an_agent_checkout_outside_its_home_sharing_a_recorded_vm_key_is_refused(
    db: Database, vm: VMRow, recorded_key: str
) -> None:
    write_files(db, "vm", "box", "vm", {recorded_key: _record(b"x\n")}, operation="vm-reinit")

    with pytest.raises(ConfigError):
        check_agent_dotfiles_destination(db, "box", destination="/srv/agent-dots", home="/home/agt-a1")


@pytest.mark.parametrize("destination", ["/srv/other-dots", "~/dots"], ids=["elsewhere", "in-home"])
def test_an_agent_checkout_clear_of_every_recorded_vm_key_passes(db: Database, vm: VMRow, destination: str) -> None:
    write_files(db, "vm", "box", "vm", {"/srv/agent-dots": _record(b"x\n")}, operation="vm-reinit")
    write_files(db, "vm", "box", "admin", {"dots/x": _record(b"x\n", 0o600)}, operation="vm-reinit")

    check_agent_dotfiles_destination(db, "box", destination=destination, home="/home/agt-a1")


def test_an_agent_checkout_outside_its_home_is_refused_when_the_vm_record_does_not_decode(
    db: Database, vm: VMRow
) -> None:
    from agentworks.db import AppliedStateKey, VersionedPayload

    db.instance_state.replace_applied_slices(
        "vm", "box", "vm-reinit", {AppliedStateKey.FILES: VersionedPayload(1, {"components": []})}
    )

    with pytest.raises(StateError) as refused:
        check_agent_dotfiles_destination(db, "box", destination="/srv/agent-dots", home="/home/agt-a1")
    assert (refused.value.entity_kind, refused.value.entity_name) == ("vm", "box")

    # A checkout in the home never reads the record.
    check_agent_dotfiles_destination(db, "box", destination="~/dots", home="/home/agt-a1")


# -- The workspace's Git warning (R3) -------------------------------------------------------


def _git_requests(guest: ModeledGuest) -> list[Command]:
    return [call.request for call in guest.calls if isinstance(call.request, Command) and call.request.argv[0] == "git"]


WORKSPACE_PLACE = workspace_place("/srv/team/workspaces/team", group="ws-team", admin_username="admin")


def _apply_workspace(guest: ModeledGuest) -> None:
    place = WORKSPACE_PLACE
    files = plan(
        "workspace", {"notes.md": {"text": "n\n"}, "tmp/log": {"text": "l\n"}, ".git/hooks/x": {"text": "h\n"}}
    )
    apply_files(guest.files(), guest.files(), place, PreparedFiles(files, {}), {}, {}, buffered_checkpoint)


@pytest.mark.parametrize("status", [0, 1])
def test_written_workspace_files_git_does_not_list_as_ignored_draw_one_warning_naming_them(
    status: int, captured_output: CapturedOutput
) -> None:
    guest = ModeledGuest(git=Result(Completed(status), b"tmp/log\0" if status == 0 else b""))

    _apply_workspace(guest)

    [request] = _git_requests(guest)
    assert request.argv[-5:] == ("-C", "/srv/team/workspaces/team", "check-ignore", "--stdin", "-z")
    assert isinstance(request.stdin, Bytes)
    assert request.stdin.data.split(b"\0") == [b"notes.md", b"tmp/log", b""]
    assert not request.elevated
    [warning] = captured_output.warnings
    assert "/srv/team/workspaces/team/notes.md" in warning
    assert ("/srv/team/workspaces/team/tmp/log" in warning) is (status == 1)


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("git") is None, reason="runs Git and a shell monitor")
def test_the_ignore_check_starts_no_monitor_the_clone_configures(
    tmp_path: Path, captured_output: CapturedOutput
) -> None:
    started = tmp_path / "started"
    monitor = tmp_path / "monitor"
    monitor.write_text(f"#!/bin/sh\ntouch '{started}'\n")
    monitor.chmod(0o755)
    clone = tmp_path / "clone"
    subprocess.run(["git", "init", "-q", str(clone)], check=True)
    subprocess.run(["git", "-C", str(clone), "config", "core.fsmonitor", str(monitor)], check=True)
    (clone / "tracked").write_text("t\n")
    subprocess.run(["git", "-C", str(clone), "add", "tracked"], check=True)
    started.unlink(missing_ok=True)
    access = RecordingVMAccess([], Admin())
    access.answer = _run_here

    warn_unignored(access, str(clone), ["notes.md"])

    assert not started.exists()
    [warning] = captured_output.warnings
    assert f"{clone}/notes.md" in warning


def _run_here(call: Call) -> Result:
    request = call.request
    assert isinstance(request, Command) and isinstance(request.stdin, Bytes)
    ran = subprocess.run(request.argv, input=request.stdin.data, capture_output=True, check=False)
    return Result(Completed(ran.returncode), ran.stdout)


@pytest.mark.parametrize(
    "outcome",
    [Result(Completed(128)), ConnectivityError("unreachable")],
    ids=["no-clone", "failed-request"],
)
def test_any_other_git_outcome_warns_nothing(outcome: Result | Exception, captured_output: CapturedOutput) -> None:
    guest = ModeledGuest(git=outcome)

    _apply_workspace(guest)

    assert len(_git_requests(guest)) == 1
    assert captured_output.warnings == []


def test_workspace_files_git_ignores_are_written_in_the_workspace_group_silently(
    captured_output: CapturedOutput,
) -> None:
    guest = ModeledGuest(git=Result(Completed(0), b"notes.md\0tmp/log\0"))

    _apply_workspace(guest)

    assert captured_output.warnings == []

    writes = [params for _, params in guest.operations("write_if")]
    assert {(write["mode"], write["group"], write["parent_mode"]) for write in writes} == {
        (0o660, WORKSPACE_GID, 0o2770)
    }


# -- Refusing a file a feature keeps --------------------------------------------------------


@pytest.mark.parametrize("state", ["link", "directory", "denied", None], ids=lambda state: state or "dotfiles-checkout")
def test_a_refused_feature_file_names_its_feature_in_the_refusal_and_the_remedy(state: str | None) -> None:
    guest = ModeledGuest()
    key = "dots/kept"
    if state is not None:
        guest.states[f"/home/agt-a1/{key}"] = {"kind": state}
    declared = plan("agent", {key: {"text": "x\n"}})
    kept = FilesPlan(
        "agent", {name: replace(file, declared_by=("feature", "double")) for name, file in declared.files.items()}
    )
    place = account_place("agent", "agt-a1", dotfiles_destination="~/dots" if state is None else None)

    with pytest.raises(DeclaredFileRefused) as refused:
        _apply(guest, place, kept)

    assert "double" in str(refused.value) and "double" in (refused.value.hint or "")


def test_an_agent_checkout_sharing_a_vm_file_a_feature_keeps_names_the_feature(db: Database, vm: VMRow) -> None:
    kept = replace(_record(b"x\n"), declared_by=("feature", "double"))
    write_files(db, "vm", "box", "vm", {"/srv/agent-dots": kept}, operation="vm-reinit")

    with pytest.raises(ConfigError) as refused:
        check_agent_dotfiles_destination(db, "box", destination="/srv/agent-dots", home="/home/agt-a1")

    assert "double" in str(refused.value)
