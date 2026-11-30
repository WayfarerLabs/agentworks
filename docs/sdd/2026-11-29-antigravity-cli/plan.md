# Antigravity CLI delivery plan

Owner: effort lead `wf-agw-neon`. Requirements: [FRD](frd.md). Design: [HLA](hla.md).

Vehicle: one feature PR on `feat/antigravity-cli`, initially draft for pre-implementation review,
followed by a small closeout PR after post-merge shipped-build validation. The feature PR leaves
this SDD unlocked; the closeout PR records the remaining evidence and locks the completed effort.
Label: `sdd:antigravity-cli`. Current base inspected: `0d9aa2fe8`.

The authenticated allowance is at most three published feedback/fix cycles per PR. Before each
round, collect the fixed batch only after the standard handoff interval of at least one hour. Track
the round, head, batch and dispositions below. Private reviews do not consume this allowance.
Requirements changes return to the operator. Do not equate a clean review with merge authorization.

## 1. Acceptance and native proof

- [x] Publish the draft FRD, HLA, research and plan after the private project/complexity review.
- [x] Obtain authenticated acceptance of the FRD and designation of this governing SDD.
- [x] Verify the latest stable upstream executable, installation behavior and flags on Linux.
- [x] Prepare isolated OAuth access and obtain operator sign-in without transporting credentials.
- [ ] Prove native fresh launch, initial-prompt and goal dispatch, saved-state shape, exact resume,
      strict-resume absence/error distinctions, root/subagent identity and concurrent-session
      isolation. Record commands, observed values, version and gaps in a binding LLD.
- [x] Resolve settings, rules/skills/agents/MCP discovery and reference semantics with real native
      inventory or behavior observations. Separate authenticated and unauthenticated evidence.

Done when the binding design is supported by observed primary-conversation identity and native
resumability, and the accepted requirements have no implementation-blocking ambiguity.

## 2. Implementation

- [x] Delegate plugin registration, installer, templates, session config, readiness and all launch
      intents to an isolated developer at a named head, using the approved binding LLD.
- [x] Delegate or sequence user/workspace settings and artifact translation with complete ownership,
      discovery checks, conflicts and retirement. Preserve existing integration behavior.
- [x] Add behavioral tests for intent policies, state boundaries, concurrency, argv quoting and
      inheritance, settings roles, native metadata and artifact ownership/cleanup.
- [x] Update permanent harness docs, native setup guide, README integrated-software inventory,
      sample config and any affected completion/schema collateral in the implementation change.

Done when the real shipped CLI exposes the plugin and native files represent their claimed behavior,
with durable exact resume and explicit unsupported-artifact handling.

## 3. Validation and handoff

- [x] Run ruff, format, mypy and the coherent affected pytest suites. Run required repository
      file-quality, rulesync-drift, locked-SDD and architecture checks.
- [x] Run independent project, complexity and generic correctness/security lanes at one pinned
      implementation head in isolated worktrees; dispose every material finding.
- [ ] Drive real Agentworks discovery, enablement, installation, setup, session create, attach,
      process-loss recovery, resume-only, force-new, and teardown on an authorized backend. Exercise
      existing integrations as far as credentials permit and inspect native outputs.
- [ ] Record command-surface coverage, workstation/backend, tool versions, measured outcomes and
      gaps. Verify cleanup independently and retain only the explicitly requested operator setup.
- [x] Push the complete green head and publish the exact handoff with review/live evidence, then
      mark ready. The operator's integration tester then supplies backend validation using its
      configured test environment. Obtain the independent PR-level review and monitor CI and
      published feedback.
- [ ] Complete or escalate the authorized feedback/fix rounds, respecting the per-PR limit.

Completed gate/review/handoff milestones above describe the first implementation handoff at
`b0c0a1783`. Every corrected head still needs its own required private lanes, complete green gates
and exact Ready handoff. Backend authenticated acceptance remains open.

## 4. Live delivery and closeout

- [ ] Obtain the operator's disposition of the final reviewable PR and merge/activation path.
- [ ] Verify merge, CI and the intended shipped version. Install or update the selected operator
      environment and enable the integration only within the agreed configuration scope.
