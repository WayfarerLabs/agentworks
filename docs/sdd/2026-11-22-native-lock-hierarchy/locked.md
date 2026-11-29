# Native lock hierarchy: locked

2026-11-29: The effort is complete. Its PRs are merged:

- the design PR, [#949](https://github.com/WayfarerLabs/agentworks/pull/949);
- PR 1, [#972](https://github.com/WayfarerLabs/agentworks/pull/972): shared-state fixes, newly
  guarded mutators and prompt moves under the single lock (0.20.0);
- PR 2, [#973](https://github.com/WayfarerLabs/agentworks/pull/973): the hierarchy (0.20.0);
- fixes after release: [#987](https://github.com/WayfarerLabs/agentworks/pull/987), short lock-file
  digests for Windows path limits (#986), and
  [#988](https://github.com/WayfarerLabs/agentworks/pull/988), write transactions that take the
  write lock up front (#985);
- the simplification, [#993](https://github.com/WayfarerLabs/agentworks/pull/993).

## What shipped

The `native_locks` package replaced the single per-VM native mutation guard, as the HLA and LLD
describe. Two pieces of PR 2 have no plan box of their own:

- **Restore hints:** a refusal after recorded intent says how to restore the old intent.
- **Tool homes:** a harness tool home must resolve beneath the account's physical HOME.

**The simplification.** After release, a proportionality review found the core of the design
right-sized: the four levels, shared and exclusive modes, the fixed order, fail-fast refusal and the
reuse of 0.19's VM lock file. It found three pieces built past "the major collisions", mostly
because the original R5 required every guarantee of the single lock. On 2026-11-29 the operator
ruled to simplify before locking and amended R5. #993 then made three cuts:

- **Path locks:** each workspace path's lock chain is built on the workstation from the stored path.
  The guest walk is retired. A legacy path with `..` also holds each directory its lookup climbs out
  of. Copy's source archive and rehome refuse a path the guest resolves to `/`.
- **Holder records:** a record names the holder's process ID, checked for liveness on refusal.
- **Grants:** the `grant` and `grant-all` kinds are retired. Grant and revoke hold the workspace and
  the account. Grant-all passes re-check eligibility under the transaction that inserts, create a
  group only for a workspace their set holds, and never delete a grant row.

The races R5 now accepts are listed in the LLD's grant section. Each leaves a mismatch between grant
rows and group membership that `workspace repair` or a re-run of the same command fixes.

The permanent homes are:

- the `native_locks` and `recheck` module docstrings: the hierarchy, the operation sequence, the
  re-check rule and the named-slot binding;
- the request builders in `agents/locks.py` and `workspaces/locks.py`: the lock sets;
- the command reference's busy paragraph;
- the orchestration README;
- the 0.20 upgrade guide.

No permanent doc refers to this directory.

## Validation

- **#972:** three integration rounds. The
  [final report](https://github.com/WayfarerLabs/agentworks/pull/972#issuecomment-7220442171)
  recommended merging as-is, with coverage gaps.
- **#973:** three integration rounds from a Linux workstation, against Proxmox 9.2 (round 1) and GCP
  (rounds 2 and 3). The
  [final report](https://github.com/WayfarerLabs/agentworks/pull/973#issuecomment-7234484921)
  recommended merging as-is, with no Blocking or Important finding.
- **#993:** a private review loop on the change and on each fix round, then four integration rounds.
  - Rounds 1 to 3 found the races the first cut admitted beyond R5, and each was fixed. Those rounds
    ran native lock probes on Windows and on Linux (process liveness, stale records, exclusion, the
    0.19 interlock, SQLite contention), but no guest workflows.
  - The
    [round 4 report](https://github.com/WayfarerLabs/agentworks/pull/993#issuecomment-7263345558)
    recommended merging as-is. It ran 40 commands live from a Linux workstation against Lima: VM
    create, workspaces with a grant-all agent, a rehome, `revoke --all` then `grant --all`, repair,
    agent reinit and two concurrent workspace creates. All passed.
- **CI:** green on each PR's merged head, on Linux and Windows. The Windows job runs the primitive's
  conflict tests through `LockFileEx`. There is no macOS job.

**Not validated.**

- **PR 2's last plan box and the live checks in LLD section 6 did not run.** The operator merged
  #973 without them, on the tester's merge-as-is recommendation. One of the gaps backs a design
  assumption: that shadow-utils serializes concurrent account edits and group-member removals, which
  no run has observed on trixie. [#981](https://github.com/WayfarerLabs/agentworks/issues/981)
  tracks these.
- **The simplification's live-validation box stays open.** Its done-condition asked for a refused
  command naming its holder on a live VM. That ran only as the native lock probes above, not as a
  guest command. Its condition also named macOS CI, which does not exist. Forced failures and
  cancellations of the grant-all passes were not driven live.

## Follow-ups filed

- [#974](https://github.com/WayfarerLabs/agentworks/issues/974): a stored overlay from a newer
  release breaks the registry load.
- [#975](https://github.com/WayfarerLabs/agentworks/issues/975): the grant table has no unique key,
  so explicit grant rows can be duplicated.
- [#977](https://github.com/WayfarerLabs/agentworks/issues/977): instance IDs for workspaces, agents
  and consoles, which would retire the named-slot binding in `recheck.py`.
- [#978](https://github.com/WayfarerLabs/agentworks/issues/978): three console runtime checks
  compare whole rows, which spuriously refuses a console another command just started.
- [#979](https://github.com/WayfarerLabs/agentworks/issues/979): workspace create doesn't re-check
  its VM's init status under the lock.
- [#981](https://github.com/WayfarerLabs/agentworks/issues/981): the outstanding live validation.
- [#995](https://github.com/WayfarerLabs/agentworks/issues/995): deleting a workspace whose legacy
  stored path contains `..` and no longer resolves, or ends in `..`.
- [#997](https://github.com/WayfarerLabs/agentworks/issues/997): a flaky console-preparation test.
- [#999](https://github.com/WayfarerLabs/agentworks/issues/999): repair's recursive steps don't
  check where a legacy stored path resolves.
