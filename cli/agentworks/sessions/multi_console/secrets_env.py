"""Eager-prompting SecretTarget builders and pane env composition.

Everything here answers one of two questions for a console pane (the
sidecar shells a console opens alongside a session's own tmux server):
"what secrets would opening this pane need?" (the ``_*_secret_target(s)``
builders, consumed by callers to eager-resolve before any tmux command
runs) and "what env does this pane actually get?" (``_resolve_pane_env``,
called at split time once the values are in hand).

Some of these names (``_pane_secret_target``, ``_admin_only_secret_target``,
``_console_build_secret_targets``, ``_resolve_pane_env``) are monkeypatched by tests directly on the
``agentworks.sessions.multi_console`` package object. Because a patch there
only rebinds the *package's* attribute, not this module's own global, every
call site anywhere in the package (including the ones below that call a
sibling function defined in this very file) goes through the package object
at call time (``_mc.<name>(...)``) rather than a bare or directly-imported
reference, so the patch is honored no matter which entrypoint the test
drives.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, Protocol

import agentworks.sessions.multi_console as _mc
from agentworks.errors import NotFoundError

from .attach import _pane_runs_as_admin, _session_linux_user

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agentworks.db import AgentRow, ConsoleSessionRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.env.applied import EnvScopes
    from agentworks.resources.registry import Registry
    from agentworks.secrets import SecretTarget


class _ConsoleDefinition(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def admin_shell(self) -> bool: ...


class _PaneScopes(NamedTuple):
    """The applied env scopes a console pane composes, and the rows they belong to; no ``agent`` in an admin pane."""

    workspace: WorkspaceRow
    agent: AgentRow | None
    scopes: EnvScopes


def _pane_scopes(
    db: Database, registry: Registry, *, vm: VMRow, session: SessionRow, is_admin_pane: bool
) -> _PaneScopes | None:
    """The VM's, the workspace's and the pane user's scopes, or ``None`` when a row they need is gone."""
    from agentworks.env.applied import applied_scopes

    workspace = db.get_workspace(session.workspace_name)
    if workspace is None:
        return None
    agent = None
    if not is_admin_pane:
        agent = None if session.agent_name is None else db.get_agent(session.agent_name)
        if agent is None:
            return None
    return _PaneScopes(
        workspace, agent, applied_scopes(db, registry, vm, workspace=workspace, agent=agent, admin=is_admin_pane)
    )


def _pane_secret_target(
    db: Database,
    registry: Registry,
    *,
    vm: VMRow,
    session: SessionRow,
    is_admin_pane: bool,
) -> SecretTarget | None:
    """Build the SecretTarget for a console pane, for eager-prompting.

    Mirrors the scope-selection logic of ``_resolve_pane_env``. Console
    add-shell panes are sidecar shells rooted in a workspace (not in the
    session itself), so the scope chain stops at workspace:

    - Admin pane: vm + workspace + admin.
    - Agent pane: vm + workspace + agent.

    Session-template env is NOT included: those vars are for the session
    itself, not for sidecar shells attached to its window. Returns
    ``None`` when the session row is missing fields the resolver would
    need.

    ``is_admin_pane`` is the PROMOTED value, not the operator-passed
    --admin flag: callers pass ``_pane_runs_as_admin``'s answer, the rule
    the panes run by. Passing the raw flag for an admin-mode session (one
    whose owner is the VM's admin) would route through the ``agent_name is
    None`` branch and silently return ``None``, breaking the eager-resolve
    guarantee for that shape.

    Every console command builds its panes' targets before it resolves their
    secrets, so this is where it warns, once per request, of each composed
    scope with declared changes it has not applied.
    """
    from agentworks.interpolation import context_values
    from agentworks.pending_changes import warn_if_pending

    pane = _pane_scopes(db, registry, vm=vm, session=session, is_admin_pane=is_admin_pane)
    if pane is None:
        return None
    target = pane.scopes.target(label=f"console-pane:{session.name}/{'admin' if is_admin_pane else 'agent'}")
    # Before the check, since applying the pending changes may be what corrects an invalid value.
    warn_if_pending(db, registry, vm, workspace=pane.workspace, agent=pane.agent, admin=is_admin_pane)
    target.validate_context(
        context_values(
            vm_name=vm.name,
            user=vm.admin_username if pane.agent is None else pane.agent.linux_user,
            agent_name=None if pane.agent is None else pane.agent.name,
            workspace_name=pane.workspace.name,
            workspace_dir=pane.workspace.workspace_path,
        )
    )
    return target


