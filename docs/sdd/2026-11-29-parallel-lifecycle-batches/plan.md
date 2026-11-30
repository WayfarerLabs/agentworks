# Parallel lifecycle batches: delivery plan

Owner: the operator-directed `agw-ns-onboard-disco` effort lead. Scope: #778 plus #992. Landing
order: #936 only if a supported correction is established, this effort, #777 afterward. An
unresolved #936 may sit under the operator's latest ruling; it does not block batching.
Source/design work proceeds in parallel. No existing effort's locked or owned artifacts change.

## Governing material

- [Requirements](frd.md), accepted with the dated attempt-all error-policy ruling.
- [Architecture](hla.md).
- [Execution and ownership LLD](execution-lld.md).
- [Agent incarnation LLD](agent-incarnation-lld.md).
- [Agent reinit LLD](agent-reinit-lld.md).
- [GCP power-wait LLD](provider-power-wait-lld.md).
- [Selected declaration freshness response](declaration-freshness-lld.md).
- [Research](prior-art-research.md).
- [Transition](migration-strategy.md).

## Delivery vehicle and authority

Draft PR #1001 on `feat/parallel-lifecycle-batches` is the design-review vehicle. Extend it into
complete multi-name/parallel session lifecycle, including every shared primitive it actually
consumes and the accepted GCP power-wait correction.

The implementation inventory at `b5311eb03` (2026-11-30) already spans 51 changed files and 5,085
added lines, including the SDDs, before agent reinit. Use the planned second portable stacked PR for
complete batch agent reinit so each implementation review has one complete command surface to hold.
It bases on the first branch and does not introduce a second design stream. These are independently
useful command surfaces, not an unused-framework PR followed by its first consumer. The final agent
slice carries the shared implementation acceptance audit. The SDD remains open for followup tweaks
under the operator's later lock-deferral direction below.

The first slice must receive clean material-feedback disposition before work is stacked above it.
Both slices must preserve the operator's conditional #936 ruling and keep #777 after batching. Every
SDD PR carries `sdd:parallel-lifecycle-batches`; a label/checkpoint is applied only with a pushed
coherent head and signed handoff. No `locked.md` ships in this effort while the operator's later
lock-deferral direction remains in effect.

The operator authorized up to three published PR feedback/fix iterations per PR, confirmed in
Agention thread 3, message 10. Wait at least an hour after each published handoff and for its
separate integration result for a ready implementation handoff before starting a subsequent fix
round. Draft design checkpoints request review, not a live-validation run. Private correction/review
cycles do not consume published-round budget. Do not self-merge.

## Phase 1: evidence and design

- [x] Record current command, secret, lock, mutable-state and cancellation seams at `716a3ec99`,
      revalidating the native-lock delta at `782cdd79d`; distinguish source observations from
      measured evidence (2026-11-29).
- [x] Preserve exact main `782cdd79d` (0.20.2) as a frozen base wheel and verify all 546 package
      payload files against source and installation. The operator selected "Implement, then compare"
      in Agention thread 3, message 23 (2026-11-30), moving live comparison to the normal
      independent handoff before final default selection/readiness. No measured latency is inferred
      from source.
- [x] Inventory reachable provider activation/hold lifetimes, including calls without deadlines and
      detached-wrapper ownership; record the accepted power-only synchronous GCP wait and nominal
      timeout tradeoff (2026-11-29, Agention thread 3, messages 13 and 17).
- [x] Obtain operator acceptance of FRD R1-R8 and record the actual ruling, including common-setup
      abort, attempt-all target execution and three feedback/fix rounds per PR (2026-11-29, Agention
      thread 3, message 10).
- [x] Independently review the architecture, execution boundary, migration and validation matrix
      with project and complexity lanes at `63f96784a`, followed by scoped GCP implementation
      reviews at `6737384b3` (2026-11-29). The live-baseline gate is not waived by these reviews.
- [x] Add a generic correctness/security lane for ownership and secret lifetime at `d82ae3121`,
      including adversarial verification of the final-observation race and native-set ownership;
      review the new GCP implementation separately at `6737384b3` (2026-11-29).
- [x] Publish the complete draft artifacts at `8aa543b0e` as draft PR #1001, with a signed
      checkpoint handoff and `review-requested` (2026-11-30, 00:08:35 UTC). Hosted checks, including
      Windows, passed. This checkpoint does not claim complete batch implementation or live
      validation.
