# Named stop latency: evidence and delivery

Owner: `agw-ns-onboard-disco`. Scope: #777. Landing follows the expanded #778/#992 work; analysis
and measurement preparation may overlap. Under the operator's latest ruling, #936 remains
investigation-only and may sit without blocking the other work.

## Starting evidence

The source inventory at `716a3ec99` predicts 14 guest requests for a healthy complete admin runtime
and 15 for an agent, plus provider observations. The stable fingerprint helper performs five ordered
remote reads. These are not measured request counts or latency. Named mutation requests are
currently unbounded, unlike the bulk native coordinator's per-request deadline.

Existing operation logs have completion timestamps and request shapes but no monotonic
start/duration. A scratch harness provides an unmodified installed-CLI control and separate
fixed-hook phase instrumentation. Private review corrected four supervision/provenance/isolation
defects; isolated standard-library tests and actual Linux installed-CLI missing-target refusals
passed at base `782cdd79d` (0.20.2). All 546 payload files matched source, wheel and installation.
Both modes retained the actual refusal status 1. No healthy stop, actual interruption, Windows or
real-backend latency conclusion is available yet; the prototype remains unpromoted.

## Plan

- [x] Accept [requirements R1-R6](frd.md), recording the operator's ruling (2026-11-29, Agention
      thread 2, message 6).
- [ ] Validate any phase instrumentation needed after the initial direct controls for privacy,
      package provenance, coverage, ownership and unchanged command/result behavior. Do not use the
      unpromoted collector before its outstanding safety findings are resolved.
- [ ] Record actual installed-command base timings and phase attribution on owned resources,
      separating workstation, platform, identity and conditions.
- [ ] Rebaseline after the expanded #778/#992 work lands; #936's investigation-only disposition does
      not block this effort. Do not optimize superseded source.
- [ ] Produce HLA, an observation LLD and research before any capture-to-kill or verification
      change, using the measured dominant cost to select the work.
- [ ] Independently review the design with project/complexity lanes and a focused correctness pass
      on identity, uncertainty and cancellation boundaries.
- [ ] Implement only the justified observation/latency changes, preserving exact authority, stable
      incarnation checks, deadlines, absence proof and CAS.
- [ ] Add behavioral regressions for changing PID/boot/ticks, wrong socket type or owner,
      malformed/partial observations, matching live and absent runtimes, legacy shared servers, off
      parents and interrupted completion reporting.
- [ ] Measure matching before/after actual command cases and retain original failures; do not
      substitute instrumented timing for unmodified controls.
- [ ] Update permanent identity/timeout documentation and promote a measurement harness only after
      it has earned the maintained-harness contract.
- [ ] Run required exact-head gates, private lanes, immutable package and installed-command checks
      before a complete ready handoff; receive the normal ready-triggered independent live report
      before final acceptance. The earlier measurement prerequisite remains separate and required.
- [x] Resolve the pre-existing accepted-FRD Markdownlint MD018 issue at its wrapped issue-reference
      line before PR validation, preserving the accepted R1-R6 content (formatting-only approval:
      2026-11-30, Agention thread 2, message 16; full file gate passes).
- [ ] Apply the operator's published feedback/fix budget only after the standard hour/report gate;
      resolve or escalate every material item honestly.
- [ ] Audit R1-R6, record the outcome, add the final lockfile, and retire only owned temporary
      resources while preserving scoped receipts.

## Delivery choice

Start with an accepted-requirements and measurement checkpoint on `perf/named-session-stop`. This is
a complete artifact-seeding increment intended to merge as-is, not a claim that latency work is
finished. Its normal independent handoff requests the real baseline before an optimization is
designed. The first baseline uses direct unmodified installed commands. The bespoke private
collector is not cleared for live use and is not supplied as acceptance tooling. If phase profiling
is needed to choose a response, prepare the smallest safe observational method separately; no
instrumented sample substitutes for the direct controls. Promotion still requires demonstrated
utility and the maintained-harness contract.

If the artifact checkpoint merges first, resume implementation against the landed SDD in a later
complete PR. If it remains open when the measured response is available, return it to draft before
extending it. Either way, publish and review the measurement-informed HLA/LLD before changing native
observation or verification composition. Do not publish an empty performance claim or a lockfile
while measurement or a required operator disposition is outstanding. If evidence supports no
optimization, obtain that ruling rather than redefining done.

## Post-batching baseline, 2026-11-30

Session PR1001 and agent PR1002 are merged. Main `d33989171` has exactly the final accepted
`02e3bc4f0` tree. This branch's three prepared SDD artifacts are rebased onto that main; the prior
`8fc8a5f0e` tip is preserved locally. No stop implementation or accepted requirement changes with
that rebase.

The preserved non-editable CLI now has direct provenance at merged main: all 567 source, wheel and
installed package payloads match, with isolated imports and launcher verification. Wheel SHA256:
`4c869c3d39f42f5cbe8c2a8837768578325c3f3bbb9d2efbfe49d6d19afe2780`. These are artifact facts, not
healthy timing or a completed performance rebaseline.

