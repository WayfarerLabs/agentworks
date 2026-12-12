# Parallel lifecycle batches: architecture

Status: draft response to [the accepted requirements and rulings](frd.md). Initial inventory:
`716a3ec9952857745a5dbafb6f2414dcc3429230`, 2026-11-29. Current main baseline after the native-lock
simplification: `782cdd79dc79a67862e696b6e4c1fe3b6d4ef3f8` (0.20.2).

## Shape

Keep authored command orchestrators. Share a bounded target dispatcher, scoped resolved-secret
delivery, cancellation ownership and target-labelled output, not a general workflow interpreter.
Agent reinit and session lifecycle retain their domain-specific preparation, execution, persistence
and recovery.

```text
CLI operands and filters
  -> deterministic local selection and target snapshots
  -> local validation, target graph/preflight and planned lock requests
  -> one confirmation and all-or-nothing distinct-secret collection
  -> complete common VM-route preparation with cached provider credentials
  -> any common setup failure aborts before target dispatch
  -> bounded conflict-aware dispatch
       -> own target context / DB facade / graph / log
       -> acquire own native set and recheck snapshot
       -> authenticated readiness and domain work
       -> final validation / persistence / acknowledged immutable result
       -> dispose target values and release set on its owner thread
  -> drain all submitted work / aggregate immutable results
```

Ordinary single-name commands use the same domain primitives without a new batch confirmation or
presentation wrapper. Bulk reconciliation of a VM and its children retains its separately scoped
contract; this effort changes the explicit session lifecycle batch, not every runtime-state caller
accidentally.

## Current seams and required changes

### Session execution

`runtime_state.run_session_batch` already owns one workload-secret resolution boundary. It delegates
to `run_selected`, whose family sets cover all selected resources on a VM and remain held through
invocation completion. Its launch loop is serial. Existing prepared launches contain the caller's
database and mutable nodes; they are not transferable worker inputs.

Separate explicit lifecycle selection from family reconciliation. Prepare value-free target
snapshots on the coordinator. Construct an independent execution graph with the worker's own
database facade for each launch or restart. Preserve intent acceptance, declaration rechecks,
harness continuation and conditional runtime writes from the existing primitives. Do not clone a
shared `LiveVMNode` by reference or set `check_same_thread=False` to conceal a shared database
facade.

For stop, retain the existing immutable dedicated-teardown authority and caller-side completion
receipt/persistence discipline. Integrate admission and the job budget with that pool rather than
nesting another unrestricted pool around it. Legacy shared-server stop stays exact-session work,
ordered against conflicting targets, and cannot gain dedicated-server authority from batching. The
coordinator owns each stop set through caller-side receipt reconciliation and acknowledged
notification; remote workers consume immutable authority only. Launch and reinit workers instead own
their own sets/facades. The shared dispatcher accommodates these authored domain callbacks, not a
universal cross-thread transfer of lock ownership.

### Agent reinit

Add the operator-required durable agent incarnation ID while preserving the name primary key and
existing native account keys. The [identity and migration response](agent-incarnation-lld.md)
defines legacy backfill, existing creation/restore behavior and UUID-bearing prepared snapshots; it
does not turn identity metadata into a new lock namespace or a universal interactive-access
atomicity claim.

Extract the existing reinit into an authored preparation stage and a cached-value execution stage.
Preparation captures the agent identity, route, template/layers, required secret names and native
request. Worker execution opens its own database/graph/log, acquires its own set, rechecks the
capture and applies the existing setup and grant-replay behavior. Read-only planning does not accept
declaration intent; existing accepted-intent writes remain after consent under their required
authority.

The single-target accepted template/spec intent survives a later setup failure today. Preserve that
recovery contract; a batch is not a transaction over all agents, and successful peers are not rolled
back when another agent fails. Single-target-only declaration changes remain refused on multi-target
requests.

## The coordinator owns the invocation

The coordinator owns selection, confirmation, the only secret source access, dispatch admission,
cancellation request, aggregate results and shared VM hold lifetimes. It emits a planned-set summary
before slow work and periodic progress while no target has produced a new result. It does not hold
target native locks while collecting secrets.

Use deterministic ordering for selected targets and final results. Schedule an eligible target only
when its expanded native request modes do not conflict with any active target and the invocation job
budget permits it. That bound also caps each VM without duplicate accounting. A pending conflicting
target does not block an unrelated later target. Reuse native request builders and their ancestor
closure; do not duplicate the entity tree.

A planner's conflict decision is an admission optimization, never a lock. Actual acquisition remains
authoritative. A refusal caused by another command produces a blocked result immediately. Do not
retry uncertain mutations or introduce a second lock-wait policy. Releasing a completed target's set
lets an unrelated command proceed before the rest of this batch finishes. Final validation and
reconciliation happen before that release. Later coordinator aggregation cannot reclassify a
completed result using a fresh observation taken after another command could have legally changed
the resource.

