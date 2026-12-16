"""A workspace's files step, in ``workspace create`` and ``workspace repair``.

Every declared file is the admin's, in the workspace's group, observed as
root. Create applies the template's files once the workspace's directory
exists and before its native setup, and records them in the transaction that
inserts the row. Repair prepares them before its gate from the stored binding
by strict selection (:func:`prepare_repair_files`), and applies them once the
admin is in the workspace's group, recording each change as it is made
(:func:`repair_workspace_files`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from agentworks import output
from agentworks.declared_files.apply import AppliedComponent, apply_files, direct_checkpoint
from agentworks.declared_files.places import workspace_place, workspace_root
from agentworks.declared_files.prepare import PreparedFiles, prepare_files, workspace_files_plan
from agentworks.declared_files.record import read_files
from agentworks.errors import AgentworksError, NotFoundError

if TYPE_CHECKING:
    from agentworks.db import Database, WorkspaceRow
    from agentworks.declared_files.apply import Checkpoint
    from agentworks.execution.files import Files
    from agentworks.resources.registry import Registry
    from agentworks.workspaces.template import WorkspaceTemplate


@dataclass(frozen=True)
class UnresolvedBinding:
    """A workspace whose stored template binding strict selection cannot resolve, as when its template is gone.

    Its files step changes nothing, so the template's files are neither
    retired nor rewritten from the overlay alone. ``overlay_declares_files``
    says whether the stored overlay declares any, which makes the step warn
    as a record of applied files does.
    """

    template: str
    overlay_declares_files: bool


@dataclass(frozen=True)
class HeldPreparation:
    """A failure preparing a workspace's files before repair's gate, which its files step raises instead."""

    error: AgentworksError


type RepairFiles = PreparedFiles | UnresolvedBinding | HeldPreparation
"""What ``workspace repair`` prepared for its files step before its gate."""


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


def prepare_repair_files(db: Database, registry: Registry, workspace: WorkspaceRow) -> RepairFiles:
    """Plan and capture ``workspace``'s files from its stored binding, holding any failure for the files step.

    A binding strict selection cannot resolve is :class:`UnresolvedBinding`.
    Any other ``AgentworksError`` (merged keys that nest, a source that
    cannot be captured, a stored overlay that no longer validates) is held
    rather than raised, so repair's other steps still run. Nothing here
    prompts: a workspace's files register no secret.
    """
    try:
        plan = workspace_files_plan(db, registry, workspace)
    except NotFoundError:
        return UnresolvedBinding(
            "default" if workspace.template is None else workspace.template, _overlay_declares_files(db, workspace)
        )
    except AgentworksError as error:
        return HeldPreparation(error)
    try:
        return prepare_files(plan)
    except AgentworksError as error:
        return HeldPreparation(error)


def repair_workspace_files(
    db: Database,
    files: Files,
    workspace: WorkspaceRow,
    *,
    admin_username: str,
    prepared: RepairFiles,
    operation: str,
) -> AppliedComponent:
    """Apply ``workspace``'s files as repair prepared them, recording each change directly.

    A held preparation failure raises before anything is observed. An
    unresolved binding changes nothing, keeping every path and its record,
    and warns, naming the template, when a record exists or the stored
    overlay declares files.
    """
    match prepared:
        case HeldPreparation(error=error):
            raise error
        case UnresolvedBinding(template=template, overlay_declares_files=declares):
            if declares or read_files(db, "workspace", workspace.name).get("workspace"):
                output.warn(
                    f"The declared files of workspace '{workspace.name}' were left as they are: its template "
                    f"'{template}' does not resolve, so which files it declares is unknown."
                )
            return AppliedComponent.nothing()
    return apply_workspace_files(
        db,
        files,
        workspace.name,
        workspace.workspace_path,
        admin_username=admin_username,
        group=workspace.linux_group,
        prepared=prepared,
        checkpoint=direct_checkpoint(db, "workspace", workspace.name, "workspace", operation=operation),
    )


def _overlay_declares_files(db: Database, workspace: WorkspaceRow) -> bool:
    from agentworks.instance_specs import get_instance_overlay

    overlay = get_instance_overlay(db, "workspace", workspace.name)
    return overlay is not None and bool(cast("WorkspaceTemplate", overlay.declaration).files)
