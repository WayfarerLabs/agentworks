# Desired runtime state and recovery

Agentworks remembers whether each VM, session, and named console should run. This target is
independent of observed power or tmux state. A host restart, external shutdown, or normal session
exit leaves the target unchanged. Reconciliation applies that recorded intent when explicitly
requested; there is no background controller or completed-job state.

## Choose a target

| Resource           | Target      | Meaning during reconciliation                                                               |
| ------------------ | ----------- | ------------------------------------------------------------------------------------------- |
| VM                 | `running`   | Restore the VM even when it has no running workloads                                        |
| VM                 | `on-demand` | Permit activation when a selected running workload needs it; otherwise leave an idle VM off |
| VM                 | `stopped`   | Keep the VM off and block running children                                                  |
| Session or console | `running`   | Restore its ordinary runtime when absent                                                    |
| Session or console | `stopped`   | Stop its runtime while keeping its definition                                               |

Legacy sessions and consoles may have no target yet. They require explicit adoption; neither their
old process records nor their current absence determines what the operator intended.

Targets belong to individual resources in the state database. They are not template, instance-spec,
or configuration settings. To record intent without starting, stopping, observing, or resolving
secrets, use the owning resource's setter:

```console
agw vm set-desired-state workstation on-demand
agw session set-desired-state development running
agw session set-desired-state retired-work stopped
agw console set-desired-state daily running
```

Plain `vm list`, `session list`, and `console list` show stored targets using local inventory.
Describe and `list --status` show live observations separately. `--names-only` remains a local
one-name-per-line stream. See [Runnable status inspection](runnable-status.md).

## Adopt, preview, then recover

After an upgrade or outage, inspect the local inventory and select targets from your known intent.
Do not adopt everything as running merely because it once ran. The setters above are useful even
when the resources are currently absent. Explicit start or stop also adopts the accepted target.

Preview one VM and its stored sessions and consoles, then apply the reviewed recovery:

```console
agw vm reconcile workstation --dry-run
agw vm reconcile workstation
```

A running-intent VM is activated even when every child is stopped or awaiting adoption. An on-demand
VM is activated only when selected running workloads require it. A stopped-intent VM blocks running
children, retains their targets, and is never activated for them. To bring that VM back and then
restore its children, use two explicit operations:

```console
agw vm start workstation
agw vm reconcile workstation
```

VM start establishes running intent, starts the VM, and waits for it to answer over SSH; a VM that
does not answer fails with a hint to check the path with `tailscale ping`, then either allow a slow
link more time or run `agw vm recover`. It does not restore session or console runtimes
automatically.

Fleet recovery requires explicit selection. Use it only when recovery of the entire managed fleet is
intended:

```console
agw vm reconcile --all --dry-run
agw vm reconcile --all
```

An omitted VM name does not select the fleet. A VM name and `--all` are alternatives. There are no
saved executable preview plans; execution selects and validates current resources again.

For a focused retry, apply just the named workload's existing target:

```console
agw session reconcile development --dry-run
agw session reconcile development
agw console reconcile daily
```

A focused operation may activate its permitted parent VM, but does not change unrelated workloads.
Console reconciliation restores only that console view, including its stored member order, shell
panes, and optional admin shell. It does not start member sessions. Membership does not own session
targets: stopping a console leaves sessions alone, and a console may show a waiting view for an
absent member. VM-scoped recovery processes sessions before console builds.

To apply the stored targets for a group of sessions, preview and apply the same selection:

```console
agw session reconcile --all --workspace project-a,project-b --dry-run
agw session reconcile --all --workspace project-a,project-b
```

Use either one session name or `--all`. The batch form accepts `--vm`, `--workspace`, `--agent`,
`--harness-integration`, `--console`, and `--admin`. Comma-separated names within a flag match any
of those names, and flags narrow the selection together. Use either `--agent` or `--admin` to filter
by mode. Each match keeps its own target, so a batch can restore absent sessions and stop running
sessions. `--console` selects member sessions and leaves the console view alone.

## Lifecycle acceptance and safe recovery

Creation with an initial runtime, start, and restart record running intent. Explicit stop records
stopped intent, including when the runtime is already absent. Ordinary batch session start adopts
running intent for accepted already-running matches too; batch stop adopts accepted absent matches.
Dependency activation preserves an on-demand VM's target.

Local validation, known read-only policy refusals, and required confirmation precede acceptance. A
refused fresh-conversation start of a running session, for example, leaves its target unchanged.
After acceptance, credential failure, provider or guest failure, or cancellation retains the target
for a later retry. A valid child start under a stopped parent accepts running intent but reports
blocked with a nonzero exit and performs no activation. Failed creation keeps the domain's ordinary
cleanup policy: a definition removed by cleanup does not survive solely to retain its target.

