# AWS Secrets Manager plan

## Delivery and authority

Use one independent feature branch from `main` and one PR for AWS Secrets Manager. Azure, GCP, and
macOS Keychain ship separately. This effort's requirements were accepted in Agention thread `#157`,
message 5. The lead owns architecture, sequencing, and this plan; implementation follows that
acceptance. No lockfile is appropriate while delivery remains open.

## Definition of done

The backend meets the accepted requirements through the existing contract, permanent collateral
matches its behavior, required checks are green at the handed-off head, private review is clean, and
a complete published PR-level review and integration-testing disposition support merge readiness.
Overall goal completion additionally requires the operator's confirmation that all requested secret
work is done and working.

## Design

- [x] Obtain authenticated requirements acceptance and designation of this SDD.
- [x] Complete factual scouting and official SDK/service prior-art research.
- [x] Review the FRD, architecture, plan, and authentication policy at one exact artifact head.
- [x] Publish the draft SDD checkpoint for review before implementation handoff.

## Implementation

- [x] Register the capability and typed source/mapping models with schema and offline-inspection
      tests first; then implement version selection and exact text handling.
- [x] Add operation-local SDK lifetime, authentication-impact policy, failure taxonomy, and
      diagnostic containment without changing credential identity or the core contract.
- [x] Update permanent operator collateral with the working backend.
- [x] Add meaningful backend, real credential-chain, schema, and resolver-boundary tests.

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

Independent project and complexity lanes cleared the revised proposal at `d8c760155` against main
`54ba3adcd`. Their optional wording corrections are incorporated. File-quality, relative-link,
typography, diff and locked-SDD checks pass; no runtime tests or provider operation are claimed for
this documentation-only revision. The final review-record update changes no implementation. CI and
the coherent checkpoint handoff remain pending.

## Accepted scope extension, 2026-12-24

The operator accepted this SDD in Agention thread `#157`, message 5, including the added selector
direction transcribed verbatim in the FRD. The earlier acceptance-pending statements are historical
checkpoint records. Implementation is now authorized under the continuing goal.

- [x] Complete provider-specific selector research and update architecture/acceptance evidence for
      metadata matching, newest-item selection, ambiguous ties, list permissions and consistency,
      selected-read races, and selected-identifier propagation into declared files.
- [x] Review the selector extension before delegating implementation and hand off the accepted
      requirements, current architecture and source-boundary tests to the implementation owner.

Selector acceptance evidence additionally covers exact all-pair matching, empty/Unicode values,
complete pagination and empty intermediate pages, newest matches across pages, ties and timestamp
precision, repeated metadata/tokens, valid no-match versus failed listing, selected-read deletion
races, separate list/access permissions, direct mappings without any listing, and selected item
identity propagation into file records. Live evidence must qualify provider consistency limits.

Both private design lanes cleared the selector extension at `f79462723`. The lead's implementation
charter grants ownership of provider code, focused tests and permanent collateral in a separate
implementation branch; the lead retains the architecture and all SDD artifacts. This is design
clearance and delegation, not implemented behavior or live evidence.

## Implementation evidence, 2026-12-24

The lead integrated worker commit `cb0f938e4e2c823fd5ec329ecd8be21818280020`, preserving the
operation-owned credential-file architecture recorded after the design review. Its delegate reports
67 focused tests passing on that exact commit, including real native credential-chain execution in
fresh subprocesses with synthetic environments. Strict typing, Ruff and scoped pinned documentation
checks pass. These are local SDK-boundary and synthetic credential tests, not live AWS evidence.
Full required gates and independent private code reviews remain before a Ready handoff.

The backend shares the checked regular-file reader extracted from Azure in commits `110694554` and
`12370776e`; the separate shared/Azure regression suite reports 117 passing tests. This preserves
genuine pre-open absence while keeping post-open read/close failures from triggering credential
fallback. The AWS tests cover complete tag pagination, duplicate metadata, selected ARN propagation,
whole text, encoding once and file preparation through existing shared consumers. Native credential
subprocess tests are POSIX-specific; Windows native-chain evidence remains open.

