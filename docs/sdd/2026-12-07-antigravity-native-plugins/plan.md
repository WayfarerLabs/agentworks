# Native plugin delivery plan

Owner: effort lead `wf-agw-neon`. Base: `442c17a1537dd738a9e6a4ee0390f8436fbf21b0`.

The operator requested building native `agy` plugin management from latest main on 2026-12-07.
Requirements are drafted in [frd.md](frd.md). The operator's authenticated build instruction is the
implementation charter; the lead withdrew a separate coding-permission gate in Agention thread #519.
Formal acceptance and governing-SDD designation are not claimed. All three authorized source
correction rounds are complete. The final candidate has green hosted checks, clean private and
separate source reviews, passing local native checks and passing managed-backend plugin lifecycle
validation. Final operator merge/release disposition and shipped-build acceptance remain open.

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
- [x] Complete a separate PR-level review and the configured independent backend validation handoff.
- [x] Critically read published findings and complete authorized feedback/fix rounds as needed.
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

The record-only commit `c828d286bfd291ec17a2bfda9f346673a5ca505c` left the complete tested CLI tree
unchanged. CI run `47978773045` passed all ten jobs: each Linux Python version passed 17,164 tests
with 273 skipped; Windows passed 870 with 23 skipped. PR source re-review `6233955397` confirmed F1
fixed in source and B1/I1/I2 still fixed, without new material issues. The PR returned Ready at
2026-12-08 03:39:45 UTC through handoff comment `7504987932`.

## Backend report and correction round three

Configured integration report `7613393263`, published on 2026-12-11, verified F1 on macOS 27.2 ARM64
controlling local Lima 2.3 and Windows Server 2025 controlling remote Lima 2.3. Both actual
administrator and ordinary-agent accounts acquired native installed raw ownership correctly. The
report also covered public GitHub and Stripe catalog lifecycle, equivalent GitHub URL stability,
saved settings, preferences/MCP composition, quoted paths and controlled LFS-pointer refusal. Its
wheel SHA-256 was `35a5480aba292b62ccdd04401179d04a1eac9ef21e05327fda0ee8d65009edd7`. These are the
configured tester's observations, distinct from the lead's local namespace evidence.

The tester's separate managed Antigravity 1.5.28 health prompt returned `TEST_OK` using Gemini 3.6
Flash/Medium. Operator-approved first-run terms kept optional interaction sharing off. This verifies
harness health in an empty-plugin profile, not plugin-specific AI tasks. Live cancellation remained
unvalidated because the test harness failed before its acknowledgement/interrupt step. Other backend
cells, exact Windows 11/WSL2, private-source authentication and required-variable UI were outside
that run. The testing session independently checked cleanup; this lead has not audited its remote
inventory.

Two Important findings remain from that head. F2: unrelated native inventory can omit optional
`source`, which the observer reads before selecting its target, blocking otherwise-owned withdrawal.
F3: account-wide native listing can remove an unrelated import registration when its package is
missing. A parser-only fix cannot preserve that registration. The lead accepted both in critical
reading `7666792770`, with moderate localized observation/guard work expected. Optional M1 narrows
shared adoption guidance to Antigravity's actual package and registration evidence.

Round three freezes F2, F3 and M1 after the original Ready handoff's one-hour window has elapsed.
The PR was verified Draft before changes. Latest main `e98173d81d36403b8e89ac2e3f03ecae19382fed` was
integrated at `d4ba0e5ceae7bfddc988728afffa03295d909502`. A bounded native factual scout is checking
observation and mutator side effects before the lead finalizes the safety boundary. An isolated
developer owns product, tests and permanent collateral; the lead retains architecture and this SDD.
The operator explicitly requires waiting for the actual integration report on every iteration, even
when it takes hours. Ready alone will not end this round's monitoring.

The native scout reproduced account-wide list pruning on released 1.5.25 and checksum-verified
latest stable 1.5.30. Direct install, enable, uninstall and validate preserved the stale unrelated
registration in the measured controls. There was no supported target-scoped list. The lead selected
a bounded no-follow real-directory proof for every registered name before listing, plus target-only
inventory source-format verification. Missing or unverifiable registered packages refuse the list
and preserve state for recovery. This is a conservative preflight, not an account-wide cleanup or an
atomic guard against concurrent native changes. Persisted metadata accepts an omitted unrelated
source label but continues to reject a present non-string value.

