# macOS Keychain plan

## Delivery and definition of done

One independent feature branch from `main` and one PR deliver this backend. Requirements acceptance
is pending in Agention thread `#159`. The lead owns architecture, sequencing, and this plan;
implementation is delegated only after acceptance. Keep the SDD unlocked while work remains.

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

- [ ] Add portable plugin registration, typed source/mapping models, offline readiness, and lookup
      description through the current backend contract.
- [ ] Add the isolated native worker, exact ABI bindings and ownership, interaction policy, typed
      native outcomes, and exact text handling.
- [ ] Add bounded parent execution, strict value-free preview/result protocol, cancellation, pipe
      containment, and cleanup.
- [ ] Update permanent operator collateral and add meaningful portability, protocol, deadline,
      resolver, and native-boundary tests.

## Validation and delivery

Follow the repository's `agentic-dev-process` and `integration-testing` skills for gates, private
lanes, exact green handoffs, independent PR-level/live validation and feedback batching. The
operator's continuing goal permits up to three feedback/fix rounds per PR. This checklist records
backend-specific evidence rather than restating that procedure.

- [ ] Recheck current main and pending PR #1080 before implementation handoff; use only the actual
      shared closed results and declared-files contracts, or record an explicit predecessor.
- [ ] Exercise one provider-backed name shared by environment and file references, exact multiline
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