Current main remains `54ba3adcd229599fdfd35a210d8496c4d6eeb3fd`, including PRs 1046, 1081 and 1082.
PR 1080 is still unmerged at `4e7271d6df2d46a30fa842b4cb07658816373a3c`. The backend uses actual
shared result types from main; any newly merged taxonomy must be incorporated at the next freshness
check. Live provider coverage, disposition and operator confirmation remain open.

## Private implementation review, 2026-12-24

The project lane found three material issues at `002523d35`: native SSO credential absence could
become secret absence, the shared reader could follow descriptor aliases into redirected input, and
three permanent teaching/inventory paths still omitted the backend. The separate reader repair
`08a508a94` checks aliases before dereferencing, preserving ordinary projected-file symlinks and
genuine absence. GCP consumes that same patch. The AWS repair `ff224f929` requires both an actual
value-read phase and `GetSecretValue` operation evidence for missing, covers real native SSO signing
through the shared resolver with a populated fallback, and updates the missing collateral.

The complexity lane found no material blocker. Its optional duplicate timestamp check and unused
HTTP-session ID bookkeeping are removed; native metadata clients still close through the operation
stack. The repaired code reports 68 AWS tests and 73 shared/Azure file tests passing, plus scoped
typing, Ruff and documentation checks. These are private corrections, not an additional published
feedback/fix round. Exact-head private follow-up and full/live validation remain open.

The generic lane then reproduced the detached-process SIGINT cleanup defect in the native AWS
credential process. Shared repair `5ef75a87d` supplies one small captured-process lifetime for the
two actual AWS/Keychain consumers, with private bytes or closed stdin as their only input shapes.
AWS integrates the identical helper patch as `88bc2c103` and adapter/regression repair `5502164b0`.
The real native signing/credential-process regression fails before the repair and passes afterward;
85 AWS/shared-process tests pass, with scoped typing and Ruff checks. This changes lifecycle
ownership, not native credential selection, parsing or refresh.

The separate shared-reader patch `4161363fa` rejects ASCII case variants of known aliases before
opening, retaining actual path lookup and ordinary symlinks. This covers hosts with case-insensitive
filesystems; no native macOS result is claimed. Its 23 focused reader tests pass. These changes
remain in the private loop before a complete green handoff.

The operator accepted the expanded scope before another proposal-checkpoint signal was needed; this
round now ends with the complete implementation handoff. Portable consumer/privacy checks above
record local contract evidence. Live provider evidence and operator working confirmation remain
separate unchecked requirements.

Test-only commit `ce69c9ddd` closes the full Config/Registry/Resolver handover check with four
plain/base64 and explicit/tag cases. The same declaration feeds environment and file consumers, with
one provider read per operation, exact multiline Unicode, fresh rotation and correct selected ARN
behavior. The affected test module passes 46 cases.

## Implementation handoff and feedback round 2, 2026-12-25

Round 1 ended with the complete Ready handoff at `c498abea439d49427bb560b171c934396c9f1ccb`. All 14
required checks passed, including the three Linux Python versions, Windows and CodeQL. Project,
complexity and generic private lanes cleared the exact head, each with 105 scoped tests. Whole-CLI
style/format/typing, file quality, Rulesync and locked-SDD checks passed locally. The earlier full
baseline's three unchanged timing-sensitive failures remain disclosed; no fully green current-head
local run or real AWS success is inferred. Live disposition and working confirmation remain open.

After the full reporting window, round 2 of the authorized three began from that head. Its fixed
batch is the December 25 published implementation complexity review, the lead's critical reading,
and the Copilot quota notice, which supplied no source review. The PR returned to Draft before
changes. Feedback arriving after the batch belongs to the next round.

