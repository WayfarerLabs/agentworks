# Idempotency

Agentworks init, reinit, and repair operations are safe to re-run where listed below. This document
states the guarantees and limitations for `vm reinit`, `agent reinit`, and `workspace repair`.

## Install commands

An install-command is one logical shell invocation written as a single-line YAML scalar, either
plain or quoted. Prefer the template's `apt`, `apt_packages`, `snap`, or `mise_packages` fields,
then a maintained package-manager or vendor entry point. Embedded scripts, block scalars,
here-documents, multi-step installers, state machines, signature pipelines, and cleanup routines do
not belong in an install-command manifest.

Init and reinit may both reach the resource. Its invocation must be repeat-safe itself or declare
`test_exec`, `test_file`, or `test_dir` completion checks that reliably skip it after success. When
at least one check is declared, Agentworks skips the command only when every declared check passes.
With no checks, the command always runs.

## Re-pointing the bound template

One named `agent reinit` accepts `--update-template <name>` and `--spec`, including an explicit
one-target `--jobs 1` batch. Multi-name and `--all` requests refuse those declaration modifiers. The
DB declares the desired state and reinit converges live state to it, so re-pointing is a two-part
operation: the flag changes _which_ template the agent is bound to (validated against the resource
registry, then persisted to the DB), and the existing reinit run then applies it exactly as it
applies any template change. Plain reinit already re-reads the current content of the stored
template each run; the flag only changes the binding.

An undeclared template name is rejected up front, before any prompt or on-VM work, and leaves the
stored binding untouched.

The re-point is persisted before the on-VM convergence, so it is deliberately non-atomic: if setup
fails partway through, the agent stays bound to the new template and a plain `agent reinit <name>`
(no flag) re-converges toward it.

The same boundary accepts an inline `--spec` as the final instance-specific layer. Omitting the
option retains the prior layer, supplying a JSON object replaces it, and `--spec '{}'` or
`--spec ''` clears it. The empty-value shorthand is specific to `agent reinit`; create commands
still require a JSON object.

When `--update-template` and `--spec` are supplied together, Agentworks validates and stores the new
template binding and instance layer as one desired-state change before convergence. A later plain
reinit reads both stored inputs again.

Source capture can fail after those desired inputs have been saved, even before guest mutation.
Inspect the recorded template and instance spec, then correct the source or explicitly restore the
intended binding/layer before retrying. The stored declaration remains the desired state for retry.

## VM reinit

`vm reinit` re-runs initialization using the current config. Many core installation steps collect
warnings and can finish with a `partial` status. Required system-package installation is fatal on
failure. A valid VM/admin harness facet's domain or transport failure preserves confirmed progress,
records its reason, and lets independent setup and the terminal authorized-key write finish. The VM
is recorded as partial before the command reports collected failures and exits unsuccessfully.
Cancellation, shared persistence failures, invalid activation preflight and unexpected internal
errors still abort. An integration failure does not report complete setup.

If the VM was created with `--spec` or `--admin-spec`, reinit consumes both stored final layers
after their selected VM and admin templates. `vm reinit --admin-template <name>` re-points the admin
user and `--admin-spec` replaces the admin layer (`'{}'` or `''` clears it), with the same
validation, retry behavior and tolerance of a stored layer that needs replacing as
`agent reinit --update-template` and `--spec` above. Both are stored only once the VM contract's
checks have passed, just before initialization. The VM layer cannot change after create.

Reinit never writes Agentworks' own files in a home through a symbolic link: the profile and rc
fragments, the rc files' source lines, the mise config and lockfile, and `~/.ssh` and its
`authorized_keys`. A linked rc file (`~/.profile`, `~/.bashrc`, `~/.zprofile`, `~/.zshrc`) whose
target already sources the Agentworks fragment is accepted as it is; one whose target does not is
left alone with a warning naming the line to add, and every reinit stays partial until the line is
there. Git checkouts of dotfiles, and what your install commands and dotfiles installer do, follow
links as before. The same holds for agent reinit.

