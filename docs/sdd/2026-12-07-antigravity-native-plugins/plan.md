# Native plugin delivery plan

Owner: effort lead `wf-agw-neon`. Base: `442c17a1537dd738a9e6a4ee0390f8436fbf21b0`.

The operator requested building native `agy` plugin management from latest main on 2026-12-07.
Requirements are drafted in [frd.md](frd.md). The operator's authenticated build instruction is the
implementation charter; the lead withdrew a separate coding-permission gate in Agention thread #519.
Formal acceptance and governing-SDD designation are not claimed. The initial implementation and
round-one corrections have green hosted CI and completed source reviews. Configured backend testing
identified a separate directory-permission ownership defect; round-two revalidation is underway.
Final backend retesting and disposition remain open.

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

- [x] Run affected local behavior tests and required repository gates on a coherent exact head.
- [x] Complete independent private project, complexity and generic correctness/security reviews.
- [x] Exercise actual generated setup against isolated native plugin fixtures and independently
      verify cleanup, keeping source/unit evidence distinct from native and backend observations.
- [x] Publish the complete feature head and pass full hosted CI before Ready.
- [ ] Complete a separate PR-level review and the configured independent backend validation handoff.
- [ ] Critically read published findings and complete authorized feedback/fix rounds as needed.
- [ ] Record final disposition and exact evidence, coverage gaps and remaining operator actions.

Done when the requested native-plugin lifecycle has measured evidence at its real boundaries and the
final handoff identifies the exact reviewed head and checks. A green unit suite alone does not
complete native or backend acceptance.

## Implementation and private validation evidence

The implementation is published in draft PR #1029 at `db02ac205cbe2cd5b5ea7cd535a1a5dfc9c2433e`.
Latest main was refreshed and incorporated at `d2343d3985cd65ec1705d7f7831952fa04fb60ac`. All three
private lanes returned clean rechecks of that implementation. Earlier findings corrected source
identity, replacement preflight, cancellation, traversal, close mutation guards and configuration
preservation.

On that exact implementation, the coherent affected/adjacent test selection passed 500 tests. One
existing supplementary-group case passed separately in a mapped fixture environment because the
outer host's overflow group is not mapped. Full Ruff, formatting, mypy (1,281 files), file quality,
rulesync, locked-SDD and CI's exact Typer isolation check exited zero. Website Node tests passed 103
cases; deterministic double builds matched for both site bases. The initial Python website run
failed 11 Chromium startup checks; an isolated mapped run passed all 160 cases. Full hosted Linux
and Windows test matrices remain separate required evidence.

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
remain unmeasured there. Git-specific withdrawal was not exercised after the 80-command limit; its
disposable profile was removed. Unit or source review evidence does not close these gaps.

## First handoff and correction round one

The first Ready handoff was `207193d875642b61bc30d1544b9599da8b750ad2` at 2026-12-08 00:59:05 UTC.
Full hosted CI run `47957003852` passed all ten jobs on that head. Each Linux Python 3.12, 3.13 and
3.14 suite passed 17,139 tests with 273 skipped; Windows passed 870 with 23 skipped. The configured
independent backend tester was requested through Ready, following the operator's handoff
instruction.

The separate PR-level source review found three material defects: case-only GitHub URL edits could
clear saved variables, cancellation could discard an acknowledged install before its ownership
checkpoint, and capture could accept unresolved Git LFS pointers. The lead independently reproduced
the witnesses, accepted all three within the existing design and published the critical reading in
PR review `6232444976`. Copilot reported quota exhaustion and supplied no source review.

After the required one-hour window, the fixed batch remained those three items, with no additional
published findings or inline threads. The lead verified draft state before edits. The original
implementation owner delivered `c097320add92b95f0a1ef67740c1064c48f1d7f1`, preserving equivalent
GitHub identities, reconciling acknowledged mutations before cancellation and refusing unresolved
pointers before replacement. The owner's coherent 13-module selection passed 442 tests; full Ruff,
formatting, mypy and changed-guide checks exited zero. This is correction round one of the
operator-authorized maximum of three, not a new requirements amendment.

The first private candidate `c4af30c1b0f8691069f2ab6cd9673991f0268e8b` passed three affected native
scenarios in 43 commands, including actual acknowledged install/uninstall cancellation and
independent SQLite queries. Cleanup was independently verified. Private rechecks found related
edges: canonicalization changed Git's transport URL, the pointer check missed supported legacy or
whitespace-prefixed forms, and pending cancellation masked a fatal checkpoint error. That
candidate's native report remains historical evidence rather than final clearance.

