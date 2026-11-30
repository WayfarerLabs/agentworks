# Complete agent reinit execution

Implementation response to the accepted batch contract and
[incarnation ruling](agent-incarnation-lld.md). Baseline `994799401`:
`agents.manager.lifecycle.reinit_agent` combines declaration acceptance, graph/preflight,
activation, source resolution and held setup in one method. Extract those domain stages; do not call
that monolith once per worker or copy its implementation into a second path.

## Public entry and selection

Add `reinit_agents` as the public plural service and retain `reinit_agent` as the ordinary one-name
wrapper over the same domain stages. CLI reinit accepts names or `--all`, CSV `--vm`, `--template`
and `--inherits-from-template` filters with `--all`, positive `--jobs`, and `--yes`/`-y`.
Multi-name, `--all` or explicit `--jobs` selects the batch; `--yes` alone does not. A one-name
ordinary call retains its existing no-extra-confirmation behavior and declaration-intent recovery
semantics.

Reject duplicate/unknown names, invalid filters, names plus all, filters without all and invalid
jobs before confirmation or writes. Preserve explicit operand order and sort bulk targets by name.
Validate the complete CSV filter inventory before filtering. Exact template compares the stored
binding; inherited-template selection uses the existing cycle-refusing inheritance resolver and
includes the bound declaration itself, using implicit default only as already specified. AND
composes filter categories, OR composes each category's values.

`--update-template` and `--spec` remain one-named-agent modifiers, including an explicitly serial
one-target batch. Refuse either for bulk selection even if it happens to match one row. Candidate
validation must still allow an explicitly supplied replacement/empty overlay to supersede an
unsupported stored overlay. The CLI parses grammar and delegates service checks; it does not own a
parallel selection implementation.

## Domain extraction

Keep concrete agent-owned preparation and execution functions, not a plan interpreter:

1. **Read-only candidate preparation** resolves the proposed template/overlay, gates recipes and
   references, publishes prospective live resources, captures the original VM/agent UUIDs and
   declaration/layer evidence, and builds the native request. No intent acceptance or source read.
2. **Accept declaration intent** runs after batch confirmation (or the ordinary wrapper's existing
   validation boundary) under brief individual account authority. Recheck the selected incarnation
   and original declaration before saving update-template/spec atomically. Preserve the existing
   outcome/recovery report and accepted-intent retention on later failure. Never hold a family union
   while collecting secrets.
3. **Build local setup preparation** constructs that invocation's registry, live VM/agent/template
   roots, `SetupInputs`, operation scope, layers and required-secret footprint. These mutable graph
   objects belong to the preparing flow, not a transferable worker plan.
4. **Execute prepared setup** consumes only resolved cached values and that flow's held native set.
   It constructs credential requests/scoped contexts, validates prepared setup, initializes the
   existing user, applies native setup, replays recorded grants, performs legacy conversion and
   preserves existing setup-failure reporting. It does not activate a VM, resolve a source or accept
   a new declaration.

The ordinary wrapper owns its Resolver, activation gate, final set and existing final SSH-config
refresh, invoking the extracted stages. Keep its public signature and ordinary output/recovery
behavior. `create_agent` and buffered creation are not rerouted through reinit.

The coordinator's transferable target contains value-free detached snapshots: original incarnation,
VM route/identity, accepted declaration/layers, immutable native request and required secret names.
Do not transfer the coordinator DB, live node, setup integration instance, Resolver or a frozen
dataclass that merely hides those references. Failed planning/busy evidence is sanitized text, not
an exception retaining coordinator frames and unrelated values.

## Common preparation and walk-away boundary

Emit an immediate phase message before slow work. Confirm the fixed set once before intent writes,
then accept any permitted declaration edit under its short target authority. Register every known
provider, graph, credential, setup activation and setup-environment dependency with one Resolver.
Preserve cached early gate resolution rather than looking up provider secrets per target.

The coordinator owns one activation/hold lifetime per selected VM, performs the reachable graph and
setup preflights, and completes the all-or-nothing distinct-secret boundary before any worker runs.
Do not claim duplicated provider gate probes are distinct workload secret reads; count actual source
calls in tests. A prerequisite, secret or activation failure aborts all dispatch, reports all
selected outcomes and any accepted declaration/provider effects accurately, then closes all
consumers and values. It does not roll back already accepted intent or completed activation.

After common route preparation and secret completion, refresh the workstation SSH config once before
dispatch. This is a common prerequisite: failure prevents target dispatch. The rebuild already
serializes its full-inventory read/write with the established local lock; reinit workers do not
change alias inputs, so repeating that global operation in every worker adds serialized work without
a per-target benefit. Keep it outside the cached-value setup executor, not behind a new per-target
skip-refresh flag. Ordinary one-agent reinit retains its existing final refresh.

An external busy target is a target result, not an unrelated common configuration failure. Retain
its original selected identity and report it blocked without replacing the target or cancelling
peers. Predictable malformed declarations and common prerequisites remain all-or-nothing.

Use the existing joined, fresh-context preparation reporter at the shared orchestration layer when
both domains need it; move that helper with its tests rather than importing a session-private module
or copying its cancellation-sensitive implementation. Each report names the agent batch and carries
presentation only, never authority or values. There is one reporter per common phase, not nested
duplicate heartbeats.

## Independent worker and one scheduler

