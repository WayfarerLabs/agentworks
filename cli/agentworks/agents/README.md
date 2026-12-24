# Agent reinitialization

The public manager exposes `reinit_agent` for ordinary one-name execution and `reinit_agents` for
selection and explicit bounded batches. A single named agent without `jobs` retains ordinary
behavior, including no additional confirmation; `yes` alone does not select batch execution.
Multiple names, `all_agents`, or an explicit positive `jobs` use the batch boundary. Template and
instance-spec replacement require exactly one named target, even with `jobs=1`.

Both paths use the same declaration, acceptance, local graph and cached setup stages in
`manager/_reinit.py`. Candidate validation precedes any acceptance. An accepted binding or overlay
remains saved if later setup fails, so a retry converges the same intent. Unsupported legacy
overlays can be replaced or cleared without decoding the discarded payload. Recipe and
effective-reference gates run against the prospective declaration before any setup or write.

## Batch ownership

The coordinator fixes the target order, validates the entire set and obtains one confirmation before
accepting intent under brief account holds. Explicit names preserve operator order; bulk selection
is sorted. Exact template filters match stored bindings; inheritance filters use the existing
cycle-refusing resolution walk, including the implicit default template.

Common preparation owns provider observation, activation and one active hold per VM. It registers
the union of eligible graph and native setup secrets in one resolver, resolves that union completely
and refreshes SSH configuration once before dispatch. Any common failure prevents worker dispatch;
accepted intent and completed VM starts are not rolled back. Busy targets are blocked branches
rather than common failures.

Batch setup graphs and source-free input validation precede consent and intent acceptance. After
acceptance only the permitted agent declaration evidence is updated; ancestor snapshots are not
refreshed from unconfirmed state. Ordinary one-agent execution retains its earlier acceptance
boundary, so even a later setup-input refusal leaves its accepted intent available for recovery.

The existing bounded dispatcher schedules nonconflicting native requests and attempts later branches
after a target fails. A worker receives detached target evidence and only its own cached name/value
projection. It opens and closes its own current-schema database, reconstructs its registry and
graph, and never migrates, activates its VM, prompts or resolves a source. Account/VM identity,
route, declaration layers, full native request and secret footprint are checked under the acquired
target set before setup. Terminal validation retains the identity, route and declaration fences
under that original set; it deliberately does not reject a newly recorded grant that the existing
replay can join without creating an uncovered workspace group.

Common preparation uses one loaded manifest set for its Resolver and every candidate registry. Each
worker loads its own fresh manifests. Authored input evidence follows the selected agent's outbound
runtime dependencies and each member's composition ancestry, without walking the standalone
dependencies of additional parents or inbound VM children. Normal runtime host readiness remains
enabled; evidence alone comes from separate structural registries with host readiness probes
disabled. Evidence contains detached normalized specs, excludes description/source metadata, and
never broadens the actual secret union.

Under the original target set, compare the coordinator and worker evidence and fresh structural
declarations before provider/guest work, then compare fresh declarations again before success.
Ordinary reinit uses the same held and terminal checks. A changed selected declaration refuses; an
unrelated valid resource edit does not. This is checkpoint comparison, not atomic exclusion of
operator file edits. Completed setup or activation is not rolled back by a later declaration
refusal.

Each target owns its operation log, installs redactions before setup can write bytes and reports the
actual opened path even on a partial failure. Immutable outcomes retain sanitized diagnostics, not
raw exceptions or secret values. Later coordinator/reporting errors are separate invocation
failures; they do not rewrite a target outcome already frozen under its native authority. Caller
progress uses the shared, joined preparation reporter; execution uses the existing
cancellation/pump/drain lifecycle. All admitted workers drain before projections, common resolver
values and active holds are released.

If the execution reporter fails after dispatch returns its drained batch, the coordinator still
aggregates and attempts to render those frozen target results before reporting the sanitized
invocation error or late interruption. A failure before any batch result is returned propagates
without inventing target outcomes.

Native-set release and database-close errors are separate sanitized cleanup diagnostics. They
preserve the held target status, primary reason and log path, do not stop eligible peers, and make
the invocation fail even if every target's setup succeeded. Every owned close is attempted and
target values are discarded after cleanup. A cleanup error can leave cleanup uncertain; its warning
is not a claim that an unlock or facade close completed.
