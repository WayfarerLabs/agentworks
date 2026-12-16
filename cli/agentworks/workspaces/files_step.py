"""A workspace's files step, in ``workspace create``.

Every declared file is the admin's, in the workspace's group, observed as
root. Create applies the template's files once the workspace's directory
exists and before its native setup, and records them in the transaction that
inserts the row.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks import output
from agentworks.declared_files.apply import AppliedComponent, apply_files
from agentworks.declared_files.places import workspace_place, workspace_root
from agentworks.declared_files.record import read_files

if TYPE_CHECKING:
    from agentworks.db import Database
    from agentworks.declared_files.apply import Checkpoint
    from agentworks.declared_files.prepare import PreparedFiles
    from agentworks.execution.files import Files


def apply_workspace_files(
    db: Database,
    files: Files,
    name: str,
    root: str,
    *,
    admin_username: str,
    group: str,
    prepared: PreparedFiles,
    checkpoint: Checkpoint,
) -> AppliedComponent:
    """Apply workspace ``name``'s declared files under ``root``, written by the admin in ``group``.

    ``files`` is the admin's. With nothing declared or recorded no place is
    built, so a stored path the file operations cannot address refuses only
    a workspace that has files, naming it. A workspace's files hold no
    secret, so their contents need no resolved value.
    """
    recorded = read_files(db, "workspace", name).get("workspace", {})
    if not prepared.plan.files and not recorded:
        return AppliedComponent.nothing()
    output.info("Applying the workspace's declared files...")
    place = workspace_place(workspace_root(name, root), group=group, admin_username=admin_username)
    return apply_files(files, files, place, prepared.plan, prepared.contents({}), recorded, checkpoint)
