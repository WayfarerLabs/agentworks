# macOS Keychain plan

## Delivery and definition of done

One independent feature branch from `main` and one PR deliver this backend. Requirements were
accepted in Agention thread `#159`, message 5. The lead owns architecture, sequencing, and this
plan; implementation follows that acceptance. Keep the SDD unlocked while work remains.

Completion requires accepted behavior, matching permanent collateral, green required checks, clean
private review, a complete published PR-level review, live macOS evidence and disposition, and
operator confirmation of working support. The overall secret goal additionally includes the other
separately delivered backends and final operator confirmation.

## Design

- [x] Obtain authenticated requirements acceptance and SDD designation.
- [x] Complete repository and primary Apple API/source research without reading real keychains.
- [x] Review the proposed FRD, architecture, research, and plan at one pinned artifact head.
- [x] Publish a draft SDD checkpoint for review before implementation handoff.

## Implementation

- [x] Add portable plugin registration, typed source/mapping models, offline readiness, and lookup
      description through the current backend contract.
- [x] Add the isolated native worker, exact ABI bindings and ownership, interaction policy, typed
      native outcomes, and exact text handling.
- [x] Add bounded parent execution, strict value-free preview/result protocol, cancellation, pipe
      containment, and cleanup.
- [x] Update permanent operator collateral and add meaningful portability, protocol, deadline,
      resolver, and native-boundary tests.

## Validation and delivery

Follow the repository's `agentic-dev-process` and `integration-testing` skills for gates, private
lanes, exact green handoffs, independent PR-level/live validation and feedback batching. The
operator's continuing goal permits up to three feedback/fix rounds per PR. This checklist records
backend-specific evidence rather than restating that procedure.

- [x] Recheck current main and pending PR #1080 before implementation handoff; use only the actual
      shared closed results and declared-files contracts, or record an explicit predecessor.
- [x] Exercise one provider-backed name shared by environment and file references, exact multiline
      UTF-8 bytes, secret-level encoding, rotation on reapplication and unchanged version/address
      behavior. Reuse shared declared-files tests for lifecycle and selected-identifier persistence.
- [x] Confirm static inspection performs no provider work and records/logs contain no plaintext or
      persisted secret digest. Selection evidence is historical, not a provider-drift query.
- [ ] Receive backend-specific live evidence and disposition with explicit workstation, identity,
      provider/error coverage and remaining gaps. No mock-only live-success claim.
- [ ] Establish merge readiness and record authenticated operator confirmation of working support.
- [ ] Complete reviewed closeout and lock only when this backend effort is actually done.

## Proposal feedback round 1, 2026-12-24

The initial checkpoint received its private document reviews and publication in November. The
December 23 published complexity review and the operator's December 24 request to align with PRs
1046, 1080, 1081 and 1082 form this round's fixed batch. The initial reporting window has elapsed.
`review-requested` is removed during revision. This is one of three authorized rounds; requirements
acceptance remains pending and no implementation has begun. The revised response preserves the
proposed capabilities and records scope-cut suggestions for the operator rather than silently
implementing a narrower backend.

- [x] Complete the revised proposal's private project/complexity reviews and documentation gates,
      and record the operator acceptance authorizing implementation.
- [x] Publish one coherent implementation handoff after the accepted scope, full gates and private
      code reviews converge.

Independent project and complexity lanes cleared the revised proposal at `4811ea51a` against main
`54ba3adcd`. Their optional wording corrections are incorporated. File-quality, relative-link,
typography, diff and locked-SDD checks pass; no runtime tests or provider operation are claimed for
this documentation-only revision. The final review-record update changes no implementation. CI and
the coherent checkpoint handoff remain pending.

## Operator acceptance, 2026-12-24

The operator accepted this SDD in authenticated Agention thread `#159`, message 5, including the
interpreter-level native approval consequences. The earlier acceptance-pending text records the
checkpoint before that decision. The accepted requirements and current architecture now govern
implementation under the continuing separate-PR and feedback/fix-round authorization.