Reconciliation never rewrites targets, creates missing definitions, reinitializes environments, or
replaces a healthy runtime to refresh its configuration. It preserves ordinary harness continuation
behavior without forcing a fresh conversation. Unknown runtime state blocks recovery; safe residual
cleanup follows existing domain rules, while broken state requiring explicit force remains blocked.
Stopping a VM uses its platform's ordinary stop policy and retains child targets. An already-off VM
needs no activation solely to stop its children; the result identifies that the guest was not
inspected.

While a parent is off, session stop and stopped-target reconciliation retain the last known runtime
fingerprint. Platforms can preserve guest memory during suspension, so the stored PID, boot and
process start time remain useful ownership evidence after resume. The current result reports the
session inactive without clearing that evidence. Once the VM is reachable, reconcile again to stop a
surviving runtime whose desired state is stopped. A real shutdown followed by a new boot uses the
existing absence and recovery checks.

Stop and reconciliation results qualify observations inferred from parent inactivity: the guest was
not inspected for that observation, and inactivity alone does not clear recorded runtime evidence.
This qualification also applies to previewed stopped targets. A fresh guest observation replaces
that qualification; earlier native teardown in the same operation can still have cleared evidence.

One ordinary named session stop stays synchronous. Explicit multi-name and `--all` lifecycle
requests, or one named session with `--jobs N`, use the batch contract: a fixed selection, one
confirmation, and a shared positive concurrency bound. `--jobs 1` keeps that contract serial.
Complete-fingerprint dedicated stops can overlap; native conflicts and legacy shared-server work
remain ordered. An actionable unknown runtime refuses destructive bulk teardown before any session
is stopped; accepted stopped intent remains available for retry. Reconciliation keeps
independent-target recovery rather than applying that public bulk-stop refusal to unrelated
families.

## Secrets, failure, and cancellation

An explicit session launch batch accepts child intent under a stopped-desired parent but reports
that target as blocked, without probing its guest or preparing its provider or credentials. Other
eligible targets can proceed; the blocked target still makes the command exit nonzero.

