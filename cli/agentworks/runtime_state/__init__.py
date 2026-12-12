"""Explicit synchronous reconciliation of stored runtime targets."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict, Unpack

from agentworks import output
from agentworks.capabilities.harness_integration import HarnessLaunchIntent
from agentworks.errors import ValidationError
from agentworks.secrets.policy import require_exact_tty_interaction_policy

from ._selection import select_console_scope, select_session_scope, select_vm_scope, session_selection
from ._service import run_selected

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agentworks.config import Config
    from agentworks.db import Database, SessionRow
    from agentworks.manifests import ManifestSet
    from agentworks.secrets.policy import TtyInteractionPolicy

    from ._models import RuntimeSelection, SessionDeclaration, SessionOperation


def _reconcile(
    db: Database, config: Config, selection: RuntimeSelection, *, dry_run: bool, interaction: TtyInteractionPolicy
) -> None:
    if dry_run:
        from ._preview import preview_selected

        preview_selected(db, config, selection, interaction=interaction)
    else:
        run_selected(db, config, selection, interaction=interaction, intent=HarnessLaunchIntent.RESUME_OR_NEW)


def reconcile_vm(
    db: Database,
    config: Config,
    *,
    name: str | None = None,
    all_vms: bool = False,
    dry_run: bool = False,
    interaction: TtyInteractionPolicy,
) -> None:
    selection = select_vm_scope(db, name=name, all_vms=all_vms)
    require_exact_tty_interaction_policy(interaction)
    _reconcile(db, config, selection, dry_run=dry_run, interaction=interaction)


class SessionReconcileFilters(TypedDict, total=False):
    vm_name: str | list[str] | None
    workspace_name: str | list[str] | None
    agent_name: str | list[str] | None
    harness_integration_name: str | list[str] | None
    console_name: str | list[str] | None


def validate_session_reconcile_selectors(
    name: str | None,
    *,
    all_sessions: bool,
    admin_only: bool,
    **filters: Unpack[SessionReconcileFilters],
) -> None:
    """Reject inconsistent selectors before opening state or loading config."""
    if (name is not None) == all_sessions:
        raise ValidationError("select one session name or --all", entity_kind="session")
    if admin_only and filters.get("agent_name") is not None:
        raise ValidationError("--admin and --agent are mutually exclusive", entity_kind="session")
    if name is not None and (admin_only or any(value is not None for value in filters.values())):
        raise ValidationError(
            "--vm, --workspace, --agent, --harness-integration, --console, and --admin require --all",
            entity_kind="session",
        )


def reconcile_session(
    db: Database,
    config: Config,
    *,
    name: str | None = None,
    all_sessions: bool = False,
    admin_only: bool = False,
    dry_run: bool = False,
    interaction: TtyInteractionPolicy,
    **filters: Unpack[SessionReconcileFilters],
) -> None:
    """Apply each selected session's stored target in one runtime invocation."""
    validate_session_reconcile_selectors(name, all_sessions=all_sessions, admin_only=admin_only, **filters)
    require_exact_tty_interaction_policy(interaction)
    if name is not None:
        selection = select_session_scope(db, name)
    else:
        from agentworks.sessions.manager import filter_sessions

        sessions = filter_sessions(db, config=config, admin_only=admin_only, **filters)
        if not sessions:
            output.info("No matching sessions to reconcile.")
            return
        selection = session_selection(db, sessions, allow_missing_parents=True)
    _reconcile(db, config, selection, dry_run=dry_run, interaction=interaction)


def reconcile_console(
    db: Database, config: Config, *, name: str, dry_run: bool = False, interaction: TtyInteractionPolicy
) -> None:
    selection = select_console_scope(db, name)
    require_exact_tty_interaction_policy(interaction)
    _reconcile(db, config, selection, dry_run=dry_run, interaction=interaction)


def run_session_batch(
    db: Database,
    config: Config,
    sessions: Sequence[SessionRow],
    *,
    operation: SessionOperation,
    force: bool,
    intent: HarnessLaunchIntent,
    running_restart_authorized: frozenset[str],
    interaction: TtyInteractionPolicy,
    declarations: Mapping[str, SessionDeclaration] | None = None,
    manifests: ManifestSet | None = None,
) -> None:
    """Run ``operation`` on ``sessions`` as one runtime invocation.

    ``declarations`` maps a session to a declaration the batch accepts with
    its intent, under the family's brief set (``session start --spec``'s
    layer), so nothing outside the batch locks around it.
    """
    require_exact_tty_interaction_policy(interaction)
    if not sessions:
        return
    run_selected(
        db,
        config,
        session_selection(db, sessions),
        interaction=interaction,
        intent=intent,
        operation=operation,
        force=force,
        authorized_running=running_restart_authorized,
        declarations=declarations,
        manifests=manifests,
    )
