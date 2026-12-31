# GCP Secret Manager plan

## Delivery and definition of done

Use one independent feature branch from `main` and one PR. Requirements and designation were
accepted in Agention thread `#161`, messages 5 and 7. The lead owns architecture, sequencing, and
this plan; implementation follows that acceptance. Keep the SDD unlocked while work remains.

Done means accepted behavior, matching permanent collateral, green required gates, clean private
review, complete published PR-level review, live GCP evidence and disposition, and operator
confirmation of working support. The overall secret goal also requires the other separate backend
deliveries and final operator confirmation.

## Design

- [x] Obtain authenticated requirements acceptance and SDD designation.
- [x] Complete repository and primary Google API/SDK research without live service or credential
      access.
- [x] Review the proposed FRD, architecture, research and plan at one pinned artifact head.
- [x] Publish the draft SDD checkpoint before implementation handoff.

## Implementation

- [x] Register the capability and typed source/mapping models with schema/offline-inspection tests
      first; then implement native version resources and global/regional routing.
- [x] Add the supported credential dispatcher, precedence, safe file/supplier policy, and
      operation-local SDK transport without login or certificate-command execution.
- [x] Add checksum/text validation, value-free preview, structured failure projection, logging
      containment, and reliable resource cleanup.
- [x] Add latest stable required dependencies, update permanent collateral, and add meaningful
      schema, backend, authentication and resolver tests.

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

Independent project and complexity lanes cleared the revised proposal at `cc7b19971` against main
`54ba3adcd`. Their optional wording corrections are incorporated. File-quality, relative-link,
typography, diff and locked-SDD checks pass; no runtime tests or provider operation are claimed for
this documentation-only revision. The final review-record update changes no implementation. CI and
the coherent checkpoint handoff remain pending.

## Accepted scope extension, 2026-12-24

The operator accepted this SDD in Agention thread `#161`, message 5, including the added selector
direction transcribed verbatim in the FRD. The earlier acceptance-pending statements are historical
checkpoint records. Implementation is now authorized under the continuing goal.

- [x] Complete provider-specific selector research and update architecture/acceptance evidence for
      metadata matching, newest-item selection, ambiguous ties, list permissions and consistency,
      selected-read races, and selected-identifier propagation into declared files.
- [x] Review the selector extension before delegating implementation and hand off the accepted
      requirements, current architecture and source-boundary tests to the implementation owner.

The native metadata meaning is being clarified in Agention thread `#161`, message 6: Secret Manager
labels versus Resource Manager tags. That answer gates selector-specific work; the accepted
explicit-address and authentication scope remains authorized.

The operator resolved that clarification in message 7 by selecting Secret Manager labels. The
selector uses the service's key/value labels rather than Resource Manager tag-binding APIs.

Selector acceptance evidence additionally covers exact all-pair matching, empty/Unicode values,
complete pagination and empty intermediate pages, newest matches across pages, ties and timestamp
precision, repeated metadata/tokens, valid no-match versus failed listing, selected-read deletion
races, separate list/access permissions, direct mappings without any listing, and selected item
identity propagation into file records. Live evidence must qualify provider consistency limits.

Both private design lanes cleared the selector extension at `0da8dffca`. The lead's implementation
charter grants ownership of provider code, focused tests and permanent collateral in a separate
implementation branch; the lead retains the architecture and all SDD artifacts. This is design
clearance and delegation, not implemented behavior or live evidence.

## Implementation evidence, 2026-12-24

The lead integrated worker commit `7fb11c97cdcd9054bb6aefbfd83eb2af6d5105cb`, retaining the
foreground per-RPC authentication architecture. The implementation uses the shared checked-file
reader through the exact approved patches, locally cherry-picked as `0003a3223` and `f6d9649a7`.
Native credential preparation runs on the caller thread; each gRPC call receives an immutable
snapshot of its prepared authentication metadata. Synthetic TLS tests exercise the actual SDK,
routing and callback context without accessing real ADC, gcloud or cloud services.