Explicit lifecycle batches complete selection, confirmation, required-secret collection, and common
infrastructure preparation before target dispatch. Any failure in that common path aborts dispatch;
previously accepted intent or completed activation remains available for retry. After dispatch
begins, every selected branch is attempted regardless of peer failures. Each target completes its
final validation and persistence under its own native authority; a later batch-wide observation does
not overwrite that terminal outcome. The ordered summary reports every target and succeeds only if
all succeeded. Ctrl-C stops admission, requests active cancellation, and drains submitted work
before releasing its resources. See the
[session command reference](../../cli/command-reference.md#sessions).

Reconciliation finishes eligible workload checks and collects required session and console-pane
secrets together before changing any workload runtime. Healthy no-ops and refused actions contribute
no unused workload secrets. One required workload secret failure prevents all deferred changes in
that batch, including restarts, console staging cleanup, and VM stops. Correct the missing input and
retry the intended scope.

Infrastructure preparation happens first. Required VM activation may already have completed when
workload preparation fails; it is not rolled back. Activation waits for each VM to answer over SSH
and requests no Tailscale key: a VM that does not answer, including one the provider reports
running, blocks its family with `vm start`'s failure, whose hint has you check the path with
`tailscale ping` before allowing more time or running `agw vm recover`, which repairs the
connection. An infrastructure credential failure blocks only the families that need it, so
independent families may continue. If an eligible workload also needs that failed credential, the
complete workload-secret barrier still fails. Execution and final observation do not open another
secret prompt between workload changes.

Cancellation stops further work and retains accepted targets and completed effects. It does not
promise rollback of provider or guest changes. Results distinguish unchanged, changed, failed, and
blocked resources; any selected failed or blocked target produces a nonzero exit. Inspect the result
before retrying. Bounded final observations describe this invocation, without guaranteeing continued
uptime, useful harness progress, or restored conversation state.

## What preview does

`--dry-run` does not write targets, activate VMs, repair process evidence, create or remove tmux
staging, preview or resolve workload secrets, or take a native lock. Provider status may still need
its ordinary observation credentials and their configured authentication behavior. When the VM is
off, the preview identifies guest checks as conditional on later activation; it does not claim to
have inspected an unreachable workload. Unknown attempted observations remain blockers.

## Busy families and WSL2 access

Mutating operations lock what they change: a runtime command locks its selected sessions and
consoles, with their VM shared, so runtime work on unrelated sessions of one VM runs together. A
refused command fails at once, naming the operation, entity and time that hold it; wait for that
operation to finish and retry. An ordinary lifecycle command records its intent under a brief lock,
prepares its infrastructure (gate secrets, provider observation, a boot) with nothing locked, and
only then takes its targets for the rest of the run; a target refused at that point keeps the intent
already recorded, and its result (or, for `vm start` and `stop` and `console start`, `restart` and
`stop`, the refusal) shows the `set-desired-state` command that restores the previous one. Outside
explicit lifecycle batches, workload and pane secrets can be asked under the targets' lock, after a
line naming what is held. Confirmations and other commands' secrets are asked before locking; a
command whose rows changed between its question and its lock refuses, and running it again asks
again about the current state. Admission to a power hold takes the VM shared only briefly and is
released before the interactive shell, attach, or forwarding body runs, so diagnostic access is
refused only while a VM-wide operation holds the VM.

Explicit lifecycle batches collect required secrets before execution locks. Each dispatched target
holds only its own expanded native set through final validation and persistence, then releases it
without waiting for peers. A target whose route or declaration changed since preparation refuses the
fresh recheck rather than applying an approved operation to a replacement.

On WSL2, a live VM with stopped intent receives no idle-shutdown protection during access **or
management commands**. A long shell, workspace creation, or agent reinitialization may lose the
guest mid-command. If normal holds and future automatic activation are intended, explicitly select
on-demand first:

```console
agw vm set-desired-state workstation on-demand
```

Alternatively, select `agw vm set-desired-state workstation running` when recovery should also
restore an idle VM. Both policies permit activation as well as normal holds; selecting one is not
merely a keepalive toggle. Otherwise leave stopped intent in place and accept the lack of idle
protection for live diagnostics. Commands do not alter the target just to obtain a hold. WSL hold
entry waits for acknowledgement from its own guest keeper before allowing command work; that
acknowledgement does not prove Tailscale readiness or cancellation of every guest effect if entry
fails.

Normal WSL holds last for the command, not for the lifetime of its sessions. After a hold ends,
either the distro's `[general] instanceIdleTimeout` or the utility VM's `[wsl2] vmIdleTimeout` can
shut down idle work. Their documented defaults are 15000ms and 60000ms respectively. WSL2 creation
reads the Windows user's `.wslconfig` and warns once when either enabled timer is below 60000ms
(60s), or when the file cannot be interpreted reliably. Provisioning continues without changing
settings. The advisory reads on-disk configuration, not WSL's currently loaded settings; setting
support depends on the Windows and WSL versions. A finite timeout provides attachment grace, not
persistent sessions between commands. WSL Settings can change these global values; changes require a
WSL restart to apply. Leave settings unchanged if that global impact is unwanted. See
[Microsoft's WSL configuration reference](https://learn.microsoft.com/en-us/windows/wsl/wsl-config#wslconfig).

## Upgrade and rollback

Schema migration 39 replaces the old VM `operator_stopped` storage: true becomes `stopped`, and
false becomes `on-demand`. It does not infer always-running intent from historical power state.
Existing sessions and consoles receive null targets pending adoption, preserving their definitions,
membership, runtime evidence, and harness state. Newly created resources record running intent.

**Breaking lifecycle changes:**

- Explicit VM start now records running intent even when the VM is already running. Select
  `agw vm set-desired-state NAME on-demand` to return to permission-only activation.
- Batch session start/restart no longer resolves and launches one session at a time. A missing
  required workload secret prevents the complete deferred batch instead of leaving earlier sessions
  restarted. Explicit lifecycle batches abort before dispatch on any common setup failure;
  reconciliation retains its independent-family infrastructure failure policy.

The normal database-open path offers a pre-migration snapshot. An older binary refuses the newer
schema; rollback requires a full pre-migration database backup and a release that understands it,
not an in-place downgrade or reconstruction of the retired flag. A database restore does not undo
provider or guest changes made since the backup. Full database backups preserve console targets and
memberships; the VM metadata/file export has its existing narrower scope. See
[Database commands](../../cli/command-reference.md#database) for backup and restore details.

Operational JSON remains v1 and adds `desired_runtime_state` to runnable list and describe records.
VM targets are strings; legacy session and console targets may be null. Older v1 producers may omit
this additive field. The VM `operator_stopped` output remains a derived compatibility boolean, true
exactly when the target is stopped; it is not a separate policy. A stopped/deallocated VM has
`manual` disposition for stopped intent, `idle` for on-demand, and null for running intent. Running
and unknown observations also have null disposition.