The original owner refined the same batch at `7857a12c4459dc75484d4e0561aaaf59b3f2a76b`, separating
acquisition spelling from identity, retaining fatal checkpoint failures and recognizing the
decoder-supported pointer forms. The coherent 13-module selection passed 444 tests; full Ruff,
formatting, mypy and guide checks exited zero. These private refinements do not consume a second
published correction round.

All three private lanes returned no material findings at `23043685eaec82a8d5e4e8303aead7b4102728ee`.
The generic lane's optional pointer-format wording note is clarified in the research record. The
installed wheel from that exact head passed the refined native acceptance in 43 further commands,
for 86 in round one. The test proved the mixed-case Git route, equivalent-source stability, legacy
pointer refusal, real acknowledged cancellation and a scoped SQLite trigger failure whose original
error survived pending cancellation. A retry confirmed native absence before clearing the retained
claim. All 14 feature payloads matched the Git blobs, wheel and installed resources. The wheel
SHA-256 was `59c3e3c41c31a85eeb7bb1cbaf6a82ceeb62a4b2caaa98d84dba887ce3f22cd9`. Cleanup was
independently verified. Local namespace transport, injected event timing and a controlled SQLite
fault remain distinct from actual terminal interrupts, SSH and managed-backend evidence.

The record-only commit `cc9c387d734444f81e8670e0c4581bdc1291a849` left that CLI tree unchanged. All
ten jobs in CI run `47971456597` passed: each Linux Python version passed 17,152 tests with 273
skipped; Windows passed 870 with 23 skipped. Independent PR re-review `6233623306` confirmed B1, I1
and I2 fixed, with no new material checkpoint finding. Round one closed as a draft
`review-requested` checkpoint, observed at 2026-12-08 02:53:38 UTC, because carried F1 still blocked
merge intent. No lock or final completion claim was made.

## Correction round two

The configured integration tester published F1 at 02:07:54 UTC, after round one's fixed-batch
freeze. Its real admin/agent tests on both controller routes found valid `0755` directories
recreated as `0750` by native installation under managed `umask 027`; ownership verification failed
and withdrawal left the enabled package. That mode path was unchanged by round one. The lead
accepted F1 in critical reading `7503830601`; the checkpoint re-review reconfirmed it as carried
rather than a new defect.

Round two froze F1 alone after final input checks at 03:02 UTC. It answers the original 00:59:05 UTC
Ready handoff, whose one-hour window had elapsed. An independent literal reading of the delivery
rule confirmed that a new clock is not inferred for this carried report; feedback about the new
checkpoint retains its own clock and later batch. The lead removed `review-requested` before source
work. Refreshed main remained `d2343d3985cd65ec1705d7f7831952fa04fb60ac`.

Permission research measured both ACL-bearing and ACL-free native creation. The lead's two-digest
response received a bounded complexity review. It preserves exact staged guards, raw ownership and
conservative unowned/unknown matching, with no public or persistent field or account-policy change.
The original owner delivered `f350727bd72ae191689512372ec96bcde5e322a3`. Its coherent 13-module
selection passed 456 tests, including 112 focused cases; full Ruff, formatting, mypy, Python 3.11
guest checks and changed-guide checks exited zero.

All three private lanes returned no material findings at `7653adddcb6536167a428c5490ac386d56b6dff3`.
Independent checks preserved the historical raw encoding across directory/file mode combinations and
confirmed that only directory execute changes leave package equivalence intact. The raw staging
guard, acknowledged-only comparison, actual raw claim and immediate enablement path were traced
independently.

The exact installed wheel from that head passed six native scenarios in 67 commands. ACL-free `027`
and ACL-bearing `022` produced different raw stage/installed hashes while the package digests
matched, and SQLite recorded the installed raw fingerprint. Repeat and disable/re-enable preserved
configuration. A later installed directory execute-bit change blocked withdrawal; restoring it
allowed complete removal. Preexisting raw-mismatched state stayed unowned, staged directory drift
refused native publication, acknowledged transformed-install cancellation retained its claim, and
the offline Git lifecycle passed. All 14 feature payloads matched Git, wheel and installed
resources. Wheel SHA-256: `3e585673d6775b8d8e86dfcf316d146ffe09df4d7e0f76ccf09cca61cdacefb3`.
Cleanup was independently verified. These are local namespace observations with controlled event
timing, not actual managed account, SSH or terminal-interrupt acceptance.

This record-only update leaves the CLI tree unchanged. Exact-head hosted CI and final PR-level
re-review remain pending. The configured backend F1 retest follows a new Ready request after the
gates pass. This is round two of the authorized maximum of three; final disposition remains open.