The developer delivered `024ef3e68e20e7a90bd676d465b0961ce41af869`. It guards every persisted
registered name before listing, accepts source-less unrelated rows, retains target source-format
proof and adds preservation/recovery regressions. Shared adoption guidance now distinguishes
native-reported associations from Antigravity's package-equivalence evidence. The six-module
Antigravity suite passed 273 tests; the two strengthened source-omission cases also passed. Full
Ruff, formatting (1,323 files), mypy (1,283 files), Typer isolation, Python 3.11 guest compile/load
and changed-document checks exited zero.

## Validated candidate and publication handoff

All three private lanes returned no material findings at `9c51e64e4e24bbae67e06074a54c212dfb7ee58a`.
The project lane's optional suggestion to extend the registered source-less neighbor withdrawal test
was acknowledged through a mandatory real native case rather than more fake-only coverage. Lead full
file-quality, rulesync and locked-SDD checks exited zero. CI run `49073040594` passed all ten jobs:
each Linux Python version passed 17,278 tests with 273 skipped; Windows passed 935 with 23 skipped.
The PR returned Ready at 2026-12-13 05:58:07 UTC through handoff comment `7667076675`.

The exact installed wheel passed four lifecycle scenarios in 60 released Antigravity 1.5.30
commands. Its SHA-256 was `209a9111e74b1dc4865dabdf437e332cd2b763b9730ebedb575fbaf082fafb6c`. All 31
checked production payloads matched Git, wheel and installed resources. Actual source-less neighbors
survived repeat and withdrawal, including the registered case whose omitted source native uninstall
normalizes to an empty string. Missing or symlinked registered packages stopped before listing,
preserving metadata and claims. Fresh installation ran only validation while a neighbor was missing;
restoration allowed install and withdrawal. Actual raw fingerprints under umask 027, preferences/MCP
composition and acknowledged-install cancellation also passed. The lead independently verified
cleanup and the 60 successful native exits. Controlled cancellation timing and namespace execution
remain distinct from actual terminal interrupts and SSH under ordinary accounts.

Separate PR source re-review `6318245500` found F2/F3 fixed, M1 addressed and no new material issue.
The reviewer independently exercised the guard and target-source boundaries and verified hosted
conclusions. The lead accepted that reading. No new product change followed this candidate.

Configured integration report `7667715103`, published at 2026-12-13 06:49:26 UTC, tested that exact
candidate and recommended merge as-is with no Blocking or Important finding. Linux workstation to
remote Lima and macOS 27.2 to local Lima both exercised native Antigravity 1.5.30, administrator and
ordinary accounts, and exact installed-wheel provenance. The tester's wheel SHA-256 was
`d7c76d17a04e0a6b60e756f6986c537136a7bf8407b8b55b39a19e972eddce22`. The tested head and CI
composition had the same complete tree. Sixteen Linux and 22 Mac structural checks passed.

Both F2 and F3 passed on those routes. A genuine source-less unregistered neighbor survived repeat,
replacement and explicit-null withdrawal. While a registered neighbor's package was absent, setup
reported incomplete and retained native documents, registrations, trees and claims; restoring it
allowed withdrawal to complete. Native directory modes, preferences and managed/unmanaged MCP
remained correct. The Mac run also exercised public Better Stack Git and Stripe catalog lifecycle
and a fresh account generation. The testing session independently verified remote cleanup; the
lead's separate cleanup audit covered local fixtures, not the tester's remote inventory.

The current native model-health attempt returned `Model unavailable` without an assistant response.
It does not prove successful current-model authentication or inference, and its cause is
unestablished. No provider fallback, billing or IAM change was made. Earlier successful model-health
and fresh/resume/force-new results retain their actual versions and fixtures. Current-head Windows,
cloud/PVE/WSL, private Git, required-variable UI, guest power-cycle and live cancellation were not
covered by this backend run. CodeQL run `49073036809` passed all three jobs. Copilot's separate
quota failure supplied no code-review verdict.

The lead accepted the report in critical reading `7667779327`. Its two optional Minors, identifying
the offending registration in diagnostics and adding more shared-guide signposts, are acknowledged
without further source changes. Current recovery guidance and corrected adoption documentation are
adequate. The three-round source correction allowance is exhausted, with every material item
resolved. A new material correction would require authenticated operator disposition.

This evidence-only update preserves the complete CLI tree from the validated candidate. It leaves
the SDD unlocked because operator disposition and actual shipping remain open; formal acceptance of
the draft requirements is not inferred from a review or merge. Final steps are operator-directed
feature/release publication, verification of the containing published artifact, and bounded native
acceptance of that shipped build. The earlier authenticated AI Pro research profile remains an
authorized candidate fixture for this goal, without inspecting or copying credential material.