def _admin_only_secret_target(
    db: Database,
    registry: Registry,
    vm: VMRow,
    *,
    label: str,
) -> SecretTarget:
    """SecretTarget for an admin-only console pane (no workspace context).

    Used for ``console.admin_shell`` panes at build time: a vanilla
    admin login shell with vm + admin scope. Workspace and session
    contexts don't apply (the admin shell isn't tied to either). Like
    :func:`_pane_secret_target`, it warns of pending changes.
    """
    from agentworks.env.applied import applied_scopes
    from agentworks.interpolation import context_values
    from agentworks.pending_changes import warn_if_pending

    target = applied_scopes(db, registry, vm, admin=True).target(label=label)
    warn_if_pending(db, registry, vm, admin=True)
    target.validate_context(context_values(vm_name=vm.name, user=vm.admin_username))
    return target


def _console_build_secret_targets(
    db: Database,
    registry: Registry,
    *,
    console: _ConsoleDefinition,
    vm: VMRow,
    members: Sequence[ConsoleSessionRow] | None = None,
) -> list[SecretTarget]:
    """Build the SecretTarget list for every pane the console build path
    would open from scratch.

    The set covers panes that OPEN NEW SHELLS:

    - The admin shell window (when ``console.admin_shell`` is set):
      vm + admin scope.
    - For each session window: every configured shell pane
      (``_member_secret_targets``; a session-attach pane joins the session's
      existing tmux server and consumes no new secrets, so it is skipped).
    """
    targets: list[SecretTarget] = []
    if console.admin_shell:
        targets.append(
            _mc._admin_only_secret_target(
                db,
                registry,
                vm,
                label=f"console={console.name}/admin-shell",
            ),
        )
    for member in members if members is not None else db.list_console_sessions(console.name):
        targets.extend(_mc._member_secret_targets(db, registry, vm=vm, member=member))
    return targets


def _member_secret_targets(
    db: Database,
    registry: Registry,
    *,
    vm: VMRow,
    member: ConsoleSessionRow,
) -> list[SecretTarget]:
    """A SecretTarget for each of ``member``'s configured shell panes.

    Each pane's scope follows ``_pane_runs_as_admin``, the rule the panes
    themselves run by, so the eager resolve covers what opening them will
    consume. A session whose row or agent is gone has no panes to open, so
    it gets none (matching ``_pane_secret_target``'s defensive fallthrough);
    the operator surfaces these via ``agw doctor``.
    """
    targets: list[SecretTarget] = []
    session = db.get_session(member.session_name)
    if session is None:
        return targets
    try:
        session_user = _session_linux_user(db, session, vm)
    except NotFoundError:
        return targets
    for shell in member.shells:
        pane = _mc._pane_secret_target(
            db,
            registry,
            vm=vm,
            session=session,
            is_admin_pane=_pane_runs_as_admin(vm, session_user, admin_shell=shell["admin"]),
        )
        if pane is not None:
            targets.append(pane)
    return targets


def _require_pane_secrets_resolved(
    targets: Sequence[SecretTarget],
    values: Mapping[str, str],
    *,
    console_name: str,
) -> None:
    """Refuse the console's new panes when their environment needs a secret the command did not resolve.

    ``targets`` are the panes' targets built under the command's lock set
    from the same VM, session, workspace and agent rows the panes'
    composition reads; see :func:`agentworks.secrets.require_targets_resolved`.
    """
    from agentworks.secrets import require_targets_resolved

    require_targets_resolved(
        targets,
        values,
        entity_kind="console",
        entity_name=console_name,
        message=f"the panes of console '{console_name}' now need a secret this command did not resolve",
    )


