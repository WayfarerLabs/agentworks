# Batch output delivery

Owner: agw-ns-onboard-disco. New independent PR from main d33989171, branch `feat/batch-output`. The
operator accepted [requirements](frd.md), append-only dots and implementation after private review
in Agention thread 4, message 4 (2026-11-30). The published feedback/fix allowance is three rounds
total for this PR, not three per stage. No scheduling/performance feature is smuggled into this
presentation change. The separate named-stop effort remains open with its own baseline-measurement
handoff. Design checkpoint and implementation use one PR, intended to merge only when the complete
output behavior is ready. Return a handed-off ready head to draft before changing it.

## Design

- [x] Inspect main's output, heartbeat and complete batch caller inventory with independent
      read-only source scouts; assess preflight concurrency constraints.
- [x] Obtain acceptance of [requirements](frd.md) and the explicit interrupted-dot response in
      [architecture](hla.md); obtain the new PR's feedback/fix allowance (2026-11-30, Agention
      thread 4, message 4: "Append-only continuation"; "Accept and implement").
- [x] Review HLA, [rendering LLD](rendering-lld.md), [migration](migration-strategy.md) and
      [research](prior-art-research.md) privately with project and complexity lanes (72a813c14;
      material findings resolved, 2026-11-30). This does not accept requirements or implement
      output.
- [x] Publish the complete design packet as recoverable WIP draft PR1010 (2026-11-30), without a
      ready or checkpoint-review signal. Operator acceptance after private review authorizes
      implementation on the same draft; no published feedback round has started.

The prior unchecked proposal for a separate green design-checkpoint handoff is superseded by the
operator's implementation direction after private review. The first formal handoff will describe a
complete green implementation; normal published-feedback wait/report gates apply from that handoff.

## Implementation

- [x] Implement shared stable target identity, final-line prefix placement, independent
      palette/severity rendering and uncolored coordinator presentation.
- [x] Migrate all preflight, worker, callback, deferred, result and cleanup output boundaries in
      both batch families, preserving selection identities across lanes.
- [x] Implement the accepted dot-line ownership rule and joined reporter behavior, including
      prompts, streams, suppression and failed/canceled disposal.
- [x] Add structural/concurrency/color/stream tests and preserve real cancellation, secret, lock,
      outcome and receipt regressions. No authored-prose pins.
- [x] Update permanent output/orchestration and operator documentation with the code.

Implementation fa12d2abd and private corrections eda2499ac include 602 focused passing tests plus
nine additional workspace-deprecation tests. Earlier failed attempts and their actual working-state
heads remain in the developer's verification handoff. Three independent private lanes reproduced and
then verified corrections for early batch errors/configuration color, request-wide manifest advisory
ownership, and real Ctrl-C during a terminating write. Exact eda2499ac project review passed 235
focused tests; complexity review passed 182 plus a two-test mutation demonstration; generic
correctness passed 164 plus the separate original manifest oracle. These overlap and are not added
together as distinct coverage. All three original findings are resolved; no new material issue.

The generic lane additionally demonstrated recoverable real-file I/O failure: a rejected newline at
a file-size limit followed by lifting that limit can leave recovered stdout on the partial line. The
project reviewer agrees this is a non-gating failed-sink limitation, not a working-stream pass. The
rendering LLD and permanent orchestration README explicitly retain this qualification and the
original phase error. No requirements are changed and no general sink-recovery mechanism is added.

## Prerequisite: 2026-12-01

The authenticated operator requires fixing #996 first (Agention thread 4, message 8); no
local-native exception is accepted. Deliver the existing native inventory/test-contract correction
separately, without filtering production inventory or changing the output requirements. Main has
advanced to 5b9e4f3f1 through Antigravity PR1005; its policy files are unchanged. Preserve all old
gate results at their actual heads rather than calling the refreshed branch validated by the old
runs.

- [x] Deliver and validate the complete #996 correction, then pick up its landed main state before
      #1010 becomes ready.
- [x] Merge current main and rerun the output change's required gates and affected private reviews,
      including actual native tests without a #996 exception.

PR1011 landed as main e05db4b0f on 2026-12-01. Its test-only correction passed 203 actual native
cases and a 16,797-pass full run before handoff. No terminal independent report was observed before
its merge; the merge is not represented as such a report. Output merge 4cbf8ec0f picks up that
actual main. Its complete tree hash equals the independently reviewed private combined tree
d96b71075: 6f7a26582dcda84682b27a609909f2d37c1f1872. This is a verified equivalence, not a claim
that a historical execution ran at a later commit.

At d96b71075, the canonical local non-integration suite returned 0: 16,843 passed, 89 skipped and
four existing SDK deprecation warnings in 998.42 seconds. JUnit reconciliation confirms all 68
historical native failures actually ran and passed, without an exception or exclusion. Project
review passed 184 focused cases; complexity passed 88; generic correctness passed 214 focused cases,
four local Antigravity cases and one independent manifest oracle, plus real Ctrl-C and PTY probes.
Counts overlap and are not summed. All three lanes are clear.

Static, full file, locked-SDD, Rulesync, website Python160/Node103, four builds and both comparisons
returned 0 at that exact tree. A fresh non-editable wheel matches all 580 source, wheel and
installed payloads, isolated import and launcher. Its real installed CLI passed 39 session and 29
agent local cases with unchanged logical database fingerprints; real PTY, NO_COLOR and redirected
renderer probes passed. No live backend or Windows workstation run is claimed by these local checks.
Raw logs, original failures and ownership/cleanup evidence remain in the session's private
namespace. The final plan-only update does not alter runtime, tests or package inputs. Its final
hosted gates and normal independent handoff are still required; no earlier result is relabelled
fresh.

## Delivery

- [x] Run project, complexity and generic correctness private reviews at one exact head, resolve
      material findings and retain original failed attempts.
- [x] Run required static, full file, policy, website and full CLI gates; bind an immutable
      installed artifact and representative installed-command checks.
- [ ] Publish a complete signed, green ready handoff to the normal separate integration-test
      pipeline, requesting actual Linux/Windows output transcripts, interleaving/cancellation and
      independently verified cleanup on owned fixtures.
- [ ] Critically read terminal reports and published feedback; perform only allowed rounds after the
      standard wait/report gate, or escalate remaining decisions.
- [ ] Audit R1-R6 and complete shared-prefix/heartbeat migration, permanent collateral and final
      cleanup. Record truthful acceptance and normal closeout state; do not recreate the other
      batching SDD's intentionally deferred lock.