## Resolve once, scope per target

Use the existing declaration walk, secret union and all-or-nothing `complete_or_raise` boundary. Any
selection, shared validation, secret or common infrastructure failure prevents target dispatch. No
partial-success secret API is needed. The batch must not inspect private value dictionaries or
resolve a provider again for each target.

Construct the target-to-secret dependency map before dispatch. After all required names resolve,
targets receive only their declared subset through the existing scoped context, including cached
provider values. A worker's graph recheck refuses any drift that would require another secret. Once
target dispatch begins, one branch's failure does not close admission or cancel a peer; every
selected branch is attempted and its result is aggregated. There is no stop-on-error option.

Workers receive a source-disabled value view, not the coordinator's mutable Resolver. Each view is
closed after its target, and invocation storage is cleared only after all consumers have drained.
Logs are registered with their redaction set before receiving any bytes. Exceptions and
representations carry no secret values. Python strings cannot be promised secure erasure; the
contract is no retained references beyond their owned invocation lifetime, not memory wiping.

## Mutable state stays target-owned

- Each launch/reinit worker constructs and closes its own database facade and graph; stop uses one
  coordinator facade for serial reconciliation with remote-only workers. Queries and short
  transactions use the current DB protocol; no transaction spans remote I/O, a prompt or waiting for
  another worker.
- Each target has its own mutable VM-node lock binding and harness instance. Shared configuration is
  treated as immutable input, not ambient worker state.
- The coordinator enters and exits VM activation holds. Workers receive route observations and their
  own access/node bindings, not one shared context manager or `ExitStack`.
- Each worker gets an explicit output/cancellation context without inheriting another target's
  held-lock ContextVar. Never replace the process-global output handler independently in several
  workers.
- Each target log is independently owned; final result metadata names its actual path. A shared VM
  log is not relabelled as several separate target logs.

## Interruption is an execution concern

The existing ordinary `VMAccess.run` path does not carry target cancellation into its pipe pump. Add
a narrowly scoped execution cancellation context, inactive for unrelated calls. Check it before
dispatch and during active owned I/O. Reuse the pump's stop/check facility and existing client
cleanup; do not kill arbitrary processes or claim that closing SSH proves the guest did not run.

On Ctrl-C the coordinator closes admission and signals every target context. Queued work is
canceled. Active commands observe cancellation and follow their existing interruption/recovery path,
with bounded cleanup allowed to run without being repeatedly interrupted by the same request.
Already-established teardown receipts still reconcile on the caller before their locks are released.

An external provider SDK may only observe cancellation at its supported boundary. Common
infrastructure preparation remains coordinator-owned. Apply the accepted
[GCP power-wait correction](provider-power-wait-lld.md): start/resume/stop wait synchronously
without an escaped SDK thread, retaining a nominal polling timeout rather than a hard total return
bound. Other existing synchronous provider limitations remain accurately disclosed. Keep the
unrelated hard-wall route/create/delete helper unchanged, and do not treat a timeout wrapper
returning as proof that its underlying consumer finished. The CLI must disclose draining rather than
silently exit or advertise an instantaneous remote rollback. A second interrupt must not convert
indeterminate native work into a false stopped result.

## Output and result model

Add a per-flow target label to the existing semantic output path. Serialize presentation through the
installed handler without buffering an entire long operation until it ends. Preserve section depth,
warning/error roles, machine output suppression and secret redaction. Target-labelled progress is
sufficient; an interactive dashboard is not required.

Use value-free immutable target results, delivered to the coordinator. Keep success, failure,
blocked, skipped and canceled distinct. Record real log paths, explain missing logs, retain
restore-intent diagnostics and uncertain runtime evidence, and summarize every selected target once.
Non-success affects aggregate exit status but never peer admission. Only explicit operator
cancellation, not a branch failure, requests cancellation of the invocation. Common setup failure
aborts before dispatch and reports any already accepted intent or infrastructure effects truthfully;
it is not a transaction that rolls those effects back.

## Delivery and dependencies

The operator's latest ruling leaves #936 investigation-only if its cause cannot be established; that
does not block this effort. Prioritize session start/restart here, then deliver the remaining
approved batching scope before #777. Analysis may overlap. Native-lock simplification PR #993 is
merged: consume its public request API without editing its FRD or requiring removed grant kinds. The
merged prerequisites include
[write transactions](https://github.com/WayfarerLabs/agentworks/pull/988) and
[Windows lock paths](https://github.com/WayfarerLabs/agentworks/pull/987).

Use one design review vehicle first, then complete command slices only if the implementation diff is
too broad for one review. Every slice must provide a complete working operator surface with matching
permanent docs. No unused scheduler, cancellation hook or new secret API lands alone. The plan
records the chosen PR boundaries after the implementation inventory is reviewed.
