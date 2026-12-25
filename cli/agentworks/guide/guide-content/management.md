---
description: Inspect, configure, and operate an existing Agentworks installation.
index-order: 30
---

# Managing Agentworks

Agentworks separates declared resources from the live VMs, workspaces, agents, sessions, and
consoles created from them. Use resource commands for configuration and the owning operational group
for live instances.

## Inspect what is available

`agw resource kinds` lists the installed vocabulary. Use
`agw resource list --kind KIND --include-disabled` to inspect one kind, including its origin,
enablement, and readiness. Use `agw resource show KIND/NAME` for the complete focused view of one
loaded resource, including its direct relationships, current live uses, attributable diagnostics,
and normalized declaration when it has one. Selectable instance templates also include the fully
resolved spec and where each value came from. Use the live kind's `describe` command for its current
declaration, stored instance layer, lifecycle evidence, and drift. Use `agw graph show KIND/NAME`
for broader relationship traversal and `agw doctor` for installation-wide health.

Use `--output json` when the result will be consumed programmatically.

For a preview of effective managed env, use `agw env show --session NAME` or select a VM, workspace,
or agent with the corresponding context option. This reads what each scope last applied without
connecting to the VM and keeps secrets redacted. It lists the changes still waiting, with the
command that applies each. Plaintext values can use context references such as
`${agw:user_home_dir}`; `agw env show --help` describes the inspection options.

## Change declared resources

`agw resource explain KIND` describes a manifest shape, while `agw resource explain KIND/NAME`
describes one capability implementation. Start new declarations with `agw resource sample KIND`;
edit existing operator-owned declarations with `agw resource edit KIND/NAME`.

Workstation settings and enabled system plugins remain in the operator configuration and can be
changed with `agw config edit`.

## Operate live instances

The `vm`, `workspace`, `agent`, `session`, and `console` groups own their live state. Begin with
`agw GROUP list`, inspect one item with `agw GROUP describe NAME`, and use `agw GROUP --help` for
the current operations. Read the result after a change rather than assuming it succeeded.

Sessions and consoles have explicit runtime lifecycle. `start` realizes a stopped runtime and is a
no-op when it is already running; `restart` replaces it; `stop` removes it; and `attach` only
connects to a running runtime. Session start and restart resume the harness conversation when
possible. For sessions, add `--resume-only` to refuse unless a resume is possible, or `--force-new`
when a new conversation is required. These options are mutually exclusive. An integration that does
not implement the requested policy reports that explicitly before an existing runtime is replaced.
Ordinary restart asks before replacing a live running session; `--yes` skips that confirmation.
`--force` remains separate and only permits recovery from broken runtime state.

For an authorized group of sessions, `session start`, `session stop`, and `session restart` accept
space-separated names, or `--all` with filters. Review the complete selected set before accepting
the single batch confirmation. `--yes` approves that set without prompting. `--jobs N` sets a
positive concurrency bound; `--jobs 1` keeps batch consent and reporting while running serially. One
named session without `--jobs` retains ordinary behavior. These operations change selected runtime
intent and may change runtimes or activate permitted parents; inspect with `session list` or
`describe` instead when that scope is not authorized. Use `agw session start --help`,
`agw session stop --help`, or `agw session restart --help` for current selection and modifier rules.

Any common batch setup failure prevents target dispatch. Once dispatch begins, each selected branch
is attempted despite peer failures. Read every final outcome before deciding what needs a retry.
Ctrl-C stops new dispatch, requests cancellation, and drains submitted work; completed effects and
uncertain runtime evidence remain available for recovery.

Agent setup changes can also use a fixed batch: `agw agent reinit build review --jobs 2 --yes`, or
`agw agent reinit --all --vm build-vm --inherits-from-template tools --jobs 4 --yes`. These commands
reapply declared setup and recorded workspace access to the selected Linux accounts; they may
activate permitted parent VMs and change native configuration. Review the selected set before
approving it. Inspect `agent list`, `agent describe NAME`, or `agw agent reinit --help` first when
that work is not yet authorized. Filters select agents and do not replace their template bindings.

One named agent without `--jobs` keeps ordinary reinit behavior without extra batch consent, even
with `--yes`. An explicit `--jobs 1` uses batch consent and reporting serially. Template/spec
replacement still requires exactly one named agent without `--all`. Common prerequisites must
succeed before any target dispatch; later branch failures do not stop peers. Accepted declarations,
completed activation, and native checkpoints remain after a failure or cancellation: review every
outcome before retrying, and do not assume atomic rollback or that setup success started a harness.

## Record intent and recover

Runtime exit and external shutdown leave desired state unchanged. Plain lists expose recorded intent
without guest work; `list --status` and describe add observations. Before adopting a legacy session
or console, establish what the operator wants to keep running. Use the owning group's
`set-desired-state NAME STATE` help to record that decision without changing runtimes. Targets are
per-instance state, separate from reusable declarations.

When the operator has authorized recovery of a named VM and its workloads, preview with
`agw vm reconcile NAME --dry-run`, review blockers, then use `agw vm reconcile NAME` to apply its
recorded targets. Execution can activate the VM, start or stop workloads, rebuild views, or stop the
VM according to those targets. `--all` selects the fleet only when that broader scope is intended.
Focused `session reconcile NAME` or `console reconcile NAME` applies only that workload's target.
When the operator authorizes recovery of multiple sessions, use `agw session reconcile --help` for
filters that narrow `--all`. Preview the authorized selection with `--dry-run` and review which
sessions would start or stop before applying. Applying can activate a permitted parent VM. Guest
checks for an inactive parent remain conditional until activation. Console recovery does not start
member sessions. VM start alone does not restore children.

If intent or recovery scope is unknown, inspect and report the adoption requirement or blocker
instead of selecting targets or changing runtimes. A stopped parent blocks running children while
retaining their targets. Read results before retrying: accepted intent survives later failure or
cancellation, and infrastructure activation may remain after workload-secret failure.

Reconciliation collects eligible workload secrets before any deferred runtime changes. A required
workload secret failure blocks that complete batch, including deferred VM stops during
reconciliation. An infrastructure credential failure instead blocks the families that require it; if
an eligible workload also needs that credential, the shared workload-secret boundary still fails.
No-op targets contribute no unused workload secrets. Busy families may be waiting on a batch's
secret interaction; finish the existing operation before retrying.

For setup, return to `agw guide show concept-onboarding`. For failures, use
`agw guide show concept-troubleshooting`. Exceptional conversion from retired configuration belongs
to `agw guide show concept-migration`.