The combined GCP, shared-reader and Azure-file test run reports 171 passes and two existing Azure
subprocess probes exceeding their eight-second startup deadline. Both exact failures pass isolated
reruns (2 passes); that does not turn the combined run into an all-green result. After a final
cancellation-propagation correction, the native-authentication suite passes 30 tests. Scoped Ruff,
formatting, strict typing, pinned documentation and relative-link checks pass. Full required gates
and all private code-review lanes remain open.

The new dependencies are Secret Manager SDK 2.34.0 and CRC32C 1.9.1, with required gRPC 1.86.1 and
IAM 0.14.6 transitive changes. Unrelated locked versions, including Google auth 2.61.0, remain
unchanged. Current main is `54ba3adcd229599fdfd35a210d8496c4d6eeb3fd`, including PRs 1046, 1081
and 1082. PR 1080 remains unmerged at `4e7271d6df2d46a30fa842b4cb07658816373a3c`; no local taxonomy
substitute is introduced. Shared file/environment encoding and rotation are covered by synthetic
resolver tests. Live provider evidence, disposition and operator working confirmation remain open.

## Private implementation review, 2026-12-24

The generic lane reproduced two HTTP-boundary defects at `568eb4fc5`: conventional mixed-case
response headers broke native attached-identity refresh, and non-HTTP URL suppliers could bypass the
regular-file guard. Repair `ccf6a5f20` keeps copied headers case-insensitive and gates every urllib
dispatch to HTTP(S), including internal redirects and proxy re-entry. The existing locked Requests
dependency is declared at runtime for its header container; no package version changes. The repaired
native-auth/HTTP suite passes 37 tests. The same repair completes plugin inventories, the retained
secret guide and plugin enablement teaching, with scoped type/style/document checks passing.

The shared-reader correction `08a508a94` is integrated here as `b317ef26e`: check POSIX descriptor
aliases before dereferencing symlinks, retaining ordinary projected-file resolution and absence
semantics. Its owning AWS branch reports 73 shared/Azure file tests passing. Exact-head project,
complexity and generic follow-up reviews and full/live validation remain open. These private
corrections do not consume another published feedback/fix round.

The project lane then reproduced identity fallback through a present dangling local ADC symlink, and
Authorization forwarding across redirect origins. Repair `1b54a48bb` distinguishes genuine absence
with `lstat`, fails present invalid entries without attached-identity fallback, and adds a small
standard redirect handler. Authorization stays within the normalized scheme/host/effective port;
cookies and proxy credentials are discarded on redirects. Existing HTTP(S) dispatch checks remain.
The strict label grammar also makes the optional second identity check unnecessary, so it is
removed. The affected authentication, redirect and configuration suites pass 79 tests, plus scoped
typing, Ruff and whitespace checks.

The identical shared-reader case-variant correction `4161363fa` is integrated as `2c79ac561`; its
owning branch reports 23 reader tests passing. Full source lint/format/typing checks on the
preceding review heads passed for all three providers; exact new-head checks and private follow-up
still precede handoff. No live provider success or operator confirmation is inferred from these
results.

The operator accepted the expanded scope before another proposal-checkpoint signal was needed; this
round now ends with the complete implementation handoff. Portable consumer/privacy checks above
record local contract evidence. Live provider evidence and operator working confirmation remain
separate unchecked requirements.

## Final implementation gates and installed-guide repair, 2026-12-25

All three independent private implementation lanes cleared `6f09b781f`: Agentworks project and Muntz
each passed 102 scoped tests, and the generic correctness lane passed 72 authentication, HTTP and
shared-reader tests. Full CLI Ruff check/format and strict mypy, full file lint, locked-SDD and
Rulesync checks passed on that exact head.

Hosted Linux Python 3.12, 3.13 and 3.14 each reported 18,722 passes, 279 skips and one failure: the
existing shipped-guidance command test rejected the GCP setup link because its relative destination
escaped the installed guide's repository mapping. Windows and the other independent checks passed,
but the aggregate CI gate failed. This is an in-scope collateral defect, not a provider-runtime
failure or a green handoff.

