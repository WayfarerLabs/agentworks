# Artifact bundle sources: plan

## Delivery and authority

Complete the implementation on the existing feature branch and PR after the accepted design
checkpoint. The operator owns the requirements and has settled the import, relative-path and plugin
MCP behavior in the recorded rulings. Direct declarations have merged. Internal phase boundaries
organize the work and validation; they do not authorize partial feature merges.

The phases below are working cut points, not an automatic PR series or separate approval gates. The
operator's recorded rulings settle the import, path and ordinary plugin MCP contracts. Directory
discovery can run and validate before definition import and plugin delivery are integrated. Private
checkpoint evidence lives in the handoffs; unchecked items remain work to complete.

## Design checkpoint

- [x] Review and accept the FRD, including an explicit initial Agent Plugins import profile.
- [x] Settle relative-reference containment, imported inheritance and ordinary local-path migration.
- [ ] Complete the [source ingestion LLD](source-ingestion-lld.md): one whole-source selector, its
      inheritance/null clearing, candidate naming, explicit-map precedence, definition depth,
      invalid files and bounded expansion. Include parent-explicit/child-source precedence and all
      requested source forms, plus missing/stale collection inventory in inspection.
- [ ] Review the frozen design with the project reviewer and Muntz; record dispositions and obtain
      authenticated direction for any requirements changes.

## Phase 1: directory discovery

- [ ] Add the bundle-only selector using ordinary offline inheritance and whole-selector
      replacement/null clearing. Keep shared direct definitions as explicit maps. Use the existing
      source grammar in this phase; do not change relative-path meaning for only one artifact form.
- [ ] Select known type locations on workstation and Git sources, capture each type directory once
      with the existing reader, then discover entries from captured members. Expand the mixed layout
      into those same selections. Keep neighbor accounting/link rejection, revision resolution,
      canonical validation, normalization and existing changed-during-read checks.
- [ ] Overlay the effective explicit maps after discovery, then use existing ordered owner bundle
      composition. Prove stable names, ambiguity/error behavior, add/change/remove and no partial
      successful capture without inventing a second inheritance fold.
- [ ] Reuse member provenance and supported capture reads. Make captured versus unknown collection
      membership clear in offline inspection. Preserve unchanged explicit-only fingerprints and
      native identities; omit an unset selector from declaration hashing and do not change the
      normalized group codec solely for discovery. Persist collection evidence in the versioned core
      capture envelope when needed.
- [ ] Ship the phase's permanent guide/reference/examples with its code and validate the working
      directory-only increment before adding definition imports.

## Phase 2: relative references and definition imports

- [ ] Implement the [source migration](migration-strategy.md) for existing cwd-relative artifact
      references across bundles, owner templates and stored instance overlays. Cover inherited
      entries, independent overrides and declarations without a file base. Preserve authored
      provenance and avoid a silent fallback.
- [ ] Normalize references at the declaring-document boundary without acquiring content; verify
      inherited bases and same-repository/ref cache reuse. Include known base changes in offline
      declaration identity while keeping imported bodies/revisions out of it.
- [ ] Import a workstation/Git bundle definition under the accepted containment/inheritance/depth
      and cross-repository trust contract. It can select directories and explicit artifacts. Reject
      unsupported nesting or bound/reject cycles if deeper definition imports were accepted. Use the
      five-map/one-directory-selector content shape: discovery, imported explicit entries, then the
      wrapper's explicit entries, retaining existing changed-content override warnings.
- [ ] Retain definition provenance and recorded membership for inspection without claiming a current
      remote inventory. Define any necessary persisted-format transition and retain supported reads.
- [ ] Ship migration guidance, remote/local worked examples and boundary/cleanup tests with this
      working increment. Preserve all phase-1 behavior and explicit-map override rules.

## Phase 3: Agent Plugins profile

- [ ] Implement the operator-approved initial profile through the same source/discovery boundary.
      Validate supported metadata/components and explicitly reject semantics the profile cannot
      preserve. Add source-compatibility fixtures and native registration checks where applicable.
- [ ] Preserve ordinary plugin stdio semantics: package-relative executables, default and explicit
      working directories, and plugin root/data context. Capture package files without execution,
      publish them before registration, and keep mutable runtime data separate from managed files.
      Reuse ordinary ownership, reservations, collision checks and optional-artifact handling.
- [ ] Ship the profile's supported/unsupported contract and examples alongside its code. Complete
      R1-R6 for the accepted overall scope before claiming this SDD complete.

## Validation and closeout

- [ ] Exercise local and Git variants of all discovery/import paths. Test add/change/remove,
      inherited relative bases, cross-directory invocation, duplicate names, malformed content,
      escaping paths, rejected nesting or accepted-depth cycles, acquisition bounds and a moving Git
      ref during capture. Ignore ordinary neighbors as artifacts while accounting for their bytes;
      reject links/submodules anywhere in a selected type directory and malformed selected
      artifacts.
- [ ] Verify inspection performs no source acquisition and exposes metadata rather than content or
      credential values. Exercise existing bundles, direct declarations, multiple scopes and
      bundle-to-source transitions without native identity churn.
- [ ] Run required gates, package/install and guide/schema checks. Run independent project and Muntz
      reviews, plus the generic correctness lane for code-heavy work, at the exact handoff head.
- [ ] Hand off ready with exact-head evidence and a scoped integration charter through the standard
      [delivery process](../../../.rulesync/skills/agentic-dev-process/references/delivery.md).
      Follow the [integration process](../../../.rulesync/skills/integration-testing/SKILL.md);
      transient timing/budget directions belong in handoffs, not this specification.
- [ ] Complete live add/change/remove and cleanup validation on the approved profile through the
      separate integration-test session. Record unreachable surfaces and resolve material findings.
- [ ] Promote durable contracts, reconcile acceptance against R1-R6, retire owned fixtures and
      scratch, then lock only when all accepted requirements are complete or explicitly disposed.

## Resumption notes: 2026-12-24

The operator confirmed this SDD as the active effort. The
[operator rulings](frd.md#operator-rulings) settle the import/path contracts and normal plugin MCP
behavior. Implementation is underway on the existing feature PR from the refreshed main baseline.
Completion boxes below the design checkpoint remain open until their code and evidence exist.
