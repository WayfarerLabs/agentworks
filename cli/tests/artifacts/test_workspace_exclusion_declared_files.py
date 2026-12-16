"""Workspace delete and rehome keep Git's exclude file off the workspace's declared files.

A ``.git`` gitfile can put Git's exclude file anywhere, a declared workspace
file included, and rehome's copy keeps that gitfile pointing into the old tree.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from agentworks.artifacts.git_excludes import _pair
from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.declared_files.record import PlaintextContent, RecordedFile, write_files
from agentworks.harness_setup.cleanup import cleanup_workspace_excludes
from agentworks.harness_setup.state import read_native_setup
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.workspaces.manager import rehome_workspace
from tests.artifacts.test_git_excludes import apply, file, git
from tests.artifacts.test_workspace_exclusion_rehome import move_case as move_case
from tests.artifacts.test_workspace_exclusion_rehome import save
from tests.capabilities.test_native_setup_deletion import deletion as deletion

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux guest filesystem operations")


def _clean_up(db, deletion, target, operation: str, new: Path) -> None:
    """Run ``operation``'s exclusion maintenance: delete's directly, rehome's through a rehome keeping the old tree."""
    if operation == "delete":
        cleanup_workspace_excludes(db, db.get_workspace("project"), target.access, redactions=())
        return
    rehome_workspace(
        db,
        deletion.config,
        "project",
        target_path=str(new),
        remove_old=False,
        yes=True,
        interaction=TtyInteractionPolicy.REFUSE,
    )


@pytest.mark.parametrize("operation", ["delete", "rehome"])
def test_a_declared_file_at_a_gitfile_s_exclude_destination_is_left_as_it_is(
    db, deletion, move_case, operation, captured_output
):
    target, _ = move_case
    old, new = target.home / "old", target.home / "moved"
    git("init", "-q", "--separate-git-dir", old / "meta", old)
    item = file(old / ".agents/skills/policy/SKILL.md")
    claims, _, _ = apply(target, old, (item,))
    exclude = old / "meta/info/exclude"
    assert claims[0].destination == str(exclude)
    save(db, "project", claims, (item,))
    db.update_workspace_path("project", str(old))
    declared = RecordedFile(0o660, ("workspace-template", "default"), PlaintextContent("a" * 64))
    write_files(db, "workspace", "project", "workspace", {"meta/info/exclude": declared}, operation="workspace-create")
    before = exclude.read_bytes()

    _clean_up(db, deletion, target, operation, new)

    assert exclude.read_bytes() == before
    assert _pair(claims[0], "codex") in before
    current = read_native_setup(db, "workspace", "project").records[0]
    assert current.pending_cleanup and current.incomplete_reasons
    assert captured_output.warnings


@pytest.mark.parametrize("operation", ["delete", "rehome"])
def test_an_undecodable_files_record_leaves_the_exclusions_as_they_are(
    db, deletion, move_case, operation, captured_output
):
    target, _ = move_case
    old, new = target.home / "old", target.home / "moved"
    git("init", "-q", old)
    item = file(old / ".agents/skills/policy/SKILL.md")
    claims, _, _ = apply(target, old, (item,))
    save(db, "project", claims, (item,))
    db.update_workspace_path("project", str(old))
    db.instance_state.replace_applied_slices(
        "workspace", "project", "workspace-create", {AppliedStateKey.FILES: VersionedPayload(1, {"components": []})}
    )
    exclude = old / ".git/info/exclude"
    before = exclude.read_bytes()

    _clean_up(db, deletion, target, operation, new)

    assert exclude.read_bytes() == before
    current = read_native_setup(db, "workspace", "project").records[0]
    assert current.claims == tuple(claims)
    assert current.pending_cleanup and current.incomplete_reasons
    assert captured_output.warnings
    if operation == "rehome":
        # The copy's exclude file is the old one's, as the copy left it: neither retired nor re-established.
        assert (new / ".git/info/exclude").read_bytes() == before
        # Placement evidence still follows the copy, as it does for any other exclusion failure.
        assert current.artifact_files == (
            item.model_copy(update={"path": str(new / ".agents/skills/policy/SKILL.md")}),
        )