Worker repair `be73ac0a7`, integrated as `17677ac4d`, replaces only that destination with the
established permanent GitHub main documentation URL. The targeted existing test reproduced the
failure before the repair; all 145 guide tests pass afterward. Prettier, cspell, markdownlint and
whitespace checks pass. No implementation or authored-prose assertion was added. The documentation
repair still requires independent project/complexity review and exact-head CI before Ready.

The earlier full local baseline at Keychain implementation `3aedcb68c` recorded 18,464 passes, 97
skips and three unchanged timing-sensitive failures. The log-name collision test crossed a timestamp
second; shell completion and database-lock tests exceeded existing waits. All three passed together
on unchanged main `54ba3adcd` in 18.16 seconds. That isolated rerun does not make the baseline a
fully green current-head suite. Website validation passed 160 Python and 103 Node tests, with
deterministic builds at both supported bases. Live GCP evidence and authenticated operator
confirmation remain open.

## Implementation handoff and feedback round 2, 2026-12-25

Round 1 ended with the complete Ready handoff at `07b1ece709de04ccea292b4bdfaefa3035d9c1dc` after
all 14 required checks passed, including the repaired installed guide. The earlier failed matrix and
its red-to-green reproduction remain recorded above. Independent live GCP evidence and operator
working confirmation remain open.

After the full reporting window, round 2 of the authorized three began from that head. Its fixed
batch is the published implementation complexity review, the lead's critical reading, and the
Copilot quota notice, which supplied no source review. The PR returned to Draft before changes;
feedback arriving after the batch belongs to the next round.

Adopt the identical neutral logging helper used by Azure/AWS, remove the independent GCP lock, and
retain one process-wide restoration policy. Original shared commits `dde7d8404`, `739093ec3` and
`862ba6ea0` are integrated as `28d79a5de`, `808e7f975` and `bf037476c`: logging extraction/Azure
conversion, redundant final alias-check removal, and meaningful overlapping-context regression. The
existing component/symlink and regular-file protections remain intact. GCP's consumer conversion is
still pending in this private working state.

The provider response removes unreachable API-core and repeated SDK-interior checks, passes native
transport method names directly, and adds bounded retry delay. Preserve foreground credential
preparation on each page/RPC/retry and immutable callback headers; the whole-listing frozen-metadata
alternative is not taken. Optional behavior tests cover supported credential-format, normalization
and Windows path rules rather than prohibit an implementation symbol. The accepted credential
envelope, CRC32C, regional support, exact text, selector and file-consumer behavior remain
unchanged.

Implementation results, all three private lanes and exact green re-handoff remain pending. Merge
tracking is in Agention thread `726`; its ask does not waive those gates. Current main remains
`54ba3adcd`; PR 1080 remains unmerged at `4e7271d6d`, so no local taxonomy substitute is introduced.

Worker repair `b17ea91cf`, integrated as `f5238c0dd`, converts GCP to the identical common logging
context, removes redundant SDK-interior checks, and passes transport/RPC names explicitly while
preserving authentication context. Native service observations verify the 0.1/0.2-second bounded
retry spacing. The combined GCP, Azure, reader, logging, client and conformance scope passes 415
tests; scoped strict typing, Ruff and permanent-document checks pass. Token-format, JSON-field,
newline and ambiguous AWS supplier cases are covered. No whole-listing authentication snapshot or
accepted feature cut is introduced.

Test-only follow-up `3626386e7` adds native Windows application-data and system-drive selection
cases with isolated environment and mocked inspection/read/loading. On Linux, the focused auth/token
scope reports 45 passes and two Windows-only skips; native Windows execution is not claimed.
Required Windows CI will exercise those cases. All three exact-head private lanes and full required
gates remain pending, along with real provider evidence and operator working confirmation.

