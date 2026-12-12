"""Legacy workspace removal through the managers and a disposable Linux filesystem."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from posixpath import basename
from typing import TYPE_CHECKING

import pytest

from agentworks.db import SessionMode
from agentworks.errors import StateError
from agentworks.execution.requests import Command
from agentworks.execution.results import Completed, NotDelivered, NotDeliveredReason, Result
from agentworks.native_locks import NativeLockBusyError, native_locks
from agentworks.native_locks.rows import vm_exclusive
from agentworks.output import Role
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.workspaces.manager import delete_workspace, rehome_workspace
from tests.artifacts.test_workspace_exclusion_rehome import RehomeGuest
from tests.conftest import admitting_boundary
from tests.workspaces._lifecycle_support import make_config as make_config
from tests.workspaces._lifecycle_support import seed, seed_live_session

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.db import Database
    from tests.conftest import CapturedOutput
    from tests.vm_access_support import Call

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux guest filesystem operations")


class RemovalGuest(RehomeGuest):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.group = self.root / "ws-ws1"
        self.group.touch()

    def answer(self, call: Call) -> Result | None:
        request = call.request
        if isinstance(request, Command):
            program = basename(request.argv[0])
            if program == "groupdel":
                assert request.argv[1:] == (self.group.name,)
                self.group.unlink()
                return Result(Completed(0))
            if program == "usermod":
                pytest.fail("fixture grant was revoked before the stale path refused")
        try:
            return super().answer(call)
        except OSError as error:
            if not isinstance(request, Command) or request.cwd is None or error.filename != request.cwd:
                raise
            return Result(NotDelivered(NotDeliveredReason.REFUSED, "cwd"))


@dataclass
class WorkspaceTree:
    guest: RemovalGuest
    config: Config
    parent: Path
    climb: Path
    source: Path
    target: Path

    def delete(self, db: Database, *, yes: bool = True) -> None:
        delete_workspace(db, self.config, "ws1", force=True, yes=yes, interaction=TtyInteractionPolicy.REFUSE)

    def rehome(self, db: Database, *, remove_old: bool = True, yes: bool = True) -> None:
        rehome_workspace(
            db,
            self.config,
            "ws1",
            target_path=str(self.target),
            remove_old=remove_old,
            yes=yes,
            interaction=TtyInteractionPolicy.REFUSE,
        )


@pytest.fixture
def tree(
    db: Database, make_config: Callable[[], Config], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> WorkspaceTree:
    config = make_config()
    seed(db)
    guest = RemovalGuest(tmp_path / "guest")
    parent = guest.home / "lexical"
    climb = parent / "climb"
    source = parent / "workspace 'quoted'"
    climb.mkdir(parents=True)
    source.mkdir()
    (source / "keep").write_text("lexical")
    db.update_workspace_path("ws1", f"{climb}/../{source.name}")
    monkeypatch.setattr("agentworks.execution.vm_access", lambda *a, **k: guest.access())
    monkeypatch.setattr("agentworks.workspaces.manager.delete.gated_vm_boundary", admitting_boundary)
    monkeypatch.setattr("agentworks.workspaces.manager.rehome.gated_vm_boundary", admitting_boundary)
    monkeypatch.setattr("agentworks.workspaces.acls.apply_workspace_acls", lambda *a, **k: None)
    monkeypatch.setattr(
        "agentworks.workspaces.backends.vm.generate_vscode_workspace", lambda *a, **k: tmp_path / "workspace"
    )
    return WorkspaceTree(guest, config, parent, climb, source, guest.home / "target")


def _forbid_activation_and_prompt(monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        pytest.fail("activation or confirmation reached for a terminal dot removal")

    monkeypatch.setattr(f"agentworks.workspaces.manager.{command}.gated_vm_boundary", fail)
    monkeypatch.setattr("agentworks.output.confirm", fail)


@pytest.mark.parametrize("dot_entry", [False, True])
def test_delete_refuses_before_teardown(
    db: Database, tree: WorkspaceTree, monkeypatch: pytest.MonkeyPatch, dot_entry: bool
) -> None:
    if dot_entry:
        db.update_workspace_path("ws1", f"{tree.climb}/..")
        _forbid_activation_and_prompt(monkeypatch, "delete")
    else:
        tree.climb.rmdir()
    seed_live_session(db, name="s1", ws="ws1")
    db.insert_agent("agent", "box", "agt-agent")
    db.insert_agent_grant("agent", "ws1", "explicit")
    before = db.get_workspace("ws1"), db.get_session("s1"), db.list_agent_grants("agent")

    def fail(*args: object, **kwargs: object) -> None:
        pytest.fail("session or grant teardown reached before the removal path refused")

    monkeypatch.setattr("agentworks.sessions.manager.ensure_pids_batch", fail)
    monkeypatch.setattr("agentworks.sessions.manager._teardown_session", fail)
    monkeypatch.setattr("agentworks.agents.grants.revoke_workspace_grants", fail)
    access = tree.guest.access()

    def answer_under_lock(call: Call) -> Result | None:
        with pytest.raises(NativeLockBusyError), native_locks(db.path, vm_exclusive("box")):
            pass
        return tree.guest.answer(call)

    monkeypatch.setattr(access, "answer", answer_under_lock)

    with pytest.raises(StateError) as caught:
        tree.delete(db, yes=not dot_entry)

    if not dot_entry:
        assert caught.value.hint is not None and str(tree.source) in caught.value.hint
    assert (db.get_workspace("ws1"), db.get_session("s1"), db.list_agent_grants("agent")) == before
    assert tree.guest.group.exists()
    assert (tree.source / "keep").read_text() == "lexical"


@pytest.mark.parametrize("rehome", [False, True])
def test_removal_follows_the_physical_parent(db: Database, tree: WorkspaceTree, rehome: bool) -> None:
    elsewhere = tree.guest.home / "elsewhere"
    nested = elsewhere / "nested"
    nested.mkdir(parents=True)
    tree.climb.rmdir()
    tree.climb.symlink_to(nested)
    physical = elsewhere / tree.source.name
    physical.mkdir()
    (physical / "keep").write_text("physical")

    if rehome:
        tree.rehome(db)
        row = db.get_workspace("ws1")
        assert row is not None and row.workspace_path == str(tree.target)
        assert (tree.target / "keep").read_text() == "physical"
        assert tree.guest.group.exists()
    else:
        tree.delete(db)
        assert db.get_workspace("ws1") is None
        assert not tree.guest.group.exists()
    assert not physical.exists()
    assert tree.climb.is_symlink()
    assert (tree.source / "keep").read_text() == "lexical"


@pytest.mark.parametrize("legacy", [False, True])
def test_delete_accepts_a_missing_final_entry(db: Database, tree: WorkspaceTree, legacy: bool) -> None:
    path = f"{tree.climb}/../absent" if legacy else str(tree.parent / "absent" / "deeper")
    db.update_workspace_path("ws1", path)

    tree.delete(db)

    assert db.get_workspace("ws1") is None
    assert not tree.guest.group.exists()
    assert (tree.source / "keep").read_text() == "lexical"


@pytest.mark.parametrize("entry", ["..", "."])
def test_rehome_can_copy_a_dot_entry_without_removing_it(
    db: Database, tree: WorkspaceTree, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    old = f"{tree.climb}/.." if entry == ".." else f"{tree.climb}/../{tree.source.name}/."
    db.update_workspace_path("ws1", old)

    with monkeypatch.context() as early:
        _forbid_activation_and_prompt(early, "rehome")
        with pytest.raises(StateError):
            tree.rehome(db, yes=False)

    row = db.get_workspace("ws1")
    assert row is not None and row.workspace_path == old
    assert not tree.target.exists()
    assert (tree.source / "keep").read_text() == "lexical"

    tree.rehome(db, remove_old=False)

    row = db.get_workspace("ws1")
    assert row is not None and row.workspace_path == str(tree.target)
    copied = tree.target / tree.source.name if entry == ".." else tree.target
    assert (copied / "keep").read_text() == "lexical"
    assert (tree.source / "keep").read_text() == "lexical"


def test_rehome_rechecks_the_parent_before_repairing_pid_evidence(
    db: Database, tree: WorkspaceTree, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.insert_session("s1", "ws1", "default", SessionMode.ADMIN)
    before = db.get_workspace("ws1"), db.get_session("s1")

    def confirm(*args: object, **kwargs: object) -> bool:
        tree.climb.rmdir()
        return True

    def fail(*args: object, **kwargs: object) -> None:
        pytest.fail("PID evidence repair reached before the stale parent refused")

    monkeypatch.setattr("agentworks.output.confirm", confirm)
    monkeypatch.setattr("agentworks.sessions.manager.ensure_pids_batch", fail)

    with pytest.raises(StateError) as caught:
        tree.rehome(db, yes=False)

    assert caught.value.hint is not None and str(tree.source) in caught.value.hint
    assert (db.get_workspace("ws1"), db.get_session("s1")) == before
    assert not tree.target.exists()
    assert (tree.source / "keep").read_text() == "lexical"


def test_rehome_retains_both_trees_when_parent_disappears_after_publication(
    db: Database, tree: WorkspaceTree, monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput
) -> None:
    def publish(*args: object, **kwargs: object) -> Path:
        tree.climb.rmdir()
        return tree.guest.root / "editor-workspace"

    monkeypatch.setattr("agentworks.workspaces.backends.vm.generate_vscode_workspace", publish)

    with pytest.raises(StateError) as caught:
        tree.rehome(db)

    assert caught.value.hint is not None
    assert str(tree.source) in caught.value.hint and str(tree.target) in caught.value.hint
    row = db.get_workspace("ws1")
    assert row is not None and row.workspace_path == str(tree.target)
    assert tree.guest.group.exists()
    assert (tree.source / "keep").read_text() == (tree.target / "keep").read_text() == "lexical"
    assert not any(role is Role.RESULT for role, _, _ in captured_output.lines)