## Implementation evidence, 2026-12-24

The implementation is integrated at `3aedcb68c4ab9dfdfc3c043812adb18133110811`. The delegate reports
102 focused backend, protocol, native-boundary and consumer tests passing, plus 304 shared plugin,
conformance, guide and sample tests. Full CLI typing, Ruff and formatting checks pass. These are
portable tests using synthetic native results and real child-process boundaries, not evidence of a
live macOS lookup. Full required lead gates and the independent private code-review lanes remain in
progress before a Ready handoff.

Current main is `54ba3adcd229599fdfd35a210d8496c4d6eeb3fd`, including PRs 1046, 1081 and 1082. PR
1080 remains unmerged at `4e7271d6df2d46a30fa842b4cb07658816373a3c`; the backend uses the actual
shared result types on main. The consumer tests exercise the existing shared resolver and
`PreparedFiles` directly, including one lookup for environment/file references, exact UTF-8 bytes,
base64 encoding once, rotation in a new operation and no dynamic selected identifier for this
explicit-address backend. Existing declared-file tests retain ownership of persistence and lifecycle
behavior. Live macOS coverage, its disposition and operator working confirmation remain open.

## Private implementation review, 2026-12-24

At `6fcf7196e`, the project lane reproduced two contract defects: the parent returned a core-only
failure reason for worker failures, and it did not subtract request preparation time before
launching the worker. It also found the required Apple administration link missing from permanent
guidance. The lead corrected all three: worker failures return legal `EXTERNAL`, IPC rejects
core-only failure reasons, exhausted preparation budgets prevent launch and the child receives only
the remaining timeout. Permanent guidance now links Apple's Keychain Access guide.

The complexity lane found no additional material issue. Its optional removal of blanket Windows
selection from mock-only worker and consumer tests is included; native/process cases retain their
selection. The child clock remains because it prevents additional native lookups after its own batch
deadline. The corrected code passes 111 focused tests, including shared-resolver validation of
worker failures and shrinking-budget regressions. Full gates and the private follow-up lanes remain
open; this private correction is not a published feedback/fix round.

The generic correctness lane then reproduced incomplete child cleanup after real SIGINT at
`9d4981cd2`: three isolated synthetic runs propagated cancellation but left the killed child as a
zombie until explicitly waited on. The separate repair `308325c0f` replaces `subprocess.run` with a
small standard `Popen`/`communicate` helper that kills and waits on exceptional exits and closes the
private pipes. Launch time also reduces the remaining timeout. All 122 Keychain tests now pass
locally, including actual SIGINT/reaping, real child timeout, protocol and cleanup regressions.
Exact-head private follow-up and full validation remain open. The original implementation tree is
unchanged while its separate full-suite baseline run completes.

The same verified defect in AWS's native credential process justifies shared helper `5ef75a87d`.
Keychain repair `7464edb1f` imports it and removes the duplicate local runner and lifecycle tests.
The neutral helper has exactly the two real input shapes: private batch bytes and closed stdin. Its
shared tests exercise EOF, actual SIGINT/reaping, timeout, launch budget and cleanup for both; 127
combined Keychain/shared-process tests pass, with scoped typing and Ruff checks. This is a small
shared lifetime, not a plugin process framework. Exact-head follow-up and full/live validation are
still required before final disposition.

The operator accepted the expanded scope before another proposal-checkpoint signal was needed; this
round now ends with the complete implementation handoff. Portable consumer/privacy checks above
record local contract evidence. Live provider evidence and operator working confirmation remain
separate unchecked requirements.

The full local non-integration baseline at `3aedcb68c` completed with 18,464 passes, 97 skips and
three failures in unchanged log-name, Zsh-completion and database-concurrency tests. All three pass
in isolation on main `54ba3adcd`; that does not make the full run green. The log-name fixture
spanned two timestamp seconds, and the other failures hit existing startup/event timeouts. The
website suite passes all 160 Python and 103 Node tests, both site bases build deterministically, and
Rulesync/locked-SDD checks pass. Its file lint scanned local tool-cache contents; clean lead tree
checks, rather than that contaminated scan, determine file quality. Exact final-head required CI
remains a handoff gate.

