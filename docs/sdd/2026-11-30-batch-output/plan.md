# Batch output delivery

Owner: agw-ns-onboard-disco. New independent PR from main d33989171, branch `feat/batch-output`. The
operator's numbered 2026-11-30 output requirements govern scope; the draft FRD records them for
acceptance. No scheduling/performance feature is smuggled into this presentation change. The
separate named-stop effort remains open with its own baseline-measurement handoff. Design checkpoint
and implementation use one PR, intended to merge only when the complete output behavior is ready.
Return a handed-off ready head to draft before changing it.

## Design

- [x] Inspect main's output, heartbeat and complete batch caller inventory with independent
      read-only source scouts; assess preflight concurrency constraints.
- [ ] Obtain acceptance of [requirements](frd.md) and the explicit interrupted-dot response in
      [architecture](hla.md); obtain the new PR's feedback/fix allowance.
- [x] Review HLA, [rendering LLD](rendering-lld.md), [migration](migration-strategy.md) and
      [research](prior-art-research.md) privately with project and complexity lanes (72a813c14;
      material findings resolved, 2026-11-30). This does not accept requirements or implement
      output.
- [ ] Publish a coherent green draft design checkpoint; use only the operator's authorized published
      feedback rounds and normal wait/report gate.

## Implementation

- [ ] Implement shared stable target identity, final-line prefix placement, independent
      palette/severity rendering and uncolored coordinator presentation.
- [ ] Migrate all preflight, worker, callback, deferred, result and cleanup output boundaries in
      both batch families, preserving selection identities across lanes.
- [ ] Implement the accepted dot-line ownership rule and joined reporter behavior, including
      prompts, streams, suppression and failed/canceled disposal.
- [ ] Add structural/concurrency/color/stream tests and preserve real cancellation, secret, lock,
      outcome and receipt regressions. No authored-prose pins.
- [ ] Update permanent output/orchestration and operator documentation with the code.

## Delivery

- [ ] Run project, complexity and generic correctness private reviews at one exact head, resolve
      material findings and retain original failed attempts.
- [ ] Run required static, full file, policy, website and full CLI gates; bind an immutable
      installed artifact and representative installed-command checks.
- [ ] Publish a complete signed, green ready handoff to the normal separate integration-test
      pipeline, requesting actual Linux/Windows output transcripts, interleaving/cancellation and
      independently verified cleanup on owned fixtures.
- [ ] Critically read terminal reports and published feedback; perform only allowed rounds after the
      standard wait/report gate, or escalate remaining decisions.
- [ ] Audit R1-R6 and complete shared-prefix/heartbeat migration, permanent collateral and final
      cleanup. Record truthful acceptance and normal closeout state; do not recreate the other
      batching SDD's intentionally deferred lock.
