# Plan

Delivery vehicle: one pull request from `feat/native-npm`, containing one coherent feature. The
session lead owns these artifacts, architecture, and integration.

- [x] Add validated npm fields to admin and agent declarations and resolved state; verify
      inheritance, instance overlays, schema emission, and disabled behavior.
- [x] Implement a shared native npm runner with per-user prefix, minimum age, version checks, strict
      package engines, and actionable failure handling.
- [x] Make mise optional at VM scope and arrange both user flows so mise and npm precede custom user
      install commands with their executables on PATH.
- [x] Update permanent guides, generated field teaching, and affected sample configuration to
      describe actual behavior and runtime provisioning.
- [x] Verify npm against a local registry with old/new direct and transitive releases, explicit
      pins, reinitialization, and executable invocation.
- [x] Run appropriate repository checks and independent project, complexity, and generic correctness
      reviews; resolve material findings.
- [x] Record the final validation evidence and any unavailable VM coverage before closeout. Do not
      claim unperformed checks or create a lockfile early.

## Validation

Production head `6d6289f2672b29bda0b6b1aa28d5f5685eb69f26` passed the full non-integration suite:
13,140 passed and 35 skipped. The clean rerun followed an initial run that found an outdated VM
projection field expectation and a single cancellation watchdog timeout. The projection expectation
was corrected, and the entire cancellation test group and clean full suite passed without a
runtime-state code change.

The real local registry suite passed with npm 11.16.0 (six passes, one exclusion case unavailable in
that release) and npm 12.2.2 (seven passes). It verifies direct and transitive registry age
filtering, exact-pin refusal, zero-age installs, stricter age on reinit, and inherited exclusion
overrides. Native executable invocation runs with a provisioned Node binary and no mise
configuration in the isolated home. The sixth case installs a package that replaces npm with an
unsupported version and verifies that the remaining batch stops before its age policy can be
ignored. The seventh case refuses an incompatible Node engine even when user npm config enables
force and disables strict engine checking.

Eight initialization tests cover all mise/npm toggle combinations for both user roles, executing
PATH lookups inside the actual generated profiles before custom commands and after the final profile
write. Declaration tests cover inheritance, instance overlays, strict input types, and emitted
schema fields. Twelve real Bash login tests additionally cover `.profile`, `.bash_profile`, and
`.bash_login`, retaining dotfiles, handling files without a terminal newline, and avoiding duplicate
package PATH entries.

The first independent review round identified a mid-batch npm replacement bypass, Bash startup
precedence, and overly broad dependency-age wording. Corrections recheck npm before every install,
attach the managed profile to existing Bash startup files, and qualify age coverage as
registry-resolved releases. The complexity pass removed the duplicate agent mise PATH writer by
publishing package paths once before both installers. The second review caught missing newline
separation when appending to existing shell files; the corrected append is covered by actual
login-shell tests. An unused runner return value was also removed. Final project, complexity, and
generic correctness reviews at the tested production head report no remaining material findings.
Exact source-line matching also prevents a filename mentioned in a comment from suppressing managed
profile setup.

ruff, mypy, formatting, file-quality lint, Typer isolation, locked-SDD checks, and Rulesync drift
checks pass. Website verification passed 160 Python tests, 103 Node tests, and deterministic double
builds for both site bases. Isolated-HOME CLI checks passed for resource explanation, samples,
schemas, and `concept-npm` guide discovery. Those original checks used no VM backend and did not
establish remote SSH or VM create/reinit coverage; the later independent live report is recorded
under round 2 below with its actual tested head.

## Publication verification (2026-11-13)

Before publication, the feature was rebased without conflicts onto main `3ad615680`. The npm and
initialization implementation files are unchanged from the previously tested production state. The
original full-suite evidence above belongs to the pre-rebase head. On rebased head `134dd9473`, 225
focused npm, profile, initialization, projection, and upstream tmux startup tests passed; ruff,
formatting, and mypy passed as well. Full current-head CI and PR feedback are tracked on the pull
request. The operator authorized up to three feedback and fix rounds under the standard delivery
process.

## PR feedback round 1 (2026-11-13)

The operator's three-round allowance authorizes this batch. It began after the first handoff's
one-hour feedback window, with PR #902 returned to draft before changing its head.

- [x] Make the managed profile safe to source repeatedly, covering historical source spellings, Bash
      startup chains, repeated final source repair, nested shells, and later profile rewrites.
- [x] Use the same home-relative npm bin spelling as custom commands and normalize the admin
      profile's home-relative paths before deduplication. Preserve existing lookup precedence.
- [x] Resolve wrapper-provided npm to its CLI script and verify the isolated executable's version
      before testing package behavior. Require npm's resolver error for the too-new exact pin.
- [x] Replace the CodeQL false-positive URL assertion with repository setup behavior checks.
- [x] Explain the agent dotfiles-before-custom-command compatibility change in the operator guide.
- [x] Complete the private project, complexity, and correctness reviews and record their evidence.

