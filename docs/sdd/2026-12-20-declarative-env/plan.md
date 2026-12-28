# Declarative env: plan

Status: FRD accepted on 2026-12-20 and amended by the operator's rulings of 2026-12-21 and
2026-12-24; the HLA and LLD are in review. Tracks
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
- [x] Note on [#1048](https://github.com/WayfarerLabs/agentworks/issues/1048) where copied
      workspaces fail at strict template resolution today, as the operator approved on 2026-12-21.
- [x] Record the operator's ruling on R9's prompting clause, against the runtime families'
      sanctioned prompting under their lock sets, and update the FRD, HLA and LLD to match.
- [x] Record the operator's ruling on folding #1048's durable copy provenance into this effort, and
      update the copy rule in the HLA and LLD to match.
- [x] Record the operator's ruling that plaintext `env` is not sensitive, and drop the Windows
      backup refusal for `env` records from the HLA and LLD.
- [x] Record the operator's ruling on Windows backup's refusal for instance overlays (retired), and
      update the HLA and LLD to match.
- [x] Record the operator's ruling to remove `workspace copy`, which supersedes folding #1048 in,
      and replace the no-template design in the HLA and LLD.
- [x] Record the operator's rulings on `env` handed on by a feature, and state in the HLA and LLD
      where another producer joins.
- [ ] Merge the design PR.

Done when the FRD is accepted, the HLA and LLD agree with each other and with the code at HEAD, no
review finding is left undisposed, and the design PR is merged.

## Implementation

- [x] Remove `agw workspace copy` ([#1089](https://github.com/WayfarerLabs/agentworks/issues/1089)).
      Done when the command, its code, tests and docs are gone, the upgrade guide says what to use
      instead, existing copies behave as before, and the PR is merged.
- [x] Retire Windows backup's refusal for instance overlays, as the LLD's section 12 lists. Done
      when the export test runs on Windows in CI and the PR is merged.
- [ ] Implement `env` as the HLA's Delivery section lists it, in one PR. Done when every row of the
      LLD's test table passes, the collateral is updated, and the PR is merged.
- [ ] Join the `env` that features emit to the applied reader, as the HLA's
      [Other producers](./hla.md#other-producers) describes, in the same PR. Done when the LLD's row
      for it passes and the features and `env` documentation agree.

## Closeout

- [ ] File an issue for 0.24.0 to remove the upgrade fallback (the operator's ruling), once the
      implementation merges.

- [ ] Write `locked.md`.
