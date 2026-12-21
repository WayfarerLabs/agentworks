# Declarative env: plan

Status: FRD accepted on 2026-12-20 and amended by the operator's rulings of 2026-12-21, which also
fold [#1048](https://github.com/WayfarerLabs/agentworks/issues/1048) into this effort; the HLA and
LLD are in review. Tracks [#1054](https://github.com/WayfarerLabs/agentworks/issues/1054).

## Design

- [x] Have the operator accept the [FRD](./frd.md), including its ruling on how `env` is applied.
- [ ] Write the HLA: the `env` applied record and its codec, which sites compose from it, the
      session's launch record and stale comparison, pending-change reporting through
      `applied_set.py`, the apply points and their locks, harness setup's env inputs, `env show` and
      describe, and the upgrade path for scopes with no record.
- [ ] Write the LLD, citing the code at HEAD.
- [ ] Run the private review loop on the design (project review and complexity pass), address its
      findings, then mark the design PR ready and address published feedback.
- [x] Note on [#1048](https://github.com/WayfarerLabs/agentworks/issues/1048) where copied
      workspaces fail at strict template resolution today, as the operator approved on 2026-12-21.
- [x] Record the operator's ruling on R9's prompting clause, against the runtime families'
      sanctioned prompting under their lock sets, and update the FRD, HLA and LLD to match.
- [x] Record the operator's ruling on folding #1048's durable copy provenance into this effort, and
      update the copy rule in the HLA and LLD to match.
- [x] Record the operator's ruling that plaintext `env` is not sensitive, and drop the Windows
      backup refusal for `env` records from the HLA and LLD.
- [ ] Record the operator's rulings on how the #1048 migration treats existing `copied` rows (an R8
      departure), on what describe shows for a copy, and on keeping Windows backup's refusal for
      instance overlays, and update the HLA and LLD to match.
- [ ] Merge the design PR.

Done when the FRD is accepted, the HLA and LLD agree with each other and with the code at HEAD, no
review finding is left undisposed, and the design PR is merged.

## Implementation

Planned in the HLA's Delivery section once the design settles.

## Closeout

- [ ] File an issue for 0.23.0 to remove the upgrade fallback (the operator's 2026-12-20 ruling),
      once the implementation merges.

- [ ] Write `locked.md`.
