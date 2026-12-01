# Model-declared runtime interpolation: plan

Vehicle: one feature PR on `feat/model-declared-interpolation`, initially a draft `review-requested`
design checkpoint. The operator accepted groups A-D; implementation merged in PR #903. The final
regression coverage and SDD closeout use `test/interpolation-sdd-closeout` in one follow-up PR. This
effort is independent of the test-only cleanup in PR #896 and does not change that PR.

## Design checkpoint

- [x] Draft requirements, architecture, mechanism and migration strategy.
- [x] Audit core and all shipped system plugins, tracing candidate fields to consumers.
- [x] Publish the migration inventory with recommendations, costs and explicit choices.
- [x] Discuss and record the operator's disposition of new field adoption.
- [x] Complete independent project and complexity reviews of the design checkpoint.

Definition of done: the operator can select concrete field groups from the inventory; the design
distinguishes established requirements from proposed adoption. New runtime support is not implied by
publishing the draft.

## Shared declaration and existing support

- [x] Add the marker, bounded placement checks and schema extension.
- [x] Extend the common field documentation projection and scalar shorthand metadata.
- [x] Add the model-aware rendering adapter and migrate winning plaintext env.
- [x] Migrate selected Shell commands and native extra arguments with existing semantics.
- [x] Verify schema/documentation/runtime agreement and the literal unmarked default.

Definition of done: existing support has one eligibility declaration, normal model loading stays
context-free, and existing lifecycle, secret and compatibility behavior is preserved.

## Agreed new consumers

- [x] Replace proposed inventory dispositions with the operator's agreed adoption list.
- [x] Implement only agreed fields, including context threading and destination handling.
- [x] Validate each new boundary and preserve existing path/merge conventions.
- [x] Review the shipped manifests; change examples only where the new language helps, without
      mechanically replacing ordinary shell variables or already useful tilde paths.

Definition of done: each adopted field has a concrete consumption boundary, consistent checking and
execution values, destination handling that preserves its contract, field-aware failures and useful
examples.

## Permanent documentation and handoff

- [x] Add the dedicated `concept-templating` guide and useful command signposts.
- [x] Update the runtime-context reference, schema README and affected component docs.
- [x] Resolve the compatibility-cutoff documentation alignment with issue #878 as an explicit scoped
      decision, preserving the operator's two-minor-release policy.
- [x] Run appropriate behavioral tests and required gates; review generated field output.
- [x] Run independent project, complexity and correctness reviews for implementation.
- [x] Hand off the exact green head through the standard PR-level validation process.
- [x] Complete the SDD only after implementation, review and accepted validation; add its lockfile
      in the final delivery state.

## Post-merge closeout

- [x] Add behavioral regression cases for hidden nested interpolation, root-model placement and
      registration after forward-reference resolution.
- [x] Record the qualified PR-level integration evidence and permanent documentation homes.
- [x] Validate and independently review the closeout PR, including proving each new case detects
      removal of its guard.

Definition of done: the closeout PR retains production behavior, covers the three material review
gaps, preserves the integration report's limitations and delivers the lockfile with this work.

## Evidence

Candidate audit snapshot: `3ad615680ee8e1ef56c864170deaf62392578661`, 2026-11-13. Design-only
checkpoints do not claim implementation or live validation results. Record checkpoint checks, review
dispositions and later implementation evidence here as they occur.

### 2026-11-13 design checkpoint

Draft PR #903 publishes the six artifacts and the field list. Independent core and system-plugin
audits traced the recommendations against the snapshot above. Project and complexity reviews of
`fc5ac9f8d` found no material issues. Neither review approves new runtime fields before operator
disposition. The complexity review calls out PATH serialization as an implementation-design
prerequisite if group A is accepted.

Local file quality, relative document links, typography inspection, locked-SDD protection and
Rulesync checks passed. Exact-head CI results and the completed checkpoint signal are recorded in
the PR handoff. No runtime code, tests, permanent documentation or locked artifacts change in this
checkpoint.

### 2026-11-13 implementation checkpoint

The operator accepted groups A-D and marketplace deferral. Implementation migrated the six existing
declarations and ten new declarations; installer PATH remains unmarked/literal while its
source-boundary choice is open. New core metadata, model-aware adapters, Shell/native arguments,
installer command/checks, dotfiles fields, guide packaging and compatibility-window alignment are
implemented.

Independent project review was clean. Generic review reproduced hidden named-alias metadata which
could advertise interpolation without rendering; the correction rejects that unsupported shape while
preserving ordinary aliases. Complexity review found invented installer owner labels; the correction
names the real system/user install-command kinds. A focused complexity check confirmed that static
alias inspection is necessary even where schema emission hides a node, and that ordinary CLI imports
do not invoke the opaque-alias schema fallback.

The full unit run at `331a17c83` recorded 13,146 passes, 35 skips and five failures in 1,771.53
seconds; 15 nested checks also passed. The failures were outdated expectations for new
writable-directory interpretation, a moved render spy and an exact scalar schema node assertion. The
updated fixtures preserve explicit namespace literals and the planned-context-before-mutation guard.
All 114 tests in the affected orchestration, env-entry, schema and setup files passed with the two
private corrections composed. Ruff/format and strict Mypy across 1,038 source files passed.

Six actual CLI commands covering guide discovery/rendering, Shell/Codex explanation, install-command
samples and schema exited zero in a minimal environment and an isolated home. The home contained no
files after the read-only drive. The source distribution and rebuilt wheel carry the canonical
runtime-context guide source.