The generic private lane found a semantic Timestamp regression at `5822807f3`: actual SDK/TLS
deserialization accepts out-of-range seconds or nanoseconds, so removing the range check could
select an invalid item and read its version. Protobuf typing is insufficient for this semantic
boundary. Repair `5e72768e1` uses the public native `ToDatetime()` validation before retaining the
raw seconds/nanoseconds tuple for ordering. Wire-boundary cases prove invalid timestamps cause no
access call, older-item substitution or source fallback, while valid nanosecond ordering and ties
remain covered. All 44 targeted backend/consumer tests and scoped typing/style checks pass.

At the earlier head, project and complexity reported 322 and 155 passes respectively with two
Windows-only skips; generic reported 155 passes and independently confirmed the timestamp defect.
Whole-CLI style/format/typing, Rulesync and locked-SDD checks passed, while file lint caught one
environment-variable spelling in this new evidence paragraph; its wording is corrected. All three
lanes and required exact-head gates must clear the repaired state. This is a private correction
within round 2, not an additional published fix round or a live-provider claim.

## Current integration and final feedback round, 2026-12-25

Round 2 ended Ready at `ec6910cdc9c6cb5a126fa2a8593bb5fb1a6646b8`, with all 14 required checks green
and all three private lanes clear. The completed independent report verified the installed wheel on
macOS 27.2 and passed ten CLI checks. One real native GetSecret preflight then returned
`SERVICE_DISABLED` before fixture creation intent or mutation. The API limitation does not establish
name availability, service-account fixture permissions or product value behavior. Global/regional
values, CRC, empty/fallback/version/rotation/file/label live checks remain open. The tester records
testbed needs in its Agention thread 737; this effort does not enable a service, change IAM or
select a different identity. Cleanup is independently reported complete, original profile and SSH
metadata unchanged, zero cloud creation attempts and no platform matrix cell selected.

Two source-only discrepancies are accepted. The locked attached credential's native request path
uses the owned adapter for account-info and token refresh, then can construct another adapter in the
universe-domain getter. A lead-run no-network native probe reproduces the ownership difference. Keep
operation-owned bounded synchronous HTTP across that supported path without replacing native refresh
or weakening the transport contract. The selected narrow implementation seam is pending bounded
investigation and the lead's ruling. Label predicates also differ from the published Secret Manager
schema: initials require `Ll`/`Lo`, and suffixes/values include all `N` categories rather than only
decimal digits; modifier letters are excluded. A local model probe confirms current admission of
modifier letters and rejection of a permitted numeric category. No real provider rejection or
incorrect fallback was measured.

After the full reporting window, round 3 of the authorized three takes this complete report and
prior superseded closeout, the no-material complexity re-review including native Timestamp
validation, and the quota notice supplying no source review. The PR returned to Draft before edits.
Smaller conditional discovery-setting, response representation, repeated failure-only initialization
and alias-assignment observations do not establish additional runtime failures or justify new
product mechanisms; the lead's published critical reading records their scope. This is the final
standing round; later material feedback needs separate authenticated disposition. Accepted FRD and
completed plan history remain unchanged. Implementation, all three private lanes, exact-state gates,
renewed independent disposition and operator working confirmation remain pending.

The bounded SDK investigation then found that native request preparation can start Regional Access
Boundary HTTP in a background thread for supported attached and sibling credential families. The
lead approves two narrow native seams: use the SDK universe getter with the owned adapter before
public attached-credential construction on the reached global path; and apply the native blocking
boundary-lookup control once after final credential/quota selection for all supported families.
Preserve regional skips and native discovery, eligibility, headers, cooldown and ordinary failure
handling. A missing callable control fails opaque authentication rather than using an unguarded path
or another identity. This completes the existing foreground ownership contract within the current
private round; it adds no authentication family, refresh framework or copied manager. Functional
ownership/thread/lifetime and regional regressions are required before handoff.

Worker repairs `eb534eb0f` and `a8b05014c`, integrated as `2e2bf36ef` and `a32397931`, implement the
approved native seams and label grammar. The internal ADC helper now requires the caller's owned
request, with no fallback adapter construction. Native blocking-mode selection honors the returned
configured credential, including a compatible clone-returning control. Missing or failing callable
controls refuse selected authentication while preserving protected cancellation.

