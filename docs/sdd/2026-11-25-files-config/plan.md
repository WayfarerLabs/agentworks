# Files config: plan

Status: in implementation. The operator accepted the [FRD](./frd.md) on 2026-11-28, and the design
merged in #968 on 2026-12-16.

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

- [ ] Schema: `files` on the four templates, merge, graph edges, and the key rules at load (LLD
      section 2).
- [ ] Applied set: the `files` key, its codec in backup and doctor, and the kind-neutral `compare`
      (LLD section 3).
- [ ] Application: preparation and redactions with each source captured once by the command's own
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
- [ ] Pending changes: the describe comparisons and lifecycle evidence, the `text` projection in
      describe and show, the warning at the composition roots, the remedies (LLD section 9).
- [ ] Collateral: the ADR, sample config, idempotency guide, README, templating and secrets guide
      topics, `db/README.md` and field docstrings (LLD section 11).
- [ ] Permission warnings and the way to force permissions, per the operator's 2026-12-16 ruling:
      the step warns wherever it assumes a file's or directory's permissions (LLD section 6), and
      each warning's remedy names the operator's chosen way to force them. Blocked on the operator
      choosing that way (a per-entry field, a command flag kept in the record, or a confirmation
      flag); the warnings are built with a placeholder remedy until then, and the PR does not go
      ready before this box is done.
- [ ] The implementation PR passes the private review loop and integration testing, its published
      feedback is addressed, and it merges.

Done when every box above is checked and the merged code matches the LLD.

## Closeout

- [ ] Write `locked.md`.