### Fully idempotent

| Step                          | Notes                                                                                                                                                                                                                                                                                                                                          |
| ----------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Apt sources                   | Key downloaded if missing; source list rewritten, and apt refreshed, only on a change                                                                                                                                                                                                                                                          |
| Env                           | The VM's and the admin's, recorded once the base checks pass and before initialization; see [Env](#env)                                                                                                                                                                                                                                        |
| Declared files                | VM files, then admin files, before the rest of setup; see [Declared files](#declared-files)                                                                                                                                                                                                                                                    |
| Declared files after packages | VM files checked again once apt has installed packages, rewriting a declared file a package replaced; a `.dpkg-old` copy beside a declared secret file draws a warning and is left in place                                                                                                                                                    |
| SSH host key preserve         | cloud-init drop-in written so host keys survive stop/start                                                                                                                                                                                                                                                                                     |
| Shell                         | Overwritten from config                                                                                                                                                                                                                                                                                                                        |
| Shell source lines            | Appended to an rc file only when it does not already source the fragment; a linked rc file is never written through                                                                                                                                                                                                                            |
| SSH authorized keys           | Overwritten from config                                                                                                                                                                                                                                                                                                                        |
| Git credentials               | Complete desired list rebuilt; empty removes Agentworks-owned credential/routing state                                                                                                                                                                                                                                                         |
| Dotfiles (git source)         | Cloned if absent; then the `ref` (the remote's default branch without one) is fetched and checked out, so a changed or dropped `ref` takes effect. A failed sync skips the install                                                                                                                                                             |
| Mise packages                 | Installed if missing, pruned if removed (when `mise_prune_on_reinit = true`)                                                                                                                                                                                                                                                                   |
| Mise activation               | Overwritten from config (disabled comment written when off)                                                                                                                                                                                                                                                                                    |
| PATH additions                | Overwritten from config                                                                                                                                                                                                                                                                                                                        |
| VM hardening                  | Sysctl baseline rewritten, and loaded, only when content differs; a failed load puts the prior baseline back. The `/proc` line in `/etc/fstab` is edited only when it has no `hidepid`, or `hidepid=0` (`off`); any other value is left as it is                                                                                               |
| Tailscale DNS                 | Startup-ordering drop-in rewritten, and systemd reloaded, only when content differs; a failed reload puts the prior drop-in back                                                                                                                                                                                                               |
| sshd AcceptEnv                | Removed: `/etc/ssh/sshd_config.d/50-agentworks-accept-env.conf`, when present, is moved to `/etc/ssh/agentworks-accept-env.reload-pending`, which sshd does not read, and sshd is reloaded. While that file exists every reinit retries the reload, and it is removed once a reload succeeds; a no-op, with no reload, when neither is present |
| Retired sudoers fragments     | Removed: one `rm -f` of the retired `env_keep` and console `setenv` sudoers fragments, a no-op when they are absent                                                                                                                                                                                                                            |
| Admin sudo grant              | Existing grant validated with `visudo -cf`, then mode repaired to 0440 in place                                                                                                                                                                                                                                                                |
| Agent tmux sockets            | The socket root reset to `root:root` `0711` and each agent's directory to the agent's own `0700` when either differs; stale sockets removed; the retired `tmux-agent-access` group deleted once every directory is reset                                                                                                                       |

If the admin grant is missing, is not a regular file, or fails validation, reinit warns and leaves
it unchanged. Its contents and any symlink to a regular grant are preserved.

### Additive only

These add things on reinit but do not remove them when removed from config:

| Step                    | Notes                                                                                                                                          |
| ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| Apt packages            | Never removed. Transitive deps not cleaned up. Too risky for reinit.                                                                           |
| Snap packages           | Never removed.                                                                                                                                 |
| npm packages            | Reconciled to the requested version or range; removed declarations leave existing packages installed.                                          |
| System install commands | Not uninstalled when removed from config. Commands must be repeat-safe intrinsically or use reliable completion checks to skip completed work. |
| User install commands   | Same as system install commands.                                                                                                               |
| Mise packages           | When `mise_prune_on_reinit = false`, stale tool versions are not removed.                                                                      |
| `azure` feature         | Updates the Azure CLI it installed at each reinit. Removing the activation stops that and leaves the CLI and its apt source.                   |

### Other

| Step                    | Notes                                                                                                                                                                                                                                                                                            |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Dotfiles (local source) | Replaced whole through a temporary sibling, not merged; the previous tree comes back if the upload fails. Side effects from previous installs may linger. A destination at a tool's own directory, such as `~/.claude` or `~/.codex`, is replaced whole on every reinit, runtime state included. |

## Agent reinit

For a shared declaration change, `agw agent reinit build review --jobs 2 --yes` selects several
agents in operand order. `--all` selects inventory alphabetically and supports CSV VM,
recorded-template, and inherited-template filters. A nonempty batch confirms its fixed set once;
`--yes` approves it without a prompt. One named agent without `--jobs` retains ordinary behavior.
`--jobs 1` explicitly uses the serial batch contract. See the
[agent command reference](../../cli/command-reference.md#agents) for exact filter and modifier
rules.

Common selection, preparation, credential, activation, and SSH-config failures abort target
dispatch. Accepted declarations and completed activation remain recorded. Once dispatch begins,
every selected branch is attempted regardless of peer failures; native conflicts are serialized, and
independent target work can overlap within the job bound. Each target keeps its own operation log
and reports setup success or failure independently. Successful siblings are not rolled back when
another target fails. Ctrl-C stops new dispatch, requests active cancellation, and drains submitted
work; completed checkpoints and uncertain guest effects retain their existing retry semantics rather
than becoming an atomic transaction.

`agent reinit` re-runs the full agent setup using the stored template. The user step converges
rather than blindly creating: an existing user is left in place (with its shell corrected if the
template changed), and a missing user is created. If its home remains, reinit reuses the home's
numeric UID and GID through exclusive native account and group creation. An occupied UID, GID, or
agent group name stops recovery without changing retained ownership. A UID collision can leave the
newly created group behind. Failed or uncertain creation can leave both the account and group;
inspect both on the VM and resolve the collision before retrying. Reinit never falls back to another
UID/GID or recursively changes retained ownership. Named and numeric identity lookups must agree
before the recreated account receives home permissions or SSH setup.

Native account/group writers in agent create/reinit, workspace create/repair, and explicit workspace
grants lock what they change locally, keyed by the state database path and VM name: the account, the
workspace, or the account's membership in the workspace's group. Two writers of the same account,
workspace or membership refuse each other with retry guidance; writers of different ones on one VM
run together, relying on the guest's own account-file locking for the shared account and group
files. This coordinates cooperating commands using that database; guest administrators and commands
from another control-plane database remain outside these locks. Identity lookups do not establish
global NSS uniqueness.

The user step is detection-based and reports the true outcome (it is verifying, not blindly
creating): it probes the agent user with `getent passwd` first, then reports `Created agent user`
when the user was absent, `Agent user '<name>' already exists` when it converged as a no-op, or
`Fixed agent user '<name>': shell <old> -> <new>` when an existing user's login shell diverged from
the template. Because the report is driven by detected state rather than by the calling command, a
truly-gone agent user recreated on reinit is honestly reported as created, not silently
"reinitialized" into existence.

After the user step, reinit reconciles the agent's workspace group memberships against its recorded
grants. This matters when the user was recreated: a fresh Linux user lands with no group
memberships, while the DB grant rows survive the reinit untouched, so without this pass the agent
would hold grants in the database but no actual on-VM workspace access. The reconcile is idempotent
(each group add is a no-op when membership already holds), so it runs on every reinit, and it
touches on-VM state only: the grant rows are left as they are. A grant row pointing at a
since-deleted workspace is skipped with a warning rather than failing the repair. On success reinit
reports how many grants it reconciled, so an operator recovering a gone user gets confirmation the
access was restored.

### Fully idempotent

| Step                       | Notes                                                                                                                                                                              |
| -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| User creation              | Detection-based: created if absent, shell corrected if diverged, else no-op                                                                                                        |
| Workspace group            | Skipped if exists                                                                                                                                                                  |
| Workspace grant membership | Reconciled from the agent's recorded grants: idempotent group add per granted workspace, no-op if already a member. Repairs a recreated user whose memberships were lost           |
| Env                        | The agent's, recorded before its account's setup; see [Env](#env)                                                                                                                  |
| Declared files             | The agent's files, once its home exists and before the rest of its own setup; see [Declared files](#declared-files)                                                                |
| Shell rc (prompt)          | Overwritten from template                                                                                                                                                          |
| Git credentials            | Complete desired list rebuilt; empty removes Agentworks-owned credential/routing state                                                                                             |
| Dotfiles (git source)      | Cloned if absent; then the `ref` (the remote's default branch without one) is fetched and checked out, so a changed or dropped `ref` takes effect. A failed sync skips the install |
| Mise packages              | Installed if missing, pruned if removed (when `mise_prune_on_reinit = true`)                                                                                                       |
| Mise activation            | Overwritten from template                                                                                                                                                          |
| PATH additions             | Overwritten from template                                                                                                                                                          |
| Shell source lines         | Appended to an rc file only when it does not already source the fragment; a linked rc file is never written through                                                                |

### Additive only

| Step                  | Notes                                                                         |
| --------------------- | ----------------------------------------------------------------------------- |
| User install commands | Not uninstalled when removed from template.                                   |
| npm packages          | Reconciled on reinit; removed declarations leave existing packages installed. |
| Mise packages         | When `mise_prune_on_reinit = false`, stale tool versions are not removed.     |

### Other

| Step                    | Notes                                                                                                                                                                                                                                                                                            |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Dotfiles (local source) | Replaced whole through a temporary sibling, not merged; the previous tree comes back if the upload fails. Side effects from previous installs may linger. A destination at a tool's own directory, such as `~/.claude` or `~/.codex`, is replaced whole on every reinit, runtime state included. |

## Env

A scope's `env` is applied with the rest of the scope. Applying it records what the scope declares,
each plaintext value as written and each secret by name, and writes nothing to the VM. Shells,
sessions and harness setup use that record.
[When an `env` change takes effect](../../cli/README.md#when-an-env-change-takes-effect) lists the
commands that apply each scope and how to see what is waiting.

- Re-applying unchanged declarations changes nothing.
- A reinit or repair writes the record before the scope's other setup runs, so it stands even if
  that setup then fails. A create that is rolled back leaves none.
- A record that cannot be read stops every shell and session that needs it. Applying its scope
  replaces it.
- What the scope's [features](features.md#emitted-environment) emit is not part of this record. It
  is kept with their setup. Each successful run of a feature replaces what that feature emitted. A
  failed run usually keeps it, with the exceptions listed in
  [Emitted environment](features.md#emitted-environment) and
  [Emitted secrets](features.md#emitted-secrets).
- `workspace repair` applies no `env` when the workspace's template is not declared. It keeps what
  was applied before and warns, naming the template to declare.

## Declared files

A scope's `files` are applied during that scope's own setup, before the rest of it: the VM's and the
admin's by `vm create` and `vm reinit`, an agent's by `agent create` and `agent reinit`, and a
workspace's by `workspace create` and `workspace repair`. Applying them makes the VM match the
declarations:

- A declared file that is missing is written, and a recorded one that differs from its declaration
  is rewritten. A secret file takes the value its source holds now, so re-applying its scope is how
  a rotated secret reaches the file.
- A file at a declared path that Agentworks has no record of is adopted when it already holds
  exactly the declared content, and is Agentworks' from then on. Anything else there is refused.
- A recorded file whose entry is no longer declared is removed only while it still holds its
  recorded content (for a secret file, while it is still the file Agentworks wrote or adopted).
  Otherwise it leaves the record with a warning naming it and stays in place. Parent directories are
  never removed.
- Nothing is written or removed through a symbolic link.
- Every file takes the `mode` its entry declares, or its scope's mode without one, and its scope's
  owner, and a parent directory a write creates its scope's directory mode. A changed `mode` is a
  pending change that the scope's next application writes without a warning. The step warns, naming
  the paths, when it changes the mode or owner of an existing file that was not as last applied, or
  writes a file from an executable source that declares no `mode`, and each warning says how to
  declare one. A run that does neither warns of neither.
- The VM's files are checked again once initialization has installed packages, since apt replaces a
  configuration file a package ships with the package's version. A declared file a package replaced
  is rewritten, and dpkg's copy of the previous file, `<path>.dpkg-old`, is left in place; beside a
  declared secret file that copy may hold the secret, so the step warns, naming it.

A refusal names the path and what blocks it, and writes none of that scope's files. It stops create
and reinit, since later setup may rely on the files. `workspace repair` reports a files failure,
including a refusal, a failed request or a failure preparing the template's files, still runs its
remaining steps, and exits non-zero. When a workspace's bound template is not declared, repair
changes none of its files, keeps their record and warns, naming the template to declare. The
template named `default` is always declared, since Agentworks supplies an empty one: repairing a
workspace on it removes the unchanged files an earlier `default` declared. After writing a
workspace's files, the step warns, naming each written path the workspace's clone does not ignore.

Each confirmed change is recorded as it happens, so an interrupted run leaves at most one file the
record does not show; the next run adopts it while it still holds its declared content. Re-applying
unchanged declarations changes nothing. A declaration edit reaches the VM only when its scope is
applied again; until then `vm describe`, `agent describe` or `workspace describe` lists the pending
paths.

## Interrupted writes

Every file Agentworks writes on a VM after provisioning it (initialization's files, declared files,
artifact publication and the tmux config among them), a local dotfiles upload and a fresh git
dotfiles clone are staged beside the destination and renamed into place, so none of these
destinations is left half written. Provisioning writes in place, including the admin account's
bootstrap (its shell rc files and `authorized_keys`) and WSL2's `/etc/wsl.conf` and fstab; the
admin's sudo grant is the exception, staged, validated with `visudo -cf` and renamed into place. A
git file source, such as a `mise.lock`, is fetched into a staging directory under `/var/tmp` and
removed afterwards. A controller, or a provisioning script on the VM, killed without a chance to
clean up can leave any of these behind, and nothing collects them:

| Leftover                                 | Where                                  | What it is                                                                                                         |
| ---------------------------------------- | -------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `.agentworks-tmp-*`                      | beside any file staged this way        | A file write staged before its rename                                                                              |
| `.agentworks-new-*`, `.agentworks-old-*` | beside a local dotfiles destination    | The uploaded tree, possibly partly extracted, and the tree it replaces                                             |
| `.agentworks-clone-*`                    | in a git dotfiles destination's parent | A fresh clone being checked out before its move into place                                                         |
| `/var/tmp/agentworks-source-ref-*`       | on the VM                              | A git file source's repository, fetched to read one file                                                           |
| `/etc/sudoers.d/.agentworks-sudoers.*`   | on the VM                              | The admin's sudo grant staged before its validation and rename; sudo skips a name with a dot, so it grants nothing |

A matching name alone proves neither that Agentworks made an entry nor that no run is still using
it, so remove one only while no Agentworks command is running against that VM. A `.agentworks-old-*`
directory can be the only remaining copy of the destination it replaced, including anything that
existed only on the VM: inspect it, and move it back or copy out what you need, before discarding
it. Agentworks never reads these again, and a later run recreates the destination each was staging,
except the admin's sudo grant, which only provisioning installs. A `.agentworks-tmp-*` file is worth
removing, since it can hold the content of a file later rotated or retired; it stays mode 0600 to
its writer until just before its rename, when it takes its final owner and mode.

## Workspace creation and interruption

Workspace creation reserves its destination exclusively. Repository clones run in private, unique
attempt directories beside that destination; only a confirmed successful clone is published into the
workspace. An old guest clone may survive a controller timeout or cancellation, but its attempt path
is separate from any later workspace using the same name. Recursive workspace ACL repair skips these
private attempt trees.

The attempt path is `<workspace-path>.agentworks-clone-<32-hex-digits>`, with the clone inside its
`checkout` child. For example, a workspace at `/workspaces/project` can leave a sibling named
`/workspaces/project.agentworks-clone-0123456789abcdef0123456789abcdef`. This naming pattern is
reserved for private clone attempts. Cleanup failures report the actual attempt path. Killing the
controller without allowing cleanup can leave an attempt without a warning; inspect the workspace's
parent directory on the VM for this pattern. Agentworks does not automatically collect these
leftovers.

Cleanup of the attempt and the final reservation proceeds independently. Before confirmed clone
publication, cleanup removes only an empty final reservation, including for a workspace without a
repository. Unrelated contents are preserved.

A lost reservation or publication response, or a reservation that gained content, leaves that path
and its group for inspection. An absent database row does not establish that a leftover directory is
empty or safe to remove.

Inspect and preserve valuable contents before manual cleanup or choosing another name. Check for a
surviving Git process using the exact attempt path and stop it before removing that attempt. Do not
recursively delete the final workspace path based on the naming pattern or a failed create alone.

## Workspace repair

`workspace repair` reconciles the on-VM workspace's access mechanics with its database grants, and
its repo-local git identity, its [env](#env) and its [declared files](#declared-files) with the
current template. Beyond those it is not template convergence: it runs no harness setup (see
[Harness setup reconciliation](#harness-setup-reconciliation)). It does not establish complete
lifecycle evidence and never re-clones the repo. The only workspace contents it deletes are files
whose `files` entries were removed, and only those Agentworks recorded that still hold their
recorded content. Repair does revoke stale agent group memberships when database grants are removed.

Repair refuses a stored path that resolves to the VM's filesystem root. It checks the directory
before each ownership, mode, SGID, or ACL operation. If the permissions or ACL step fails or its
outcome cannot be verified, the final summary counts that step as unverified.

### Fully idempotent

| Step                         | Notes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Workspace group + membership | Group created if missing; admin and granted agents reconciled against the grants. Reports `Fixed:` per change, `OK:` when already correct.                                                                                                                                                                                                                                                                                                                                           |
| Env                          | The workspace's, recorded before the files; see [Env](#env)                                                                                                                                                                                                                                                                                                                                                                                                                          |
| Declared files               | The workspace's files, once the admin is in the workspace group and before the ownership step; see [Declared files](#declared-files)                                                                                                                                                                                                                                                                                                                                                 |
| Ownership, permissions, SGID | Canonical chown/chmod re-run every time (no-ops on already-correct state), but carry `-c` so the step observes whether anything changed and reports `Fixed:` vs `OK:` accordingly.                                                                                                                                                                                                                                                                                                   |
| ACLs                         | Canonical setfacl (the same recursive spec `workspace create`, `rehome`, and VM init apply, via one shared helper) re-run every time; the step snapshots the tree's ACLs with `getfacl` before and after and compares, reporting `Fixed:` only on a real change and `OK:` otherwise. Because all workspace ACL paths share the spec, a first repair of a freshly created or rehomed workspace is a no-op. A snapshot that fails or passes 64 MiB leaves the comparison not verified. |
| Parent traversal             | `chmod a+x` re-applied up each ancestor, seeded from the workspace's PARENT so the walk never touches the workspace dir's own canonical `2770` (which carries no world bits by design). Carries `-c`, so the step reports `Fixed:` when it opened a missing traversal bit and `OK:` when every ancestor was already traversable. A freshly created workspace whose ancestors are already traversable reports `OK:` here, so a first repair after create is a true no-op.             |
| Git identity                 | Template `git_user_name` / `git_user_email` stamped into the checkout's repo-local config; detection-based, so an already-correct value is left as-is. No-op when no identity is declared or the workspace has no repo.                                                                                                                                                                                                                                                              |

## Harness setup reconciliation

Activated VM and user integration facets run during the owning VM or agent create and reinit.
Activated workspace integration facets run after workspace directory and repository creation.
`workspace repair` does not rerun harness setup; applying a changed workspace mapping requires
explicit workspace recreation. Session create, start, and restart inspect declared prerequisites
without implicitly running any ancestor setup.

Before recreating a workspace, preserve tracked edits, untracked files, commits not yet pushed and
stashes outside that workspace. Correct and push any repository content needed by the next clone,
and correct workstation mapping sources as applicable. A change made only inside the old guest
checkout does not change the next workspace's inputs.

Owning setup receives both the effective activation map and prior applied state. It reconciles
matching owned effects, retires removed associations where ownership can be established, and
preserves incomplete or pending cleanup evidence on failure. Removing an activation from config
therefore takes effect at the next owning setup operation, not at configuration load. Omitting the
map or supplying `{}` inherits existing activations. Entries merge by integration name, with each
configuration following its facet's merge rules. A null entry, such as `codex: null`, disables that
integration while preserving the others; a later layer can reactivate it with fresh configuration.

A confirmed empty routing result remains usable even when the ancestor has an incomplete native
entry. Unrelated descendant setup can still update or retire its own content. Truly unresolved
inputs protect affected prior setup placements; a fresh workspace's completed local work does not
become permanently incomplete merely because an ancestor needs repair. Session launch reports and
records unavailable delivery as unhandled/incomplete while continuing with known inputs. Repair the
owning ancestor and restart the session to reconsider those inputs.

Cleanup is deliberately bounded. Settings mappings retain their native document when removed and
have no separate ownership claims; they do not restore overwritten values. Native plugins and
marketplaces are removed only when their recorded identity still proves ownership, without affecting
unowned or project dependencies. Claude Code and Codex adopt entries whose native-reported source
and association match the request. Their installed versions can change while the association remains
owned. Antigravity adopts an enabled personal plugin when its registration and entire installed tree
match the captured package, including directory and file executable bits. These checks do not
authenticate historical package origin. Adoption records and reports the claim and permits safe
removal when the entry is no longer declared. Differing unowned entries are preserved and reported
individually while other setup continues. See [native harness setup](native-harness-setup.md) for
collision and retirement behavior, and [migrating Claude setup](migrating-claude-setup.md) for old
declarations and stored overlays.

Setup and parent deletion take their owner's lock (the VM, the account or the workspace), so they
cannot race on one owner. Parent deletion uses the existing core lifecycle and clears setup records
in its database transaction; it does not first uninstall native plugins. Workspace deletion attempts
exact owned Git-exclusion retirement through existing state; unresolved cleanup warns without adding
a deletion prerequisite. Rehome uses the known old/new owner paths to reconcile those exclusions
where safe. It moves project settings without rerunning facets or relocating general native setup
records. Readiness still checks whether recorded setup matches the current destination. Existing
workspaces have no harness reinit operation.

[Harness facets](harness-facets.md) explains configuration, owning scopes, environment composition,
and required versus recommended session prerequisites.
