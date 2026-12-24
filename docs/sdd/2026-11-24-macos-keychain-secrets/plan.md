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
- [ ] Confirm static inspection performs no provider work and records/logs contain no plaintext or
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

- [ ] Complete private project/complexity review and applicable documentation gates on the revised
      proposal, then publish one coherent checkpoint and reapply `review-requested`.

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
1080 remains unmerged at `92a463c4e4d5fbda15df1a2782bbb1277c242e73`; the backend uses the actual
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

The generic correctness lane then reproduced an unreaped detached worker after real SIGINT at
`9d4981cd2`: three isolated synthetic runs propagated cancellation but left the killed child as a
zombie until explicitly waited on. The separate repair `308325c0f` replaces `subprocess.run` with a
small standard `Popen`/`communicate` helper that kills and waits on exceptional exits and closes the
private pipes. Launch time also reduces the remaining timeout. All 122 Keychain tests now pass
locally, including actual SIGINT/reaping, real child timeout, protocol and cleanup regressions.
Exact-head private follow-up and full validation remain open. The original implementation tree is
unchanged while its separate full-suite baseline run completes.