- [ ] Run an authenticated Antigravity session through that build and verify exact resume again.
- [ ] Promote remaining operational knowledge into permanent docs. Review and merge the closeout PR
      with truthful completion records and the lockfile after shipped-build validation.
- [ ] Settle PR-related Agention threads whose matters are over and remove owned scratch, worktrees
      and disposable runtime resources. Audit every FRD acceptance item before completion.

## Published rounds

Draft [PR #1005](https://github.com/WayfarerLabs/agentworks/pull/1005) published the reviewed
`5a005c59d` checkpoint on 2026-11-30. Its checkpoint label was removed when implementation began.

The complete implementation at `59c7f8f66` was published after authenticated terminal authorization
on 2026-11-30. CI run `46371321060` passed all ten jobs. Before Ready, the freshness check found
`main` had advanced to `0d9aa2fe8`; merge `3600beef7` integrated it without conflicts. The refreshed
head's first file-quality run failed on two SDD files; their formatting was corrected.

The first implementation handoff was `b0c0a17833a5e463d01cc63da742771c3308840a`, Ready at 2026-11-30
07:36:25 UTC. All three exact-head private lanes were clean and CI `46373498630` passed all ten
jobs. The independent PR-level source review and terminal integration-test report then identified
the corrections below. Copilot's quota failure is not a completed code review.

### Round 1 of 3: active

The hour interval ended at 2026-11-30 08:36:25 UTC. The full current batch was captured after that
boundary, and the PR was verified draft at unchanged `b0c0a1783` before source changes. The
operator's authenticated standing allowance authorizes the in-scope corrections. Feedback arriving
after the fixed batch belongs to the next batch.

- **D1, accepted:** diagnose actual-user visibility of confirmed ancestor artifacts, including
  CLI-priority skill roots and personal manifest exclusions for skills, rules and agents. Preserve
  native precedence, unrelated files and existing core context contracts.
- **F1, accepted:** support search-only ancestors in the shared recorder/probe walker while
  retaining no-follow protection and readable descriptors for owned-directory operations.
- **M1, accepted optional:** refresh the stale draft/review/CI narrative in this plan during the
  same artifact update.
- **Not a correction:** the custom-home hypothesis did not establish a supported failing account
  path. Native authenticated backend acceptance is an open validation gate, not waived by keyless
  test observations or the earlier signed-in workstation research.

The lead owns design, integration and collateral. Isolated developers implemented D1 and F1 in
separate branches; the integrated code head is `2b8086128`. The combined focused suite passed 186
tests, full Ruff lint/format passed and full mypy passed 1,227 source files. Independent private
review, fresh complete gates, thread closure and a new Ready handoff remain in progress. No round
has been completed and no merge clearance is claimed.

F1's developer-branch push was rejected before execution by automatic approval review for missing
exact-payload/destination source-export authorization. The commit was integrated locally; D1 was
handed back locally without a push attempt. The concrete combined publication must satisfy that gate
as well as the review/check requirements.

References:
[source review](https://github.com/WayfarerLabs/agentworks/pull/1005#pullrequestreview-6108455115),
[discovery addendum](https://github.com/WayfarerLabs/agentworks/pull/1005#discussion_r4736463147),
[tester report](https://github.com/WayfarerLabs/agentworks/pull/1005#issuecomment-7272821273),
[critical reading](https://github.com/WayfarerLabs/agentworks/pull/1005#issuecomment-7272886600),
[fixed batch](https://github.com/WayfarerLabs/agentworks/pull/1005#issuecomment-7273160030).

## Evidence and decisions

- 2026-11-29: The operator approved the research plan in Agention thread 1 and asked how to use an
  existing Google AI Pro subscription for experiments. The lead prepared an isolated native CLI
  terminal and requested direct OAuth completion. No token material is copied or logged.
- 2026-11-29: The official release manifests advertise CLI `1.5.20`, ahead of the documentation's
  previously observed `1.5.16`. The Linux ARM64 binary was downloaded and SHA-512 verified. Its help
  reports `--settings` as an invocation-only JSON/file override and confirms `--conversation`.
- 2026-11-29: Factual scouting found the existing high-level native settings/plugin reconciler is
  Claude/Codex-specific. Reuse the settings/publication primitives and add a bounded Antigravity
  adapter; do not remodel separate native roots as one directory.
- 2026-11-29: The official installer completed non-interactively in the isolated native profile,
  including checksum verification and shell setup. Repeating it took the successful installed
  branch. This does not yet prove the bundled Agentworks install-command path.
- 2026-11-29: A separate network-isolated synthetic API fixture observed exact TUI callback IDs,
  distinct same-workspace conversations, independent A/B/A headless resume and SQLite persistence.
  Callback transcript paths did not exist. No completed TUI response, child identity, actual
  Google-account behavior or startup-goal dispatch was proved. See
  [the research findings](prior-art-research.md#native-protocol-fixture-observations).
- 2026-11-29: Additional offline cases observed child summary nesting, native empty-mode behavior,
  literal MCP placeholders with direct stdio environment inheritance, user/workspace artifact
  discovery and precedence, and visibility despite exact local Git exclusions. These narrow the
  adapter design; they do not complete the account-backed or TUI proof obligations.
- 2026-11-30: The operator completed Google OAuth directly in the isolated terminal (Agention thread
  1, message 7). An independent native `agy models` check returned exit 0. No credential content was
  inspected, copied or logged.
- 2026-11-30: The operator authorized draft publication (Agention thread 3, message 5), then
  accepted the unchanged FRD and designated this SDD (message 7). PR #1005 contains the reviewed
  draft.
- 2026-11-30: The operator directed the lead to complete available checks and mark the completed PR
  ready for the integration tester, which owns the configured backend environment (Agention thread
  2, message 2). Backend acceptance evidence remains required; this changes its handoff sequence.
- 2026-11-30: Signed-in TUI recovery retained its exact conversation ID and synthetic fact after
  process loss. During a real native child run, all 26 nonempty parent callbacks among 30 total
  retained the parent ID. The binding LLD selects invocation-only recording and direct read-only
  SQLite validation, with no shared hook or summary classifier.
- 2026-11-30: Native setup integrated from local commits `548e64229` and `713b664c2`. Its focused
  run reported 441 passed and one existing Claude-specific skip. The harness lane's initial handoff
  `b5e8166e9` reported 245 affected tests passed, including manager ordering and generated-shell
  execution. Full integrated gates and independent reviews remain unchecked above.
- 2026-11-30: The real source CLI in a private filesystem profile listed Antigravity as disabled,
  hid it without `--include-disabled`, exposed it after explicit enablement, listed exactly three
  bundled posture templates, and explained the session fields with exit 0. HOME was unchanged; no
  operator configuration or backend was used.
- 2026-11-30: Automatic approval review rejected the intermediate setup-branch push because trusted
  direction did not explicitly authorize that private-source payload to GitHub. No retry or
  alternate publication route was used. Finish the concrete integrated head and private review
  before requesting publication authorization for that payload.
- 2026-11-30: All three private review lanes are clean at corrected implementation head `96081d670`.
  The complete local suite was not clean; all 11 failed/error cases passed after correcting the
  registry expectation and exercising valid host fixture conditions. The final website Python run
  passed all 160 tests. See [validation](validation.md) for exact counts, failures, reruns and gaps.
  Published-head CI remains required before ready handoff; no full-suite green claim is made.
- 2026-11-30: One final production-validation prompt used the actual recorder and canonical MCP
  projection at `b29c635ad`. It completed with one generation record, a nonempty production binding
  and matching saved marker. The local stdio server initialized/listed tools, inherited its named
  parent canary and retained the literal. This closes the signed-in native MCP/production-recording
  gaps; actual Agentworks backend/session lifecycle and shipped-build evidence remain pending.
- 2026-11-30: The operator authorized feature-branch publication, including force pushes if
  necessary, under the standard process with up to three feedback/fix rounds per PR. The source push
  was a fast-forward. Agention thread 3 records that direction and the resolved publication request;
  validation and tester handoff continue in thread 2.