The response checks native hook attributes before replacement, uses SDK pagination with complete
cycle coverage, simplifies non-atomic candidate observations, and retains deleted-item exclusion.
Actual native credential providers reopen selected files after `full_config`; keep those checked
parser boundaries and verify their read behavior. Shared logging containment converts the actual
Azure/AWS operations to one lock; GCP has the same concrete behavior and its separate conversion
will follow in that feature's authorized round. The two converted consumers already justify the
extraction. The shared process reduction is coordinated with Keychain; existing 1Password migration
is recorded for the project owner in Agention thread `153`, message 25, outside these feature
scopes.

The response preserves accepted authentication, strict text, selection and file-consumer behavior.
Implementation evidence, all three private lanes and exact green re-handoff remain pending. Merge
tracking is in Agention thread `725`; the ask does not waive any validation gate.

Worker head `3010a9677` completes the scoped response. Shared logging commit `dde7d8404`, integrated
as `f3f443d54`, provides the neutral locked context, Azure conversion and behavior tests. Shared
reader reduction `739093ec3` is integrated as `f653c602a`; process reduction `bfe9a8fd0` is picked
through `5aa41bf40` as `10636b18f`. The shared blobs remain available for the separately authorized
GCP and Keychain consumers without adding a dependency PR.

AWS repair `3010a9677`, integrated as `c1c5c8402`, checks missing hook attributes, uses native
pagination and removes contradictory-copy bookkeeping. Real SDK cycle tests queue a valid sentinel
response and assert bounded calls for consecutive and longer cycles, avoiding false success from
exhausted mocks. Both parser hooks have behavioral tests of native reads after `full_config`, and
deleted items remain excluded. The worker reports 278 AWS/KeyVault/shared tests passing, scoped
strict typing, Ruff and documentation checks. All three independent private lanes and required
exact-head green re-handoff remain pending.

Test-only follow-up `862ba6ea0`, integrated as `920a7d2d5`, strengthens the shared logging
regression: the second context must remain outside while the first is held, then enter after release
and restore the original handlers. An isolated temporary copy with the lock omitted fails at that
assertion; committed runtime is unchanged and the scratch is removed. All 169 selected logging and
KeyVault tests pass, with scoped typing and Ruff checks. This supplies behavioral evidence for the
lock rather than merely exercising a favorable thread order.

Project, complexity and generic lanes cleared the runtime at `7bb632f71`, reporting 278, 182 and 104
scoped passes respectively. Whole-CLI style/format/typing and full file/Rulesync/locked-SDD checks
passed there. Their factual scope note is corrected: this tree converts Azure and AWS; GCP's
separately coordinated conversion is pending. The optional tag-text reduction is taken in worker
patch `92c0e2155`: validate nonempty text directly, retaining empty values and the same error
translation. All 47 existing AWS module tests and scoped type/style checks pass. Final-head private
confirmation and required CI remain pending.

## Current integration and final feedback round, 2026-12-25

Round 2 ended Ready at `14258d8676719d959c2aa13cdbc262c32cec1fb8`, all three private lanes clear and
all 14 required checks green. The completed independent report verified the exact installed wheel on
macOS 27.2 and passed ten CLI calls covering version, registrations, empty inventories, help and
backend explanation. These are installed CLI checks, not AWS secret-value coverage.

The real fixture preflight completed identity discovery, then the first Secrets Manager metadata
read returned access denied. It stopped before resource creation or mutation, without retrying a
different identity or changing permissions. Plain/binary values, fallback, version pinning,
rotation, declared-file delivery and tag selection remain untested live. The tester records
scoped-access needs in its Agention thread 736. Cleanup is independently reported complete, with
original profile and SSH metadata unchanged; no cloud creation was attempted. No
workstation/platform matrix cell was selected.

The source-only finding is a native cache compatibility defect: the checked SSO cache inherits the
generic JSON writer while the locked native token provider selects its SSO serializer. A lead-run
no-file/no-network comparison with a public synthetic UTC datetime confirms generic `UTC` versus
native `Z` expiry suffixes. This is not an observed real refresh, downstream reader failure or
credential loss. Preserve the native serializer alongside checked reads and provider-owned refresh.
A discriminating multi-pair tag regression is also accepted; existing selection already matches all
pairs by inspection. The denied live preflight remains an environment gap rather than a product
failure, and this work does not change IAM or select another identity.