Reuse `orchestration.batch.dispatch` for conflict-aware admission, target labels, clean context, one
job budget and coordinator interruption/drain. The provisional default remains four, subject to the
normal independent matched comparison. Admission is local: it copies the target's own cached secret
projection, not a closure capable of indexing the all-target union. Worker failure does not close
admission; every eligible selected branch is attempted unless the operator cancels.

Each worker opens its own current-schema-only DB facade through the canonical safe-open boundary,
builds its own registry/VM node/setup graph and operation log, and acquires its actual account and
recorded-workspace native set. No migration, new source lookup, parent activation or nested executor
may run in a worker. Refuse stale prepared infrastructure instead of activating it again.

The [declaration freshness response](declaration-freshness-lld.md) defines coherent manifest
preparation and selected dependency/composition evidence, including referenced admin and site
configuration. It is not sufficient to compare only the resolved agent template or secret names.

Under the set, compare the captured agent/VM incarnation, route, declaration/layers, native request,
effective setup inputs and complete required-secret footprint before the first target mutation.
Construct every setup/credential context from the target-scoped source-disabled values. Native setup
keeps its normal incremental checkpoints; recorded grant replay retains `join_workspace_group`'s
covered/uncovered distinction and does not create a group outside the held snapshot.

Keep the set through terminal identity/route/declaration validation and the worker's final
persistence. Exact freshly rebuilt request equality is required at acquisition, not after grant
replay: workspace creation may legitimately add a grant while this account is held. Preserve the
original held request and the established join-only treatment of subsequently discovered uncovered
grants; do not turn that supported drift into terminal failure.

A target succeeds only if setup, required grant replay, log closure and terminal validation succeed.
The common SSH-config prerequisite already succeeded before dispatch. This is reinit setup success,
not a claim that a harness process is running or that every guest artifact receives an independent
observation. Freeze sanitized immutable outcome metadata before releasing authority; coordinator
aggregation cannot reclassify it afterward.

Native-set release and database-facade closure can themselves fail after that result was frozen.
Retain its target status, primary reason and actual log path. Carry subsequent cleanup diagnostics
as separate immutable sanitized companion data on the result, without raw exceptions or retained
frames. Attempt each remaining owned cleanup, report its actual uncertainty and keep the invocation
nonzero even if every target completed successfully. Cleanup failure does not cancel eligible peers
or replace a primary target failure. The result's companion diagnostics are not additional
under-held validation and do not imply that a failed release completed.

## Cancellation, values and outcomes

Reuse the actual execution cancellation context so owned active pipe I/O observes the shared event.
No peer failure sets it. Coordinator Ctrl-C stops new admission, signals active work and drains all
submitted consumers; a second interrupt or raising output sink must not abandon cleanup. Existing
native setup/retry semantics retain uncertain state and completed checkpoints rather than inventing
rollback. Synchronous provider limitations remain disclosed during common preparation.

Use concrete agent results with success, failed, blocked, skipped and canceled states, one per
selected target in selection order. Report the actual independent log path, including partial
failures, or an explicit missing-log reason. Register redactions before bytes and preserve primary
failures if a notice also fails. Raw exception/context chains must not escape as supposedly
sanitized worker results. Close target value copies and invocation Resolver storage only after
consumers drain; do not promise Python string erasure.

The execution reporter is presentation, not a second owner of completed work. If its exit raises
after the dispatcher has returned, retain that returned batch result, aggregate and render the
original frozen target outcomes, then report a sanitized invocation failure or preserve the late
control action. Do not retain the reporter's raw exception/traceback as result data. A failure
before dispatch returns still propagates through the existing cleanup path; it supplies no returned
outcomes to invent or relabel. Keep this handling in the agent coordinator, without a new shared
reporter policy knob or a change to the report-gated parent.

A late success-coded `SystemExit` cannot override a known failed/blocked target, cleanup diagnostic
or coordinator failure. Keep those invocations nonzero without rewriting target metadata. Safe
nonzero exit codes and ordinary interruption/abort control remain intact.

## Validation

Preserve all ordinary reinit candidate/overlay/intent-retention, recipe gates, native setup and
grant replay tests. Add public grammar/filter/service tests, inheritance cycles/dangling bindings,
exact single-target modifier rules, deduplicated secret reads and target canaries. Use barriers and
actual SQLite/native sets for independent overlap, conflicting serialization, external busy targets,
same-name replacement, request drift, release-before-batch-end and attempt-all after failures.

Cover common failure before dispatch, accepted-intent reporting, user cancellation during owned I/O,
raising sinks, failed log close and retained native checkpoints. Prove workers cannot reach Resolver
sources, activate parents, migrate a DB or use a coordinator facade. Keep completion-order tests
separate from the deterministic final summary contract. Mark appropriate host-only cases for
Windows.

Inject failures after real native release and actual facade closure for both successful and failed
target execution. Verify the original status/reason/log remain, cleanup canaries are redacted,
remaining cleanup still runs and independent work remains admissible. Record these as controlled
fault observations, not proof that every real failed unlock has released its authority.

Ship service/function names, help, all shell completions, permanent guide teaching, command
reference and ownership/secret docs with the code. Full exact-head gates, installed wheel
provenance, actual installed commands and the normal separate live/Windows report precede final
acceptance. Basic serial/parallel samples include real shared guest file/account waits; do not add
per-VM tuning or a benchmark framework without measured need. The shared SDD locks only after both
command slices and their full acceptance close out.
