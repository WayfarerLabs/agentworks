# Target execution and ownership

This is the draft implementation response to [R1-R8](frd.md), not an extension of the native-lock
entity hierarchy. Names below describe responsibilities; implementation may use existing equivalent
types rather than parallel copies.

## Selection and plans

The service layer validates the complete request. The CLI parses operands and options and delegates;
it does not reproduce manager checks. Represent a selection as an ordered tuple, retaining explicit
operand order and sorting a bulk inventory by name. Reject duplicate operands and unknown names
before any interactive or mutating stage. Reject filters without `--all` and explicit names combined
with `--all`.

Agent bulk selection adds `--vm`, `--template` and `--inherits-from-template`. The last filter uses
the existing inheritance resolver, not a second DFS. It includes the bound template itself. Resolve
current template declarations and detect cycles with the normal diagnostics. A stored null template
uses the existing implicit `default` binding for inherited-template selection; exact-template
selection still matches the stored selection. A dangling named binding is an error, not an implicit
default. Validate every CSV name before matching the inventory.

Preserve `--update-template` and `--spec` on one named agent; reject them on a multi-agent or bulk
request in this iteration. Preserve session `--spec` on one named session and refuse it for
larger/bulk requests. These operators edit instance intent, not the selection criteria. Shared
template changes are the ordinary mass-reinit path this effort addresses.

A value-free target plan contains:

- name, VM route and native request modes;
- the stable row identity and declaration/layer evidence used to prepare it;
- the deterministic required-secret names, including provider dependencies;
- operation and command-specific flags, never resolved secret values.

Do not serialize a prepared graph or a database facade into a generic job. Keep the typed
command-specific plan. Each homogeneous command supplies its authored executor once; a target does
not carry a second domain or executor selector.

## Preparation and the walk-away boundary

Common preparation is coordinator-owned, with no target worker running. It validates local state,
declarations, executable prerequisites and confirmation policy, then registers the complete union
before its resolution pass. Predictable selection errors are request errors, not a collection of
partially run targets.

Initial planning is read-only. In particular, extracting reinit must not move its existing accepted
template/spec writes before confirmation. Declaration/intent acceptance and infrastructure readiness
remain explicit common stages after consent under the existing authority. All common prerequisites
must succeed before dispatch. A common failure aborts the invocation, not a selected subset.
Accepted intent or a completed provider activation survives a later setup failure and is reported
accurately; the batch does not add cross-target rollback.

Classify launch targets whose parent already has stopped desired state before guest observation.
After consent, accept their child intent and any declaration under the existing brief authority,
then mark them blocked before gate credential collection or provider preparation. Eligible targets
continue through common preparation; a blocked target is not a failed shared prerequisite. Retain
the under-held identity, route and intent checks so consent-time changes do not become permission to
adopt a newly eligible parent.

The current activation contract sometimes resolves gate credentials before guest preflight. Retain
the existing no-double-resolution mechanism: register all known provider and workload names, memoize
early required gate outcomes, and include them in the completed boundary. Any later gate consumes
only the cached result. If authenticated guest preparation is necessary to discover a new secret,
move that dependency discovery into declarative/local preparation instead of allowing worker
prompts.

The confirmed set is fixed. Declaration or identity changes while prompts are open do not authorize
updating the set; the affected target refuses its fresh recheck. Cancellation at confirmation or
secret collection prevents dispatch.

## All-or-nothing secrets, scoped execution

Keep the existing `ResolutionBatch.complete_or_raise` contract. The one resolution pass must
complete successfully before any target worker starts. A failed source attempt aborts common setup;
it is not converted into per-target dependency skips. Do not add a partial-result projection API,
inspect private value dictionaries, or introduce a second source-chain driver.

The coordinator maps each target to its declared names and delivers only that subset after the
successful boundary, using the existing scoped-secret contract. Cached provider values participate
in that same ownership. No worker can resolve a source again.

The worker receives an owned, closeable cached-value projection. A context lookup still enforces
declared names. No backend-capable Resolver is shared with workers, and no new registration after
the boundary is accepted. A worker reconstructing its graph rechecks the declaration/secret
footprint before any new mutation. Each consumer clears its copies; the coordinator closes its batch
only after the last consumer has drained.

## Bounded conflict-aware admission

Use one small dispatcher for lifecycle targets, with command-specific callbacks. It tracks pending,
active and finished targets. A target is eligible when:

1. no explicit invocation cancellation is active;
2. the invocation job budget has capacity;
3. its expanded request modes do not conflict with active targets on the same VM.

