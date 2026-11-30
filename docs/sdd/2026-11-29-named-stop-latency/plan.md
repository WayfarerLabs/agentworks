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
- [ ] Review the observational harness for privacy, actual package provenance, hook coverage,
      failure restoration and unchanged forwarding semantics.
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
- [ ] Resolve the pre-existing accepted-FRD Markdownlint MD018 issue at its wrapped issue-reference
      line before PR validation, preserving the accepted R1-R6 content.
- [ ] Apply the operator's published feedback/fix budget only after the standard hour/report gate;
      resolve or escalate every material item honestly.
- [ ] Audit R1-R6, record the outcome, add the final lockfile, and retire only owned temporary
      resources while preserving scoped receipts.

## Delivery choice

One PR on `perf/named-session-stop`, initially a draft checkpoint only when its design is coherent.
Do not publish an empty performance claim or a lockfile with measurement-only work still
outstanding. If evidence supports no optimization, obtain an operator ruling on that measured
outcome instead of redefining done.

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
