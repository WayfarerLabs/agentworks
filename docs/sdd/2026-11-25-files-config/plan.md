# Files config: plan

Status: locked; see [locked.md](./locked.md). The operator accepted the [FRD](./frd.md) on
2026-11-28, the design merged in #968 on 2026-12-16, and the implementation merged in #1046 on
2026-12-19.

## Design

- [x] Have the operator accept the FRD.
- [x] Write the HLA: the declaration schema; application early in each scope's create, reinit and
      repair; the applied set and pending-change reporting; applying changes through those existing
      verbs; the lock entities and re-checks each application uses under the native lock hierarchy;
      inspection; how `env` would map onto the same model; and the ADR 0013 amendment for secret
      files at rest.
- [x] Write the [LLD](./files-lld.md) for path rules and application records, citing the code at
      HEAD.
- [x] Run the private review loop on the design (project review and complexity pass), address its
      findings, then mark the design PR ready and address published feedback.
- [x] Merge the design PR.

Done when the FRD is accepted, the HLA and LLD agree with each other and with the code at HEAD, no
review finding is left undisposed, and the design PR is merged.

## Implementation

One implementation PR after the design merges, as the HLA's Delivery section sets out, since the
pieces are useless apart. Each box is done when its LLD section is implemented, its tests in the
LLD's test plan pass, and the repository's gates are green.

- [x] Schema: `files` on the four templates, merge, graph edges, and the key rules at load (LLD
      section 2).
- [x] Applied set: the `files` key, its codec in backup and doctor, and the kind-neutral `compare`
      (LLD section 3).
- [x] Application: preparation and redactions with each source captured once by the command's own
      flow or batch coordinator, the forbidden places under the lock (the VM's, each account's
      dotfiles destination, and each scope's setup-written list with the VM's `LOCK_PATH`), the
      `observe` operation with the VM's containment check, its batch on stdin and its fixed reply
      limit, ownership and adoption, the reserved paths handed to harness setup and artifact
      publication, which drops them from its own record, removal with a checkpoint per change, the
      warning for a written workspace file the clone does not ignore, the agent dotfiles check
      against recorded VM files, and the file program's changes (`_replace` reporting the written
      file's identity, `write` and `write_if` returning it, `remove_if(identity=...)`, `observe`
      reporting identity), in every create, reinit and repair, with repair resolving its template
      before its gate and keeping its files when their preparation fails; and the retired tmuxinator
      cleanup in `vm reinit` honoring a workspace's files record (LLD sections 4 to 8).
- [x] Pending changes: the describe comparisons and lifecycle evidence, the `text` projection in
      describe and show, the warning at the composition roots, the remedies (LLD section 9).
- [x] Collateral: the ADR, sample config, idempotency guide, README, templating and secrets guide
      topics, `db/README.md` and field docstrings (LLD section 11).
- [x] Permissions, per the operator's 2026-12-16 rulings: an optional per-entry `mode` (LLD section
      2), and a warning wherever the step changes an existing file's mode or owner or drops an
      executable source's execute bit, each naming `mode` as the remedy (LLD section 6).
- [x] The implementation PR passes the private review loop and integration testing, its published
      feedback is addressed, and it merges.

Done when every box above is checked and the merged code matches the LLD.

## Closeout

- [x] Write `locked.md`.