## Implementation handoff and feedback round 2, 2026-12-25

Round 1 ended with the complete Ready handoff at `e07f3279e77a5551d71218ce14dde9bf3e21e6d9`. All 14
required checks passed, including the three Linux Python versions, Windows and CodeQL. Project,
complexity and generic private lanes cleared that exact head, with 127 Keychain/shared process tests
passing. Whole-CLI style/format/typing, file quality, Rulesync and locked-SDD checks passed locally.
The full baseline limitations above remain disclosed. No native macOS success or operator working
confirmation is inferred from portable evidence.

After the full reporting window, round 2 of the authorized three began from that head. Its fixed
batch is the December 25 published implementation complexity review, the lead's critical reading,
and the Copilot quota notice, which supplied no source review. The PR returned to Draft before
changes. Feedback arriving after the batch belongs to the next round.

Use standard process context ownership with explicit exceptional kill/wait and one native-batch
timeout, retaining the accepted process-launch limitation. Remove repeated elapsed-time checks and
the later-started worker deadline. Core owns result-map completeness, intent and reason legality;
IPC conversion retains strict UTF-8 before declared-file delivery and opaque conversion failures.
Use ordinary native ownership and cleanup, preserving native cancellation and refusing a value whose
buffer release fails. The detached worker does not receive the parent's terminal signal, so
simulated Python-cancellation flags do not justify extra native paths.

These changes simplify the architecture without changing the accepted FRD. Existing 1Password
process migration is recorded for its owner in Agention thread `153`, message 25, outside this
backend. Actual macOS ABI, native UI/ACL, lock/unlock and grant identity still need live evidence.
Implementation results, all three private lanes and exact green re-handoff remain pending. Merge
tracking is in Agention thread `727`; the ask does not waive those gates.

Shared process repair `bfe9a8fd0`, integrated as `c0625facc`, uses standard context ownership and
passes six actual-child cases covering both input shapes, SIGINT/reaping, timeout, pipe cleanup and
terminal detachment. Keychain repair `5d3510cde`, integrated as `f45fe843a`, simplifies conversion,
timeout and native cleanup. The worker reports 736 scoped Keychain/core/declared-file/conformance
tests passing, plus 14 final consumer tests, scoped strict typing, Ruff and README quality checks.
Real resolver-boundary cases distinguish opaque conversion failures from core-owned protocol
failures without leaking values. The permanent timeout guidance now states the process-creation
limit. All three independent private lanes and required exact-head CI remain pending.

The private project lane then confirmed a status-provenance defect at `ca7d9c26e`: a successful
lookup followed by a buffer-release error could become missing, cancellation or indeterminate when
the cleanup code was interpreted as a lookup code. These are synthetic native-wrapper/worker
observations, not claims about codes currently emitted by macOS. Repair `ac376b084` maps cleanup
failure to a fixed opaque hard failure, including after item absence, while preserving genuine
primary lookup cancellation. No extra ownership flags or framework are added. The actual wrapper,
worker, IPC and resolver path now proves cleanup cannot trigger source fallback; 127 relevant tests
pass, with scoped typing and Ruff checks. Exact-head follow-up in all three private lanes and CI
remain required. This is a private correction within round 2, not another published fix round.

## Current native integration and final feedback round, 2026-12-25

Round 2 ended Ready at `9f5893ac15aa1db62a70a75a35e1add23eaf93c1`, with all 14 required checks green
and all three private lanes clear. The current independent integration report exercised the
byte-verified installed wheel on macOS 27.2, Apple silicon and Python 3.14.10. It reports 34 CLI
calls and two installed resolution-service calls using a real explicitly named disposable file
Keychain. Text, empty values and permitted environment fallback matched expected bytes before and
after rotation. Expected missing/locked verification refusals were distinguished from available
results; no runtime timeout overrun was reproduced.