The public design review raises still-open scope and explicit-render-contract choices. The lead
recommends C/D-only new adoption and a missing-annotation error for explicit render calls, with the
unreleased raw helper removed. Those amendments await operator direction; no requirement change is
inferred from the review. PR #903 remains draft with `awaiting-direction`, and no implementation
completion or merge readiness is claimed.

### 2026-11-13 explicit-render contract ruling

The operator accepted the missing-annotation error and removal of the unreleased raw helper, and
requested an explanation of the proposed adoption reduction. Explicit scalar/list adapters now
require the matching declaration, including for null and empty values. Ordinary unmarked model
access remains literal. The existing A-D adoption scope is unchanged pending that discussion.

All 384 affected schema, env, secrets, harness and setup tests passed. Strict Mypy across 448 source
files, targeted Ruff and repository file-quality checks passed. Private review evidence and the
exact pushed head will be recorded in the PR update.

### 2026-11-15 PATH adoption and branch integration

The operator retained all A-D fields and explicitly required interpolation of PATH contributions,
with documentation of their ultimate handling. Both installer runners now render those elements
before remote checks or execution. They preserve skipped/successful contributions and failed-install
exclusion. Profile writers retain textual shell-fragment handling, leading tilde conversion and
their existing ordering/deduplication. The unused insertion-encoding hook is removed. No shell
grammar restriction or downstream escaping change is introduced.

The permanent runtime-context reference and its guide import explain both processing stages,
available setup context, batch timing, reinitialization and the difference between namespace
escaping and shell quoting. Resource field guidance explains the same destination. Existing bundled
install manifests retain useful tilde paths; no mechanical spelling migration is needed.

The PATH worker passed 156 focused tests, including six controlled real-shell cases across both
runners' success/skip/failure paths and two located unavailable-context checks. Root merged main at
`432766fad`, preserving its Claude conversation selection alongside model-aware argument rendering;
166 merge-focused tests passed. Source/test Mypy passed across 1,071 files, Ruff and formatting
passed, and six real CLI discovery/explanation/sample/schema commands exited zero in an isolated
home. The PATH element advertises interpolation and the home remained empty. Full-suite and final
private-review results are still pending at this checkpoint.

### 2026-11-15 implementation validation

The composed implementation at `e0284d19c2bac49cc140a2cecc8e5fef5156c20c` passed the full
non-integration suite: 13,766 tests passed, 58 skipped and 15 nested checks passed in 361.86
seconds. The test selection matches CI and used four workers plus the Python 3.11 conformance
interpreter. Independent project, complexity and generic correctness reviews are clean on that exact
head, including PATH consumption, documentation, encoder removal and the Claude merge intersection.

Ruff, formatting across 1,107 files, strict Mypy across 1,071 source/test files, typer isolation,
repository file quality, locked-SDD protection and Rulesync drift checks passed. Website Python
tests (160), Node tests (103) and deterministic double builds for both site bases passed. The first
local build invocation refused an output path inside the checkout; the corrected temporary-output
builds passed and removed their outputs. Six actual CLI commands passed in an isolated home, as
recorded above. No managed backend resources or model calls were used; these checks do not claim
live VM initialization coverage.

Implementation is complete for the six migrated declarations and eleven accepted additions. The PR
handoff records final CI and requests independent integration validation. SDD closeout and its
lockfile remain open until that PR-level evidence is accepted; neither is claimed by the private
quality loop.

### 2026-11-29 closeout authorization

The operator directed "Please do #1 and #2 in your list above": the focused regression tests and SDD
closeout, plus directly related issue housekeeping. The operator also authorized up to three PR
feedback/fix cycles per PR through the standard development process. The accepted integration
evidence and remaining limitations are recorded in [validation](validation.md); no new runtime
feature or broader shell/transport repair is part of this closeout.

PR #903 was handed off at `6444bf58b7f2038a027e3435b898a0dd75e2b9d6`, with all fourteen hosted
checks passing, and merged on 2026-11-16. Its integration report recommends merge as-is for the
changes exercised and identifies no new product fix. The final material complexity-review finding
was missing behavioral coverage for three retained validation guards; this follow-up supplies those
cases before locking the effort.

At base main `782cdd79d`, the closeout's schema/conformance selection passed 2,248 tests and its
focused installer/profile selection passed 125 tests. Removing each of the three guards separately
made its new regression case fail; production source was restored after every experiment. Strict
Mypy passed across 1,202 source/test files, and the edited Python files pass Ruff lint and format.
No production source changes are included.

Issue housekeeping closed the original request #426 and the now-resolved setup issue #874 with
implementation and behavioral evidence. Issue #878 stays open with its stale alignment paragraph
corrected and shipped 0.20.0/0.20.1/0.20.2 recorded. These patch releases form one warning minor
line; compatibility remains supported through 0.21.x, with removal planned for 0.22.0 after both
warning releases actually ship.

Independent project and complexity reviews of closeout head `8fae676f3` found no blocking or
important findings. Both confirmed that the three tests exercise distinct real validation
boundaries, preserve production behavior and avoid prose assertions; the complexity review read the
guard-removal evidence. The final follow-up records those reviews and corrects a spelling-only lint
finding in the evidence summary. Hosted CI and the PR-level handoff provide the final delivery
checks.
