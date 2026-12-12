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

The last three shipped in 0.20.2.

## What shipped

The `native_locks` package replaced the single per-VM native mutation guard, as the HLA and LLD
describe. PR 2 also shipped two pieces with no plan box of their own:

- **Restore hints:** a refusal after recorded intent says how to restore the old intent, where that
  intent can still be restored.
- **Tool homes:** a harness tool home must resolve beneath the account's physical HOME.

**The simplification.** After release, a proportionality review found the core of the design
right-sized: the four levels, shared and exclusive modes, the fixed order, fail-fast refusal and the
reuse of 0.19's VM lock file. It found the layers built on that core went past "the major
collisions", mainly because of R5 and R6. On 2026-11-29 the operator ruled to simplify before
locking, and amended R5. #993 made three cuts:

- **Path locks:** each workspace path's lock chain is built on the workstation; the guest walk is
  retired.
- **Holder records:** a record names the holder's process ID, checked for liveness on refusal.
- **Grants:** the `grant` and `grant-all` lock kinds are retired.

The amended R5 accepts two kinds of race:

- one whose only outcome is a mismatch between grant rows and group membership, which
  `workspace repair` or a re-run of the same command fixes;
- one that needs a symbolic link to make two workspace paths one directory.

The `native_locks` package docstring states the first. The `tree_entity` docstring in
`cli/agentworks/workspaces/locks.py` and the command reference state the second.

The permanent homes are:

- `cli/agentworks/native_locks/__init__.py`: the hierarchy, memberships, account files and the
  operation sequence;
- `cli/agentworks/recheck.py`: the re-check rule and the named-slot binding;
- `cli/agentworks/agents/locks.py` and `cli/agentworks/workspaces/locks.py`: the lock sets;
- `cli/command-reference.md`: the paragraph beginning "Mutating operations lock what they change";
- `cli/agentworks/orchestration/README.md`;
- `docs/guides/upgrading-to-0.20.md`: "Operations lock what they change".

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
  - Rounds 1 to 3 found races the first cut admitted beyond R5, and each was fixed. Those rounds ran
    native lock probes on Windows and Linux (process liveness, stale records, exclusion, the 0.19
    interlock, SQLite contention), but no guest workflows.
  - The
    [round 4 report](https://github.com/WayfarerLabs/agentworks/pull/993#issuecomment-7263345558)
    recommended merging as-is. It ran 40 commands live from a Linux workstation against Lima: VM
    create, workspaces with a grant-all agent, a rehome, `revoke --all` then `grant --all`, repair,
    agent reinit and two concurrent workspace creates. All passed. Its one optional finding was
    [declined](https://github.com/WayfarerLabs/agentworks/pull/993#issuecomment-7263910787).
- **#982 (this closeout):** its integration run drove 23 commands live from a Linux workstation
  against Lima, on 0.20.2's code. Two workspaces were rehomed at once, to different targets, and
  both succeeded. A repair launched during a rehome refused and named the rehome as its holder. A
  named grant and revoke ran at once and left the grant rows and group membership in agreement. The
  [report](https://github.com/WayfarerLabs/agentworks/pull/982#issuecomment-7264547615).
- **CI:** green on each PR's merged head, on Linux and Windows. The Windows job runs the primitive's
  conflict tests through `LockFileEx`. There is no macOS job.

**Not validated.**

- **PR 2's last plan box and the live checks in LLD section 6 did not run.** The operator merged
  #973 without them, on the tester's merge-as-is recommendation. One of the gaps backs a design
  assumption: that shadow-utils serializes concurrent account edits and group-member removals, which
  no run has observed on trixie.
- **The simplification's last plan box did not run:** forced failures and cancellations of the
  grant-all passes, and a macOS CI job.
- **No guest run:** #993's fixes for workspace copy, legacy `..` paths and paths that resolve to `/`
  were checked by source review and host-side regression tests, not on a guest. Neither were the
  accepted races. No Windows or macOS workstation drove a guest.

[#981](https://github.com/WayfarerLabs/agentworks/issues/981) tracks the outstanding live
validation. The operator's ruling "Simplify now, before locking" chose locking after the
simplification, ahead of that run.

## Follow-ups filed

- [#954](https://github.com/WayfarerLabs/agentworks/issues/954): `config sync-vscode-workspaces` can
  recreate a deleted workspace's file.
- [#955](https://github.com/WayfarerLabs/agentworks/issues/955): ADR 0019 describes the batch secret
  order backwards.
- [#957](https://github.com/WayfarerLabs/agentworks/issues/957): `workspace rehome --remove-old` can
  delete a nested workspace.
- [#974](https://github.com/WayfarerLabs/agentworks/issues/974): a stored overlay from a newer
  release breaks the registry load.
- [#975](https://github.com/WayfarerLabs/agentworks/issues/975): the grant table has no unique key,
  so grant rows can be duplicated.
- [#977](https://github.com/WayfarerLabs/agentworks/issues/977): instance IDs for workspaces, agents
  and consoles, which would retire the named-slot binding in `recheck.py`.
- [#978](https://github.com/WayfarerLabs/agentworks/issues/978): three console runtime checks
  compare whole rows, which spuriously refuses a console another command just started.
- [#979](https://github.com/WayfarerLabs/agentworks/issues/979): workspace create doesn't re-check
  its VM's init status under the lock.
- [#981](https://github.com/WayfarerLabs/agentworks/issues/981): the outstanding live validation.
- [#989](https://github.com/WayfarerLabs/agentworks/issues/989): standalone database writes raise a
  raw `OperationalError` when the busy timeout expires.
- [#995](https://github.com/WayfarerLabs/agentworks/issues/995): deleting a workspace whose legacy
  stored path contains `..` and no longer resolves, or ends in `..`.
- [#999](https://github.com/WayfarerLabs/agentworks/issues/999): repair's recursive steps don't
  check where a legacy stored path resolves.