The tester reports complete fixture cleanup and unchanged original profile, SSH metadata and
Keychain preferences. Packaging and hosted checks are separate evidence from those native calls.
Default-keychain selection, interactive authentication/cancellation, CLI reveal formatting, guest
delivery/reinitialization and the unselected workstation/platform cells remain untested. Native
fixture lock observations differed across processes; testing stopped, inspected state and used
narrow revised fixture checks, with no claim that the underlying cause was established.

One Important source discrepancy remains: the authoritative capability contract requires a shrinking
deadline across the complete source turn. Preparation currently precedes the full worker allowance.
After the reporting window, round 3 of the authorized three accepts the narrow fix: establish one
client deadline, charge request conversion/serialization, refuse an exhausted handoff, and pass only
its remainder. Preserve the standard helper, native launch limitation and successful-result
behavior; do not restore worker clocks or a post-success elapsed-time rejection. The shared
capability contract remains unchanged. The optional preview/fallback teaching is clarified without
changing resolution or preview semantics.

The fixed batch is the current integration report, its prior superseded closeout, the no-material
round-two complexity re-review, the already-recorded optional 1Password maintenance item and the
quota notice supplying no source review. The PR returned to Draft before edits; later findings
require separate disposition. This is the last standing fix round. AWS and GCP remain unchanged for
their complete current reports. Implementation results, private project/Muntz/generic review,
exact-head gates and renewed independent disposition remain pending; working confirmation is open.

The implementation repair `3d20b8f11`, integrated as `40aa245f1`, starts one deadline in the
operation-local client. Mapping/configuration conversion and request serialization consume its
allowance; exhaustion returns `deadline-exceeded` before worker launch, and successive client calls
retain the same deadline. The shared process helper and native worker are unchanged. Nineteen
deterministic functional cases cover preparation at three stages, partial/exact/over budget in core
preview and resolution with an available fallback, and client reuse. The implementation delegate
reports 781 scoped Keychain, native, core secret, declared-file, process and conformance tests
passing, scoped typing/style checks and README file quality passing. This is portable evidence, not
a renewed native Mac validation of this successor. Exact-state private reviews and complete gates
remain the next handoff requirements.

## Upstream integration on current main, 2026-12-25

The ongoing file-secret alignment instruction now brings main `b343b0e4a` into this branch. It
includes PR 1084's 1Password selected-item recording and the workspace/backup changes. The 1Password
adapter now supplies the already-existing `BackendResolved.selected_identifier` on resolution; this
backend already uses that contract with no selected identifier for direct service/account lookups.
No shared contract version or accepted requirement changes. Secret files remain at VM/admin/agent
scopes, with no workspace secret-file support. PR 1080 is not on this synchronized main; no local
failure-taxonomy substitute is introduced.

The backend, shared secret helpers and dependency declarations are byte-identical to the previous
feature handoff. Guide conflicts, where present, retain both the new 1Password provenance teaching
and this backend's available selector. This is upstream integration under the original alignment
instruction, not another published feedback/fix round; the completed three-round allowance stays
closed. Exact-state private review, required checks and renewed independent disposition are required
before re-handoff. Earlier native/installed evidence remains attributed to its actual head, and
operator working confirmation remains separate.

## Merged file-secret contract alignment, 2026-12-25

Main `fa867ce3f` now includes merged PR 1080's shared permission reason, schema error framing and
Azure structured-refusal handling, alongside PRs 1046, 1081, 1082 and 1084. The branch inherits
those shared changes directly. The HLA now records the actual merged contract and distinguishes a
result constructor rejection from a forged backend-protocol result. Keychain's native implementation
is unchanged: its handled authentication and interaction statuses do not prove an authenticated
identity lacks permission, so the new reason does not justify a guessed grant-access hint.

The FRD, completed plan history and Azure closeout locks remain unchanged. This continues the
operator's requested upstream alignment, without reopening the exhausted three-round feedback
allowance. Private review, exact-state required checks and renewed independent disposition precede
the next handoff; prior native results remain attributed to their tested heads. Operator working
confirmation remains open.