Local verification passed 158 focused npm, declaration, initialization, and shell-profile cases,
plus 13 mise and install-command cases. Native npm 11.16.0 passes six cases with one unavailable
age-exclusion case, both through the host shim and with PATH selecting the runtime's npm shell
wrapper directly. Native npm 12.2.2 passes all seven cases. The isolated fixture checks that its
resolved CLI reports the selected version before any negative install case can run. ruff,
formatting, full mypy, file-quality lint, and whitespace checks pass. Remote VM coverage remains
unavailable; these results exercise the real local npm resolver and local shells.

The private project and generic correctness lanes found that retaining the first normalized admin
PATH entry changed lookup precedence. The correction retains the last occurrence, matching prepend
semantics and the agent flow. Interleaved-path tests now guard both roles and all toggle
combinations; independent competing-executable probes pass under sh, Bash, and Zsh. All three
private lanes are clean at code head `09adfebd6`. Current-head CI, thread disposition, and the round
handoff are tracked on PR #902. An initial draft push found a formatting issue in this evidence
paragraph; it was fixed before the round handoff.

## PR feedback round 2 (2026-11-29)

The operator resumed the effort and explicitly requested careful integration with current main. The
prior ready handoff was `77bc66b43`; refreshed main is `782cdd79d`. The PR returned to draft before
integration. This round retains main's account-bound execution requests, installer PATH publication,
locking, interpolation, and initialization behavior while porting npm and the independent VM-level
mise flag onto those APIs.

- [x] Integrate current main and adapt the npm runner, both user initialization flows, and their
      behavioral tests without restoring the retired transport interface.
- [x] Clarify new-login behavior and current installation ordering in the guide, and record the
      newly received independent live report with its actual tested head and limitations.
- [x] Complete independent project, complexity, and correctness reviews of the combined runtime.
- [x] Finish combined-runtime validation and record its limits. The round-2 handoff, separate
      PR-level review, and final-head CI are tracked on PR #902.

The independent tester's report published on 2026-11-14 recommends merging `77bc66b43` as-is. It
reports all twelve local gate families passing, 13,424 non-integration passes with 61 skips,
verified packaging, and a Linux aarch64 workstation driving remote Lima on Debian 13. The campaign
covered admin/agent packages, release-age and engine policies, toggle combinations, reinitialization
and repair, shell PATH behavior, a managed session, reboot, and scoped cleanup. Its first
npm-enabled admin initialization was reinit after explicit runtime staging, not initial VM-create
bootstrap. Other workstation/backend combinations and authenticated model use were not established.
This evidence belongs to the pre-integration runtime and does not validate the upcoming combined
head. The full qualifications and preserved observer/proxy/setup failures remain in
[the published report](https://github.com/WayfarerLabs/agentworks/pull/902#issuecomment-6868394831).

The round-2 private review reproduced a precedence failure in the earlier PID guard: Debian's stock
interactive Bash startup sources the managed profile through `.bashrc`, prepends `~/.local/bin`,
then skips the final managed source. This round supersedes that guard with repeat-safe per-directory
PATH prepending, retaining the earlier completed requirement for idempotent profile application. The
correction is checked against stock startup files and exact PATH-field edge cases.

An initial combined-head full-suite run was intentionally interrupted after that defect was
confirmed. It recorded 8,896 passes, 114 skips, and six environment failures: four tmux socket paths
exceeded Unix socket limits under the workspace's long temporary path, and two tests inherited
collaboration ACL/setgid state before exercising their subject. The unchanged head passed all 26
related cases using the private short root `/tmp/npm902-r2-kiuoipmx`. The new full run uses that
short root; reports remain in session scratch and the short root will be removed after validation.

All three private lanes are clean at `cdfc32370`. The project lane passed 273 scoped cases and 96
additional PATH probes. The correctness lane checked stock Bash startup and thirteen PATH cases
under four shells. The complexity lane passed 217 focused cases. A proposed shorter helper was
withdrawn after actual Bash DEBUG hooks observed four unavailable-command intervals with incremental
PATH assignment and none with the complete replacement. A permanent behavior test covers that
boundary. The remaining explanatory correction describes the actual double-quoted evaluation and
repeat-safe PATH behavior. These final test and documentation additions do not change runtime logic.

CI run `46357248867` and all CodeQL checks passed at `cdfc32370`. The full local non-integration run
at that fixed head completed with exit 1: 16,064 passed, 85 skipped, 68 failed, and fifteen nested
test cases passed. All 68 failures concern the three built-in plugins returned by installed Claude
Code 2.1.332, in four unchanged native harness test files. The native harness implementation and
fixtures are also unchanged from main. The retirement case
`test_native_plugin_update_keeps_ownership_for_repeat_and_retirement[False-claude]` reproduces the
same failure on main `782cdd79d`. This is recorded as an existing native harness compatibility
issue, outside npm support; no clean local full-suite result is claimed.

The final test and documentation delta passed all 67 fragment tests and independent project and
complexity re-review. Runtime logic remains identical to `cdfc32370`; final-head CI and the separate
PR-level review are recorded on PR #902. The unchanged npm runner passed all seven local registry
cases with native npm 12.2.3; npm 11.16.0 passed six with the version-dependent exclusion case
skipped. Six isolated-HOME CLI guide, explanation, and sample commands returned zero. No
combined-head remote VM coverage is claimed.