- [x] Inspect checkpoint feedback after the required one-hour window (2026-11-30, 01:10 UTC). No
      published comments or reviews had arrived; no published fix round was consumed. This is not an
      implementation approval or a waiver of the later independent validation.
- [x] Revalidate against merged native-lock simplification at `782cdd79d`, preserving public
      builders, full-mode rechecks, owner-thread release, spelled paths and covered-workspace
      membership behavior without restoring removed grant entities or guest walks (2026-11-29).

Definition of done: accepted requirements, no unresolved material design finding, and a reviewed
concrete architecture that delivers the full operator surface.

## Phase 2: complete session lifecycle batches

- [x] Implement multi-name start/stop/restart alongside the existing bulk filters, with one
      planned-set consent and preserved per-target policy/modifiers (`b5311eb03`, 2026-11-30).
- [x] Implement the caller-owned GCP power wait, shared safe classification and permanent timeout
      documentation at `6737384b3`, preserving the other hard-wall consumers and no-compensation
      behavior; 416 focused tests pass after removing six redundant cases (2026-11-29). Live GCP
      validation remains part of the later handoff gate.
- [x] Replace the explicit lifecycle family-union lifetime with target ownership, preserving
      separate VM/console reconciliation behavior and its tests (`299f77542`, 2026-11-30).
- [x] Integrate independent start/restart execution and harness-state persistence with the shared
      interaction and admission contracts, including coordinator-admitted target-only value
      projections (`299f77542`, 2026-11-30).
- [x] Integrate dedicated teardown with the one job budget, preserving immutable authority,
      caller-side receipts/CAS, serial legacy ordering and bulk admin access (`6ead42473` and
      `b04ce125e`, 2026-11-30).
- [x] Add behavioral coverage for runtime replacement, off-parent, uncertain transport, common-setup
      abort, attempt-all execution after target failure and interruption/reporting boundaries
      without native retries. Component runs include 231 owned runtime tests, 356 focused
      CLI/adapter tests, 44 integrated direct-adapter tests and 38 final core tests (2026-11-30).
      These runs are not full-suite or live validation.
- [x] Remove the replaced bulk family branch, obsolete dedicated executor and unused plural
      restart-consent branch; preserve ordinary single-name and reconciliation paths (`6ead42473`
      and `8311c73b8`, 2026-11-30).
- [x] Update completions, CLI/service names, guides and permanent architecture alongside their
      implementation (`88f5426aa`, `299f77542` and `cfff93cdb`, 2026-11-30).
- [x] Run exact-head full gates, private project/complexity/correctness reviews, installed-package
      checks and separate Linux/Windows real-backend validation.
- [x] Through the normal independent handoff, compare the preserved base and candidate with basic
      matched serial/parallel samples; record state, sample counts and any dominant shared wait. Use
      that evidence to confirm the conservative default, not to build a tuning framework.

Private validation checkpoint (2026-11-30): the frozen `deb9834d0` full CLI run returned 16,043
passed, 79 failed and 88 skipped. The 68 Claude native-plugin failures have exactly the established
issue #996 baseline node IDs. Nine change-related failures and two separate-environment launcher
failures were investigated separately, not hidden by a baseline exception. Corrections at
`8874bb175` and `a33cba081` preserve planned-set consent and fresh absence proof, update the actual
public CLI seams, and route worker database opens through current-schema inspection and canonical
safe-open without worker migration. The focused CLI run passed 256 tests with four PowerShell skips;
the focused runtime/safety run passed 93 tests. Five Windows-marked database cases passed on Linux,
not on a Windows workstation. A new exact-head full run and bound private re-review remain required.

The `deb9834d0` non-editable wheel passed all 555 source/wheel/installation payload comparisons and
27 actual local CLI grammar/refusal cases with no live targets, no logical database change and no
operation log. These results establish that artifact's local behavior, not a later head, healthy
runtime execution, Windows coverage or latency. Its first scratch acceptance attempt omitted config
initialization and correctly refused; the corrected harness explicitly initializes an isolated
config and disposable key pair. Both raw observations are retained. At that checkpoint, disposition
of the #996 implementation baseline remained an operator question, answered by the later ruling
recorded below.

Definition of done: all three session commands deliver the same explicit batch contract, without
regressions to resume, force-new, intent, identity, teardown or single-name behavior. No hidden
nested concurrency exceeds the requested cap.