After the full reporting window, round 3 of the authorized three takes the complete fixed batch: the
current report and prior superseded closeout; the no-material complexity re-review, completed GCP
logging coordination, and repeated quota notice providing no source review; plus the optional tag
regression. The earlier cancellation concern was withdrawn. The PR returned to Draft before edits.
This is the final standing round; feedback arriving later requires separate disposition.
Implementation evidence, all three private lanes, exact-state gates and renewed independent
disposition remain pending. Operator working confirmation remains unchecked.

Worker repair `7c23025ee`, integrated as `38cf293fa`, selects the checked cache through the native
token provider's cache factory. The native constructor continues to supply its own serializer; no
datetime formatter is copied. Expected factory and resulting checked-cache guards refuse an
unsupported SDK interface. Legacy token-cache reads remain checked separately. The regression
executes an actual near-expiry named-session refresh using synthetic SDK responses and an owned
temporary cache, verifies native `Z` expiry output, then loads the new token in a fresh guarded
session without another refresh. It failed on the generic `UTC` output before the repair. The
additional selector case refuses a newer partial tag match in favor of the older complete match. The
worker reports 82 AWS tests, scoped strict typing, Ruff and whitespace checks passing; this is
offline SDK evidence. Exact-state private lanes, full gates and positive live disposition remain
required.

## Upstream integration on current main, 2026-12-25

The ongoing file-secret alignment instruction now brings main `b343b0e4a` into this branch. It
includes PR 1084's 1Password selected-item recording and the workspace/backup changes. The 1Password
adapter now supplies the already-existing `BackendResolved.selected_identifier` on resolution; this
backend already uses that contract with the selected AWS ARN. No shared contract version or accepted
requirement changes. Secret files remain at VM/admin/agent scopes, with no workspace secret-file
support. PR 1080 is not on this synchronized main; no local failure-taxonomy substitute is
introduced.

The backend, shared secret helpers and dependency declarations are byte-identical to the previous
feature handoff. Guide conflicts, where present, retain both the new 1Password provenance teaching
and this backend's available selector. This is upstream integration under the original alignment
instruction, not another published feedback/fix round; the completed three-round allowance stays
closed. Exact-state private review, required checks and renewed independent disposition are required
before re-handoff. Earlier native/installed evidence remains attributed to its actual head, and
operator working confirmation remains separate.

## Merged file-secret contract alignment, 2026-12-25

Main `fa867ce3f` now includes merged PR 1080's shared permission reason, schema error framing and
Azure structured-refusal handling, alongside PRs 1046, 1081, 1082 and 1084. This branch inherits
those shared changes directly. The HLA records the merged contract and the narrow Secrets Manager
error-code/operation evidence required to use the shared permission reason. Native ambiguous and
credential-provider refusals retain their earlier classifications; no local contract shim or new
dependency is introduced. Core remains responsible for operator guidance and exception classes.

Implementation `c9f93bd94` adds five runtime lines and 34 functional cases for read/list/preview,
structured-code rather than HTTP-status classification, ambiguous and credential-provider errors,
core normalization, authorization errors, diagnostic containment and stopping fallback. Its delegate
reports 200 focused tests plus full CLI Ruff, format and strict typing passing. Delegate file lint
was canceled after traversing scratch caches; clean lead file gates remain required. No provider
access or new live evidence was obtained.

The FRD, completed plan history and Azure closeout locks remain unchanged. This continues the
operator's requested upstream alignment without reopening the exhausted three-round feedback
allowance. Private review, exact-state required checks and renewed independent disposition precede
the next handoff; prior live results remain attributed to their tested heads. The existing live
coverage disposition and operator working confirmation remain separate and open.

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

The existing consumer fixture now passes an explicit empty `EmittedEnv` to `SecretTarget`, whose
shared signature requires that choice. This fixture activates no features; its value, encoding,
file, selection and fallback assertions are retained.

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
