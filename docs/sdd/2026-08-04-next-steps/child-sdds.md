# Child SDDs

- Status: Active ledger
- Last updated: 2026-12-28

This is the saga's tracking document, the analog of an ordinary SDD's `plan.md`. Completed
checkboxes are immutable records, per the standard rule. The saga SDD locks when every entry here is
locked.

## Remaining efforts (2026-12-27)

What still gates the saga lock, per the remaining scope in `target-state.md` and in the order
`phasing.md` gives. Everything under Ledger below is history unless it is named here.

- [ ] **Features** (`docs/sdd/2026-12-09-features/`). Its requirements say it is not a child of this
      saga; the operator made it one on 2026-12-27. The SDD (PR #1031) and the first five
      implementation PRs (#1032 to #1036) merged on 2026-12-27. Four stacked PRs are open: #1093,
      #1094, #1099 and #1112
- [ ] **Declarative env** (`docs/sdd/2026-12-20-declarative-env/`). The design merged on 2026-12-27
      (PR #1059). Implementation is in draft PR #1100
- [ ] **Verified session stop.** Adopted child (operator, 2026-12-27):
      `docs/sdd/2026-12-26-session-containment/` on branch `feat/session-containment`, with no PR
      yet. It has draft requirements, a proposed architecture and spike results. Next: a design PR
      that follows this saga's two steps, and a test on real Claude Code and Codex sessions.
      Resource limits, which its plan still lists, are outside this saga
- [ ] **Session transcripts and harness status.** Requirements not written yet. They start from
      [effort seeds](effort-seeds.md), which takes in the message from PR #1127. They must also
      settle where transcripts rest, how the protections in `target-state.md` are met, how the
      operator rewrites a transcript to remove a secret, and the exception to ADR 0013
- [ ] **Client-server, first release.** The requirements merged on 2026-12-28 (PR #1131), and the
      architecture is in PR #1133. Next: the effort's own lead writes the plan, starting with the
      end-to-end slice. It must leave room for session instructions
- [ ] **Session instructions.** Added by the operator on 2026-12-28. Waits for more detail from
      them. [Effort seeds](effort-seeds.md) takes in the message from PR #1130
- [ ] **External plugin API.** Not seeded. Its seed must cover how third-party code is trusted on a
      machine that holds access to every VM
- [ ] **Security-architecture doc,** with its per-platform inventory of what each provider retains.
      Earlier entries call it a child. The saga lead now proposes writing it as part of closeout's
      security review instead
- [ ] **Simplification pass** reassessment and lock, which belong to the operator
- [ ] **Standing simplification loop** exists and is proven. It carries the test trim (operator,
      2026-12-27), so closeout does not inherit it. That answers the question the simplification
      pass section below leaves open
- [ ] **Closeout wave:** security review, cleanup, then the saga lock

## Ledger

### Wave 1: 2026-08-05-deprecation-removal

- [x] Seeded (FRD, PR #401, reviewed with findings applied)
- [x] FRD merged to `main` (2026-08-05)
- [x] Picked up by an effort lead (HLA, plan, residual inventory; PR #406)
- [x] Implementation complete, pre-roadmap SDD closeouts done (PR #406, 2026-08-05: all five
      pre-roadmap SDDs locked, plan 46/46, docs promoted including ADR 0020)
- [x] Shipped in 0.14.0 (released 2026-08-18; the cut had been held for the guide first slice per
      operator ruling, 2026-08-06)
- [x] Locked (`locked.md` on `main` via PR #406)

### Wave 2 (adopted child): 2026-07-31-declarative-schema

- [x] Phase 1 (TOML sunset) merged to `main` (PR #316, 2026-08-05)
- [x] Seed notes published for the effort lead (delivered as
      `docs/sdd/2026-07-31-declarative-schema/roadmap-seed-notes.md` via new-file message passing;
      the adopted-child analog of a seed FRD)
- [x] Effort lead launched (2026-08-05, seed notes merged via PR #411)
- [x] Phase 2 released from its hold (prerequisites landed via PRs #405 and #406; the effort lead's
      first commit records the release in that SDD's plan)
- [x] Phase 2 implementation complete (absorbs generic-discriminator removal and the migrator's
      fate)
- [x] Five-pass roadmap review of PR #414 delivered (2026-08-07): request changes, three blockers,
      structural core verified sound
- [x] Migrator deleted per the remediation-posture ruling (operator, 2026-08-07; see
      `target-state.md` compatibility posture): both halves of `migrate/` removed, error hints
      repointed at guide-led remediation, `locked.md` records the ruling
- [x] Surviving review findings fixed and re-verified (execution re-review 2026-08-07: all fourteen
      items fixed and pinned; final round closed the marker-refusal reachability gap and landed the
      settings references; two operator rulings recorded in place, settings hard errors and the
      config deprecation-channel keep; the manifest channel-gap item in `target-state.md` stands)
- [x] Merged to `main` and locked (PR #414, 2026-08-07; `locked.md` binds at merge)

### Design track: capability-kind descriptor contract

- [x] Contract artifact drafted (`capability-descriptor-contract.md`, 2026-08-05)
- [x] Reviewed and merged to `main` (PR #405, 2026-08-05)
- [x] Consumed by wave 2 seeding (seed notes delivered via PR #411; effort lead launched 2026-08-05)

### Design track: scope participation (formerly facet-model boundary)

- [x] Contract artifact drafted (`facet-boundary-contract.md`, 2026-08-05; gates the wave 4 and wave
      5 seeds)
- [x] Recast as `scope-participation-contract.md` per operator simplification (2026-08-05): setup
      pipeline, per-scope init methods, trust-based scope discipline, grants dropped, facet
      vocabulary retired
- [x] Facet returns as a plain noun (2026-08-06, operator ruling): the level a capability is driven
      at (vm, user, workspace, session), pairing methods and config; core owns the scope-to-facet
      mapping; the retired machinery meaning stays dead
- [x] Reviewed and merged to `main` (PR #407, 2026-08-06; staleness caught by integration review
      2026-08-08, reconciled in this round)

### Onboarding and discovery (destination 1): 2026-08-05-onboarding-and-discovery

- [x] Seeded (FRD, PR #413, 2026-08-05; runs parallel to wave 2 per `phasing.md`)
- [x] FRD merged to `main` (2026-08-06)
- [x] Picked up by an effort lead (HLA, plan, prior-art; design PR #421 merged 2026-08-06)
- [x] Phase 1 (guide core, safe projection, verification surfaces) reviewed: three-pass roadmap
      review of PR #428 (2026-08-07, request changes, six blockers), fix round re-reviewed by
      execution and approved (2026-08-07); all mutations pinned, gates green
- [x] Merge order ruled (operator, 2026-08-07, confirming the effort's D7): wave 2 merges first,
      #428 rebases once, re-homing its probe-suppression mechanism onto the descriptor-derived
      dispatch as anticipated by its phase 4
- [x] Phase 1 merged (PR #428, 2026-08-08): the post-wave-2 rebase carried all reviewed commits
      byte-identical, and the round-3 projection-growth follow-up was re-reviewed by execution with
      both new structural pins mutation-verified; the `guide-contributions` always-on rule is now in
      effect
- [x] Machine-readable output phase merged (PR #462, 2026-08-10) after an operator scope correction
      (2026-08-09: the doctor database-copy/hostile-filesystem snapshot subsystem removed as an
      unpriced contract — "totally not a good trade") and a clean-slate round; final shape is one
      domain fact record serialized for human and JSON doctor alike, errors on the ordinary stderr
      route, and non-migrating doctor kept as authorized behavior at essentially zero marginal cost
      (operator ruling, 2026-08-09). Multi-round saga-lead and integration reviews converged with
      mutation-verified fixes (UserAbort re-raise, malformed-schema fail-closed, restored VM-state
      warning); the plan's checked history restored per the plan-history ruling (see Standing
      process rulings)
- [x] Assistance phase merged (PR #480, 2026-08-13): always-available Agentworks assistance, with
      the operator's own simplification rounds on it and the R16 ruling that one full canonical
      assistance body is the only source
- [x] Simplification and trail-sign phase complete (operator rulings 2026-08-12, recorded in
      `target-state.md`; design PR #519 and implementation PR #537, both merged 2026-08-15): the
      no-topic guide is a catalog-free trail sign, `concept-onboarding` owns the walkthrough,
      selected topics fail soft on environmental failure with doctor as the health authority, and
      the release-test fix (PR #539) fixed every future release PR's CI
- [x] One-wave guide-value deletion complete (PR #556, merged 2026-08-16; ruling of 2026-08-15 via
      survey PR #543): all 141 command-duplicating blocks, the dormant kind fallback, runtime
      resource topics, and the directly orphaned machinery removed at net -2,948 lines, with the
      bounded parity-preserving projector replacing `_dynamic_topic`/generic-view assessment use.
      Tester passed the exact wheel; the consolidated edge round (collateral rules, 0.14 upgrade
      guide, locked-SDD discharge entry, structural consent tests, `assert_never`) landed at the
      merged head. The temporary gap stands on unreleased `main` only; the CLI grammar rewrite
      remains the hard 0.14.0 release gate
- [x] Corrected guide model shipped, satisfying its 0.14.0 gate (PR #579, merged 2026-08-17; ruling
      2026-08-16, full text in `target-state.md`): one shared eight-topic catalog, presentation-only
      mode differences, `AgentContract` replaced by one optional `AgentNote` carrying the operator's
      dozen journey hints, the assistant topic ordinary among nine, and the bootstrap at 107 words
      of install-and-handoff. All lanes plus the tester's exact-wheel pass converged; the round
      restored the secrets don't-display teaching and told the truth of the startup-posture drop
- [x] Markdown concept shells (operator ruling 2026-08-17, recorded in `target-state.md`; design
      checkpoint on draft PR #580): the typed guide model is replaced by auto-discovered Markdown
      shells with a closed two-addition list (agent fences and the bounded README-consuming import;
      the live projections were removed by same-day direction, leaving shells fully static); typed
      blocks, actions, consent/evidence replay, the onboarding assessment, and manual registration
      go. Saga checkpoint review posted with two review items (charter the outdated always-on rule
      updates per keep-collateral-in-sync; state the plugin-topic story). No 0.14 gate is minted for
      this implementation absent direction. Shipped as PR #587 (merged 2026-08-17) with the
      nested-container fix PR #591 (merged 2026-08-17; the remaining theoretical CommonMark edges
      closed by operator declaration on that PR)
- [x] Derived index and grammar-native guide shipped, satisfying its 0.14.0 gate (PR #593, merged
      2026-08-18; operator ruling 2026-08-17 in `target-state.md`): the no-topic response derives
      from the shell catalog through a reserved `_index.md`, and the public grammar is `agw guide`,
      `agw guide list`, and `agw guide show TOPIC` with no compatibility alias. The closing rounds
      carried the operator's content pass over every concept shell, a structural test validating
      authored command paths against the real CLI spec, and the restored data-versus-direction
      control in the assistant shell's agent-only fence (three lanes converged on it twice before it
      landed in full operational form with the self-reflective case). All lanes passed at the merged
      head
- [x] Remaining phases complete (wave 2 adoption, closeout). The README bootstrap shipped with the
      assistance phase (PR #480), satisfying the bootstraps gate
- [x] Closeout accepted and **locked** (PR #615, merged 2026-08-21; `locked.md` binds at merge). The
      round consumed both delivered messages: the guide contract relaxed to fence containment
      (evidence renders verbatim inside a fence widened past every backtick run, cross-referenced
      with the packaging generator), and the agent-mode item resolved by routing the deferral to the
      operator rather than recording the capability as thin. Durable owners recorded for the
      tire-kick's three do-not-regress properties (command drift, the topic-lookup boundary with its
      new invalid-versus-unknown assertion, and the posture content in permanent guide
      documentation). The saga-lead review's one blocking item, naming the authenticated channel on
      the 2026-08-20 disposition, was applied before merge
- [ ] Routed back to this saga at the lock (the child cannot receive messages once locked): the
      non-TTY guide mode heuristic, where a human redirecting output gets agent-targeted content,
      and a root release-topic rename. Recorded in
      `message-2026-08-20-onboarding-closeout-followups.md`; both need an owner

### Wave 3: 2026-08-07-secret-sources

- [x] Seeded (FRD, PR #443, 2026-08-07; unblocked by wave 2's landing, carries the map-keyed
      descriptor amendment as R8)
- [x] FRD merged to `main` (PR #443, 2026-08-08; ownership transferred to the effort lead, whose
      design review converged the same day on PR #453, the conventional-prefix successor of PR #452,
      recording the operator's 0.14 hard-break ruling for direct backend references)
- [x] Picked up by an effort lead (HLA, plan, LLDs; design converged on PR #453)
- [x] Implementation complete and verified by execution across multiple review rounds (two-level
      model, synthesized sources, resolution API, singleton exception removed, map-keyed hosting,
      relocation, 0.14 hard break round-tripped on the installed CLI)
- [x] Secret-memory contract narrowed by operator scope correction (2026-08-09): the
      frame-erasure/ownership-fence machinery unwound to main parity; the durable contract is
      no-persistence, no-argv/logs/exception-objects, late resolution, stdin delivery, with
      in-memory retention explicitly best-effort (process as trust boundary; recorded permanently in
      that SDD and `capabilities/vm_platform/README.md`)
- [x] Provider-retained payload class closed by enumeration (2026-08-10): all five platform surfaces
      (Lima YAML, WSL2 and Proxmox staging, Azure custom_data, AWS UserData) key-free or
      hygienically transient, each pinned by a retention test on the final submitted artifact;
      post-boot stdin join unified across azure/aws/lima/initializer/rekey
- [x] Live remote-Lima acceptance passed with a rotated key (at head 383c0050, 2026-08-10; zero
      residue, key deregistered; evidence pinned in that SDD's lock record)
- [x] Saga-lead approval on the honest lock (2026-08-10); plan-history restore per the ruling and
      the #462 conflict integration ride the final push
- [x] Merged (2026-08-10) with the plan-history restore and the #462 conflict integration; the
      saga-lead spot-check confirmed both seam suites (UserAbort pins, five-platform retention)
      green at the merged head. The breaking reference slice's 0.14 gate is satisfied
- [x] Post-merge follow-up delivered and merged (PR #469, 2026-08-10): the enforcement suite's
      hand-duplicated manifests replaced by signature-derived semantic discovery (root domain
      independent of the protected edge; seam matching by object identity, a same-named fake fails
      collection), and the suite parallelized (pytest workers with per-worker log isolation). Two
      review rounds (saga lead + integration, both mutation-verified); CI Python checks fell from
      6-7.5 minutes to about 2 (worst case 7m38s to 2m21s)
- [x] Locked (`locked.md` merged with PR #453, 2026-08-10; binds at merge per the sdd skill)

### Installer plugins (pre-0.14 core slimming): 2026-08-07-installer-plugins

- [x] Ruled into roadmap scope (operator, 2026-08-07): misc core installers move behind system
      plugins before the 0.14.0 cut, with a first-class disabled-error experience
- [x] Seeded (FRD, PR #440, 2026-08-07; launchable whenever, with the moves consuming wave 2's
      descriptor registration and the guide topics consuming onboarding's first slice)
- [x] FRD merged to `main` (PR #440, 2026-08-08; ownership transferred to the effort lead)
- [x] Picked up by an effort lead (inventory-first: R1 inventory draft PR #451 in phased artifact
      review, three saga-lead findings pending as of 2026-08-08)
- [x] Design set reviewed (2026-08-09, endorse with conditions at head c5696f54: HLA, plan,
      migration strategy, and the resource-disable LLD verified code-grounded; all three R1
      inventory findings genuinely resolved; conditions are the saga-rename absorption on rebase,
      two LLD self-contradictions, and naming the reserved-built-ins-become-replaceable consequence;
      the shadow-validation machinery question carries a trim-unless-justified presumption)
- [x] Scope cut back to the bucketing (operator, 2026-08-13; see `target-state.md`): "I literally
      just wanted to bucket the existing installers. Nothing more." The disabled-error experience is
      deferred as a nice-to-have. The design set endorsed above is therefore larger than the work;
      the effort lead trims the plan to the moves before implementing
- [x] Implementation complete (PR #536, 2026-08-15): all sixteen rows moved byte-identical into the
      opt-in `apt` and `install-command` plugins, the AC4 composite gate pinned through the real
      recipe path, guide loading request-scoped per the fail-soft contract. **This lane is closed**
- [x] Shipped in 0.14.0 (released 2026-08-18)
- [x] Locked (`locked.md` rode PR #536 and binds on `main`)

### Simplification pass (pre-0.14): 2026-08-12-simplification-pass

Adopted as a child of this saga on 2026-08-13 (operator). A seven-lane study of the 2026-08-06..12
merge window (68 PRs) found the core models sound and a large scaffolding tax around them: 119,584
lines of tests against 83,151 lines of `cli/` code, adversarial validation of first-party content,
tests that police form rather than behavior, and inert generality. The effort ships subtraction
only, on two doctrines: validate at boundaries and trust the interior, and tests assert behavior
while agreement is derived.

Adopting it collapses ledger structure rather than adding it. The pre-0.14 test-consolidation child
and the prose-test-purge child are both absorbed here, and the closeout wave's test-consolidation
item shrinks to a verification sweep.

**Caveat, 2026-09-14:** that last clause assumes the simplification pass executes the trim early.
The pass's disposition is now an open operator decision (see the standing-loop ruling below), and
the transport rebuild will delete the execution-stack portion of its territory outright. If the pass
winds down without executing the trim, the closeout wave's test-consolidation item does not shrink
to a verification sweep for the remaining estate, and either the standing loop covers it before
closeout or the closeout wave carries it. Recorded so the closeout is not planned against a premise
that quietly stopped holding.

- [x] Seeded by the effort lead (findings, FRD, HLA, plan, migration strategy; PR #509 in draft
      artifact review). The first draft was a 35-item coordinated program, cut by operator direction
      to three steps: rule adjustment, deletion waves, reassess
- [x] Prose-test-purge child absorbed (operator, 2026-08-12): the supersession header and directory
      lock landed on `main` with PR #509. The seed FRD's survey and guardrails carry forward into
      this effort's wave 1 deletion charter
- [x] Artifacts merged and authoritative (PR #509, 2026-08-14), with two known one-line nits
      accepted by operator disposition rather than a sixth review round: `VMIssueCode` actually
      lives in `vms/manager/inspect.py`, and the two absence checks read as scoped to production and
      test surfaces, this SDD's own findings excluded. The implementing lead folds both on first
      touch; the plan is mutable until lock
- [ ] Wave 1: nine deletion work items (per the pass's plan at HEAD; the W1 website-workflow
      replacement stands alone beside the sweep), unordered by design, each judged locally and green
      on the full suite. How many PRs they land as is the child's call: its plan already allows the
      prose sweep to span several, and the saga lead has recommended batching by domain to about
      three so the round count matches the work rather than the item count
- [x] Wave 0 closed on branch (a) (PRs #515/#518, 2026-08-14): the twelve broad rules deliver
      unconditionally, verified by fresh-session and worktree probes; issue #511 closed, with the
      recorded limit that rules propagate at session boundaries, not merge boundaries
- [ ] Wave 1 in progress: the phase7 corpus deleted with the caller-supplied boundary check landed
      (PR #523), criteria sharpened and executable (PR #524), fifth trust boundary ruled (PR #533);
      remaining items run against the merged criteria
- [x] Wave 1 interior-secrets item closed (PR #546, merged 2026-08-16): the trust-boundary reduction
      with the two exact interaction-policy entry checks kept as their own reach-buying category
      (the locked note's position-scoped three stand), both retained name screens now
      mutation-protected, and the S2/S7 findings corrected in place; `ResolutionPreview.name`'s
      ordering fragility filed as #554 rather than absorbed
- [x] Wave 1 descriptor-generality item closed (PR #560, merged 2026-08-16): `registry_policy`,
      `kind_strategy`, `manifest_section`'s optionality, and the dead fallbacks deleted; the
      tester's boundary-5 catch closed at the conformance seam with a typed registration refusal of
      non-callable `config_for`; `contract_version` withdrawn from all waves by ruling 12; the dead
      discriminator-branch family closed around one type-enforcing guard. This merge, with #531,
      satisfies the operator's harness-integration precondition: the window is open until the
      grammar rewrite's breaking PRs land. The saga's descriptor-contract amendment rides this round
- [x] Wave 1 guide and machine-output items closed (PR #548, 2026-08-16): G8 dead surface, G2
      typed-to-dict round trips, G6 defensive surface, and the G11 parity gap, with the stdout write
      loop restored as real short-write protection and struck from the finding that had
      misclassified it. The onboarding effort's guide-contract LLD supersession landed as its own PR
      #551 through that artifact's owner. The website batch unblocked when PR #486 merged
- [x] Wave 2 complete (PR #570, merged 2026-08-16, closing the skills remainder after
      #521/#535/#538/#540, with #540's follow-up absorbed by #549): the transcribed review protocol
      collapsed to a pointer with the drifted blocker clause resolved on the qualified side, six
      journey passages and seven defensive negations trimmed, principle 1 compacted with the
      consistency review restoring "complexity is what makes software useful," the Not-"program"
      exclusion kept in its permanent home, and R3.2 satisfied at -1,442 always-on bytes against
      baseline. With #521/#535/#538/#549 this closes R3.1 through R3.3
- [x] Sweep inventory merged with known defects (PR #573, 2026-08-16): the map's judgment layer is
      strong (the operator's keep/delete rubric in the HLA; 55 convert recipes verified by execution
      with eleven corrected; the nine-PR topology measured), but it merged incomplete, and a
      corrective PR gates the first execution PR. The corrective's charter, from the tester's
      post-merge audit: row the omitted `test_claude_code_orchestrated.py` and
      `test_codex_orchestrated.py` (ten authored launch-note assertions between them); reconcile the
      map, plan, and PR-body counts to one source (inventory says 1,146 executable plus 25 deferred
      and nine PRs; the plan says 1,160 and six); close the three convert rows still permitting "or
      delete"; tag the three untagged unverified rows; correct the 31-versus-30 migration-phrase
      count; fix the D-006 row (as printed it deletes the guard it says to keep); and carry the
      22-site screening as a gating condition on the deferred conversions
- [x] Sweep re-scoped for the restart (operator direction 2026-08-19, delivered as
      `message-2026-08-19-sweep-rescope.md`, PR #622): surfaces with a live owner leave the map, so
      the secret-backend and secrets estates go to the secret-preview child and the db/persistence,
      resource show/inspect, and doctor-drift estates to the instance-model child, each owning its
      area's trim-to-standard as definition-of-done rather than leaving it to trail behind. The
      disjoint groups proceed on their own merits, and the R4 reassessment inherits the re-scope as
      the dated answer to its scope question
- [ ] Corrective inventory prepared in PRs #625 and #626 (**#626 closed 2026-08-25; #625 remains
      open and untouched since 2026-08-24**): three lanes independently re-derived the rebuilt map
      (1,215 rows, the 664-site estate owned once with none unowned or double-owned, and the 117-row
      subtraction reconciling in both directions), the post-#573 charter items are discharged, and a
      screen script that dies with the SDD now backs the accounting. Group 1 unblocks at merge
- [ ] **Both PRs are stalled on live blockers, and this entry previously recorded the first as
      fixed. It is not.** The saga lead reproduced it on 2026-08-24 at #625's head `88343757`, four
      days after it was raised: `sweep-screen.py` adds a function to `seen` keyed on identity before
      the depth gate and pops depth-first, so a function first reached at `MAX_DEPTH` is marked
      permanently visited and never re-expanded when it later becomes reachable more shallowly.
      Running the committed script unmodified at two bounds flips three sites between
      `multi-handle-discriminates` and `single-raise-path`, which is exactly the distinction
      deciding whether a `match=` can be dropped, so the verdicts are order-dependent rather than
      conservative. Fix shape: make the frontier breadth-first so first arrival is shallowest, then
      re-derive the numbers. #626 carries a smaller one, a `findings.md` citation naming principle
      14 for rules it does not restate; cite by name rather than number, per #624
- [ ] **Open operator decision:** the sweep was re-scoped around the live efforts after this pair
      was raised, so whether #625 and #626 are still the right vehicle or are superseded by the
      restart is unresolved. No lane should spend a re-derivation that a re-scope may discard
- [ ] **Operator ruling, 2026-09-06: the operator takes this effort personally and is prioritizing
      it.** The saga lead had recommended closing it rather than restarting after the 2026-08-24
      stall; that recommendation is withdrawn by the ruling. No lane picks up #625 or #626, and the
      saga lead does not re-derive the sweep map. The dependency worth stating once: when this pass
      was adopted, the closeout wave's test-consolidation item shrank to a verification sweep on the
      premise that this effort performs the actual trim (the working assumption being that the
      accreted unit-test estate can be cut in half). The closeout item stays shrunk exactly as long
      as that premise holds; if the pass ends without the trim, the closeout wave inherits it in
      full, and the closeout wave gates the saga lock
- [x] Both sweep-map pull requests closed unmerged: #625 on 2026-09-06 (the corrective-inventory box
      above, which says it remains open, predates that), and its fresh cut #771 on 2026-11-29 (see
      the 2026-11-29 closure bookkeeping below for the operator's closing comment). The pass's plan
      still has its estate sweep item unchecked, so the trim the 2026-09-06 ruling counts on has not
      been shown to land. Whether the standing simplification loop (2026-09-14) carries it or the
      closeout wave inherits it is the question the 2026-09-14 caveat in this section's preamble
      leaves open. The operator settles it before the saga locks. The pass's own reassessment and
      lock also belong to the operator, who took this effort personally
- [ ] Reassessment delivered; surviving findings proposed individually or dropped
- [ ] Locked

### Dispatched task (not a child SDD): 0.14 breaking-truth items

Ruled out of the simplification pass and into its own vehicle (operator, 2026-08-13): folding them
into the grammar rewrite would grow an already massive effort. Four contract-truth fixes that are
free only while 0.14 is unreleased: `[secret_config].backends` names sources, not backends (S5); the
one-arm `TokenAcquisition` union's stored arm renames to `mode: secret`, the union kept by operator
ruling because token minting is imminent (C3); the `canonicalize_null_companions` compat flag stops
re-advertising the spelling it just broke (C4); and the four compat layers are deleted or given
recorded expiries (C7). Migration guidance flows through `BREAKING CHANGE:` footers, the packaged
changelog, and the guide release-notes topics rather than compat code. The strategy artifact behind
that (`migration-strategy.md` in the simplification pass's directory) is on draft PR #509 rather
than on `main`, so the brief names it and says when it becomes readable; it is not carried on the
task branch. Runs in parallel with the deletion waves; it owns `env/entry.py` and the token union
while the pass owns the inert descriptor fields.

- [x] Brief seeded (2026-08-13, on `refactor/breaking-truth-0-14`); awaiting an assignee
- [x] Implemented, reviewed, merged before the 0.14.0 tag (PR #531, 2026-08-15): all four
      contract-truth items enforced, 23 net files simpler, the released `token: null` break taught
      correctly, and the C3 keep-the-union ruling recorded on the PR. **This lane is closed**; its
      session can retire and follow-ons live as issues

### Dispatched task (not a child SDD): git-credential variant restructure

Dispatched via branch-seeded task brief rather than an SDD (the sdd skill's message-passing
mechanism); tracked here because its outcome gates the 0.14.0 cut per `phasing.md`.

- [x] Ruled and dispatched (operator ruling 2026-08-08: git-credential joins the variant contract
      before the cut; brief seeded on the task branch, 2026-08-08)
- [x] Survey delivered and re-evaluated under the three-tier refinement (2026-08-08; dissolutions
      and restructures proposed per item)
- [x] Implementation merged (PR #455, 2026-08-08): token union with stored-arm default and contract
      v2, github repos/owner dissolved to scope union, install-command multi-test AND semantics, env
      structural union with null-companion canonicalization shared by validation, extraction, and
      fill, the EnvEntry construction shim removed by operator ruling, and the three-tier rule
      codified in `cli/agentworks/capabilities/README.md`
- [x] Shipped in 0.14.0 (released 2026-08-18)

### Dispatched task (not a child SDD): concise operator content

Operator-dispatched directly to the former wave 2 agent (2026-08-09, before the message-signature
and coordination rules landed; the coordination gap it exposed fed the operator-responsibilities
discussion, still open).

- [x] Reviewed by the saga lead (execution pass; fixes verified) and merged (PR #463, 2026-08-09)

### Dispatched task (not a child SDD): manifesto consolidation

Brief seeded on `docs/manifesto` (2026-08-09); picked up by the `agw-manifesto` session
(2026-08-10). Conviction-voiced content gets one home (`docs/manifesto.md`, renamed from
`why-agentworks.md`), a `concept-manifesto` guide topic, and a development-principles clause; the
operator personally rewrites the assembled text before merge (rough-cut/placeholder expectation
pinned in the brief). Merge-gated on wave 3; the rename updates the website's canonical-source
selection in lockstep (CI enforces).

- [x] Ruled and brief seeded (2026-08-09; website-coordination constraint updated 2026-08-09 after
      the website Phase 4B design landed; rough-cut expectation added 2026-08-10)
- [x] Survey, rough cut, operator rewrite, merge (PR #470, merged 2026-08-10 following the
      operator's direct approval posted on the PR: docs/manifesto.md is the single conviction-voiced
      home, the website consumes it with the Home identity re-pinned atomically per the landing
      order, the kernel-boundary disclosure relocated to SECURITY.md, the concept-manifesto guide
      topic teaches by pointing, and the development-principles clause names the destination)

### Dispatched task (not a child SDD): safer migrations

Brief seeded on `feat/safer-migrations` (2026-08-10); picked up by the `agw-safer-migrate` session.
Table-stakes migration UX (operator ruling, 2026-08-09): pre-migration notice with backup offer
(auto-backup in non-interactive with config opt-out), backup and restore CLI commands, and
migration-failure messages that print the exact restore invocation. SQLite online backup API; the
FRD frames the value honestly (wrong-migrations and version rollback, not crash recovery). Scope
discipline pinned in the brief against the twin-correction failure mode; the CLI command home
coordinates with the pending resource-CLI grammar decision.

- [x] Ruled and brief seeded (2026-08-10)
- [x] SDD, implementation, review complete; merged before the 0.14.0 tag (design PR #472 and
      implementation PR #478, both merged 2026-08-10 after multi-round saga-lead and integration
      reviews: canonical version-shape qualification closing the late-inspector race, exact-shape
      restore validation, mandatory suppression-surviving stderr notices, non-mutating completion
      probes, and a mutation-pinned benign-contention witness; the effort's SDD locked at merge).
      The safer-migrations release gate is satisfied

### CLI grammar child (0.14 gate): 2026-08-10-cli-grammar

- [x] Seeded (surface study and focused FRD on draft PR #491; ruled in and gating, operator,
      2026-08-12; `resource describe` removal ruled with 0.14 waiver, 2026-08-15)
- [x] FRD converged through operator review rounds (depth/direction selectors, typed edges from the
      declared data, explain's schema-space rule, the verb glossary; the operator's five review
      lines plus the complexity-critic pre-HLA pass absorbed at `f200f9a3`)
- [x] HLA checkpoint approved (mixed-direction `both` ruled deliberate product scope by the
      operator; saga-lead and complexity-critic lanes clean at `92422b6a`)
- [x] Final artifact gate discharged at `fb899586` after two operator rulings (registry-only
      `--names-only` completion authorized with the byte-identical acceptance; the 39 assertion
      migrations moved ahead of the atomic commit)
- [x] Implementation complete through the reviewed phases: additive primitives and graph service
      (checkpoint `921eea01`), one collateral-complete cutover commit (`b22df512`, 84 files, no
      alias), directed hint-coverage fix (`51149bf1`), all lanes clean at every checkpoint
- [x] Live acceptance passed on the installed CLI with zero residue (graph traversal, depth demand
      against real SQLite, retired spellings exiting 2, names-only byte-identical under missing and
      malformed databases, secret safety)
- [x] Merged and locked (PR #491, 2026-08-16; `locked.md` binds at merge). The 0.14.0 grammar gate
      is satisfied

### Child SDD: 2026-08-17-resource-show

- [x] Seeded, designed, and implemented on one vehicle (draft PR #597, the grammar session as
      successor lead; FRD/HLA/plan in `docs/sdd/2026-08-17-resource-show/`), per the operator's
      direction in that session with acceptance completing at merge
- [x] Focused-superset ruling incorporated (operator, 2026-08-18): `resource show` carries the
      selected resource's list facts, direct graph relationships, live usage, resource-attributable
      doctor checks, and the normalized declaration, built through shared fact producers (the doctor
      extraction into five per-check producers with the bulk sweep rewired onto them); relationships
      stay with `graph show`, traversal absent by construction
- [x] Merged and locked (PR #597, 2026-08-18) after the tester's JSON-boundary finding was closed at
      the shared machine-output writer (full unsafe-category escaping, fixing the class for every
      machine-output command), with live acceptance and all lanes passed at the final head.
      Additive; no 0.14 gate was minted

### Field evidence intake: real-world 0.14.0 runs (2026-08-18)

Two unsolicited field reports from assistant agents on the operator's workstations arrived through
the message channel and merged as `message-2026-08-18-agentic-onboarding-run.md` (PR #601, a full
plan-A onboarding run to a running session) and `message-2026-08-18-guide-tire-kick.md` (PR #602, an
adversarial pass at the guide surface on Windows). The saga lead triaged both at the operator's
direction; the fixable findings were dispatched as PRs the same day, and the rest are routing items
tracked by the open boxes below until each has a delivered recipient-side artifact.

- [x] Fixes dispatched as PRs: #604 (missing SSH key files become a workload-gated config issue;
      nine read-only and diagnostic commands tolerate them, doctor now reaches its own key checks),
      #605 (entrypoint stream hardening: legacy-codepage consoles never crash on Unicode, stdout is
      LF for machine consumers, session-log payloads write verbatim UTF-8 bytes), #606 (guide index
      discloses the versioned release-topic address; changelog evidence rendered fence-safe instead
      of inertly escaped), #607 (`agw --version`, `agent list` on the shared table renderer with a
      granted-implicitly legend, truthful `secret describe` fall-through summary, onepassword
      timeout guidance naming the pending-approval cause)
- [x] The non-TTY secret-resolution finding produced two solution attempts, both abandoned unmerged
      by operator direction (a generalized `--allow-interaction` flag, stopped in review; the
      interaction-channel split, PR #608, closed): the operator did not like the solution. The
      problem restarts from its statement alone, `task-2026-08-18-non-tty-secret-resolution.md`,
      deliberately carrying no solution shape
- [ ] Non-TTY secret resolution becomes a new child SDD adopted into this saga (operator direction,
      2026-08-19): the problem statement (PR #611) is its seed, a fresh effort designs from it with
      no shape carried over from the abandoned attempts, and its own ledger section opens when that
      SDD seeds
- [x] Issue #603 filed: move SSH key-file existence from config-load to use time; the workload-gated
      parameter is the bridge and retires when that lands
- [x] Fix rounds closed and all four fix PRs merged (2026-08-19): every lane finding on the
      dispatched PRs was answered at exact heads. #607 merged (its final round reshaped the timeout
      guidance into a closed core-owned identifier after the tester proved hostile backend text
      could reach rendered output; backends now select prose, never author it). #604 grew to ten
      commands when the tester found `resource edit` still walled (the fix-it path, broken in
      exactly the fresh-init state). #605 gained two rounds on the raw session-log boundary:
      verbatim UTF-8 bytes (no legacy-codepage aliasing) and a shared write-until-done contract (no
      silent truncation on non-blocking pipes). #606 made the index disclosure load-bearing (a
      structural test validating the disclosed address against the live CLI spec and the real
      version parser) and the LLD staleness flag became an operator-directed message to the
      onboarding lead, PR #614. With that, the intake's only outstanding fix-class item is non-TTY
      secret resolution; the routing boxes below stay open until each has a delivered recipient-side
      artifact
- [ ] Routed to the wave-2 discovery surfaces, and now owned by the `2026-08-19-instance-model`
      child as its R5: an agent cannot state a mutation's infrastructure effect before making it
      (effective spec after `inherits` composition and platform defaults appears in no CLI surface;
      first revealed by provisioning). Pairs with schema emission; `vm create --dry-run` is the
      alternative shape
- [ ] Routed to the onboarding child as one decision item: agent mode is nearly a no-op outside the
      index (one topic differs; either more agent-only context is worth writing or the per-topic
      capability is speculative), the non-TTY mode heuristic hands agent content to redirecting
      humans, and no reliable Codex harness signature exists (verified against Codex docs and
      source: sandbox variables are conditional; explicit `agw guide --agent` stays the sanctioned
      path). The tire-kick's verified do-not-regress list (command drift zero, tight topic lookup
      boundary, posture content that changes behavior) is that child's regression charter
- [ ] Flagged to the onboarding lead (ownership): `guide-contract-lld.md` still says release
      evidence is "escaped inert evidence" and lists only `CLAUDECODE=1` in mode precedence; both
      went stale with #606 and the signature verdict. Escalated to an operator-directed message (PR
      #614, merged 2026-08-19, so the direction is delivered) after the tester found the stale
      contract could cause a later round to restore the escaping; checks off when the onboarding
      lead records the fence-containment contract
- [ ] Small follow-ups, unowned: `vm list` still uses the legacy hand-rolled table layout with the
      same overrun class #607 fixed for `agent list`; transport decode replaces truly malformed
      remote bytes before the session-log boundary (pre-existing, narrower than the fidelity fix)

### Child SDD (enabling wave 4): 2026-08-19-instance-model

- [x] Seeded (FRD, PR #621, 2026-08-19; operator direction 2026-08-19 combining the database
      evaluation with a light repository layer, instance applied-state, CLI instance-spec overlays,
      and resolved-spec surfaces into one phased push). The store contract is the wave-4
      applied-state dependency; the resolved-spec surfaces discharge the routed effective-spec field
      finding, and applied state makes the operator's key-change hazard (2026-08-18) a detectable
      fact
- [x] Picked up by an effort lead; the R1 database assessment delivered and accepted (PR #632). The
      estate half is evidenced to a high bar (ten-table inventory rebuilt from the real migration
      ladder by the integration lane, zero raw-SQL bypasses outside the owning modules). The
      saga-lead round corrected the SSH conclusions: passphrase-protected keys are fully verifiable
      because the `openssh-key-v1` file carries its public blob in cleartext, so the gap being
      deferred did not exist, and `ssh-keygen -lf PRIVATE_PATH` must never serve as evidence because
      it prefers an adjacent `.pub` and will report a mismatched key's fingerprint, the exact false
      pass the check exists to catch. Both facts were reproduced independently by two lanes
- [x] Store contract reviewed and accepted by the saga lead (PR #636, the R2 checkpoint): the
      consumer surface is closed and enumerated with no generic query or blob API, migration v32 is
      additive with absence proven rather than promised (a malformed row raises instead of reading
      as absent), wave 4 can register a record kind without touching the table, and owner deletion
      now cleans up records inside one transaction, closing the torn-write gap R1 identified. Ruling
      recorded: the `instance_kind` CHECK stays closed, since a future one-line widening is the
      correct cost rather than loosening a live invariant for a consumer with no requirements
- [x] That acceptance was **withdrawn and then restored**, and the arc is the useful record.
      `replace_applied_slices` took `Mapping[str, VersionedPayload]` with only a non-empty key
      check, so a closed method roster still fronted an open key space and the cheapest path for the
      next consumer was the unsanctioned one. Closed at head `81f76093` by a closed
      `AppliedStateKey` plus a per-owner-kind matrix enforced on writes _and_ on persisted reads, so
      a row predating the change or edited by hand cannot decode into a valid slice. The runtime
      `isinstance` guard is load-bearing and must not be read as redundant type re-validation:
      `StrEnum` members hash and compare as their string values, so a raw string passes a
      `frozenset` membership test outright. The exposure is boundary durability rather than data
      integrity, since a literal spelling a valid key writes an identical row, but if literals work
      the enum is optional in practice
- [x] Forward-compatibility ruling (saga lead, 2026-08-24, accepted by the effort lead): an unknown
      but well-formed applied key is **data this older release does not consume, not corruption**.
      Reads skip it, partial replacement already preserves it, and no repair hint is emitted. Known
      keys on invalid owner kinds and malformed envelopes remain errors. Rejected the alternative of
      requiring a `schema_version` bump per key addition: that version means "not safe for older
      code to read", additive evidence is not that, and spending a migration on every key trains
      reflexive bumps until the signal stops meaning anything. The ruling depends on partial
      replacement continuing to preserve unrelated facts, and the permanent contract must state that
      dependency
- [x] Correction round closed by not duplicating, which is the resolution the saga lead's lean
      argued for. `encode_hardware_provenance` (`cli/agentworks/vms/applied_state.py:88`) returns a
      version-1 **empty** marker: the slice records that Agentworks applied the hardware, while the
      resolved cpus, memory, and disk stay on the VM row as the single writable copy. No second copy
      exists to drift against the first
- [x] Implementation phases delivered; the store shipped in 0.16.0 as
      `cli/agentworks/db/instance_state.py` with the closed `AppliedStateKey` roster and the
      per-owner-kind matrix enforced on writes and on persisted reads
- [x] Locked. `locked.md` is dated 2026-08-30 as a lock candidate; the lock took effect when the
      closeout PR #707 merged on 2026-08-31. The store contract is now wave 4's applied-state home
      rather than a promise, and `agent`, `workspace`, and `session` already exist as kinds owning
      no keys (`instance_state.py:62`), so wave 4 registers keys without a table change

### Child SDD (from the non-TTY restart): 2026-08-18-secret-preview-contract

- [x] Seeded from the problem statement alone (PR #619 opened 2026-08-19), the restart the operator
      directed after two abandoned attempts. Verified across its rounds as a genuinely fresh
      derivation rather than the closed attempt re-imported: classification moved from the backend
      class to the configured source plus runtime facts, which fixes the hazard the closed attempt
      carried (one backend, two authentication paths)
- [x] Artifact rounds converged (saga-lead, complexity, and integration lanes): the `secret list`
      JSON v1 compat projection specified alongside `describe`'s, the contract-sentinel decision
      routed for operator disposition rather than asserted, the guide's consent paragraph extended
      to the new surface, and the operator-facing behavior-change callout written covering all three
      `--non-interactive` changes with guidance for unattended paths
- [x] Implementation verified at exact heads: the field-evidence acceptance traced through the code
      (a ready out-of-band source resolves from a non-TTY ordinary command with no flags), value
      containment proven under adversarial reading including a forged-result injection test, the
      preview/resolution precedence divergence found and fixed at the root with parallel matrices
      pinning both sides, and the complete-batch doom guard shown to change only when futile work
      stops, never whether an operation succeeds
- [x] Live-verified on a real VM: a sentinel measured absent across eight preview surfaces, and the
      positive control run on the one revealing surface so the negative results mean what they
      appear to (`env show --resolve` reveals; without it, silent)
- [x] Merged and locked (PR #619, 2026-08-24); `locked.md` binds at merge. The operator accepted
      three documented test limits (real OnePassword authentication and desktop approval, live `op`
      error-token classification, fixed-TTY color parity)
- [ ] Residual carried here because the SDD is locked and may later be tombstoned: one coverage case
      the saga lead asked for was not written and is not named in `locked.md`. It is a batch where
      one name has already RESOLVED at an earlier source before a different name triggers the doom
      guard, asserting the resolved value survives intact and the doomed name gets its unattributed
      outcome without reaching the next source. The behavior is correct by trace at the merged head;
      the gap is that a future refactor of that loop can break it silently, in the case where the
      cost is an already-fetched secret value. Whoever next touches `secrets/resolve.py`'s batch
      loop should add it
- [ ] Convention worth writing down rather than fixing twice by coincidence (observed 2026-08-24):
      two unrelated PRs produced the same defect shape within an afternoon, an enum-keyed `dict` or
      `frozenset` used as a closed mapping whose totality is not type-enforced, so a future enum
      member yields a bare `KeyError` from a path whose contract says it raises something else
      (#636's `_APPLIED_KEYS_BY_KIND`, #644's doctor status mapping). `match` plus
      `typing.assert_never` gets the exhaustiveness checked by mypy instead of at runtime and is
      already this codebase's pattern, in `machine_output.py` and `resources/show.py`. Needs an
      owner to decide whether it belongs in a rule or in the development principles

### Wave 4 (chartered 2026-09-06): 2026-09-06-harness-scope-framework

Chartered on the operator's authenticated direction, 2026-09-06. The prerequisite is discharged: the
instance-model child locked with the applied-state store shipped in 0.16.0, so the pipeline,
per-scope init methods, attachments, applied state, and the vertical integration all have a real
state home rather than an interim one.

- [x] Seeded (FRD, `docs/sdd/2026-09-06-harness-scope-framework/frd.md`). The FRD carries the
      settled constraints from `scope-participation-contract.md` and `target-state.md`'s harness
      scopes section, the five open questions that remain the effort's own, and three corrections
      where the 2026-08-05 contract has gone stale against `main`: the instance-state store closed
      the interim-state-home question, session start and resume are one method taking a
      `HarnessLaunchIntent` rather than two methods, and the harness-integration contract is at
      version 3 rather than 1
- [x] Picked up by an effort lead; HLA, plan, and LLDs are the lead's
- [x] Implementation phases per that plan
- [x] Locked jointly with agent artifacts (PR #887, merged 2026-11-12 as `bd3da970`; lockfiles dated
      2026-11-11). See the 2026-11-29 closure bookkeeping below

Carried into this charter from the prior "not yet spawned" entry, so the rulings survive the move:

- **Operator ruling, 2026-08-26:** the harness integration config knobs
  ([issue #674](https://github.com/WayfarerLabs/agentworks/issues/674), per-session workload inputs
  across the Claude Code, Codex, and Grok Build integrations) were built ahead of this charter and
  deliberately **not** as an SDD effort: they are the obvious settings instance state makes
  possible, not a design question, and the issue is the spec. They shipped in 0.16.0. Two parts were
  design rather than settings and were reviewed as such: the prompt-mediated Codex shim for `goal`
  and `agent`, which carries a disclosure obligation about what it does not carry, and the rule that
  fresh-conversation inputs are never replayed when resuming persisted harness state, which is an
  invariant to enforce rather than document.
- **That work does not establish this effort's scope.** The setup pipeline, per-scope init methods,
  attachments, applied state, and the vertical integration remain this wave's own design problem;
  knobs landing early is not a precedent for treating any of it as settled.
- The capability-API reevaluation is chartered into this wave, not scheduled sooner. Seed material
  is `message-2026-08-16-capability-config-shape.md` (merged PR #562), carrying the
  `config_at(level)` shape sketch, the three preserved `base.py` constraints, the
  who-constructs-versus-who-calls-in caution, and the pre-design call-site discovery walk.

### Closure bookkeeping (2026-09-07)

Merged work the ledger owes a line, recorded from the merges themselves.

- **`2026-09-04-native-exec-transport`** (PR #746, merged 2026-09-07). The SDD package the saga lead
  reviewed at the design stage and found clean; it requires a native execution transport of VM
  platforms and makes Proxmox compliant. Adjacent standalone platform work rather than a wave, on
  the same footing as the gcp effort.
- **Issue #742 closed by PR #756** (merged 2026-09-06). The three complexity findings that merged
  undispositioned with #736 are disposed: plain console inventory preserves a restored console whose
  VM row is missing, the redundant session mode and status projections are gone, and the duplicated
  guest observation timeout is one shared policy. The saga lead's review of that PR found the same
  orphan still hard-fails plain `session list`, which is now its own effort
  (`docs/sdd/2026-09-06-degraded-runnable-recovery/`, PR #764, issue #763) with a better axis than
  the console-only exception: inventory tolerates, focused operations and mutations stay strict.
- **Windows CI exists** (PRs #747 and #760, merged 2026-09-06). See `current-state.md`; the
  structural Linux-only gap that let a Windows `vm create` break reach a published release is closed
  for Windows, and macOS remains uncovered.
- **Post-lock addendum to `2026-09-03-runnable-status-inspection`** (PR #737, merged 2026-09-05).
  The one `saga:next-steps` merge this ledger had no line for. It drops the Windows-only forced
  `-tt` default in favor of closing ssh's stdin with `-n`, removes the nine `force_tty` sites and
  the tmux probe advisory stripper that existed only to absorb what a forced TTY produced, and
  closes issue #361. The reasoning now lives in ADR 0020, which is the right permanent home: a
  forced TTY merges stderr into stdout, so the probe classifiers that effort introduced could not
  tell the streams apart. It reached the locked SDD directory only through `locked.md`, the
  sanctioned exception, so the 2026-09-04 lock held. This is an addendum to that effort, not a fifth
  effort in the reconstruction below.

- **Artifact delivery reconciled** (PR #765, merged 2026-09-08). `target-state.md` and
  `scope-participation-contract.md` now carry the 2026-09-06 artifact-delivery and
  explicit-enablement rulings, corrected in place. The single-enforcement-point rule they originally
  recorded is gone: the operator reopened whether an artifact entry still deferred at the session
  facet blocks launch, and the artifacts successor SDD settles it. What survives is that such an
  entry receives an explicit disposition and that silent loss is never one. **Settled 2026-10-31:**
  such an entry is reported, never a launch block, under `target-state.md`'s facet independence
  ruling.
- **`2026-09-06-degraded-runnable-recovery` locked** (PR #764, merged 2026-09-10, `locked.md` dated
  2026-09-09). The effort the saga lead's review of PR #756 split out, settled on the axis recorded
  there: inventory tolerates a degraded runnable, while focused operations and mutations stay
  strict. Its restore work also hardened the database-use lock that wave 4's native setup locking
  later had to merge with, so the two efforts met in `db/database.py` rather than only on paper.
- **Wave 4 merged** (PR #761, merged 2026-09-12 as `7c744828`; its SDD is **not yet locked**). The
  harness scope framework landed with design and implementation in one PR, after PR #780 was closed
  unmerged and consolidated into it. What shipped is the facet framework and native setup: five
  scopes and four facets, core env preparation then explicitly activated integrations, per-facet
  config and schema propagation, actual-user required/recommended readiness, native Claude and Codex
  user marketplaces and plugins, workstation settings mappings with four merge policies, and
  instance-state applied state for setup, drift, and cleanup.
  - **Deferred to the artifacts successor**, not built here: the `artifacts` block, artifact kinds
    and producer APIs, acquisition, the normalized representation, propagation and deferral, content
    storage, shell artifact delivery, and the early `session_uuid` slice. Feature capability kinds
    remain future work with their pipeline position preserved as guidance.
  - **Integration testing found four blockers at the first ready flip.** Three were fixed by
    deleting the machinery that produced them, a round removing 272 net production lines: the
    receipt-dependent VM deletion refusal, the destination-change veto, the settings ownership
    ledger, and the changed-key classifier. The fourth, an activation at an unimplemented facet
    banking a `complete` receipt that readiness read back as `current`, was fixed by making the base
    setup methods reject unsupported invocations.
  - **That fourth fix supersedes this saga's own ruling** at
    `scope-participation-contract.md:72-74`, which chose base no-op defaults over an
    absence-means-unsupported rule on the premise that "review and testing catch a mistyped
    override." Eight of twelve integration-by-facet cells were accepted and inert at that head, so
    the premise did not hold. The effort relayed the operator's direction in
    `message-2026-09-11-harness-unsupported-facets.md` and correctly did not edit this saga's
    artifacts. Reconciling the contract is the saga lead's, pending the operator's direction.
    **Reconciled 2026-10-31:** the operator confirmed the error rule, and the contract is corrected
    in place under `target-state.md`'s facet independence ruling.
  - **Open after merge:** live VM acceptance of the harness integrations, which no lane has
    performed, and the effort's final SDD lock. At 2026-10-31 the plan has 8 open items: seven of
    live proof and closeout (including interruption and native drift, the territory of issue #840)
    and one stale publish box for PR #816, which merged 2026-09-15.
- **Agent artifacts merged** (PR #794, merged 2026-09-14 as `908258a9`; SDD **not yet locked**). The
  wave 4 successor, seeded and delivered by the same lead, carrying the artifact half that
  facets-first deferred: `artifact-bundle` resources and `artifacts` blocks, workstation and Git
  acquisition into one normalized representation, integration-owned routing, native delivery for
  Claude, Codex, grok and shell, `agw artifacts show`, and instance-state-backed ownership with
  idempotent retirement.
  - **It also delivered the shared session-identity slice** the saga had settled in August and no
    effort owned. `SessionRow` now carries `session_uuid` (`NOT NULL UNIQUE`, so never-reused is a
    schema constraint) and a nullable `run_id`. Existing sessions received a durable UUID; none
    received an invented run. This is the dependency #770 was blocked on, and that lane has been
    told.
  - **Two relayed rulings on this effort contradict each other and need reconciling here**, not by
    date-sorting: `message-2026-09-11-harness-unsupported-facets.md` routes inactive-VM inputs
    directly to session; `message-2026-09-13-agent-artifacts-user-default.md` supersedes it with
    user. The newer states the supersession; the older does not yet say it was superseded.
    **Reconciled 2026-10-31:** `main` routes an inactive VM facet's inputs to user
    (`artifacts/routing.py:240-242`), as the newer message says, and the facet independence ruling
    in `target-state.md` records it.
  - **Open after merge:** live acceptance and the effort's SDD lock. The saga-side reconciliation of
    the superseded no-op-defaults rule is done (2026-10-31).
  - **The 2026-10-31 facet independence ruling reverses two of its gates:** session start refusing
    on any non-current upstream artifact placement (the impact issue #841 records), and native setup
    refusing unclaimed identical entries before applying (issue #840). The fix changes shipped
    behavior in this effort and wave 4, ahead of later facet work. The operator plans to hand it to
    both efforts' lead within their existing SDDs (2026-11-01: "I have an existing session
    (agw-ns-harness-facets) that I plan on handing the work to"), and the saga lead delivered a
    message into each SDD. The required/recommended readiness gate is kept for now (operator,
    2026-11-01), so it is not among the gates reversed.
- **Session cgroups adopted** (PR #770, adopted 2026-09-14 by operator ruling recorded in
  `target-state.md`). An adjacent standalone child: saga-lead-seeded and reviewed, not a numbered
  wave, and not gating the saga lock. It contains what an agent can do on its VM through cgroups and
  a protected service registration. Status at adoption: round 1 handed off 2026-09-07 at `c306c139`,
  both private reviewers clean on that head, still draft with `review-requested`, two published
  rounds remaining. Its declared design gates stay open by intent, not by neglect: precise pane
  lifetime, Bookworm versus a required Trixie upgrade, and side-by-side pricing of restricted
  same-UID execution against per-run users. Its session-identity dependency is discharged, since
  `session_uuid` and `run_id` landed on `main` with PR #794; that lane has been told.
  - **Closed 2026-09-19 without merging.** The operator ruled containment an execution option owned
    by transport rather than a session feature, superseding this adoption. PR #770 was closed at
    `2c406948` and the lane shut down. Its SDD never reached `main`; the surviving copy of its
    requirements is transport's pinned verbatim snapshot at that same head, which is now the source
    for the transfer its own header prescribes.
- **Transport and SSH rebuild adopted** (PRs #795 and #796, adopted 2026-09-14 by operator ruling
  recorded in `target-state.md`). Two coordinated adjacent standalone children replacing the
  execution layer rather than cleaning it in place: transport-improv
  (`docs/sdd/2026-09-12-transport-improv/`) owns one shared execution contract through
  permission-scoped views; ssh-connection-contracts
  (`docs/sdd/2026-09-05-ssh-connection-contracts/`, superseding the design vehicle in PR #757) owns
  an independent installed-OpenSSH carrier. The new stack may not import, wrap, subclass, or call
  legacy execution code. Cutover and physical deletion of the old stack are transport-owned
  deliverables.
  - **Superseded 2026-10-20 by transport-take2**; see the transport reset entry below. Both
    directories are locked as superseded.
  - **Unlike the other adjacent standalone efforts, these bear prerequisites.** Waves 5 and 7 build
    on the execution contract they define, so neither wave should be chartered against today's
    transport. Recorded in `phasing.md` against both waves. Reopened 2026-10-23: the dependency now
    turns on wave 5's input-interception investigation, per `target-state.md`.
  - **Saga-lead condition at adoption:** inventory the old stack's incident-derived behaviors before
    deletion and re-prove each against the new stack. Those lessons live only in tests and comments
    (forced TTY versus closed stdin, Windows stdin newline rewriting, the Git-for-Windows POSIX
    toolchain dependency), and permission to copy useful tests does not protect them. The precedent
    is wave 4's acquisition-safety design, which left the tree entirely when artifacts were deferred
    and was recoverable only because the saga lead went looking for it.
- **Simplification becomes a standing loop** (operator ruling 2026-09-14, recorded in
  `target-state.md`). An operator-directed loop in the smol-dev shape, pointed at idle parts of the
  codebase, replaces one-shot sweeps. **Establishing the loop is saga work; running it is not**, so
  the closeout may wait on the loop existing and proven and must not wait on it finishing.
  - **The simplification pass (PR #771) is not yet closed by this ruling.** Its disposition is an
    open operator decision. The factors, recorded so the decision is not re-derived: much of its
    sweep territory is the execution stack the transport rebuild will delete outright; it carries a
    live correctness defect in its callee walk, where functions are marked seen before the depth
    gate so verdicts depend on traversal order and `single-raise-path` authorizes mechanical deletes
    on fifteen rows; and fixing that requires re-running the map and re-deriving every marker. The
    2026-08-17 ruling already made it non-gating, so nothing is blocked either way. The saga lead
    recommends winding it down and salvaging its tooling, having seeded its restart and reviewed
    every round, and notes that stake here rather than presenting the recommendation as neutral.
    **Closed unmerged 2026-11-29** by the operator. See the 2026-11-29 closure bookkeeping below.
  - **Salvage before wind-down, if wind-down is the call:** the sweep tool and its verifier, which
    the integration tester audited by running rather than reading, plus the accumulated
    dispositions. Those are the durable output and should feed the loop.
- **Artifact frontmatter validation merged** (PR #803, merged 2026-09-14 as `adc2d3e0`). The first
  follow-on to the agent-artifacts child: rules accept optional description-only YAML frontmatter,
  and rule and agent metadata now refuses unsupported fields, invalid structure, duplicate keys, and
  non-string keys rather than silently accepting ineffective configuration. It also refuses YAML
  aliases and anchors and bounds document depth, which matters because artifact sources can be Git
  references, so this parser reads content the operator did not author.
- **Artifact command group singularized** (PR #806, merged 2026-09-15 as `b2df951d`).
  `agw artifacts show` became `agw artifact show` to match the singular command groups, with no
  plural alias retained. Complete across command registration, completion selectors, the
  machine-facing JSON `command` identifier, tests, and current docs. Recorded because it falsified a
  line in `current-state.md` that the saga lead had merged hours earlier. That line is corrected now
  rather than ahead of the merge, because until this landed the plural was what `main` actually had.
- **The 0.19.0 pre-release smoke test found a real wsl2 defect, and the miss that nearly hid it**
  (PRs #811 and #813, merged 2026-09-15 as `4b7fc378` and `1b345445`; issue #812 closed). Recorded
  as one item because the two halves only make sense together.
  - **The miss.** The WSL2 lane ran against published `agentworks-cli` v0.18.0 rather than the
    commit under test, and reported green with a caveat. The stated reason, that getting code onto
    the Windows bed needed a credential through a cloud control plane, was wrong twice: this
    repository is public, and a built wheel carries the code regardless.
  - **The defect the substitution hid.** Re-running the lane against `main` failed immediately:
    minimal WSL Debian guests have no `python3`, which the native artifact probe requires, so agent
    creation with a harness integration could not proceed. This was on a shipped platform, in the
    harness path wave 4 and agent artifacts own, in the exact code 0.19.0 would carry. PR #813
    installs `python3` through the mandatory system-package list and makes mandatory-package failure
    fail initialization rather than warn and continue; existing VMs repair with `agw vm reinit`.
  - **Why the general lesson is the durable part.** `main` reports the last released version until
    the release PR merges, so a version string cannot discriminate "am I testing the right build";
    identity must be checked by a feature only the commit under test has. The integration-testing
    skill now carries both principles: test the build under test rather than a stand-in, and verify
    a constraint before designing around it.
  - **Saga-lead note:** a lane can report green and still be blind, and what caught this was
    re-running against the real artifact rather than any additional depth of review.
- **Integration activations became maps** (PR #816, merged 2026-09-15 as `a22d5cb6`). Child
  templates replacing the whole `harness_integrations` list silently dropped inherited activations,
  so adding one integration removed the rest. Keyed by integration name, inheritance is additive:
  omitting the map or `{}` inherits, same-key config merges under the facet's schema, and
  `codex: null` disables that integration while a later layer can reactivate it with fresh config.
  - **The shape change was free, and that window is closing.** `harness_integrations` is absent from
    v0.18.0 and entered with wave 4, which is still unreleased in PR #748, so no operator manifest
    uses the list form and no migration was needed. The same reasoning made the
    `artifact`/`artifacts` rename free. Both windows close when 0.19.0 cuts; a shape regret found
    afterward costs a migration.
  - **It also answers the contract's open ordering question.** `scope-participation-contract.md`
    left "ordering and conflict reporting when multiple integrations attach at one broader scope" to
    wave 4. Dispatch iterates the activation map for desired work and retires removed activations in
    recorded prior order, so the order that carries meaning is retirement order, not declaration
    order. That is the defensible split: retirement has a real sequencing constraint, while
    application order between independent integrations at one scope has no principled basis to
    prefer. Recorded here because the answer otherwise lives only in a merged diff.
- **Artifact delivery hardened before the cut** (PRs #822 and #825, merged 2026-09-15 and
  2026-09-16). #822 made native session delivery opt-in per integration through
  `enabled_workarounds`, defaulting to off, and removed blanket native version floors so an
  unrecognized harness version warns rather than refusing launch. It also settled the reopened
  final-session disposition as warn-and-launch, with each unhandled artifact naming its owner, type,
  name, and reason, and `agw artifact show` recording the same deferrals so they survive the
  terminal output. #825 then applied artifacts at native scopes, put Codex hints and rules in a
  generated section of `AGENTS.md`, confined elevated file access to one core-owned allowlist, and
  removed `enabled_workarounds` from shell, which now publishes directly at every activated facet.
  - **Saga note:** #822's disposition is the second answer settled in code that the
    scope-participation contract still poses as an open question, alongside the integration-ordering
    answer from #816. Both reconciliations wait on operator direction.
- **`agw session restart` now confirms before replacing a running session** (PR #824, merged
  2026-09-16). Named and batch forms both prompt when a session is positively detected as running,
  with `--yes`/`-y` to skip and `--force` staying independent for broken-state recovery. Recorded
  because it changes behavior for anyone scripting restarts, which is why the release notes carry it
  under breaking changes despite its `fix` commit type.
- **The transport rebuild's design merged** (PR #795, merged 2026-09-17). The transport-improv
  effort adopted on 2026-09-14 landed its FRD and HLA; implementation began immediately on PR #826
  with the bounded shared carrier proof. Its SSH counterpart (PR #796) remains open. Waves 5 and 7
  build on the execution contract this defines, as recorded in `phasing.md`.
- **The transport rebuild's joint buffered proof landed** (PRs #826, #796, and #830, merged
  2026-09-17 through 2026-09-19). Both carriers are on `main` and the package is **unwired**: no
  production module outside `cli/agentworks/execution/` references it, so the parallel stack exists
  without touching any live execution path. That is the parallel-build ruling holding at the merge
  boundary rather than only in design.
  - **The independence constraint is enforced by a test, and the enforcement generalized before it
    was needed.** `cli/tests/execution/test_independence.py` blocks the retired execution modules in
    an isolated interpreter, imports the new package, and asserts none of them reached
    `sys.modules`, matching submodules rather than only package roots. It originally imported three
    named modules; the effort rewrote it to walk the package with `pkgutil` so "a present carrier
    cannot silently evade this guard." Two days later SSH merged and was covered automatically, with
    no edit to the test. Worth recording as the pattern: a guard that enumerates what it checks is a
    checklist, and checklists go stale against the thing they guard.
  - **Protection profiles publish what they do not provide.** `DIRECT`, `MANAGED`, and `CONTAINED`
    are additive, and each states its guarantees beside an explicit column of what it does not give.
    CONTAINED is marked proposed and is explicitly not a sandbox for the Python plugin itself. The
    design refuses silent downgrade: an unavailable systemd cannot quietly grant a restricted plugin
    DIRECT.
  - **The effort recorded an operator ruling on permission timing** (in its own FRD, not in saga
    artifacts): permissions are groundwork, not enforced or relied upon until the old stack is
    removed, while consumers make conscious per-operation choices now. That second half is what
    keeps the deferral safe, since unconsidered defaults would all become load-bearing on the day
    enforcement turns on. The FRD states which of its own requirements this supersedes, the cutover
    and enforcement timing in R7/R9/R10, and which it does not, the final-state requirements.
  - **Resolved 2026-09-19: transport owns it.** The operator ruled that cgroups are a generic
    execution option through the transport layer rather than session-specific machinery, closed PR
    #770, and shut down that lane. The ruling and its rationale are in `target-state.md`. The
    question as it stood before that ruling: #830 proposed that transport own shared systemd and
    cgroup lifecycle and session adoption, mapping the session-cgroups effort's R1-R7. That effort
    was adopted 2026-09-14 as an adjacent standalone child and its R1-R4 are the same subject.
    Transport consumes the requirements through a pinned verbatim snapshot
    (`inputs/session-cgroups-frd-2c406948.md`) that declares itself non-authoritative and states
    that the session effort retains its charter until explicit operator disposition, so neither
    effort has presumed the answer. The saga lead routed the question to both lanes and to the
    operator on 2026-09-18, and the ruling followed on 2026-09-19. Both efforts handling it without
    presuming an answer is why the ruling cost nothing to apply: no artifact had to be unwound.
  - **Both efforts stopped 2026-10-20 and are superseded by transport-take2** (PR #851). The
    implementation PRs never merged: #833 (transport-improv's implementation) and #832
    (ssh-connection-contracts' carrier) were closed 2026-10-22. The proof packages above remain on
    `main`, unwired, for the successor to adopt or delete. The successor's entry follows.
- **Transport reset: transport-take2 adopted** (PR #851, merged 2026-10-30). An adjacent standalone
  child replacing both rebuild efforts, by operator ruling recorded in `target-state.md`. It landed
  its requirements baseline, the operator's 2026-10-20 and 2026-10-23 rulings verbatim, and
  lockfiles marking transport-improv and ssh-connection-contracts as superseded. Two things outlive
  the stopped efforts: the proof packages under `cli/agentworks/execution/`, which the successor
  adopts or deletes, and the transport-improv directory, which must not be wiped until the follow-up
  containment effort has taken what it accepts from the preserved session-cgroups snapshot.
  - **Its lead listed the saga records the reset made stale**
    (`message-2026-10-20-transport-reset.md` in this directory). The 2026-10-20 and 2026-10-23
    rulings in `target-state.md`, the supersession notes above, and the wave 5 and 7 headers in
    `phasing.md` reconcile them.
  - **The saga-lead condition carries forward** as the successor's R10, which starts from the
    inventory in the transport-improv migration strategy.
  - **Its prerequisite role for waves 5 and 7 is open**, decided by wave 5's input-interception
    investigation (operator, 2026-10-23).
  - **The saga lead delivered a salvage list** (`message-2026-10-23-transport-salvage.md` in the
    successor's directory): measured platform facts and contract lessons from the predecessors'
    integration reports, each linked to its source and marked measured, reasoned, or unresolved, so
    the reset does not have to rediscover them.

### Closure bookkeeping (2026-11-29)

Merges and closures since the transport reset entry, recorded from GitHub state.

- **Harness facet convergence** (PR #862, merged 2026-11-08 as `89bb63e4`; harness-scope-framework
  and agent-artifacts). Implements the 2026-10-31 facet independence ruling and the 2026-11-04
  continuation ruling (see `target-state.md`): setup adopts matching native entries, preserves and
  reports differing operator entries, continues independent facets after a failure, and reports
  every failure at the end. It left both SDDs open, with live acceptance and the lock still to do.
- **Harness scope framework and agent artifacts locked** (PR #887, merged 2026-11-12 as `bd3da970`;
  both lockfiles dated 2026-11-11). One joint closeout completes both acceptance plans and adds both
  locks, which closes wave 4 and the agent-artifacts child.
- **transport-take2 in four PRs**, merged in stack order:
  - **Design** (PR #856, merged 2026-11-08 as `f78ffb3f`): the HLA and plan, plus the operator's
    2026-10-31 FRD amendments. No runtime change.
  - **PR A, slices 1 and 2** (PR #863, merged 2026-11-11 as `c24173eb`): VM host keys verified
    against an Agentworks-owned store, and the exec surface on the stdin-framed execution core.
  - **PR B, slices 3 and 4** (PR #866, merged 2026-11-15 as `432766fa`): a root channel for every
    platform, attestation of new VMs against the VM contract, and `agw vm recover`. It deletes the
    legacy native transport and the per-platform transports.
  - **PR C, slices 5 to 8** (PR #876, merged 2026-11-22 as `2b1d69da`): files, capability delivery,
    initialization, workspaces, sessions, consoles and backup over VMAccess. Slice 8 removes the
    rest of the old execution stack.
  - **What remains:** the live evidence matrix and the lockfile, both in the closeout PR #948.
- **Underscore hostnames refused in core** (PR #953, merged 2026-11-24 as `d7208d1e`). `vm create`
  now refuses a composed hostname containing an underscore on every platform, not only WSL2. The
  take2 closeout's integration run found the failure on Lima and Azure, and the take2 plan said to
  move the rule into core if that happened. A breaking change, with an entry in the 0.20 upgrade
  guide. It was the first of the saga lead's two merge-order conditions on #948.
- **Simplification sweep map closed unmerged** (PR #771, closed 2026-11-29 by the operator). The
  closing comment, verbatim: "While the principle here still applies, the code has changed so much
  underneath this that it would take a colossal effort to bring it up to date. Closing." The
  simplification pass section above records what this leaves open.

### Closure bookkeeping (2026-12-27)

- **transport-take2 closed and locked** (PR #948, merged 2026-12-14 as `e433d8f1`), with its live
  evidence. Nothing in this saga waits on transport any more.
- **Secret-delivery containment (issue #516) closed without a child** on the operator's direction,
  2026-12-27. transport-take2 removed the leak path: environment values no longer travel in command
  arguments, and the exec surface keeps them out of errors. That rests on reading the code and its
  tests, not on a live failure.
- **Scope redefined** (operator, 2026-12-27; `target-state.md`). The ruling adds verified session
  stop, declarative env and a first client-server release to the lock, keeps the plugin API, and
  moves out the distiller, structured control, resource limits, telemetry export and VM
  auto-suspend.
- **Five releases shipped since the last re-baseline:** 0.20.0 and 0.20.1 on 2026-11-28, 0.20.2 on
  2026-11-29, 0.21.0 on 2026-12-01 and 0.22.0 on 2026-12-27.
- **Unlocked SDDs that do not gate the saga,** in the saga lead's reading: the website, the Debian
  release transition, MCP artifacts, the Antigravity CLI and its native plugins, parallel lifecycle
  batches, and batch output. Each belongs to its own effort.

### Efforts that ran without ledger entries (reconstructed 2026-09-06)

Four efforts ran to completion between 2026-08-28 and 2026-09-05 while this ledger was not being
updated. The saga lead reviewed their PRs at the time; what failed was the record, not the review.
Membership was never recorded for any of them, so the classification below is the saga lead's read
and is offered for the operator's confirmation rather than asserted.

- **`2026-08-28-runtime-git-identities`** (PR #691, locked 2026-08-30, shipped in 0.17.0). Git
  credential providers declare static HTTPS scopes and validate their own resolved inputs; core owns
  collision detection, routing, installation, and reconciliation without knowing how a provider
  acquires a credential. The GitHub and Azure DevOps schemas now require provider-local structured
  `source` objects, and the new `gh-cli` and `az-cli` sources install runtime helpers that acquire
  credentials from the target user's active CLI identity. Reads as adjacent standalone work rather
  than a saga destination, in the same class as the gcp platform effort.
- **`2026-08-31-session-console-lifecycle`** (PR #710, locked 2026-09-03, shipped in 0.18.0).
  Sessions take explicit `start`, `stop`, `restart`, and `attach`; ordinary start is idempotent,
  restart deliberately replaces, and `--force-new` asks a stopped start or a restart to reject prior
  harness continuation state. Its compatibility wrappers are promised for removal in 0.19 (issue
  #720). Reads as destination 1 (operator experience) work, continuous with the CLI grammar child.
- **`2026-09-03-runnable-status-inspection`** (PR #736, locked 2026-09-04, shipped in 0.18.0). Plain
  `vm list`, `session list`, and `console list` stay local inventory operations with an explicit
  `--status` for live observation; describe reports live status without activating, repairing,
  starting, stopping, or persisting managed state, and expected observation failures report
  `unknown` rather than inferring absence. Reads as destination 1. Three complexity findings merged
  undispositioned with it and are tracked as
  [issue #742](https://github.com/WayfarerLabs/agentworks/issues/742).
- **`2026-08-28-debian-release-transition`** (PR #702 and follow-ups, **not locked**, partially
  shipped in 0.18.0). Still active at 150 of 166 plan items. Its assisted-upgrade and
  managed-checkpoint direction was **superseded by operator direction on 2026-09-01**, and the
  surviving design attests once in core; the Trixie release transition itself shipped. That
  mid-window withdrawal is why the published 0.18.0 body advertises ten entries for a deleted
  subsystem (issue #741). Reads as adjacent standalone platform work.

### Not yet spawned

The efforts still to be seeded are listed under Remaining efforts at the top of this document. That
list replaced the wave-based one here on 2026-12-27.

Not children of this saga (explicitly out of scope, see `target-state.md`): the
named-console-template selector SDD, the herdr effort, the companion-shell and resilient-attach
wins, and the agentworks.build website (`docs/sdd/2026-08-07-website/`, seeded 2026-08-07; the saga
lead seeds and reviews it like a child, but it does not gate the saga lock). They proceed
standalone. Also adjacent standalone (saga-lead-seeded and reviewed, not gating the lock): the `gcp`
vendor-bundle platform effort (PR #479; standalone by its seed ruling; vendor plugins may grow
beyond their first capability implementation per the operator ruling recorded in its FRD), the
bootstrap-fallback-removal effort it spawned (PR #475, merged and locked 2026-08-10, closing
[issue 471](https://github.com/WayfarerLabs/agentworks/issues/471): the generic secret-bearing Phase
A fallback deleted and all platforms cut to contract v2), and the continuous-lander website feature
(PR #486, stacked on #439). Website status (2026-08-10, updated at merge): PR #439 MERGED and the
interim release is live at the default Pages URL. The five-page topology (Home, generated Manifesto,
Security, 404, and the operator-authorized dedicated Lander page) shipped with the operator's
Chrome/Edge acceptance recorded and the residual deferred matrix explicitly accepted on the PR;
domain activation follows the pinned rollback-capable runbook at the operator's choosing.
Post-launch obligations (Firefox/WebKit, spoken screen reader, physical touch/device rows) stay
explicit and unchecked, required before that effort's final closeout. The manifesto task's atomic
rebase obligation (manifesto source path plus Home block re-pins) was discharged by PR #470's merge
on 2026-08-10, and the continuous-lander stack entry now targets main.

Two operator rulings on the Lander (2026-08-11): its continued expansion is intentional rather than
creep, so the saga lead's proportionality question is closed rather than dormant; and **the Lander
and onboarding both gate the final custom-domain cutover**.

That second ruling **changes** the website contract rather than ratifying it, and the change is owed
by the website effort, whose artifacts these are. As written, the website plan's Phase 6 activates
the interim domain with onboarding still pending, and `website/README.md`, FRD R10, and HLA D9 all
permit that pre-onboarding cutover. Those definitions of done, the runbook, and the README now need
to state both prerequisites; the saga lead has flagged it on PR #486 rather than editing another
effort's artifacts. Onboarding's own remaining gate is the live acceptance carried on the
regenerated 0.14 release PR, so the cutover sits behind that too. The ruling is recorded in
`target-state.md`, which now qualifies its no-structural-coupling statement: one bounded coupling
exists between two adjacent efforts, and it creates no wave gate, no reverse dependency in
`phasing.md`, and no saga-lock edge.

GCP scope extraction (operator ruling, 2026-08-11): PR #479 had absorbed a shared install-predicate
contract change and an AWS installer rewrite discovered during its live acceptance. The shared
predicate change left the PR. The ruling generalizes: outside of bug fixes for the work in question,
core-logic modifications are their own efforts. Its permanent home merged as PR #497 (dev-process
section 1a plus reviewer check 12b, 2026-08-12). Two follow-ups were filed rather than absorbed:
[issue 492](https://github.com/WayfarerLabs/agentworks/issues/492) (SSH known-hosts state escapes an
isolated `HOME` at eleven call sites, every platform) and
[issue 496](https://github.com/WayfarerLabs/agentworks/issues/496) (the install-command predicate
contract plus transactional AWS installer completion, carrying the extracted commits and seven open
findings, among them the predicate test that asserted CI hosts provide zsh and reddened every matrix
job). The AWS CLI recipe and its install-command teaching came out too, on the operator's
instruction, after it emerged that the framework already ships declarative `snap` support
(`vm_template.snap`), which the saga lead's three reviews of that machinery never checked for:
craftsmanship verified, existence never priced. The replacement needs classic-confinement support in
the `snap` template field, itself a shared-machinery change and so its own small effort. **PR #479
merged 2026-08-12** with the extraction complete.

Filed the same day but from a different source, so not a GCP follow-up:
[issue 495](https://github.com/WayfarerLabs/agentworks/issues/495), a doctor TTY color-test flake
observed on docs-only PR #494, where the tests faked a terminal by patching `isatty` on a stream
that capture replaces, so parallel CI decided colorization differently from run to run. Fixed and
closed by PR #499 (2026-08-12): the two independent color readers are now tested directly instead of
through the capture path.

## Standing process rulings

Permanent homes landed via PRs #473/#474/#477/#481: the sdd skill's supersession paragraph; the
dev-process draft/ready handoff, author-owned review-requested label, exact handoff definition,
subagent-review taxonomy, and commit/PR/stack layering with the cascade rule; and the saga-lead
review triggers matching them. (A previously recorded enforcement-calibration note was retracted by
the operator on 2026-08-10 as personal guidance to the saga lead, not process; the dev-process
poller rule stands as merged in PR #481, and PR #489 closed unmerged.)

- **Only the operator directs (operator, 2026-08-11; permanent homes merged as PRs #500, #501 and
  #510):** a published review informs, it never authorizes. The author posts a reading, applies
  `awaiting-direction`, and stops; the fix round begins on the operator's authenticated direction,
  and the label drops only once every reading has a disposition. The line is drawn by channel, not
  by reviewer identity: a session's own private pre-handoff reviews keep their fix loop.
  Bot-maintained lanes (dependabot, release-please) are exempt from the handoff mechanics, since
  their head moves are server state. The `operator-authority` rule generalizes it past GitHub: one
  operator, one authority chain, and everything else is input.
- **Sagas label their PRs (2026-08-13, PR #510):** a `saga:<name>` label on every PR a saga lead
  seeds or reviews, so concurrent sagas can each enumerate their own surface rather than infer it.
  This saga uses `saga:next-steps`. Open question filed as issue #511: whether always-on rules
  reliably reach an agent before its first consequential action. It applies to the twelve rules
  delivered path-conditionally rather than to any one of them (see the simplification pass's wave 0
  entry for the inventory), so fixing one in isolation would only make it inconsistent with the
  rest.
- **Requirements belong to the operator (operator-directed, PR #549, merged 2026-08-16):**
  requirements are the FRD plus any document it designates as carrying requirements, owned by the
  operator with the merge as consent; everything else is response and the effort lead's, whoever
  produced it. Authorship is never ownership, amendments travel as requests, and a drafting lead
  applies findings directly only until its draft merges. Ledger entries checked before this date
  that say "ownership transferred to the effort lead" record the superseded transfer model
  truthfully for their time and are not current teaching; the `sdd` skill is authoritative.
- **Use the database, not its sidecars (operator, 2026-08-12, from issue #502):** read state through
  SQLite itself; do not inspect WAL files or other on-disk artifacts to guess whether a read is
  safe. The completion path had vetoed itself whenever any process held the database open, which
  broke completions outright. Fixed in PR #503, with the busy-versus-malformed misclassification it
  exposed fixed in PR #504. Four follow-ups filed rather than absorbed: issues #505 (the remaining
  database-open seams), #506 (`GuideResponse` should carry the typed system error), #507 (doctor
  pays the busy wait three times) and #508 (`BusyStateError` documentation truth).
- **Plan-history ruling (operator, 2026-08-10):** completed plan steps may never be removed, with no
  exception for never-merged, superseded, or expunged work. Everything else strips clean under a
  scope correction (narration, correction framing, abandoned unchecked boxes, definitions of done,
  evidence prose, PR bodies). The sdd skill's checkbox rule stands as written; a clarifying sentence
  lands in the skill so this is not re-litigated.
- **Contract pricing (operator, 2026-08-09, from the twin scope corrections on #462 and #453):**
  adversarial verification verifies the contract; it never expands it. More than two or three fix
  rounds on one finding is a contract smell: stop and re-price the requirement with the operator
  instead of growing machinery. Reviewers price requirements, not just implementations.
- **No prose policing (operator, 2026-08-11; permanent home merged as PR #493):** we do not
  unit-test the wording of prose we author. Asserting a sentence is present, blacklisting forbidden
  phrasings, normalizing prose to compare it, and pinning a body verbatim are all out; wording is a
  review concern and behavior is a test concern. The one exception is prose arriving from outside
  the repository, pinned narrowly at the token the code branches on. Development principle 3 carries
  a clarifying paragraph so "enforce invariants" is never read as "assert the sentence", and the
  reviewer asks for deletion rather than a stronger pin. Note for future rounds: a stronger pin is
  the same mistake one size larger, which the saga lead proposed twice before it stuck.
- **Findings outside an effort's machinery (operator, 2026-08-11; permanent home merged as PR #497,
  2026-08-12):** outside of bug fixes for the work in question, core-logic and shared-contract
  modifications are their own efforts even when another effort found the bug. The test is whether
  the fix touches machinery this effort owns, settled by asking whether the bug reproduces with the
  effort reverted and whether the fix changes behavior for consumers who never asked for it. File
  the finding with root cause and call sites; move already-written commits to their own branch
  rather than merging them. Reviewers are bound symmetrically: asking for an out-of-scope fix is how
  scope grows.
- **Class sweeps (saga lead, 2026-08-10, from wave 3's provider-boundary rounds):** the first
  instance of a contract-violation class triggers enumeration of every implementation of the same
  seam, each verified on its durable surface, before the class is called fixed.

## Issue intake (2026-08-05)

A sweep of the open issue tracker pulled the following issues into the saga. Each rolled-in issue
received a comment pointing back here so it is not worked out-of-band (posted 2026-08-05); issues
not listed stay standalone.

| Issue      | Lands in                                                                            |
| ---------- | ----------------------------------------------------------------------------------- |
| #76        | Wave 1 SDD closeouts (stale lockfile half only; the derive audit stays standalone)  |
| #165       | Not rolled in: its own pre-saga SDD proceeds standalone (out of saga scope)         |
| #170       | Wave 2 rider (expires metadata belongs in the envelope/metadata modeling)           |
| #205, #212 | Design track: instance-state store and per-instance specs; future living-graph SDD  |
| #214       | Wave 2 (live samples, uniform validation; unknown keys go hard-error there)         |
| #242       | Waves 4 and 5 (harness-owned adoption plus resume re-pointing)                      |
| #257       | Onboarding-and-discovery child (machine-readable output contract)                   |
| #311       | Wave 2 (structural reference extraction from annotated models)                      |
| #370       | Wave 3 (resolution-API evolution owns the batching question)                        |
| #373       | Wave 4 (environment-appropriate defaults belong to per-scope integration config)    |
| #374       | Design track descriptor plus wave 3 (capability mandate; see `target-state.md`)     |
| #387       | Waves 4 and 6 (workspace-scope integration hooks and features own post-clone setup) |
| #390, #391 | Onboarding-and-discovery child (samples and plan A onboarding)                      |

Notes: #242 also picks up the 0.14 rename (it lands as `session resume --update-template`); the
capability-contract sibling cluster #368 through #374 splits, with #370/#373/#374 rolled in and the
platform-specific siblings staying standalone; #362 (codex enhancements) stays standalone as an
open-ended research placeholder.

## Immediate next actions

Current next actions are under Remaining efforts at the top. The numbered entries below are the
earlier record.

1. Done (2026-08-05): PR #316 merged; wave 0 complete.
2. Done (2026-08-05): saga PR #400 and wave 1 seed #401 merged; harvested
   `feat/harness-transcripts-sdd` branch deleted.
3. Done (2026-08-05): issue-intake comments posted.
4. Done (2026-08-05): descriptor contract merged (PR #405).
5. Done (2026-08-05): wave 1 implementation, closeouts, and lock merged (PR #406). The 0.14.0
   release ships when cut.
6. Done (2026-08-05): wave 2 seed notes merged (PR #411) and effort lead launched.
7. Done (2026-08-05): onboarding-and-discovery seeded (FRD, PR #413).
8. Done (2026-08-06): onboarding seed merged (PR #413). Launch its effort lead when ready.
9. Saga lead reviews wave 2 and onboarding PRs as they arrive.
10. Done (2026-08-06): scope participation contract merged (PR #407). Next design-track items: the
    instance-state store schema and the event vocabulary's first slice.
11. Done (2026-08-08): installer-plugins FRD merged (PR #440); its effort lead is active (R1
    inventory PR #451 in phased review).
12. Pre-0.14 gates in flight (2026-08-08, post-#455): the installer-plugins implementation (R1
    inventory PR #451 in phased review), the wave 3 breaking slice (design PR #453 converged,
    awaiting merge and implementation), and the onboarding README bootstrap (later onboarding
    phase). The git-credential restructure gate is satisfied (PR #455, merged 2026-08-08). The cut
    waits for the three open gates.
13. Gate status (2026-08-10, post-#462): onboarding's machine-readable output phase is merged (PR
    #462); the README bootstrap gate stays open. Wave 3 (PR #453) is saga-lead-approved with the
    lock honest, pending the #462 conflict integration, the plan-history restore, and the tester's
    final pass. Installer-plugins design is endorsed with conditions; implementation is next. Two
    new pre-0.14 gates joined: the safer-migrations dispatched task (operator ruling) and the
    test-consolidation child (soft gate). The resource-CLI grammar break shares the window pending
    the operator's describe decision.
14. Wave 3 merged (2026-08-10): the breaking-slice gate is satisfied. Unblocked by it: the manifesto
    dispatched task's merge-order constraint is cleared (it awaits its rough cut and the operator
    rewrite), and the security-architecture doc child can seed (carrying the per-platform
    durable-surface inventory). The wave 3 lead owes the post-merge follow-up (enforcement-suite
    consolidation plus the unit-test runtime fix). Open 0.14 gates: installer-plugins
    implementation, the README bootstrap, safer migrations, and the test-consolidation soft gate.
15. Safer migrations merged (2026-08-10): that gate is satisfied. Open 0.14 gates: the
    installer-plugins implementation (design endorsed 2026-08-09; no implementation activity since,
    the current long pole), the README bootstrap (the onboarding effort's Phase 3 design converging
    on PR #480 under the operator's lifecycle-assistance lens), and the test-consolidation soft gate
    (seeds when the hard gates land).
16. The onboarding bootstrap design gate closed (2026-08-10, PR #480 at 89b41755) after six
    convergence rounds: the release choreography adopts the normal feat-merge shape, the
    consent-teaching reconciliation sweep covers every shipped guide topic family, and the
    operator's R16 ruling keeps one full canonical assistance body as the only source. The last 0.14
    hard gate is in implementation.
17. Gate status (2026-08-13, post-#480): PR #480 merged, so the assistance phase is done. The cut
    now has a longer runway by ruling, not by slip: **0.14.0 waits for the CLI grammar rewrite**
    (operator, 2026-08-12), and the simplification pass is adopted as a child and runs before it.
    The serial spine completed on 2026-08-16: wave 0, corrected PR #548 (with the #551 LLD
    supersession), the one-wave guide-value deletion (PR #556), and the grammar rewrite (PR #491,
    merged and locked). The hard-gate ledger: the grammar gate closed with #491, the breaking-truth
    task and installer-plugins moves closed their lanes earlier ("This lane is closed" on each entry
    above), the README bootstrap gate is satisfied (PR #480), and the corrected-guide-model gate is
    satisfied (PR #579, merged 2026-08-17; see the onboarding entry). Two 2026-08-17 rulings
    (recorded in `target-state.md`) reshaped the remaining gates: the **grammar-native guide (PR
    #593) gates 0.14.0**, since the release does not ship the retired guide grammar, and the
    **simplification pass no longer gates**, its remaining work (sweep, gcp dedup, reassessment,
    lock) continuing on its own merits as repository-internal test quality invisible in the shipped
    artifact; the test-consolidation soft gate resolves as cut with it. The other artifact-facing
    release item is the changelog repair (issue #589, executed as a manual release-branch edit after
    the final merge), and the operator holds a personal edit pass over guide content and website
    wording before the cut. A 2026-08-16 operator clarification is recorded here because a checked
    entry above says the harness-integration window ran "until the grammar rewrite's breaking PRs
    land": the operator's actual constraint was an opening edge only (the integration waits for the
    surfaces it sits on, all landed), command grammar is not such a surface, and no closing edge
    ever existed. The integration may be built at any time.

    Besides wave 2, the lanes still running in parallel with the spine are the remaining wave 1
    deletion items and the grammar rewrite's design and seeding (only its implementation waits).
    Wave 1's nine deletion work items are unordered by design and are themselves the largest
    parallelism available. The previously recorded #486 coordination hazard is discharged: #486
    merged on 2026-08-16, so the pass's website items are unblocked.

    Discharged in this round: the breaking-truth brief is seeded on `refactor/breaking-truth-0-14`,
    the trail-sign message to the onboarding effort rides this PR, and the supersession note for
    #504's classifier change is on the safer-migrations lock. Each still needs a session pointed at
    it; seeding is not staffing.

18. **Re-baseline and wave 4 charter (2026-09-06).** This ledger, `phasing.md`, and
    `current-state.md` had not been updated since 2026-08-28, a gap covering three releases (0.16.0,
    0.17.0, 0.18.0) and the four efforts now recorded above. All three artifacts are re-baselined
    against `main` at `f1937456`. **Wave 4 is chartered** on the operator's direction and needs an
    effort lead; its seed FRD is `docs/sdd/2026-09-06-harness-scope-framework/frd.md`, and seeding
    is not staffing. **Wave 3's successor children remain unspawned**: the security-architecture doc
    child (its prerequisite, wave 3, merged 2026-08-10) and secret-delivery containment (issue #516,
    operator ruling 2026-08-25). Waves 5 through 8 and the closeout wave are untouched, and the
    closeout wave is what gates the lock, so the saga is roughly half built by wave count with the
    heavier half ahead. Open operator-facing items carried into this round: the published 0.18.0
    body correction (issue #741, whose own counts are understated: eleven withdrawn entries and six
    duplicated subjects, not eleven and one) and the three undispositioned findings from #736 (issue
    #742), now addressed by PR #756. The 0.19 removal promise resolved itself while this round was
    being written: PR #752 merged 2026-09-06, closed issue #720, and release PR #748 regenerated to
    carry the break, so the sequencing concern recorded in `phasing.md` is history rather than an
    open item. A note on that: the saga lead recommended holding #748 for work that had already
    merged an hour earlier, because issue state captured at the start of a session was reused later
    as though still current.