### Historical handoff and first fix round

Session head `994799401` completed all hosted CI and three private source reviews. Its full local
selection recorded 16,059 passed, 68 failed and 88 skipped; exact failed IDs matched issue #996. The
operator accepted that narrow implementation exception in Agention thread 3, message 43, not an
unqualified local-green claim. The non-editable wheel passed 555 payload comparisons and 27 local
installed cases. The ready handoff was 2026-11-30 at 02:34:35 UTC.

Four later source findings returned #1001 to draft unchanged: selected declaration freshness and
three frozen-result cleanup/reporting boundaries. They are not observed live leaks. The operator
required waiting for the independent report (thread 3, message 63). That terminal report was posted
at 04:48:35 UTC, ending on return to draft. The lead's subsequent pending-report updates were wrong.
On reading the report, both it and the hour gate are satisfied; authorized fix round 1/3 is active.

The historical Linux/remote-Lima and Windows-Server/WSL observations remain useful at their own
head, not final clearance. Preserve the session-disappearance observation that has not been
reproduced, cancelled admin/mixed replay and base timing, GCP bootstrap-before-power gap, initial
website focus failure and missing operation-log bodies. None establishes a new product fix or
corrected-head coverage.

- [x] Adopt the selected declaration response with coherent inputs and structural held checks before
      provider/guest work and terminal success.
- [x] Preserve frozen statuses/reasons/logs across worker/native/DB/coordinator cleanup and late
      reporter exit, without allowing late success-coded control to hide known failures.
- [x] Re-run three pinned private review lanes, complete exact-head gates, artifact provenance and
      installed-command checks before a new ready handoff.
- [x] Receive the new normal independent final assessment; carry the historical observations and
      coverage gaps into its validation focus without claiming a cause or erasing failed evidence.

Private round-1 source checkpoint (2026-11-30): all three pinned review lanes clear `b4bd01b93`. The
first correction passed 332 focused tests in 44.48 seconds; the stop-preparation followup passed 89
focused cases and two final oracle cases separately. Both before-fix and temporary bypass runs
caught the missed preparation fence through external I/O, repair-write and log counters. Their
original failures are retained; temporary plugins and bytecode are removed. Full typing passes 1,227
files and the full source/file/rulesync/SDD gates pass at this pin. The complete local test
selection, new installed artifact, exact final CI and new independent assessment remain pending. The
next commit records only these milestones; it is not a runtime correction or final acceptance.

The complete `6414364b0` local gate subsequently returned 16,100 passed, 77 failed, 89 skipped, four
warnings and three errors. Exact comparison found the 68 issue #996 nodes plus 12 additional nodes;
no exception covers those additional failures. Hosted Python jobs independently found five
integration boundaries: four fixture configs lacked the source path required by coherent manifest
loading, and the new held verification caller bypassed the request-loader convention. The bounded
correction at `2348d4760` keeps assertions and the guard allowlist unchanged, supplies explicit
fixture paths, and uses the existing quiet request loader. Its surrounding selection passed 161
cases, a separate focused selection passed 14, and full typing passed 1,227 files.

Seven other local nodes encountered sandbox filesystem/group restrictions. On unchanged source, the
normal-permission diagnostic selection passed all 180 cases, including all seven. Original full-gate
failures remain retained; this is not a whole-gate pass or a broadened exception. A new three-lane
source review and complete normal-permission gate remain required before handoff.