Native-functional TLS/RPC cases cover global default, missing-endpoint and nondefault universe
responses plus regional skips. They drive actual native request preparation and record one owned
request identity, caller-thread HTTP and boundary headers prepared before the RPC. Representative
service-account, file-federation and stored-user cases preserve file precedence and quota selection;
a native clone-returning control case proves the configured return is used. Label cases distinguish
modifier letters from allowed numeric categories and preserve character and UTF-8 byte limits. The
delegate reports 405 scoped GCP, guide, reader, logging and conformance passes with two Windows-only
skips, plus scoped strict typing, Ruff and documentation checks. These are synthetic SDK/transport
fixtures, not real cloud identity or value evidence. All three exact-state private lanes, full gates
and renewed independent disposition remain required before landing.

## Upstream integration on current main, 2026-12-25

The ongoing file-secret alignment instruction now brings main `b343b0e4a` into this branch. It
includes PR 1084's 1Password selected-item recording and the workspace/backup changes. The 1Password
adapter now supplies the already-existing `BackendResolved.selected_identifier` on resolution; this
backend already uses that contract with the selected Secret.name resource. No shared contract
version or accepted requirement changes. Secret files remain at VM/admin/agent scopes, with no
workspace secret-file support. PR 1080 is not on this synchronized main; no local failure-taxonomy
substitute is introduced.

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
those shared changes directly. The HLA records the merged contract and the narrow native ErrorInfo
reason/domain evidence required to use its permission reason. Generic gRPC denials and malformed
details remain ambiguous refusals. The public SDK error converter handles parsing without a local
contract shim, copied protobuf parser, new dependency or change to foreground authentication.

Implementation `235f3290b` adds ten production lines. Synthetic native TLS trailers exercise both
documented IAM domains, unrelated reasons/domains, bare and malformed denials, preview/resolution,
authorization errors, fallback refusal and diagnostic containment. The delegate reports 289 focused
passes and two Windows-only skips, whole CLI Ruff/format/strict typing and locked-SDD/Rulesync
checks passing. An initial test command named a nonexistent directory and collected nothing; the
corrected invocation produced the reported result. Initial file lint scanned pre-existing dependency
caches; a clean rerun passed and the temporary cache move was fully restored. Clean lead file gates
remain required. No live provider or attached-identity evidence was obtained.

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

## Empty ADC override correction, 2026-12-30

The operator authorized one additional bounded correction round in Agention thread `#726`, message
39, after the original three published rounds were spent. The current-head independent report
confirmed that an empty `GOOGLE_APPLICATION_CREDENTIALS` blocked valid default ADC while the
official SDK accepted it. Treat the empty override as unselected, preserving native local ADC and
attached identity precedence and terminal failure for nonempty invalid selections. This corrects the
existing accepted contract without adding credential forms or changing dependencies.

- [x] Add functional regressions for unset and empty overrides reaching local ADC and native
      attached-identity refresh, with nonempty unsupported, missing and malformed selections
      remaining terminal even when valid local ADC exists. Before the correction, both
      empty-override cases failed while the five control cases passed.
- [x] Correct the selection check and document empty-override behavior in the permanent secret
      configuration reference. The complete credential test module passes all 40 cases with
      synthetic files, HTTP responses and the existing owned loopback TLS fixture, without external
      provider access or subprocess use.
- [x] Clear independent project, complexity and correctness review lanes at correction candidate
      `b2ecf04`. All three found no issues. The correctness lane independently passed all 40 auth
      cases across two runs; the lead's full provider suite passed 184 tests with two
      platform-specific skips.
- [x] Pass local Ruff lint and format, strict mypy, file quality, locked-SDD and Rulesync checks at
      `b2ecf04`. Final documentation-only evidence changes retain identical CLI bytes.
- [ ] Complete hosted checks, publish the pushed green head and round disposition, then return the
      PR to Ready and obtain a fresh independent validation disposition. Earlier installed and live
      reports retain their tested heads; no new live pass or operator working confirmation is
      claimed by the local regressions.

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