def _resolve_pane_env(
    db: Database,
    registry: Registry,
    *,
    values: Mapping[str, str],
    vm: VMRow,
    session: SessionRow,
    pane_user: str,
    is_admin_pane: bool,
) -> dict[str, str]:
    """Compose env for a console add-shell pane attached to a session's window.

    Console add-shell panes are sidecar shells: they're organized under
    a session's window in the console UI, but they're not *in* the session
    (separate process tree, not part of the session's tmux). Under the
    env-and-secrets identity taxonomy they're "admin or agent shell rooted
    in a workspace": they see workspace dynamic identity but NOT session
    identity, and their operator env stops at workspace scope. The
    sessions themselves (the agent's actual tmux server / shells) keep
    full session context; they ARE the workload.

    Admin pane: admin + vm + workspace operator env; workspace dynamic
    identity.

    Agent pane: vm + workspace + agent operator env; workspace dynamic
    identity. ``AGENTWORKS_AGENT`` reaches the pane via the agent's
    per-user profile fragment (static identity), not via the pane's environment.

    Returns ``{}`` when the session's workspace or agent row is gone; the
    caller proceeds without env injection rather than raising
    mid-pane-split. A feature setup record this release cannot read does
    raise, naming its owner: a pane does not open without env the owner's
    setup relies on.
    """
    from agentworks.env import ResourceContext
    from agentworks.env.scopes import emitted_env
    from agentworks.vms.sites import site_platform_name

    pane = _pane_scopes(db, registry, vm=vm, session=session, is_admin_pane=is_admin_pane)
    if pane is None:
        return {}

    # Sidecar shells have their selected user and workspace context, with
    # no session context. Agent identity remains in its per-user profile.
    ctx = ResourceContext(
        vm_name=vm.name,
        platform=site_platform_name(vm.site, registry),
        site=vm.site,
        user=pane_user,
        workspace_name=pane.workspace.name,
        workspace_dir=pane.workspace.workspace_path,
        agent_name=None if pane.agent is None else pane.agent.name,
    )
    agent_name = None if pane.agent is None else pane.agent.name
    return pane.scopes.compose(
        values, ctx, emitted_env(db, vm=vm.name, workspace=pane.workspace.name, agent=agent_name)
    )


def _resolve_admin_env(
    db: Database,
    registry: Registry,
    *,
    values: Mapping[str, str],
    vm: VMRow,
) -> dict[str, str]:
    """Compose the VM/admin environment for a standalone admin shell."""
    from agentworks.env import ResourceContext
    from agentworks.env.applied import applied_scopes
    from agentworks.env.scopes import emitted_env
    from agentworks.vms.sites import site_platform_name

    return applied_scopes(db, registry, vm, admin=True).compose(
        values,
        ResourceContext(
            vm_name=vm.name,
            platform=site_platform_name(vm.site, registry),
            site=vm.site,
            user=vm.admin_username,
        ),
        emitted_env(db, vm=vm.name, agent=None),
    )


def _validate_console_build_values(
    db: Database,
    registry: Registry,
    *,
    console: _ConsoleDefinition,
    vm: VMRow,
    members: Sequence[ConsoleSessionRow],
    values: Mapping[str, str],
) -> None:
    """Compose every new console shell environment before runtime mutation."""
    if console.admin_shell:
        _mc._resolve_admin_env(db, registry, values=values, vm=vm)
    for member in members:
        if not member.shells:
            continue
        session = db.get_session(member.session_name)
        if session is None:
            raise NotFoundError(
                f"session '{member.session_name}' not found",
                entity_kind="session",
                entity_name=member.session_name,
            )
        session_user = _mc._session_linux_user(db, session, vm)
        for shell in member.shells:
            use_admin = _pane_runs_as_admin(vm, session_user, admin_shell=shell["admin"])
            _mc._resolve_pane_env(
                db,
                registry,
                values=values,
                vm=vm,
                session=session,
                pane_user=vm.admin_username if use_admin else session_user,
                is_admin_pane=use_admin,
            )
