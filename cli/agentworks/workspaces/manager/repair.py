"""Workspace repair (live-state convergence) and its supporting helpers.

``_rehome_partial_state_hint`` lives here (rather than in ``rehome.py``)
purely to keep both files comfortably under the line-count budget; it is
used by ``rehome._rehome_vm``, which imports it from this module.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks import output
from agentworks.errors import AgentworksError, NotFoundError, StateError, UserAbort
from agentworks.execution.errors import CommandFailed
from agentworks.execution.requests import CAPTURE_LIMIT_BYTES, CaptureOutput, Command
from agentworks.execution.results import Completed
from agentworks.recheck import (
    layer_inputs,
    require_layers_unchanged,
    require_unchanged,
    require_vm_unchanged,
    workspace_fields,
)
from agentworks.vms.initializer.steps import describe_failure, status
from agentworks.vms.manager import gated_vm_boundary
from agentworks.workspaces.acls import ACL_DEADLINE, repair_workspace_acl_commands
from agentworks.workspaces.guest import (
    FIND_DEADLINE,
    REQUEST_FAILURES,
    RESOLVES_TO_ROOT_STATUS,
    ensure_group,
    open_parent_traversal,
    remove_group_member,
    repair_tree_command,
    stored_workspace_path,
)
from agentworks.workspaces.manager._common import _workspace_scope

if TYPE_CHECKING:
    from agentworks.config import Config
    from agentworks.db import Database, WorkspaceRow
    from agentworks.execution.access import VMAccess
    from agentworks.execution.results import Result
    from agentworks.resources.registry import Registry
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.vms.initializer.steps import InitLog

DPKG_LOCK_TIMEOUT = 120
"""Seconds the ``acl`` install waits for the dpkg lock: another repair or an unattended upgrade may hold it."""

INSTALL_DEADLINE = DPKG_LOCK_TIMEOUT + 60
"""Seconds the ``acl`` package install may take, its wait for the dpkg lock included."""

TREE_OUTPUT = CaptureOutput(64 * CAPTURE_LIMIT_BYTES)
"""What a step keeps of a recursive command's output: a line per entry, so a large tree's can pass 1 MiB.