Main then advanced to `6b6104713` with batch session reconciliation (#1003) and interpolation
closeout (#1004). Merge `ab081660b` preserves both command surfaces: reconcile retains its singular
name or filtered `--all`, stored-target family workflow and independent failure policy; lifecycle
commands retain variadic names, jobs, consent and target-owned dispatch. Completion mappings and the
reference distinguish them. The optional coherent-manifest path and strict default session selection
remain intact. The other effort's locked interpolation artifacts are unchanged from main.

The fresh main base is preserved separately: its non-editable wheel SHA-256 is
`3a090dacfc729bfd209c1e93e3ef3725e870a3ad98fc4362e5758c8eee12d986`, with all 546
source/wheel/install payloads matching. The earlier base artifacts remain historical measurements,
not the primary base for a new comparison. The composed head still requires fresh reviews, full
gates and installed/live acceptance; neither the merge nor the base-artifact proof supplies those
results.

The composed session head `8aef6ca77` subsequently passed all ten hosted CI jobs and its complete
normal-permission local selection recorded 16,144 passed, 68 failed, 88 skipped and four existing
SDK warnings. The exact failed-node comparison matched only the authorized issue #996 baseline. Its
wheel matched all 556 source/wheel/install payloads and passed 39 installed CLI invocations,
including 33 post-setup logical-state checks. These are historical results at that head, not
clearance for later composition.

Before the next ready handoff, main advanced again to `0d9aa2fe8` with native npm initialization
(#902). Merge `c44299023` imports its initializer and account-bound npm/profile implementation
unchanged. Agent reinit must forward the effective VM `mise_enabled` flag through the shared
ordinary/batch executor; both routes need the stored-VM-overlay regression. No new batch npm model
or secret environment injection is introduced. Fresh exact-head gates, private reviews and installed
artifacts are required for both composed PRs. The superseded agent full-test attempt ended
deliberately with exit 2 after 3,284 passes and five skips; it is not a full-suite pass.

### Fresh independent report and second fix round

The first corrected ready head `8642699a8` passed all ten hosted CI jobs and the exact local
selection recorded 16,349 passed, 68 exact-baseline failures, 88 skipped and four existing SDK
warnings. All three private lanes were clear, 559 package payloads matched, and 39 installed CLI
cases completed with unchanged logical state. The ready event was 2026-11-30 at 10:50:07 UTC.

The fresh terminal integration report arrived at 12:48:54 UTC. It drove real Linux/remote-Lima,
Windows-Server/WSL2 and Linux/GCP operations, including cancellation uncertainty with recovery,
admin/mixed/legacy selections and retained operation-log bodies. Matched single-sample comparisons
showed candidate default-four stop/start/restart at 11.236/25.823/27.032 seconds against ordinary
base sequential 34.313/62.640/78.154 seconds. This supports the conservative default but is not a
statistical performance claim. Windows independent-parent batching remained blocked by a shared WSL
network failure, and GCP exceptional waits were not live-driven.

One changed-scope defect requires correction: stopped-parent batch launch observes the guest and
prepares gate/provider access before its known refusal. Authorized round 2/3 starts after the
terminal report and elapsed hour, returning the PR to draft before source changes. The exact-base
Windows console/member-loss reproduction strengthens investigation-only #936, not a batching
root-cause or speculative persistence correction. The unrelated shared WSL network cause remains
unresolved; neither finding expands this round's implementation scope.

- [x] Critically read the fresh report and preserve its measured coverage, gaps and pre-existing
      findings; publish the bounded round-2 response before changing the ready head (2026-11-30).
- [x] Exclude stopped-parent launch targets from guest observation and gate/provider preparation,
      preserving accepted child intent/declarations, freshness checks and eligible peers. Nine
      before-fix cases fail on unwanted work; the corrected surrounding selection passes 73 cases,
      including ten stopped-parent cases (2026-11-30).
- [x] Complete three pinned private review lanes, exact-head full gates, installed artifact checks
      and hosted CI, then publish the whole round with a new ready handoff.
- [x] Receive the new independent assessment at the corrected head before final session acceptance.

The initial private round-2 review at `1b043e1f1` found an entry-path bypass: explicit batch restart
with a replacement spec observed the guest before common preparation. The followup skips that
observation only for batches under stopped-desired parents, preserving ordinary restart consent.
Expanded spec tests reproduce both apparent-stopped and apparent-running bypasses before the fix;
the corrected selection passes 107 cases, including existing spec and ordinary restart consent. The
superseded complete test attempt was deliberately interrupted with exit 2 after 863 passes and four
skips, not reported as a full pass. Fresh corrected-head review and gates remain required.

Those round-2 followups completed at `441215a2d`: all ten hosted jobs pass, the full
source-equivalent local run has 16,362 passes and only the exact 68 authorized baseline failures,
and all 559 installed payloads match. The fresh independent report at 14:09:54 UTC recommends
MERGE_AS_IS after 12 real stopped-parent/mixed/spec cases and a complete source review. The lead
accepted its scoped evidence; parent source remains unchanged, with two of three published fix
rounds used. Broader Windows/GCP observations remain bound to their reported builds, not relabelled
as fresh executions.

## Phase 3: complete batch agent reinit

- [x] Complete and independently review the agent incarnation response to the operator's dated
      ruling, including safe schema migration, lifecycle/restore identity semantics and prepared
      operation fencing while preserving the name primary key (`45bfa1164`, 2026-11-30). Project and
      complexity reviews converged after removing unused supplied-ID/model-generation APIs.
- [x] Converge the concrete shared-path reinit execution response (`a3eb332de`, 2026-11-30),
      resolving the terminal-request/late-grant compatibility conflict and moving batch SSH-config
      refresh to one common prerequisite. These are design results, not implemented behavior.
- [x] Implement and test the persisted incarnation identity through every applicable row, creation,
      rename, restore, serialization and recheck path; retain canonical database safety and cover
      same-name replacement with unchanged route/declarations.
- [x] Extract reinit preparation/execution while keeping ordinary single-target behavior and
      intent-retention/retry tests green.
- [x] Implement explicit names and bulk VM/template/inheritance selection; validate the complete
      deterministic set and one-target-only modifiers.
- [x] Implement one confirmation, all-or-nothing distinct-secret resolution and scoped
      source-disabled target values, with cache disposal on every exit.
- [x] Implement bounded conflict-aware admission, actual per-target native sets and fresh
      identity/declaration/request checks and --jobs, without peer-failure admission barriers.
- [x] Implement independent DB/node/harness/log ownership, target-labelled output and cooperative
      active-I/O cancellation with drain/recovery semantics.
- [x] Converge and implement the [declaration freshness response](declaration-freshness-lld.md):
      coherent manifest inputs, selected dependency/composition evidence and held comparison before
      provider/guest work and terminal success, without extra secret reads or unrelated-target
      invalidation. Cover ordinary and batch reinit and re-review the complete candidate.
- [x] Cover shared guest file/account contention, external busy targets, common setup failures,
      interrupted work and per-target result/log reporting.
- [x] Ship matching service/API names, CLI help, all shell completions, guide teaching, command
      reference and permanent execution/secret documentation.
- [x] Run required exact-head gates, private lanes, package provenance checks and installed-CLI
      acceptance before marking the PR ready with its complete signed handoff.
- [x] Receive and critically read the normal ready-triggered separate live/Windows report and basic
      matched timing before final acceptance; preserve actual gaps and apply authorized feedback
      rounds rather than treating the ready transition as a live pass.

Private implementation checkpoint (2026-11-30): identity, backend and CLI/collateral units are
integrated. The `ab6463eee` draft push is recoverable WIP, not a handoff; its hosted Windows job
passed and the remaining full Python jobs are still running. The later private `f16fe4c9f` candidate
includes selected structural declaration evidence and cleanup diagnostics that preserve held target
outcomes. The new freshness selection passed 18 cases and the controlled real-release/ facade-close
fault selection passed six. The preceding combined selection had 144 passes and one new
readiness-owner assertion failure; that assertion was corrected and passed in the 18-case run. No
full combined suite, final whole-candidate review or live result is inferred from those focused
runs. Three final pinned private lanes, exact gates, installed artifact verification and the normal
independent live handoff remain required. No SDD lock or completed live-acceptance claim is added.

Final focused implementation checkpoint: source `7498e15db` passed 151 selected regression cases;
the following test-only `d675af898` strengthens refusal oracles with unconditional external I/O
counters and passed the 24-case freshness/cleanup selection. Full typing passed 1,240 files. The
checked implementation items above record code and focused behavioral coverage, not the separate
whole-candidate gates, private review, shared-guest timing or live/Windows acceptance still
unchecked below. The 239-case positive CLI/completion run used the actual combined service, with
five PowerShell skips; no temporary API stub supplied those results.

Further private quality corrections (2026-11-30): the actual-dispatch/reporter-exit selection
reproduced missing aggregation before its fix, then the 78-case regression selection passed in
159.43 seconds. Negative controls also demonstrated the schema and two common-preparation refusal
oracles, now checked through external attempt counters rather than caught assertions. The final
three affected oracle cases passed in 2.60 seconds. A subsequent combined fault exposed a late
success-coded exit overriding a known target failure; source `a35d0762b` corrects that precedence,
and its 17 actual-dispatch/control cases passed in 38.37 seconds with full typing clean.

The local whole-suite attempts at `ba9e33d53` and `c288383ec` were deliberately interrupted for
these corrections: respectively 494 passed/four skipped and 333 passed, both exit 2. Neither is a
full-gate pass. The latter head's typing, Python lint/format, full file lint, generated-policy and
locked-SDD gates passed. At that checkpoint, complete corrected-head review, full gates and
installed acceptance remained pending. The original parent report was subsequently received; current
stack acceptance still requires a fresh ready-triggered assessment.

Native npm composition checkpoint: worker `469b1040f` relocates main's effective VM `mise_enabled`
forwarding into the one shared ordinary/batch reinit executor. Both stored-VM-overlay routes failed
before the adapter and pass after it. The focused surrounding selection recorded 308 passes and
seven npm fixture setup errors: the private HOME could not select a runtime through the host's mise
shim. Using the existing direct Node 24.18.0/npm 11.16.0 runtime, those npm cases recorded six
passes and one unchanged capability skip requiring npm 11.17.0. No fixture, test skip or installed
tool was changed. Full worker typing passed 1,254 files. The official child is now rebased onto
parent `b1d7ba417`; these focused worker results are not final composed-head gates.

Parent round-2 composition (2026-11-30): the local agent candidate is rebased onto `441215a2d`,
including the stopped-parent session preflight and explicit spec/restart correction. The 34-commit
range comparison preserves the agent production/test patches; only SDD hunk context changes around
the inherited round-2 journal. The earlier `da8faf888` complete local suite recorded 16,545 passes,
68 exact authorized baseline failures, 89 skips and four existing SDK warnings; its package and
installed acceptance passed at that historical head. Those results do not substitute for fresh
composed-head gates. Agent publication still awaits the separate authenticated destination grant; no
denied push has been retried, and no live or hosted current-head pass is claimed.

### Initial agent handoff and first acceptance followup

The operator authorized the two named origin publication branches in authenticated Agention message
100 on 2026-11-30. The complete `72a6504be` candidate was then pushed with explicit leases, with no
unrelated files or credentials. All three private lanes clear that head; its full local selection
records 16,558 passed, 68 exact authorized baseline failures, 89 skipped and four existing SDK
warnings (exit 1). All ten fresh hosted CI jobs pass, including Windows 864 passed/23 skipped. The
installed wheel matches 567 source/wheel/install payloads; 29 agent plus 39 inherited session CLI
cases pass. The initial ready event is 15:46:10 UTC; published agent fix cycles used then: zero.

The terminal independent report at 17:06:08 UTC recommends MERGE_AS_IS with real Linux/remote-Lima
coverage of selection, actual resolver/backend counts, shared-VM/workspace overlap, native-busy peer
progress, terminal declaration/incarnation fences, partial failure and recovery. One matched
four-agent sample takes 79.806 seconds serial versus 27.038 at default concurrency; actual setup
intervals witness all six concurrent pairs. This supports the conservative default, not a general
benchmark claim. All 66 closed raw operation-log bodies were retained before verified cleanup.

Preserve its qualifications: the full local invocation exits 1 with 49 failures, 16,899 passes and
147 skips. Unchanged reruns correct 47 Git-config-environment fixture failures and two source-local
editable-layout failures, yielding a qualified aggregate of 16,948 passes/147 skips, not a green
full invocation. The stronger prompt-remote-hook-disappearance oracle also failed: all 30 local SSH
clients ended, while a delivered finite guest hook survived initial probes before later exiting.
Later ordinary recovery passed. This is not silently credited as remote rollback or a product fix.

The lead accepts that measured Linux evidence but does not waive R8: no candidate
Windows-workstation live lane was selected. Hosted Windows unit checks and older parent live results
do not supply new agent live coverage. Authorized feedback/validation cycle 1/3 returns the PR to
draft after both the hour and terminal-report gates, updates this owned evidence plan without
changing product code, then re-hands off for the remaining normal Windows lane. No surrogate tester
or inventory request.

- [x] Complete the required Windows-workstation installed/native-lock agent validation, retaining
      existing Linux evidence at its actual head and every fixture/platform qualification.
- [x] Re-run bound private review and applicable exact-head gates for this evidence-only update,
      then publish the complete followup with a new ready event.
- [x] Receive the followup assessment and finish the shared-SDD evidence audit before locking.

The evidence-only `e97bc255a` followup passed all ten fresh hosted jobs and its bound private
project/complexity lanes, then returned ready at 17:38:26 UTC. Its independently built wheel is
byte-identical to `72a6504be`. The terminal report at 19:04:29 UTC recommends MERGE_AS_IS, with a
fresh full unit invocation exiting 0 (16,948 passed/147 skipped) and actual Windows Server/NTFS,
PowerShell 5.1/7.7 and Python 3.12.16 execution against Proxmox 8.4.21. Real native account
contention, independent peer progress and 7.993 seconds of two-agent setup overlap close the R8
Windows gap. The Windows fixture's initial missing PATHEXT failure and corrected unchanged-code run
remain explicit; other platform/workstation cells are not implied passes.

The [final evidence audit](acceptance-audit.md) records the operative R1-R8 and dated rulings,
observed timings, exact source/artifact/gate provenance, preserved failures and cancellation limits,
cleanup and permanent homes. The lead accepts this measured coverage without requiring another
product-code fix. The hour and terminal-report gates both elapsed before documentation closeout
cycle 2/3 began. No accepted requirement or executable code changes in that closeout. A stale
permanent stop-orchestration paragraph was corrected during private review; because its README is
packaged, final artifact proof must measure the documentation delta rather than assume whole-wheel
identity with e97.

Definition of done: a complete useful agent batch command, no unused scheduler or placeholder worker
behavior, ordinary single-target compatibility, and honest full-surface validation. Source-parity
evidence identifies the actual artifact.

## Acceptance matrix

| Boundary                        | Required evidence                                                                                                              |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Selection and grammar           | Service and CLI tests, actual installed multi-name/CSV/invalid requests, bash/zsh/PowerShell completion checks                 |
| Secret union and setup abort    | Counting source fixtures, no target dispatch after common failures, scoped canaries, actual CLI controls, no persistent values |
| Independent/conflicting targets | Barrier-driven behavioral tests and actual native lock holders across processes                                                |
| Per-target state ownership      | Real SQLite and native locks, worker contexts, declaration replacement and harness state tests                                 |
| Active cancellation             | Owned child I/O, queued and running targets, post-effect receipt/recovery, Windows client process observations                 |
| Guest shared points             | Measured file/account lock waits during a real same-VM parallel reinit batch                                                   |
| Performance                     | Recorded serial/parallel sample counts and phase/end-to-end distributions; no safety assertion based on timing alone           |
| Platform/workstation            | Linux and Windows workstation CLI; remote Lima and WSL2 where the independent bed reaches them; every gap named                |
| Packaging                       | Frozen non-editable artifact, imported-source provenance and payload/record parity at the exact reviewed head                  |

## Phase 4: handoff and closeout

- [x] Revalidate the dependent agent branch after adopting corrected parent `441215a2d` before its
      final merge-intent handoff. The historical parent report is received; current independent
      acceptance still needs a fresh ready event. Prior agent gates describe their original tested
      head, not this new stack.
- [x] Critically read each published review and independent integration report; batch authorized
      fixes only after the wait/report gate, preserving scope.
- [x] Re-run the bound private lanes and exact-head validation after each changed handoff, and
      resolve only threads with nothing still owed.
- [x] Audit every R1-R8 requirement against actual current evidence and track any unresolved issue
      rather than calling partial implementation complete.
- [x] Promote surviving contracts into permanent homes and add an honest lockfile in the final
      implementation PR with no premature completion boxes.
- [x] Confirm the completed implementation handoffs at session `441215a2d` and agent `e97bc255a` are
      pushed, CI-green, conflict-free and independently MERGE_AS_IS against their stated bases;
      preserve bottom-up landing and the operator's merge authority.
- [x] Retire completed disposable local fixtures after independent process/socket checks; retain
      receipts, wheels and active source/review worktrees while this session's remaining goal runs.
      Keep Agention matters actionable for the pending merges, #936 investigation and #777 followup.

The checkboxes record completed implementation/acceptance milestones at their stated heads, not
future validation results. Final documentation closeout still follows the normal bound private
review, exact-state gates and signed ready handoff before it is offered to merge. That delivery does
not require another product feature or alter the accepted evidence audit. No self-merge.

### Operator lock deferral, 2026-11-30

After the c65 handoff, the operator directed this session to hold off locking the SDD so that issues
can receive followup tweaks. Accordingly, `locked.md` is removed before merge and the SDD stays
open; completed implementation acceptance is unchanged. The checked lock-creation milestone above
records work that happened before this direction and is superseded only as to shipping the lock.
Do not recreate it automatically during this handoff or on merge.
