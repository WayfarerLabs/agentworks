# Parallel lifecycle batches: final evidence audit

Date: 2026-11-30. Owner: the operator-directed effort lead. Product heads: session `441215a2d`,
agent `72a6504be` and its product-identical `e97bc255a` documentation followup; protected main
`0d9aa2fe8`. This audit closes implementation acceptance, not the operator's merge authority or
every possible workstation/platform combination.

Parent PR1001 subsequently merged as `e234c6334`, retaining the exact `441215a2d` tree. The
operator then requested leaving this SDD unlocked for followup tweaks. Its lockfile is removed
before merge; this process deferral does not retract the measured implementation acceptance below.

The operative requirements are R1-R8 plus their dated rulings. In particular, common preparation
aborts before dispatch, while admitted branches attempt all: R3's earlier partial-secret proposal
and R6's stop-on-error proposal are superseded. No requirement is amended by this audit.

## Requirement coverage

| Requirement                        | Implemented boundary and observed evidence                                                                                                                                                                                                                                                                                                    |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| R1: names, bulk and compatibility  | Both service surfaces validate names, duplicates, modifiers and fixed selections before work; actual installed grammar/refusal cases and independent session/agent ordinary, named and bulk controls pass. Ordinary single-name behavior remains distinct from explicit one-job batches.                                                      |
| R2: agent filters                  | Deterministic VM/exact-template/transitive-inheritance selection and replacement separation have service, CLI and completion coverage. The initial agent Linux live report drives exact/inherited/intersected/empty filters and template update/restoration.                                                                                  |
| R3: one interaction boundary       | Common consent, activation, SSH refresh and complete secret union precede workers. Counted resolver/backend tests and actual Linux controls show each shared/unique secret read once, scoped projections, common refusal without dispatch and later ordinary recovery; workers cannot prompt or resolve sources.                              |
| R4: native ownership and freshness | Native request scheduling, held incarnation/route/declaration checks and terminal outcome freezing have adversarial behavioral coverage. Linux live replacement/declaration refusal and native-holder tests pass. Windows ordinary B progresses while ordinary A holds its real account lock; a subsequent batch reports A blocked/B success. |
| R5: bounded execution              | One global budget also bounds each VM; no nested unbounded pool. Barrier tests establish admission/serialization. Real same-VM/shared-workspace agent intervals overlap on Linux and Windows; actual shared-file/account updates preserve identities, grants and runtime bindings.                                                            |
| R6: attempt-all results            | Behavioral cleanup/reporter faults preserve held target status/reason/log and aggregate non-success. Real Linux injected target failure permits later peer success. Windows external A refusal gives no invented A setup log while B succeeds. Final target order is deterministic.                                                           |
| R7: interruption and lifetime      | Active-I/O cancellation, admission stop, drain, cache disposal, receipts and uncertain recovery have source/behavioral coverage and actual session/agent interruption observations. Local client cleanup is measured, not equated with remote rollback; the finite delivered-hook qualification below remains explicit.                       |
| R8: public surface and validation  | Both command surfaces ship services, CLI/help, completions, guides and permanent contracts together. Exact installed artifacts, all bound private lanes, full hosted CI and real Linux/Windows workstation native-lock lanes are complete at their recorded heads. Basic matched samples support default four without a tuning framework.     |

Agent identity uses guarded migration41, canonical insertion-only UUIDs, strict reads, preserved
name/account keys, backup/restore and same-name replacement fences. Real SQLite
migration/rollback/FK and access-preparation tests cover that response; the Linux live lane adds a
controlled terminal UUID change. No new rename/import API, universal interactive-access atomicity or
all queued replacement interleavings are claimed.

The accepted GCP correction retains caller-owned synchronous power waits with a nominal 300-second
polling budget, including the disclosed in-flight overrun. The broad session report exercised real
GCP start/stop on the owner thread; exceptional power paths retain source/unit coverage. Unrelated
hard-wall provider routes are unchanged.

## Independent reports and measurements

