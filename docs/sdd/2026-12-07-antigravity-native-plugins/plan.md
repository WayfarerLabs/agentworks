# Native plugin delivery plan

Owner: effort lead `wf-agw-neon`. Base: `442c17a1537dd738a9e6a4ee0390f8436fbf21b0`.

The operator requested building native `agy` plugin management from latest main on 2026-12-07.
Requirements are drafted in [frd.md](frd.md). The operator's authenticated build instruction is the
implementation charter; the lead withdrew a separate coding-permission gate in Agention thread #519.
Formal acceptance and governing-SDD designation are not claimed. Implementation and private
validation are complete; hosted CI, independent PR validation and final disposition remain open.

## Vehicle and ownership

One feature PR from `feat/antigravity-native-plugins`, based on main, carries the coherent adapter,
behavior tests, permanent collateral and this SDD. Substantial implementation is delegated to an
isolated `agentworks-dev` branch. The lead owns architecture, this plan and integration. Independent
project, complexity and generic correctness/security lanes review one pinned implementation head
before handoff. A separate PR-level review follows publication.

The operator's existing feature-branch publication authorization and allowance of up to three
published feedback/fix rounds per PR continue to apply. Each round obeys the minimum one-hour
handoff interval and fixed-batch discipline. Final merge disposition is separate.

## Requirements and architecture

- [ ] Record the operator's requirements review and final disposition at the concrete handoff.
- [x] Complete pinned-current-main code scouting and current native CLI protocol research.
- [x] Write the HLA and any necessary ownership/command-protocol detail from observed facts.
- [x] Obtain independent design review and resolve material findings.

Done when the user-visible scope and the identity, ownership, failure, configuration and scope
boundaries are concrete enough to implement without guessing native behavior.

Both independent project and complexity lanes returned clean design rechecks at
`2ce1dbfc52c73adedfa6569d23cf630d13fde2da`. Their earlier findings corrected missing-package repair,
partial-copy ownership, source changes, account-generation recovery, native metadata cleanup,
historical empty configuration, credential-free sources and public-catalog transport boundaries.
These are design verdicts, not implementation or backend acceptance. Implementation is delegated on
the isolated `feat/antigravity-native-plugins-impl` branch.

## Implementation

- [x] Implement focused plugin declarations with existing inheritance and input boundaries.
- [x] Implement native observation, guarded convergence, adoption, retirement and retry.
- [x] Compose plugin claims with settings, artifacts and MCP without losing prior ownership.
- [x] Add meaningful behavior tests for supported sources, idempotence, enablement, drift,
      failed/interrupted mutations, retirement and claim composition.
- [x] Update permanent guides, sample configuration and affected discovery/schema collateral in the
      same change as the behavior they describe.

Done when the actual native installation, recorded state and subsequent repair agree, and existing
integration behavior remains covered.

## Validation and handoff

- [ ] Run affected local behavior tests and required repository gates on a coherent exact head.
- [x] Complete independent private project, complexity and generic correctness/security reviews.
- [x] Exercise actual generated setup against isolated native plugin fixtures and independently
      verify cleanup, keeping source/unit evidence distinct from native and backend observations.
- [ ] Publish the complete feature head and pass full hosted CI before Ready.
- [ ] Complete a separate PR-level review and the configured independent backend validation handoff.
- [ ] Critically read published findings and complete authorized feedback/fix rounds as needed.
- [ ] Record final disposition and exact evidence, coverage gaps and remaining operator actions.

Done when the requested native-plugin lifecycle has measured evidence at its real boundaries and the
final handoff identifies the exact reviewed head and checks. A green unit suite alone does not
complete native or backend acceptance.

## Implementation and private validation evidence

The implementation is published in draft PR #1029 at
`db02ac205cbe2cd5b5ea7cd535a1a5dfc9c2433e`. Latest main was refreshed and incorporated at
`d2343d3985cd65ec1705d7f7831952fa04fb60ac`. All three private lanes returned clean rechecks of
that implementation. Earlier findings corrected source identity, replacement preflight,
cancellation, traversal, close mutation guards and configuration preservation.

On that exact implementation, the coherent affected/adjacent test selection passed 500 tests. One
existing supplementary-group case passed separately in a mapped fixture environment because the
outer host's overflow group is not mapped. Full Ruff, formatting, mypy (1,281 files), file quality,
rulesync, locked-SDD and CI's exact Typer isolation check exited zero. Website Node tests passed
103 cases; deterministic double builds matched for both site bases. The initial Python website
run failed 11 Chromium startup checks; an isolated mapped run passed all 160 cases. Full hosted
Linux and Windows test matrices remain separate required evidence.

The native acceptance lane installed the wheel built from that implementation, verified installed
payloads and executed real user-facet dispatch, guest programs and SQLite checkpoints against
released `agy` 1.5.25 on Linux ARM64. Eighty native commands exercised local installation,
equivalent-source repetition, saved-variable preservation, enablement, drift protection, safe
retirement, invalid and valid replacement, malformed metadata, required-variable handling, the
public Stripe 0.0.2 archive and an actual Git capture. No product defect was observed. Required
configuration correctly retained a disabled owned package with incomplete setup and native UI
guidance. Installed CLI discovery and schema checks passed. The lead independently verified removal
of fixture profiles, archives, mounts and process working directories.

This lane used local namespace transport, not a managed backend or SSH. Official catalog archives,
authenticated sources, native UI/runtime, distinct unprivileged account execution, live adoption,
missing-package repair, generation rollover, checkpoint interruption and concurrent native changes
remain unmeasured there. Git-specific withdrawal was not exercised after the 80-command limit;
its disposable profile was removed. Unit or source review evidence does not close these gaps.