## Shared byte delivery and error containment alignment, 2026-12-26

The branch now integrates main `3c34ef3e346e0f59d09e7be27e6a977794a63579`, including PR 1109's
byte-preserving declared-file delivery and captured-output redaction, and PR 1111's session launch
error containment. Core validates every resolved value can encode with UTF-8 `surrogateescape`; file
preparation preserves those bytes. The shared backend contract also permits rejecting invalid UTF-8
as malformed value, so this backend keeps its existing strict text policy. Its provider code,
selection rules, shared provider helpers and dependencies do not change. The HLA now distinguishes
that policy from the broader consumer boundary, rather than relying on a missing core encoder guard.

This is upstream maintenance under the ongoing file-secret alignment instruction. All three
published feedback/fix rounds remain exhausted; no published finding is reclassified as a new fix.
The PR returned to Draft before its head changed. The operator-owned FRD, completed plan history,
accepted requirements and Azure's closed records are preserved. Source-composition probes against
this main passed before integration, including the core/file/log/session regression cases; those
source-only probes are not installed-build or live-provider acceptance. Exact-candidate private
reviews and complete required gates remain pending before the renewed handoff. Prior independent
reports retain their tested heads, and the standard Ready pipeline must give the new handoff its own
disposition. Operator coverage decisions and working/completion confirmation remain separate.

## Features and shared consumer alignment, 2026-12-27

The branch integrates main `61b7217e1c56907b7bc35ddb29e63cef9fd3b4fc`, including the features stack,
release 0.22 and expanded operation-wide diagnostic redaction. Documentation conflicts retain both
upstream feature setup and this backend's plugin contribution. Provider implementation, native
credential handling, payload validation, fallback and selection rules are unchanged. Shared core
files follow main, including feature secret registration and private environment delivery. The HLA
records the current consumer boundary without adding a feature implementation to this work.

One consumer test drops its assertion on the removed `PreparedFiles.redactions` method. Its exact
value, file, rotation and fallback checks remain; upstream operation-wide redaction tests cover the
shared responsibility that replaced that method. No native helper or backend code changes.

This is upstream maintenance under the ongoing alignment instruction. All three published
feedback/fix rounds remain exhausted. The PR returned to Draft before its head changed. The FRD,
completed plan history and Azure's closed records are preserved. Exact-state private reviews and
required gates precede the renewed handoff. Earlier installed and native reports retain their actual
tested heads; they do not establish acceptance of this composition. The standard Ready pipeline
supplies the next independent disposition. Working and completion confirmation remain separate, and
no SDD closeout lock is added.

The existing provider consumer test now passes an explicit empty `EmittedEnv` to the shared
`compose_env` call, whose upstream signature requires that choice. This fixture activates no
features; its secret value, encoding, file and selection checks remain unchanged.

## Feature-scoped files alignment, 2026-12-28

The branch integrates main `c15055c4ffb3053b3f94e97862830adc07c5e98a`, including feature-scoped
files in PR #1093. The shared consumer now combines authored and feature-contributed files before
preparation and applies the same secret-file handling and selected-identifier evidence. Guide
conflicts preserve both upstream feature file teaching and this backend's lookup behavior. Provider
implementation, native credentials, text policy, fallback, selection rules and dependencies remain
unchanged. The HLA records this consumer boundary without adding a feature implementation here.

This is upstream maintenance under the ongoing file-secret alignment instruction. Published
feedback/fix rounds remain exhausted at three. The PR returned to Draft before its head changed. The
FRD, complete prior plan prefix and Azure's closed records are preserved. Exact-state private
reviews and required gates precede the renewed handoff. Previous source, installed and native
reports retain their actual tested heads and do not establish acceptance of this composition. The
standard Ready pipeline supplies its independent disposition. Existing setup, coverage and cleanup
prerequisites, and operator working/completion confirmation, remain separate. No SDD lock is added.