The private observer's final preservation response at source hash `ed8f95cc` passed its 70-case
stdlib fault matrix and three independent lanes before batching landed. Its actual missing-target
direct/control/instrumented refusals at the historical heads retain their original scope. The
post-merge review refresh found additional genuine-interruption, resource-ownership, finalization
and launcher-provenance gaps; those older private clearances are not approval for healthy live
collection. The collector remains withheld, not promoted or repaired into a supervision framework
before its usefulness is established. Original snapshots, failed oracles and scoped prior results
remain retained. Inclusive nested durations are not additive costs, and a request attempt is not
proof that a client started or a guest received a command.

### Initial independent measurement packet

- Use the exact installed merged-main build on owned disposable resources. Record actual
  workstation, backend/platform/version, identity, runtime precondition and installation proof. Keep
  ordinary `session stop NAME` separate from explicit `--jobs 1 NAME` throughout.
- Start with direct unmodified console-launcher controls. Only add separately reviewed phase
  profiling if needed to attribute an observed cost. Retain actual exit status, native
  identity/absence witnesses and original failed/interrupted attempts in either case.
- On Linux and Windows beds where available, separate healthy admin/agent, already-stopped and
  off-parent cases. Aim initially for a first-after-setup healthy sample and five repeated healthy
  controls per identity, with at least three repeated stopped/off-parent controls. Report actual
  sample counts, individual values, median and range; do not claim a broad percentile from this
  small sample or flush shared host caches to manufacture a cold run.
- Start an owned persistent Shell workload normally before each healthy stop. Verify the target
  runtime and a running neighbor before and after; keep restart/setup time outside the stop
  interval. Do not edit database/native evidence to manufacture health or use paid model calls.
- Where profiling is needed, attribute provider, secret/lock, runtime/owner, fingerprint/teardown,
  persistence and final-observation costs with fixed labels. A narrow hook is not full-path
  coverage; label every missing part explicitly. Keep raw request source, stdin, environment, secret
  values and arbitrary diagnostics out of metrics. Preserve independently redacted log bodies before
  cleanup.
- State unsupported, unselected, blocked or unmeasured cells explicitly. A missing bed is not a
  pass; a refusal or source count is not healthy latency. Preserve generous synchronous operation
  supervision and explicit uncertainty rather than terminating remote work to fit a benchmark.
- Use actual observed costs to choose the smallest useful response. Native authority, absence proof,
  CAS, legacy/off-parent and interruption contracts remain unchanged during measurement.

## Main refresh, 2026-12-01

Main advanced to `5b9e4f3f1` with Antigravity PR1005. The artifact seed is refreshed onto that main
without changing the accepted FRD or stop code. The earlier d261e9e5c independent PASS remains an
artifact-only result for its original base, not a current-main latency result. Its requested direct
ordinary-stop measurement packet was not executed; routing that separate packet remains open in
Agention thread 2, ask 6.

A newly built, non-editable current-main wheel matches all 579 source, wheel and installed payloads,
with isolated import and launcher verification. Wheel SHA256:
`88973d648c601bb84a8159d8a7651acd17f47698aab1adefbae22da0d9bfa1a5`; ordered payload SHA256:
`893395055e4beceda32a338c1d12d4acd983965089b82730defd5e67687b0bfa`. This establishes only the
refreshed artifact baseline. All earlier measurements, failures and limitations retain their actual
heads, and the bespoke observer remains withheld. No measurement, optimization or final acceptance
checkbox is completed by this refresh.

## Parallel measurement preparation: 2026-11-30

A read-only source refresh at batch candidate `165ff1b22`, compared with preserved main `782cdd79d`,
confirms that ordinary `session stop NAME` still takes its existing single-name service path. The
new explicit `--jobs 1 NAME` path is a batch operation, not an ordinary-command timing control: its
preparation, request deadlines and receipt reconciliation differ. Do not use the batch's serial
sample to stand in for an ordinary named stop measurement.

For the narrow complete, healthy dedicated-runtime case (running parent, matching incarnation, no
repair/fallback, first post-kill probe finds the stored PID absent), the source prediction remains
14 admin or 15 agent guest dispatches, plus two provider-status invocations. The extra agent call is
direct-user verification. Stable fingerprint capture still performs five ordered reads. Ordinary
teardown requests remain unbounded individually; the polling grace does not bound a blocking call.
The ordinary service path also lacks the batch's immediate phase/heartbeat reporting. These are
source facts, not measured requests, latency, Windows behavior or an accepted optimization.

The private instrumented run needs fixed-label coverage for provider preparation/status, the secret
barrier/native acquisition, initial observation/direct-user verification, socket/fingerprint/kill/
absence/cleanup, receipt CAS and final observations. Distinguish attempted `VMAccess.run` from
actually reaching the pipe transport. Existing operation-log request/result objects must not be used
as the measurement carrier: never record source, stdin, environment, values or arbitrary
diagnostics. Unmodified installed-command controls stay separate.

Analysis and preparation are permitted in parallel under the accepted FRD. This refresh does not
complete the unchecked final-stack rebaseline or live measurement tasks, move implementation ahead
of evidence, or change a native safety contract. No performance PR or improvement claim follows from
these source counts alone.
