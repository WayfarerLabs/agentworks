# AWS Secrets Manager plan

## Delivery and authority

Use one independent feature branch from `main` and one PR for AWS Secrets Manager. Azure, GCP, and
macOS Keychain ship separately. This effort's draft requirements await acceptance in Agention thread
`#157`. The lead owns architecture, sequencing, and this plan; implementation is delegated after
acceptance. No lockfile is appropriate while acceptance or delivery remains open.

## Definition of done

The backend meets the accepted requirements through the existing contract, permanent collateral
matches its behavior, required checks are green at the handed-off head, private review is clean, and
a complete published PR-level review and integration-testing disposition support merge readiness.
Overall goal completion additionally requires the operator's confirmation that all requested secret
work is done and working.

## Design

- [ ] Obtain authenticated requirements acceptance and designation of this SDD.
- [x] Complete factual scouting and official SDK/service prior-art research.
- [x] Review the FRD, architecture, plan, and authentication policy at one exact artifact head.
- [x] Publish the draft SDD checkpoint for review before implementation handoff.

## Implementation

- [ ] Register the capability and typed source/mapping models with schema and offline-inspection
      tests first; then implement version selection and exact text handling.
- [ ] Add operation-local SDK lifetime, authentication-impact policy, failure taxonomy, and
      diagnostic containment without changing credential identity or the core contract.
- [ ] Update permanent operator collateral with the working backend.
- [ ] Add meaningful backend, real credential-chain, schema, and resolver-boundary tests.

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

Independent project and complexity lanes cleared the revised proposal at `d8c760155` against main
`54ba3adcd`. Their optional wording corrections are incorporated. File-quality, relative-link,
typography, diff and locked-SDD checks pass; no runtime tests or provider operation are claimed for
this documentation-only revision. The final review-record update changes no implementation. CI and
the coherent checkpoint handoff remain pending.