Two maps conflict when they name the same entity and at least one requests exclusive mode. Include
the native builder's shared ancestor closure. Different VMs do not conflict through this mechanism.
Iterate pending targets in stable order, skipping temporarily ineligible entries to admit an
unrelated one; retry admission after each completion. This is in-process ordering, not waiting on an
external lock. Actual acquisition can still refuse.

Start with a candidate default of four jobs, subject to recorded live evidence before final
acceptance. `--jobs N` sets the overall bound, which also bounds every VM's work without a redundant
per-VM counter. Do not add a separate tuning surface before a measurement demonstrates the need. A
target's internal sequential SSH requests do not consume a second pool budget; concurrent internal
native stop work must participate in the same admission budget rather than multiply it.

An external lock refusal records blocked and releases that target's local resources. Do not retry
automatically. A branch non-success never closes admission or cancels active peers; pending eligible
targets still run, including with `--jobs 1`. Target failures are result data, not a signal to set
the invocation cancellation event. Only explicit operator cancellation stops new target admission.

## Domain-owned execution

### Agent reinit

Use the durable agent UUID required by the operator's later ruling, following the
[agent incarnation response](agent-incarnation-lld.md). Name-based rows/references and native
account entities remain unchanged. Capture the UUID before prompts and compare it at each held
declaration/execution boundary; do not substitute a timestamp or silently rebind a prepared target.

Extract preparation and execution from `reinit_agent`, retaining the existing single-target entry as
a wrapper. Preserve declaration acceptance and later intent-retention semantics. The batch prepares
every target's declaration and secret needs, then runs target setup with cached values. Each target
builds its own live node, registry binding, database facade and operation log. It performs the
existing final identity/layer/request recheck under its account-scoped set.

The extraction must not change `create_agent` or replay its own source resolution inside a worker.
Shared account/file operations retain their current guest serialization. Record their actual waits
during live batch validation.

At main `782cdd79d`, reinit uses exclusive account plus shared recorded workspaces, with no grant
entities. Preserve `join_workspace_group`: a newly observed grant outside the held snapshot may join
an existing group but must not create it. Do not strengthen the existing repairable membership-drift
contract or restore the removed guest path walk as part of batching.

### Session start and restart

Separate the explicit lifecycle batch from VM-family reconciliation without duplicating the
underlying launch, continuation or persistence algorithms. Preserve the already-running ordinary
start behavior and `--force-new` refusal; restart consent is collected with the planned set before
dispatch.

Accept and recheck target intent under the existing native authority, while keeping whole-batch
secret collection outside target execution locks. Per-target graphs contain no shared mutable
VM-node lock field. Harness decisions and state writes remain target-owned and compare against the
correct current row. Do not reuse a frozen prepared object that embeds the coordinator database.

### Session stop

Keep stop-only paths from activating an off VM. Preserve the named owner route and the public bulk
stop's existing admin route rather than introducing a direct-agent SSH prerequisite on bulk stop.
Retain the existing exact dedicated teardown authority, duplicate-owner validation, receipt
persistence and caller-thread completion reconciliation. Adapt its submission/completion loop to the
shared bounded dispatcher rather than nesting another executor around stop-all: remote workers
receive only immutable teardown authority and execute the existing native teardown primitive.
Validate duplicate native authority over the complete selected set before the first submission, not
separately per admission wave, so one socket/server cannot appear in several jobs.

For this domain the coordinator owns each target's independent native set and uses one caller-owned
database facade for serial reconciliation, with no worker access or transaction spanning remote I/O.
It acquires and rechecks before dispatch, retains the set after the remote future finishes,
reconciles the receipt/CAS on the caller thread, and acknowledges the idempotent completion
notification before releasing that set on the same thread. A remote future becoming done does not
free its admission slot or authority. Interrupted reconciliation retries the established receipt,
never native work. Keep this explicit stop ownership variant instead of transferring a lock context
manager across threads or making the remote worker use the caller's database. Target logs/accesses
likewise remain alive through acknowledgement.

Completion may make idempotent terminal validation reads using already prepared credentials; it
never dispatches or replays a native mutation. In particular, an outcome based on an inactive parent
must recheck that premise while target authority is held. A changed or unknown premise refuses
rather than reporting stale success, activating the parent or clearing retained runtime evidence. An
already-stopped guest result likewise requires an under-held final observation, not only the earlier
common-preparation snapshot. Admission and release remain strictly local.

