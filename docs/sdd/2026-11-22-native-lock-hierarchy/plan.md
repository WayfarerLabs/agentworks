# Native lock hierarchy: plan

Status: locked. PR 2's last box and the simplification's live-validation box did not fully run; see
[locked.md](./locked.md).

Three PRs: the design PR (#949) carrying the FRD, HLA, LLD and this plan, then two stacked
implementation PRs, each green on its own. The first makes the shared-state fixes, guards and prompt
moves that are correct under today's single lock. The second replaces the single guard and its token
in one step, with no old and new lock paths side by side on `main`.

## Design

- [x] Draft the FRD and have the operator accept it (2026-11-23).
- [x] Write the HLA and the LLD, including the per-command lock table at HEAD.
- [x] Run the private review loop on the design (project review and complexity pass), address its
      findings, then mark #949 ready and address published feedback.
- [x] Merge the design PR.

Done when the HLA, LLD and plan agree with each other and with the code at HEAD, no review finding
is left undisposed, and #949 is merged.

## Implementation, PR 1: under today's single lock

- [x] Shared state: `groupadd -f` in the workspace-group helper, membership removal through
      `usermod -rG` with its status checked, the membership removed before the last grant row is
      deleted, workspace delete removing its normalized path and keeping its row when the removal
      fails, agent deletion stopping processes before `userdel -r` and keeping the agent's row when
      the removal fails, the per-user rebuild mutex for the SSH config, the bounded package-manager
      wait in workspace repair, and unique operation log names created exclusively.
- [x] The mutators still unguarded at HEAD (revoke, workspace copy's source, `vm import-host-keys`,
      `vm confirm-release`) take the single lock; grant, repair and copy's destination already do.
- [x] Prompts moved before acquisition per the LLD's rules and Appendix A.1, with re-checks after
      acquiring, except the rows A.1 moves to PR 2.
- [x] Tests for each, collateral where behavior changes, private review loop, integration test, and
      published feedback addressed.

Done when PR 1 is merged with green CI on all platforms and the tester has confirmed each prompt now
precedes its lock and each newly guarded mutator refuses while another operation holds the VM.

## Implementation, PR 2: the hierarchy

- [x] The primitive: the `native_locks` package (entities, modes, a probe, ordered fail-fast
      acquisition, nested reuse), POSIX `flock` and Windows `LockFileEx`, holder records and the
      busy error naming its holder, replacing `harness_setup/locking.py`.
- [x] Activation: the eight-step sequence (read, probe, confirm early, gate with a boot under a
      brief vm exclusive only when the provider reports the VM stopped, prepare, acquire with the vm
      shared, re-check, run), with admission-only shared locks for access commands and runtime
      families recording intent under a brief acquisition of their own set before the gate.
- [x] The prompt moves Appendix A.1 defers to PR 2 (vm start and stop, agent reinit's early save,
      the runtime families, console start, restart and stop), with `session start --spec`'s overlay
      hand-off to the batch and the removal of `run_session_batch(held=)`.
- [x] Every call site in the LLD's lock-set table moved to its set, each re-check comparing the
      fields the LLD names, and the three sanctioned acquisitions marked as prompting with any other
      prompt under a held set raising.
- [x] Tests: the conflict matrix at the primitive on POSIX and Windows, a crashed holder, the
      older-version interlock, holder naming, the probe, nested reuse, the prompt-notice check, and
      one concurrent pair per FRD story through real services; existing lock tests updated.
- [x] Collateral: every doc the HLA's Delivery section lists, and the upgrade guide entry.
- [x] Private review loop, three integration rounds from a Linux workstation against a live VM, and
      published feedback addressed.
- [ ] Integration test from macOS and Windows workstations, concurrent account edits on a trixie
      guest, and each FRD story driven concurrently on a live VM (#981).

Done when PR 2 is merged with green CI on all platforms, the tester has driven each FRD story
concurrently on a live VM from Linux, macOS and Windows workstations (two unrelated operations
succeed together, a conflicting one fails at once naming its holder), and no doc describes the
single guard.

## Fixes after release

- [x] Lock files use short digests, so lock paths fit under Windows' default 260-character limit,
      and a lock file that cannot be created reports its path (#986).
- [x] Write transactions take the write lock up front, so concurrent commands queue on the busy
      timeout instead of failing on a stale snapshot (#985).

## Simplification

The operator ruled on 2026-11-29 to simplify before locking, after a proportionality review found
the core right-sized and three pieces built past "preventing the major collisions".

- [x] Record the operator's amendment of R5 in the FRD.
- [x] Path locks: build each workspace path's lock chain on the workstation from its stored path,
      and retire the guest walk and its second walk under the lock set.
- [x] Holder records: a record carrying the holder's process ID, checked for liveness on refusal on
      POSIX and Windows, replacing the record lock protocol.
- [x] Grants: retire the `grant` and `grant-all` kinds; grant and revoke hold the workspace and the
      account shared (exclusive for `--all`), membership adders hold their workspaces shared, and
      each race this admits is one `workspace repair` or a re-run of the same command fixes.
- [x] HLA, LLD and collateral describe the simplified design.
- [ ] Private review loop, integration testing on a live VM from a Linux workstation, and published
      feedback addressed.
- [x] Private review loop on the change and each fix round, four integration rounds with every
      published finding addressed, and round 4 live from a Linux workstation against Lima: VM
      create, workspaces with a grant-all agent, a rehome, `revoke --all` then `grant --all`,
      repair, agent reinit and two concurrent workspace creates (#993). A refused command naming its
      holder ran only as local Linux and native Windows lock probes, not on a guest.

Done when the three pieces are retired, the lock tests pass in CI on Linux, macOS and Windows, and
the tester has driven a workspace rehome, a grant and revoke, and a refused command naming its
holder, concurrently on a live VM.

## Closeout

- [x] Write `locked.md`.