Output beyond it is an unknown outcome, which the step reports as it reports
a failed request.
"""


def _text(result: Result) -> str:
    return result.stdout.decode("utf-8", errors="replace")


def repair_workspace(
    db: Database,
    config: Config,
    name: str,
    *,
    interaction: TtyInteractionPolicy,
) -> None:
    """Repair a workspace by converging its live VM state to the DB.

    Idempotent and forward-only. Every step is detection-based: it
    reports `Fixed:` only when it actually changed live state and `OK:`
    when state was already correct, so the closing `Repaired N issue(s)`
    / `No issues found` is truthful. Steps split into two shapes by HOW
    they detect a change:

    - **Probe-first** (group existence, admin membership, agent group
      membership against the grant table): read live state, then apply a
      fix only when it diverges.
    - **Apply-and-observe** (directory ownership, permissions, SGID,
      ACLs, parent-directory traversal): re-run their canonical
      commands every time (the underlying chown/chmod/setfacl are no-ops
      on already-correct state) but observe whether anything actually
      changed. chown/chmod carry `-c`, coreutils' own changed/unchanged
      signal (a line per entry they alter, silence otherwise); setfacl
      has no such signal, so its step snapshots the tree's ACLs before
      and after and compares. A real change reports `Fixed:`, an
      unchanged run `OK:`. The ACL step applies the same spec as
      `workspace create`, so a freshly created workspace is already converged
      and its first repair reports `OK: ACLs`.

    The workspace's declared files converge here too, right after the
    admin joins the group they are written in. They are prepared before the
    gate from the stored template binding and overlay, by strict selection,
    and their record is written after each change. A binding that does not
    resolve leaves every file and its record as they are. Any
    other files failure, in preparing or applying them, is reported, the
    later steps still run, and repair then raises it.

    The workspace's ``env`` is applied from the same binding, by recording
    it. A binding that does not resolve declares nothing repair can apply, so
    its ``env`` and files stay as they were last applied, with a warning
    naming the template to declare.

    Git identity (the template's `git_user_name` / `git_user_email`)
    converges here too, detection-based: an identity added or changed on
    the template after create is stamped into the checkout's repo-local
    config, and an already-correct value reports `OK:`.

    This is the workspace analog of the `vm reinit` / `agent reinit`
    convergence (the declared state in the DB is the source of truth, and
    live state is converged to match), but it is honestly named `repair`
    because that is what it does: reconcile a workspace's on-VM
    infrastructure (group, ownership, permissions, ACLs, parent traversal,
    agent access, git identity) with what the DB declares.

    Orchestrated (``vms.manager.gated_vm_boundary``, WORKSPACE scope):
    the graph is the live VM alone (the workspace has no capability
    instances and nothing realization-shaped; convergence mutates
    through the admin's access), the activation gate replaces this
    command's ``keep_active``, opening BEFORE the preflight sweep with
    its just-in-time values seeding the boundary resolver, and the
    whole SSH convergence body runs inside the held-active span. The
    not-found checks stay pre-boundary: a refusal costs zero prompts,
    zero resolves, and zero gate events. The lock set, the workspace
    exclusive, is probed before the gate and taken after it and its
    secrets; the workspace row is read again under it. Every grant or
    revoke on the workspace holds it shared, so the memberships repair
    reconciles cannot change meanwhile.
    """
    from agentworks.agents.manager import AGENT_PREFIX
    from agentworks.bootstrap import load_request_registry
    from agentworks.env.applied import planned_table
    from agentworks.env.record import EnvRecord, write_env
    from agentworks.vms.manager import operation_log
    from agentworks.workspaces.backends.vm import admin_access

    # build_registry runs first so framework miss-policies fire before
    # any DB / VM business logic.
    registry = load_request_registry(config, live_database=db)

    ws = db.get_workspace(name)
    if ws is None:
        raise NotFoundError(
            f"workspace '{name}' not found",
            entity_kind="workspace",
            entity_name=name,
        )

    vm = db.get_vm(ws.vm_name)
    if vm is None:
        raise NotFoundError(
            f"VM '{ws.vm_name}' not found",
            entity_kind="vm",
            entity_name=ws.vm_name,
        )
    ws_path = stored_workspace_path(ws.workspace_path)

    from agentworks.native_locks import probe_locks
    from agentworks.workspaces.files_step import (
        HeldPreparation,
        UnresolvedBinding,
        prepare_repair_files,
        repair_workspace_files,
        resolve_repair_binding,
    )
    from agentworks.workspaces.locks import workspace_repair_request

    request = workspace_repair_request(ws)
    probe_locks(db.path, request)
    # The layers the env and files are prepared from, compared again under the lock.
    with db.snapshot():
        layers = layer_inputs(db, vm, ws)
        binding = resolve_repair_binding(db, registry, ws)
    declared_files = prepare_repair_files(binding)
    with (
        gated_vm_boundary(
            db,
            config,
            registry,
            vm,
            scope=_workspace_scope(db, vm, name),
            interaction=interaction,
        ) as (vm_node, _resolver, _ctx),
        vm_node.locked(request),
        operation_log(vm.name, "workspace-repair") as log,
    ):
        # The body runs on the row the gate admitted, the one compared here.
        vm = vm_node.row
        require_vm_unchanged(db, vm)
        require_unchanged("workspace", name, workspace_fields(ws), workspace_fields(db.get_workspace(name)))
        require_layers_unchanged(db, "workspace", name, layers, vm_name=vm.name, workspace_name=name)
        admin = admin_access(vm, config, log)
        ws_group = ws.linux_group
        fixes = 0
        # Count tree steps whose requests failed or whose outcome could not be
        # verified, so the summary reflects the missing checks.
        indeterminate = 0

        output.info(f"Repairing workspace '{name}' on VM '{vm.name}'...")

        if isinstance(binding, UnresolvedBinding):
            output.warn(
                f"No env or files were applied to workspace '{name}': its template '{binding.template}' is not "
                f"declared. Declare a workspace template named '{binding.template}' that holds the files to keep, "
                "or an empty one if there are none, then repair the workspace again."
            )
        elif not isinstance(binding, HeldPreparation):
            record = EnvRecord({"workspace": planned_table(binding).entries})
            write_env(db, "workspace", name, record, operation="workspace-repair")

        # 0. Ensure acl package is installed (needed for setfacl)
        try:
            if status(admin, Command(("which", "setfacl"), elevated=True)) != 0:
                admin.run(
                    Command(
                        ("apt-get", "-o", f"DPkg::Lock::Timeout={DPKG_LOCK_TIMEOUT}", "install", "-y", "-qq", "acl"),
                        elevated=True,
                        deadline=INSTALL_DEADLINE,
                        env={"DEBIAN_FRONTEND": "noninteractive"},
                    ),
                    check=True,
                )
                output.detail("Fixed: installed acl package")
                fixes += 1
            else:
                output.detail("OK: acl package")
        except REQUEST_FAILURES as e:
            output.warn(f"acl package check failed: {describe_failure(e, log.sanitize)}")

        # 1. Ensure the workspace group recorded in the DB exists on the VM.
        try:
            if status(admin, Command(("getent", "group", ws_group), elevated=True)) != 0:
                admin.run(ensure_group(ws_group), check=True)
                output.detail(f"Fixed: created group {ws_group}")
                fixes += 1
            else:
                output.detail(f"OK: group {ws_group} exists")
        except REQUEST_FAILURES as e:
            output.warn(f"group check failed: {describe_failure(e, log.sanitize)}")

        # 2. Ensure admin is in the group
        try:
            in_group = admin.run(Command(("id", "-nG", vm.admin_username), elevated=True))
            if in_group.require_completed(vm.name) == 0 and ws_group not in _text(in_group).split():
                admin.run(Command(("usermod", "-aG", ws_group, vm.admin_username), elevated=True), check=True)
                output.detail(f"Fixed: added admin '{vm.admin_username}' to {ws_group}")
                fixes += 1
            else:
                output.detail(f"OK: admin in {ws_group}")
        except REQUEST_FAILURES as e:
            output.warn(f"admin group check failed: {describe_failure(e, log.sanitize)}")

        # 2b. Apply the declared files, now that the admin can write in the
        # group they are written in. A failure is raised once every later step has run.
        files_failure: AgentworksError | None = None
        try:
            applied = repair_workspace_files(
                db,
                admin.files(),
                ws,
                admin_username=vm.admin_username,
                prepared=declared_files,
                operation="workspace-repair",
            )
            if applied.changed:
                output.detail("Fixed: declared files")
                fixes += 1
            elif applied.entries:
                output.detail("OK: declared files")
        except UserAbort:
            raise
        except AgentworksError as e:
            output.warn("declared files failed; the failure is raised once the remaining steps have run")
            files_failure = e

        # 3. Fix directory ownership, permissions, and SGID (recursive chgrp
        # so ACLs apply correctly). The -c (changes) flag makes chown/chmod
        # print a line per entry they actually alter and stay silent
        # otherwise, so a non-empty result across the three commands means
        # we genuinely converged something (Fixed) rather than re-applied a
        # no-op (OK). Note 2770 already carries the SGID bit on the top
        # directory; the recursive g+s below re-applies it to subdirectories.
        # On a badly-damaged large tree this stdout can be sizable (one line
        # per altered entry), but detection only needs its truthiness, so we
        # never parse it, just test whether anything was printed.
        try:
            owner = admin.run(
                repair_tree_command(
                    ws_path,
                    Command(
                        ("chown", "-R", "-c", f"{vm.admin_username}:{ws_group}", "."),
                        elevated=True,
                        deadline=FIND_DEADLINE,
                    ),
                ),
                stdout=TREE_OUTPUT,
                check=True,
            )
            mode = admin.run(
                repair_tree_command(ws_path, Command(("chmod", "-c", "2770", "."), elevated=True)), check=True
            )
            # Set SGID on all subdirectories so new files inherit the workspace group.
            # This is critical for atomic-write tools (including Claude Code) that
            # create a temp file and rename it over the original.
            sgid = admin.run(
                repair_tree_command(
                    ws_path,
                    Command(
                        ("find", ".", "-type", "d", "-exec", "chmod", "-c", "g+s", "{}", "+"),
                        elevated=True,
                        deadline=FIND_DEADLINE,
                    ),
                ),
                stdout=TREE_OUTPUT,
                check=True,
            )
            if any(_text(result).strip() for result in (owner, mode, sgid)):
                output.detail("Fixed: directory ownership and permissions")
                fixes += 1
            else:
                output.detail("OK: directory ownership and permissions")
        except REQUEST_FAILURES as e:
            _refuse_root(e, ws_path, name)
            indeterminate += 1
            output.warn(f"permission fix failed: {describe_failure(e, log.sanitize)}")

        # 4. Fix ACLs
        # Repair uses the same ACL spec as create, so a freshly created
        # workspace is already converged and its first repair reports OK.
        # setfacl has no changed/unchanged signal, so snapshot the tree's ACLs
        # before and after and compare. A naive whole-output compare would be
        # fooled by ordinary churn: a file created, renamed, or deleted by an
        # active session between the two snapshots (exactly the atomic-write
        # temp-file renames step 3 calls out) would shift the output and read
        # as a spurious fix. So we compare per-path ACL entries only for paths
        # present in BOTH snapshots (`_acls_changed`): added/removed paths are
        # ignored as churn, while a real ACL change on a persisting path is
        # still detected. Comparing actual before/after state, rather than
        # reconstructing the desired ACL, keeps this correct as the applied
        # spec evolves. A snapshot's own failure must not mask a failing
        # setfacl's error; but if a snapshot did not complete with status 0
        # we have no change data, so we report the check as indeterminate
        # rather than claiming a confirmed OK.
        try:
            before = _acl_snapshot(admin, ws_path)
            for command in repair_workspace_acl_commands(ws_path):
                admin.run(command, check=True)
            after = _acl_snapshot(admin, ws_path)
            if before is None or after is None:
                # Convergence still ran (the ACL passes above), but the
                # before/after probe did not, so we cannot tell OK from Fixed.
                # Warn rather than report a no-op we did not verify, and mark
                # the step indeterminate so the closing line stays honest.
                output.warn("ACLs applied, but the before/after check could not run (state indeterminate)")
                indeterminate += 1
            elif _acls_changed(before, after):
                output.detail("Fixed: ACLs")
                fixes += 1
            else:
                output.detail("OK: ACLs")
        except REQUEST_FAILURES as e:
            _refuse_root(e, ws_path, name)
            indeterminate += 1
            output.warn(f"ACL fix failed: {describe_failure(e, log.sanitize)}")

        # 5. Fix parent directory traversal. The walk seeds from the PARENT of
        # the workspace, never the workspace dir itself: the workspace's own
        # mode is step 3's business (canonical 2770, which deliberately
        # carries no world bits), and an `a+x` on it would flip 2770 to 2771
        # and fight step 3, so a pristine workspace would report Fixed on
        # every run and never reach "No issues found". Each ancestor's chmod
        # carries -c, so the loop's output is non-empty exactly when we opened
        # traversal that was missing (Fixed) and empty when every ancestor was
        # already a+x (OK).
        try:
            traversal = admin.run(open_parent_traversal(ws_path), check=True)
            if _text(traversal).strip():
                output.detail("Fixed: parent traversal")
                fixes += 1
            else:
                output.detail("OK: parent traversal")
        except REQUEST_FAILURES as e:
            output.warn(f"parent traversal fix failed: {describe_failure(e, log.sanitize)}")

        # 5b. Converge the checkout's git identity. Repo-local config is
        # actor-agnostic and idempotent, so identity joins the repair
        # convergence set: an identity added or changed on the template
        # after create lands here (detection-based, so an unchanged value
        # reports OK). Only meaningful when the workspace is a git repo; a
        # declared identity on a repo-less workspace is a no-op.
        fixes += _repair_git_identity(db, admin, registry, ws, log)

        # 6. Reconcile agent group membership
        # Get agents that SHOULD be in the group (have any grant)
        granted_agents = set()
        all_agents = db.list_agents(vm_name=vm.name)
        for agent in all_agents:
            if db.has_any_grant(agent.name, name):
                granted_agents.add(agent.linux_user)

        # Get agents that ARE in the group. The agt- prefix check covers both
        # current agents and legacy ones (whose names start with agt--).
        try:
            group_info = admin.run(Command(("getent", "group", ws_group), elevated=True))
            group_line = _text(group_info)
            current_members: set[str] = set()
            if group_info.require_completed(vm.name) == 0 and ":" in group_line:
                members_str = group_line.strip().split(":")[-1]
                if members_str:
                    current_members = {m for m in members_str.split(",") if m.startswith(AGENT_PREFIX)}

            # Add missing agents
            to_add = granted_agents - current_members
            for user in sorted(to_add):
                admin.run(Command(("usermod", "-aG", ws_group, user), elevated=True), check=True)
                output.detail(f"Fixed: added {user} to {ws_group}")
                fixes += 1

            # Remove agents that shouldn't be there
            to_remove = current_members - granted_agents
            for user in sorted(to_remove):
                remove_group_member(admin, user, ws_group)
                output.detail(f"Fixed: removed {user} from {ws_group}")
                fixes += 1

            if not to_add and not to_remove:
                output.detail(f"OK: agent group membership ({len(current_members)} agent(s))")
        except REQUEST_FAILURES as e:
            output.warn(f"agent membership check failed: {describe_failure(e, log.sanitize)}")

        # A step whose verification was indeterminate qualifies the closing
        # line either way: it must not read as a clean bill of health.
        qualifier = f" ({indeterminate} step(s) could not be verified)" if indeterminate else ""
        if fixes > 0:
            output.result(f"\nRepaired {fixes} issue(s){qualifier}")
        elif files_failure is None:
            output.result(f"\nNo issues found{qualifier}")
        if files_failure is not None:
            raise files_failure


def _refuse_root(error: Exception, path: str, name: str) -> None:
    if isinstance(error, CommandFailed) and error.status == RESOLVES_TO_ROOT_STATUS:
        raise StateError(
            f"workspace path {path!r} of workspace '{name}' resolves to '/' on VM '{error.vm_name}'",
            entity_kind="workspace",
            entity_name=name,
            hint="Check that the stored path on the VM names the workspace's own directory below '/'.",
        ) from error


def _acl_snapshot(access: VMAccess, path: str) -> str | None:
    """Read ACLs from the checked directory, or return ``None`` for an inconclusive snapshot."""
    request = repair_tree_command(path, Command(("getfacl", "-R", "-n", "."), elevated=True, deadline=ACL_DEADLINE))
    result = access.run(request, stdout=TREE_OUTPUT)
    if result.completion == Completed(RESOLVES_TO_ROOT_STATUS):
        raise CommandFailed(access.vm_name, RESOLVES_TO_ROOT_STATUS, result, streams_logged=request.log_streams)
    return _text(result) if result.completion == Completed(0) else None


def _parse_getfacl(text: str) -> dict[str, frozenset[str]]:
    """Parse ``getfacl -R -n`` output into ``{path: acl-entry-set}``.

    Each record starts with a ``# file: <path>`` line followed by that
    path's ACL entries (``user::rwx``, ``group::rwx``, ``mask::rwx``,
    ``default:...``). Comment lines (``# owner:``, ``# group:``,
    ``# flags:``) are not ACL entries and are dropped, so ownership churn
    never registers as an ACL change. Entries go into a set so the compare
    is order-independent (getfacl's traversal order between two adjacent
    snapshots is stable, but the set makes the compare robust regardless).
    """
    blocks: dict[str, frozenset[str]] = {}
    path: str | None = None
    entries: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("# file:"):
            if path is not None:  # flush the record we just finished
                blocks[path] = frozenset(entries)
            path = line[len("# file:") :].strip()
            entries = set()
        elif line and not line.startswith("#") and path is not None:
            entries.add(line)
    if path is not None:
        blocks[path] = frozenset(entries)
    return blocks


def _acls_changed(before: str, after: str) -> bool:
    """True when any path present in BOTH getfacl snapshots has different
    ACL entries.

    Paths that appear in only one snapshot are ignored: files created,
    renamed, or deleted by an active session between the two ``getfacl``
    runs are ordinary churn, not an ACL repair. A path that persists across
    both snapshots with genuinely re-ACLed entries is still detected.
    """
    b = _parse_getfacl(before)
    a = _parse_getfacl(after)
    return any(b[path] != a[path] for path in b.keys() & a.keys())


def _repair_git_identity(
    db: Database,
    admin: VMAccess,
    registry: Registry,
    ws: WorkspaceRow,
    log: InitLog,
) -> int:
    """Converge the checkout's repo-local git identity to its template.

    Mirrors the create-time stamp in
    ``workspaces.backends.vm.create_vm_workspace``: the identity lives in
    the checkout's own ``.git/config`` (actor-agnostic), so re-applying it
    is idempotent. Detection-based, so an already-correct value reports
    ``OK`` and only a real change counts as a fix.

    Three no-op cases: the template (or its resolution) is gone, the
    template declares no identity, or the on-disk workspace path is not a
    git checkout (probed with ``git rev-parse``). Note the last check is on
    the checkout, not the template's ``repo`` field: a workspace whose repo
    was later dropped from the template keeps its existing checkout, so its
    identity still converges.

    Returns the number of identity fields it actually changed.
    """
    from agentworks.errors import ConfigError, NotFoundError
    from agentworks.workspaces.templates import resolve_live_template

    try:
        tmpl = resolve_live_template(db, registry, ws.name, ws.template)
    except (ValueError, ConfigError, NotFoundError):
        # The workspace's template cannot be resolved: it is gone from config,
        # or it is a synthetic marker (a copied workspace records
        # ``template="copied"``, which is not a real template). Either way there
        # is nothing to converge git identity toward, so this is a quiet no-op.
        # Ownership/permission/ACL convergence above does not need the template.
        return 0

    declared = [
        (key, value)
        for key, value in (
            ("user.name", tmpl.git_user_name),
            ("user.email", tmpl.git_user_email),
        )
        if value
    ]
    if not declared:
        return 0

    def git(*args: str) -> Command:
        return Command(("git", "-C", ws.workspace_path, *args))

    try:
        is_repo = admin.run(git("rev-parse", "--git-dir"))
        if is_repo.require_completed(admin.vm_name) != 0:
            # "not a git repository" is the expected, quiet no-op (a
            # workspace created without a repo). Any other probe failure
            # (git missing, a broken checkout, permissions) is a real
            # problem the operator should see, not a silent OK.
            stderr = is_repo.stderr.decode("utf-8", errors="replace").strip()
            if "not a git repository" in stderr.lower():
                output.detail("OK: git identity (workspace has no repo)")
            else:
                output.warn(
                    f"git identity skipped: could not probe {ws.workspace_path} "
                    f"as a git repo ({log.sanitize(stderr) or 'unknown error'})"
                )
            return 0

        fixed = 0
        for key, value in declared:
            current = admin.run(git("config", "--local", "--get", key))
            if current.require_completed(admin.vm_name) == 0 and _text(current).strip() == value:
                output.detail(f"OK: git {key}")
                continue
            admin.run(git("config", "--local", key, value), check=True)
            output.detail(f"Fixed: git {key}")
            fixed += 1
        return fixed
    except REQUEST_FAILURES as e:
        output.warn(f"git identity check failed: {describe_failure(e, log.sanitize)}")
        return 0


def _rehome_partial_state_hint(db: Database, ws_name: str, old_path: str, new_path: str) -> str:
    """Describe the actual DB state after a rehome failure / cancellation.

    Call only after the target reservation is confirmed.

    The rehome flow copies files to the new path, then updates the DB. KI or
    an exception can land before OR after the DB update, so we read the row
    back to give the user an accurate picture rather than asserting one way.

    This is called from the KeyboardInterrupt / exception handler, so any
    DB error here would mask the original error. Catch broadly and fall
    back to a generic hint.
    """
    try:
        ws = db.get_workspace(ws_name)
    except Exception as e:
        return f"DB state could not be read ({e}); manual inspection needed."
    if ws is None:
        return "Workspace row is missing from the DB; manual inspection is needed."
    if ws.workspace_path == new_path:
        return (
            f"DB now points to {new_path}, but the on-VM move may be incomplete. "
            f"Use 'workspace describe {ws_name}' and verify the directory."
        )
    if ws.workspace_path != old_path:
        return f"DB now points to {ws.workspace_path}; inspect the rehome state manually."
    return (
        f"DB still points to {old_path}. Target {new_path} was created by this rehome; "
        "confirm copying has stopped before removing it and retrying."
    )
