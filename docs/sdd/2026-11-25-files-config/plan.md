# Files config: plan

Status: in design review. The operator accepted the [FRD](./frd.md) on 2026-11-28; the
[HLA](./hla.md) and the [LLD](./files-lld.md) are drafted.

## Design

- [x] Have the operator accept the FRD.
- [ ] Write the HLA: the declaration schema; application early in each scope's create, reinit and
      repair; the applied set and pending-change reporting; applying changes through those existing
      verbs; the lock entities and re-checks each application uses under the native lock hierarchy;
      inspection; how `env` would map onto the same model; and the ADR 0013 amendment for secret
      files at rest.
- [ ] Write the [LLD](./files-lld.md) for path rules and application records, citing the code at
      HEAD.
- [ ] Run the private review loop on the design (project review and complexity pass), address its
      findings, then mark the design PR ready and address published feedback.
- [ ] Merge the design PR.

Done when the FRD is accepted, the HLA and LLD agree with each other and with the code at HEAD, no
review finding is left undisposed, and the design PR is merged.

## Implementation

Two stacked implementation PRs after the design merges, both merged before any release, as the HLA's
Delivery section sets out. Each box is done when its LLD section is implemented, its tests in the
LLD's test plan pass, and the repository's gates are green.

PR 1, apply and record:

- [ ] Schema: `files` on the four templates, merge, graph edges, and the key rules at load and at
      preparation (LLD sections 2 and 4).
- [ ] Applied set: the `files` key, its codec in backup and doctor, and the kind-neutral `compare`
      (LLD section 3).
- [ ] Application: preparation and redactions, forbidden roots under the lock, the `observe`
      operation, ownership and adoption, the reserved paths handed to settings and MCP publication,
      removal, Git exclusion, in every create, reinit and repair, with repair resolving its template
      before its gate (LLD sections 4 to 9).
- [ ] Secret files excluded from `vm backup` and `workspace copy` (LLD section 10).
- [ ] The `text` projection in describe and show (LLD section 11).
- [ ] Collateral: the ADR, sample config, idempotency guide, README, templating and secrets guide
      topics, `db/README.md` and field docstrings (LLD section 13).

PR 2, inspection and warnings:

- [ ] Pending changes: the describe comparisons, the workstation-source digest, the warning at the
      composition roots, the remedies (LLD sections 3 and 11), and their collateral.

Both PRs:

- [ ] Each passes the private review loop and integration testing, its published feedback is
      addressed, and both merge before a release is cut.

Done when every box above is checked and the merged code matches the LLD.

## Closeout

- [ ] Write `locked.md`.
