# Artifact source migration

## Status

This response implements the accepted import and path choices in the
[operator rulings](frd.md#operator-rulings). Imported plugin MCP definitions also retain the package
paths and working-directory context ordinary harnesses provide; that response is specified in the
[ingestion design](source-ingestion-lld.md#agent-plugins-profile).

## Existing state

Snapshot: main `cbf894b7`, read on 2026-12-24. Source ingestion is not implemented on the working
branch. The existing artifact pipeline has:

| Boundary                       | Existing behavior                                                               | Required transition                                                                  |
| ------------------------------ | ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| Bundle and direct declarations | Five per-type maps; source entries are explicit                                 | Add one optional bundle collection selector; direct maps remain explicit             |
| Local source capture           | Relative paths use the invoking process cwd                                     | Bind relative addresses to their declaring file before the ordinary inheritance fold |
| Stored instance overrides      | Payloads have no recorded write-time cwd                                        | Require absolute, home-based or Git addresses when no durable declaring file exists  |
| Owning captures                | Saved under VM, agent, workspace and session instances; admin is a VM component | Keep those ownership and refresh boundaries                                          |
| Persisted content              | Supported artifact codecs v2-v4; winning entries carry provenance               | Retain reads; version enriched plugin content separately from collection evidence    |

The bounded reader is `cli/agentworks/package_sources.py`; capture persistence is
`cli/agentworks/artifacts/state.py`. This snapshot is not an inventory of the operator's private
configuration or database, and no operator source has been read to produce it.

## Path transition

There is one interpretation after the change. A relative source in a file-authored bundle or owner
template resolves against the file that declared that value, including after inheritance. A stored
override without a durable declaring file requires an explicit absolute/home/Git address. No command
cwd fallback or legacy mode is introduced.

For example, given `/home/operator/config/resources/team.yaml`:

```yaml
rules:
  setup:
    source: file::./rules/setup.md
```

The source is `/home/operator/config/resources/rules/setup.md`. If an older invocation from
`/home/operator/team` intentionally selected that directory instead, preserve that intent with an
explicit address such as `file::~/team/rules/setup.md`, or move the content beside its declaration.
Running the new CLI from the old directory does not preserve the previous interpretation.

A parent at `resources/shared/base.yaml` retains its own relative source base when inherited by a
child at `resources/teams/dev.yaml`. A child's replacement gets the child's base. Raw authored
strings remain available in the declared resource; normalize copies of typed declaration layers
before their existing merge. Diagnostic line changes alone do not change source meaning.

A Git-imported definition at `team/bundle.yaml` can refer to `../skills` within the same repository
and resolved commit. It cannot escape the repository, read workstation paths, introduce another
repository or import another bundle definition. Workstation wrappers retain explicit independent Git
sources and ordinary named-bundle composition.

## Operator and implementation sequence

1. Before applying an owner, explain ambiguous relative overrides with the owner and field. Retain
   its saved capture and native ownership; an address error must not become an empty contribution.
2. Update intentionally cwd-relative declarations to their intended explicit or file-relative
   addresses. There is no automatic rewrite based on historical applied paths: those paths do not
   establish the original authoring directory.
3. Use the owning setup to capture the newly interpreted sources. VM/admin and agent reinit retain
   their existing effects; sessions capture their own inputs on managed start/restart. Existing
   workspaces require supported recreation, preserving work first; this effort adds no workspace
   reinit.
4. Inspect saved capture and routing metadata. Inspection does not open sources, determine the
   current contents of a floating ref, refresh ancestor captures or confirm model use.

Known lexical source bases participate in declaration identity and relevant existing preparation
rechecks. An unchanged explicit absolute/home/Git declaration keeps its previous fingerprint. A
changed relative interpretation may make an ancestor capture stale; the existing owning repair
behavior remains authoritative. This is not a new global freshness gate.

## Capture compatibility and cleanup

Read supported older captures without rewriting their content or inventing collection membership.
Explicit-only captures keep their supported representation. When collection evidence is present,
version the outer capture envelope separately from the embedded normalized-group codec, including
mixed VM/admin components. The detailed boundary is in the [ingestion LLD](source-ingestion-lld.md).
No database table migration is needed solely for this envelope extension.

Only a completely validated capture replaces the owner's saved capture. A failed acquisition or
normalization retains previous evidence and produces no partial new capture. Unknown inventory is
not an empty or removed collection. Successful owning setup uses existing recorded ownership to
clean up removed artifacts; native names and cross-scope precedence remain unchanged.

There is no claim that an older executable can interpret a newly written envelope version. An
unsupported-version refusal must retain capture and native ownership state and identify the required
compatible executable, following the existing persisted-state boundary.

## Required evidence

- Invoke from different directories and prove a file-authored relative reference has one meaning.
- Inherit across files, replace one entry and verify each effective source retains its declaring
  base.
- Move a relative-source declaration between directories during a prepared operation and verify the
  existing declaration-input recheck notices; a line-only change does not alter its meaning.
- Reject an ambiguous stored override before replacing capture or changing native state.
- Read supported old captures and preserve unchanged explicit-only fingerprints and native names.
- Exercise empty, wholly overridden and removed discovered entries, with offline inspection and
  ordinary cleanup after successful owning setup.

## Imported plugin content

Ordinary explicit MCP artifacts keep their representation and identities. Enriched imported stdio
content needs a new supported normalized codec version for its validated context and package
members. Existing v2-v4 captures remain readable; collection evidence uses an independent
core-envelope version. Older executables must reject unsupported new captures rather than silently
dropping members.

Package files and generated launchers use existing per-file ownership and cleanup. Native names
remain unchanged. Mutable plugin data is separate, uses stable owning identity, and survives
ordinary package updates or session restart. Withdrawal retires only unchanged managed files and
registrations; it does not recursively remove runtime-created data or native OAuth credentials.
