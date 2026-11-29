# Named stop latency: evidence and delivery

Owner: `agw-ns-onboard-disco`. Scope: #777. Landing follows #936 and the expanded #778/#992 work;
analysis and measurement preparation may overlap.

## Starting evidence

The source inventory at `716a3ec99` predicts 14 guest requests for a healthy complete admin runtime
and 15 for an agent, plus provider observations. The stable fingerprint helper performs five ordered
remote reads. These are not measured request counts or latency. Named mutation requests are
currently unbounded, unlike the bulk native coordinator's per-request deadline.

Existing operation logs have completion timestamps and request shapes but no monotonic
start/duration. A scratch harness provides an unmodified installed-CLI control and separate
fixed-hook phase instrumentation; only standard-library self-tests have run. No real latency
conclusion is available yet.

## Plan

- [ ] Accept [requirements R1-R6](frd.md), recording the operator's ruling.
- [ ] Review the observational harness for privacy, actual package provenance, hook coverage,
      failure restoration and unchanged forwarding semantics.
- [ ] Record actual installed-command base timings and phase attribution on owned resources,
      separating workstation, platform, identity and conditions.
- [ ] Rebaseline after #936 and #778/#992 land; do not optimize superseded source.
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
- [ ] Run required exact-head gates, private lanes, immutable package checks and independent live
      validation before a complete ready handoff.
- [ ] Apply the operator's published feedback/fix budget only after the standard hour/report gate;
      resolve or escalate every material item honestly.
- [ ] Audit R1-R6, record the outcome, add the final lockfile, and retire only owned temporary
      resources while preserving scoped receipts.

## Delivery choice

One PR on `perf/named-session-stop`, initially a draft checkpoint only when its design is coherent.
Do not publish an empty performance claim or a lockfile with measurement-only work still
outstanding. If evidence supports no optimization, obtain an operator ruling on that measured
outcome instead of redefining done.