The existing file consumer test passes the registry and owner name required by the shared file
planner. Its file bytes, selected identifier and fallback assertions are retained.

## Feature-private files and command redaction alignment, 2026-12-29

The branch integrates main `9534bddbc364e2e8f3c73753f47c197fe7f4d9f6`, including feature-private
files in PR #1094 and command/error redaction in PRs #1132 and #1125. Private file references use
the ordinary resolver; shared core owns temporary guest files, their paths and bounded cleanup.
Private env and files stay outside recorded feature config and persistent scope-file evaluation.
Shared command redaction retains accepted raw and transformed values for the invocation's error and
diagnostic rendering. Provider implementation, helpers, native credentials, dependencies, text
policy, fallback and selection rules remain unchanged. The HLA records this consumer boundary.

This is substantive upstream maintenance under the ongoing file-secret alignment instruction, with
all three published feedback/fix rounds still exhausted. The PR was Draft before its head changed.
The FRD, complete prior plan prefix and Azure's closed records are preserved. Exact-state private
reviews and required gates precede the renewed handoff. Earlier source, CI and native reports retain
their tested heads and do not establish acceptance of this composition. The standard Ready pipeline
supplies its next independent disposition. Existing setup, coverage, cleanup and operator
working/completion requirements remain separate. No SDD closeout lock is added.

## Emitted secret references and Azure CLI alignment, 2026-12-30

The branch integrates main `81a19a7b6738dcec8b3679dfc4c10741c7c6a2d1`, including feature-emitted
secret references in PR #1099 and Azure CLI installation in PR #1112. Shared core collects emitted
secret names with each command's ordinary resolution batch and records names instead of values.
Private inputs and workspace emissions retain their restrictions; declared files retain their
existing rotation and application lifecycle. Provider implementation, helpers, authentication,
dependencies, text policy, fallback and selection evidence remain unchanged. The HLA records this
consumer boundary, and the sample config retains both upstream Azure teaching and this backend.

All three published feedback/fix rounds remain exhausted. This upstream maintenance follows the
ongoing secret-design alignment instruction; existing published disposition questions remain with
the operator. The PR was Draft before its head changed. The FRD, complete prior plan prefix and
Azure's closed records are preserved. Exact-state private reviews and required gates precede the
renewed handoff. Earlier source, CI and native reports retain their tested heads and do not
establish acceptance of this composition. The standard Ready pipeline supplies the next independent
disposition. Existing coverage, cleanup and operator working/completion requirements remain
separate. No SDD closeout lock is added.

## Applied environment records alignment, 2026-12-31

The operator explicitly directed integrating the latest main into each remaining backend, followed
by the standard integration tester and selected testing on their workstations. The branch merges
main `7a1baa4f0b4ab3dd21050a0f67032daff46adfa1`, including applied environment records in PR #1100.
Shared core now reads applied declarations and feature emissions through one scope view for secret
collection, precedence and launch composition. Secret names are recorded instead of resolved values.
For scopes with applied records, changes to those names require scope application; value rotation
under the same name is resolved at the next launch. A legacy scope without a record still uses
current declarations until 0.24.0 under ADR 0030. Secret files retain their existing application
lifecycle.

Provider consumer fixtures use the current composition and secret-target interfaces while retaining
their exact-value, once-only encoding, selected-identity and reapplication assertions. Provider
implementation, credential behavior, dependencies and accepted requirements remain unchanged. The
HLA records the new shared consumer boundary. Prior completed plan history and Azure's closed
records are preserved, and no SDD closeout lock is added.

The PR returned to Draft before its head changed. This is explicitly authorized upstream alignment;
it does not reopen a spent published feedback allowance. Exact-state private review and required
checks precede the renewed handoff. Earlier installed and native reports retain their tested heads
and coverage qualifications. Returning the complete green head to Ready requests a fresh standard
independent disposition, after which the operator plans selected workstation testing. Existing
validation questions and working/completion confirmation remain separate.