- [Broad session assessment](https://github.com/WayfarerLabs/agentworks/pull/1001#issuecomment-7278960381):
  actual Linux/remote-Lima, Windows Server/WSL2 and Linux/GCP observations at its stated build.
  Four-family default-four session samples take 11.236/25.823/27.032 seconds for stop/start/restart
  versus 27.789/66.200/77.256 with one job. These are fixture samples, not universal performance
  guarantees.
- [Final corrected session assessment](https://github.com/WayfarerLabs/agentworks/pull/1001#issuecomment-7280936192):
  MERGE_AS_IS at `441215a2d`, after 12 actual stopped-parent/mixed/spec cases and complete source
  review. Earlier Windows/GCP results retain their original scope; they are not relabelled fresh
  executions. The final correction never contacts a stopped-desired parent's guest or gate on the
  explicit batch paths.
- [Initial agent assessment](https://github.com/WayfarerLabs/agentworks/pull/1002#issuecomment-7285720800):
  MERGE_AS_IS at `72a6504be`, actual Linux/remote-Lima with four agents and two shared workspaces.
  One matched sample takes 79.806 seconds serial and 27.038 at default four, with all six concurrent
  interval pairs observed. Actual secret, native-busy, failure/peer, declaration/identity and
  recovery controls are reported.
- [Windows acceptance followup](https://github.com/WayfarerLabs/agentworks/pull/1002#issuecomment-7288802874):
  MERGE_AS_IS at `e97bc255a`; independently byte-identical wheel to the initial agent product.
  Windows Server 2025/NTFS, PowerShell 5.1 and 7.7, Python 3.12.16 drive real Proxmox 8.4.21.
  Two-agent one/two-job samples take 56.203/30.859 seconds with 7.993 seconds of guest overlap.
  Actual account conflict, unrelated progress, A-blocked/B-success, stable
  identities/grants/run/tmux witnesses and independently checked cleanup close the missing Windows
  requirement.

## Exact validation and retained qualifications

Session `441215a2d` and agent `e97bc255a` each have all ten hosted jobs green. The latter's actual
Linux3.12 job records 16,822 passed/273 skipped/four existing SDK warnings; Windows records 864
passed/23 skipped. The fresh independent full CI-selected agent invocation actually exits 0: 16,948
passed/147 skipped in 699.60 seconds. Its typing covers 1,255 files; Python/static, file lint,
rulesync, locked-SDD, website160 Python/103 Node and both deterministic comparisons exit 0.

Earlier owner full local runs exit 1 with exactly the authenticated 68 #996 baseline failures:
session source-equivalent `f50482099` has 16,362 passes; agent72 has 16,558 passes. They are not
relabelled green or exact later-doc runs. The initial agent tester's 49-failure invocation and
unchanged corrective subsets remain historical, as do interrupted attempts. The new successful
invocation is separate evidence. Initial Windows PATHEXT fixture omissions, original diagnostics and
corrected environment-only reruns are retained; no product/test patch, exclusion or
certificate-verification weakening supplied that result.

Agent e97/72 wheels are byte-identical, SHA256
`36fd37306d006d7c272c609bc25563a0298cf49a75e8e4608ab1eb8d2a8bd436`. The independent audit checks 567
Git payloads/571 RECORD entries and 575 installed Windows file hashes/import origins. Parent441 has
559 matched installed payloads. Owner installed local CLI controls add 29 agent and 39
session/reconcile cases, unchanged logical SQLite, no operation logs and zero live targets. Those
local controls are not substituted for healthy live execution.

The agent interruption lane observed all 30 local SSH clients gone, but a delivered finite guest
hook initially survived. Its stronger prompt-remote-exit oracle failed and is not credited as a
pass; the hook later ended and ordinary recovery passed. Existing execution uncertainty is not
remote rollback, containment or a promise to kill arbitrary detached guest work. Independent
security containment remains #715.

The Windows followup selects Python3.12/PVE8.4 with hostname/CA/leaf verification enabled; it is not
PVE9.2 or newer-Python live coverage. Windows11, macOS, local Lima, other candidate
provider/workstation cells and authenticated Claude/Codex/Grok are unselected. Builtin Shell is the
actual health harness; no paid model prompts. Known WSL networking, distro-lifetime and exact-base
console/member observations remain separate pre-existing qualifications. #936 stays
investigation-only; #777 named-stop optimization remains after batching lands.

Closed operation-log bodies were retained before deletion: 158 in the broad session round, 66 in
initial agent validation and 19/114,089 bytes in Windows followup. Later retention does not
retroactively recover the earlier missing-log observation. The reports independently verify touched
guest/process/account/storage/network/DB/ profile/token/lease cleanup. Base testbed resources
retained for another campaign are not described as this PR's leaked fixture. Owned generated local
test fixtures are retired after process/socket checks; raw logs, wheels and active review/source
worktrees remain scoped to this still-running session.

## Permanent homes and delivery

The lasting contracts already ship with the implementation:

- `cli/agentworks/runtime_state/README.md`: explicit session lifecycle preparation,
  start/restart/stop ownership, stopped-parent behavior, results and reconciliation separation.
- `cli/agentworks/agents/README.md`: shared ordinary/batch reinit, declaration and terminal fences,
  source-disabled values, native ownership and cleanup outcomes.
- `cli/agentworks/orchestration/README.md` and `cli/agentworks/secrets/README.md`: invocation
  interaction, scoped values and independent domain orchestration.
- `cli/agentworks/db/README.md`: agent identity and canonical persistence boundary.
- `docs/guides/gcp.md`: caller-owned power waits and nominal timeout limitation.
- CLI reference, all shell completions and installed management guide: operator grammar.

No lasting artifact depends on this SDD's continued presence. Session PR1001 and agent PR1002 land
bottom-up, under operator authority. Final source closeout is a documentation-only cycle2/3; its own
private review, gates and ready handoff remain ordinary delivery obligations, not additional feature
requirements or merge approval.
