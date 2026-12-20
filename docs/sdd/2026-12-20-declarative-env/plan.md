# Declarative env: plan

Status: FRD accepted on 2026-12-20; writing the HLA. Tracks
[#1054](https://github.com/WayfarerLabs/agentworks/issues/1054).

## Design

- [x] Have the operator accept the [FRD](./frd.md), including its ruling on how `env` is applied.
- [ ] Write the HLA: the `env` applied record and its codec, which sites compose from it, the
      session's launch record and stale comparison, pending-change reporting through
      `applied_set.py`, the apply points and their locks, harness setup's env inputs, `env show` and
      describe, and the upgrade path for scopes with no record.
- [ ] Write the LLD, citing the code at HEAD.
- [ ] Run the private review loop on the design (project review and complexity pass), address its
      findings, then mark the design PR ready and address published feedback.
- [ ] Merge the design PR.

Done when the FRD is accepted, the HLA and LLD agree with each other and with the code at HEAD, no
review finding is left undisposed, and the design PR is merged.

## Implementation

Planned in the HLA's Delivery section once the design settles.

## Closeout

- [ ] File an issue for 0.23.0 to remove the upgrade fallback (the operator's 2026-12-20 ruling),
      once the implementation merges.

- [ ] Write `locked.md`.
