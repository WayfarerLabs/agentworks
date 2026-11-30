# Named session stop latency

Status: accepted requirements. The operator authorized #777 through merge-ready on 2026-11-29,\
after #936 and the expanded #778/#992 batching work. Analysis and measurement preparation may
proceed in parallel.

## Purpose

Stopping one session should not spend avoidable time on sequential control-plane round trips.
Improve measured latency without turning an unanswered probe into absence, weakening
process-incarnation checks or changing what stop owns.

## Requirements

### R1. Measure the real command

Record end-to-end latency for the exact installed candidate and its base on owned disposable
resources. Separate cold/warm samples, admin/agent identity, healthy/already-stopped/off-parent
conditions and transport/provider observations. State sample counts and distributions, not a single
favorable run. Attribute phases with separately labelled observational instrumentation where needed;
instrumented runs are not unmodified-command controls.

Source-derived request counts and local fixtures can guide the investigation, but cannot establish
Windows or real network latency. Retain original failures and corrections, and report missing beds
explicitly.

### R2. Optimize the observed cost

Reduce proven avoidable latency rather than choosing a shortcut from call counts alone. Prefer
combining equivalent ordered observations within one guest dispatch over deleting identity or
verification work. Record before/after actual request counts and timings on matching cases. Do not
introduce an optimization whose benefit exists only in a fabricated-delay benchmark.

If measurements do not justify a code change, the effort must return that evidence and an explicit
operator disposition rather than claim an unimplemented performance improvement.

### R3. Preserve stop authority and evidence

Keep exact dedicated-socket targeting, canonical managed identity, stable PID/boot/start-tick
checks, post-stop absence proof and exact stale-socket cleanup. A matching or indeterminate live
incarnation is not permission to signal a numeric PID. `--force` retains its current recovery
boundaries. An inactive parent does not authorize a guest connection or discarding suspended-runtime
evidence. Legacy shared-server rows retain exact-session stop only.

Do not apply prepared work or persistence to a same-name replacement. Preserve conditional runtime
writes, completed teardown receipts, reporting-failure recovery, cancellation/draining and
preservation of unrelated sessions.

### R4. Bounded observations and visible waits

Every new or combined observation must have an explicit request deadline and return unknown for
malformed, incomplete, unreadable or unanswered evidence. Bounded polling must not silently become
an unbounded remote call. Report the target and action before potentially slow work and retain
meaningful progress while it drains; do not trade a quiet long delay for a slightly faster happy
path.

### R5. Reusable, private measurement evidence

Measurement output contains only fixed phase labels, monotonic elapsed values, counts, bounded
target identifiers and outcome classes. Do not record request source, stdin, environment, secret
values or arbitrary diagnostic strings. Actual CLI logs remain independently owned and redacted.

Any promoted harness must be reusable, require explicit isolated test state, verify the installation
it invokes, preserve command/result behavior and meet the existing test-harness maintenance
contract. It must not create, select or stop an operator resource by default.

### R6. Complete review and compatibility

Use an SDD before changing capture-to-kill or verification composition. Retain single-session and
bulk-stop regression coverage, plus real installed-command validation on Linux and Windows
workstations where the beds permit. Permanent docs describe the actual shipped identity/timeout
behavior, not only this SDD. No CLI spelling, database migration, new signal fallback or containment
model is required for this performance effort.

## Out of scope

- Parallel start/restart or agent reinit (#778/#992).
- Fixing console/member-session lifetime (#936).
- Whole-process containment (#715), numeric-PID killing, a background daemon or speculative generic
  batching/transport framework.
- Removing final observations solely to make a benchmark smaller.

## Acceptance

These requirements are drafted within the operator's #777 charter. Record acceptance and any
performance/safety tradeoff ruling before implementing a changed native observation contract.

The operator accepted the attached R1-R6 requirements in Agention thread 2, message 6, on 2026-11-29
(answer: "Accept R1-R6"). No native observation change or performance claim was accepted by that
requirements ruling.