Legacy shared-server work remains ordered and exact-session only. Unreachable or uncertain native
identity never becomes permission to kill a numeric PID. Retain the current CAS predicates and
evidence when a parent is off or a receipt cannot establish absence.

### Terminal validation

Finish each target's final runtime validation and persistence while its own native set is still
held, then freeze its value-free result before release. Do not reuse the old whole-invocation final
observation pass to reclassify a completed target: another command may legitimately change that
target while this batch still executes a peer. Post-drain coordinator work aggregates immutable
results only; any later observation must be explicitly non-authoritative and cannot overwrite them.

## Cooperative cancellation

Add an invocation-owned cancellation event and independent per-target execution contexts. The
coordinator handles Ctrl-C, closes admission and signals every active context. Worker entry and safe
operation checkpoints observe the event. The reachable ordinary `VMAccess` SSH pump observes it
while active as well. Do not extend the unrelated provisioning/recovery root-channel pump without a
concrete consumer in these commands.

Use a narrow execution context rather than adding batch parameters to every business method. It is
inactive outside this invocation. Enter each worker with an explicitly constructed context; do not
copy ambient native lock authority from the coordinator. A canceled-before-dispatch request raises
before spawning. An interrupted delivered request remains potentially executed and follows the
existing uncertainty/recovery discipline.

Do not rely on `Future.cancel()` for active work, asynchronous Python exception injection, broad
process-group kills or a second interrupt as a cleanup proof. Pump cleanup owns and reaps only its
client. A provider call without supported cancellation must finish before its owned consumers and
values are disposed. Do not assume an existing deadline: for example, Azure activation currently
waits on `begin_start(...).result()` without a timeout, and a bounded wrapper elsewhere can abandon
its underlying daemon call. Draining that wrapper is not proof its underlying call has finished.

The completed source inventory and operator ruling require the narrow
[caller-owned GCP power wait](provider-power-wait-lld.md), with its explicit nominal-timeout
tradeoff. Keep common infrastructure preparation on the coordinator. A target graph must not
silently repeat activation in a worker after that boundary; if its fresh readiness/identity check no
longer holds, that branch reports failure without activating a changed route or abandoning peers.
Preserve other inherited synchronous provider limitations, report ongoing wait, and do not route a
new secret-bearing target operation through a detached wrapper. Unrelated provisioning/root-route
contracts do not change.

Cancellation is shielded only for bounded existing cleanup/receipt reconciliation that must finish
after an established effect. No new target work may begin through that shield. Final results
preserve completed successes, distinguish queued skips and interrupted active work, and return the
normal interrupted invocation status. Logs and locks stay valid until all submitted consumers have
stopped using them.

## Output and results

Provide per-flow target attribution through the semantic output API and serialize emission through
one handler. Do not swap the process-global handler in each worker. Split multiline presentation
consistently so every emitted line carries its target, while semantic warning/error roles and
section depth survive. Machine-output suppression remains effective in worker contexts.

Each target owns an operation log. Report its actual path when created, including on a partially
failed target; use an explicit missing-log reason for work skipped before logging. A failure to
write or close a log remains a real failure, not a reported success. All values used for redaction
are registered before logging.

The coordinator receives value-free immutable results and emits the final ordered summary. Every
selected target has exactly one terminal outcome: success, failed, blocked, skipped or canceled. An
exception from reporting must not abandon already submitted native work. Non-interruption
non-success returns nonzero; interruption retains the established cancellation status.

## Behavioral validation

- Use barriers to prove independent overlap, conflict serialization, one job budget,
  release-before-batch-end and attempt-all admission after branch failures, not wall-clock
  thresholds as a safety oracle.
- Count secret-source calls to prove distinct-name deduplication and common-failure abort before any
  target starts. Use canary values to verify target scope and redaction without credentials.
- Use actual SQLite connections and native locks, including Windows selection, to catch facade
  sharing and file lifetime errors.
- Complete stop B before A: releasing B after its caller-side acknowledgement must leave A busy,
  unrelated C acquirable and no stale B in the prompt guard. All sets leave that guard after drain.
  Repeat with actual native locks on Linux and Windows, not only fake context managers.
- Interrupt before dispatch, during active pipe I/O, after an established native effect and during
  completion reporting. Verify exact owned process/resource cleanup and retained uncertain state.
- Exercise the actual installed commands on disposable real resources. Compare serial and parallel
  timing separately from correctness assertions, and retain original nonzero outcomes rather than
  replaying them into a pass.
