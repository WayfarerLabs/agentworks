# Target declaration freshness

Response to R4's existing declaration-fencing requirement, not a new configuration or plugin
contract. Session fix round 1 adopts this response on draft PR #1001. The dependent agent-reinit PR
uses the same projection and must adopt the corrected parent before its final handoff. The
operator's report-wait condition is satisfied by the terminal report posted at 04:48:35 UTC on
2026-11-30, which ended on return to draft and does not establish corrected-head merge clearance.

## Gap and boundary

`Config` retains settings, not resource declarations. `load_request_registry` reloads YAML unless
given an explicit `ManifestSet`. Comparing templates, DB overlays and secret names omits referenced
declarations. A selected site's endpoint or TLS setting can change without a new credential name.
The agent slice also consumes referenced admin-template settings outside its old template check.
These are verified source paths, not observed live leaks.

Refuse changed selected declaration inputs before provider or guest work. Native authority protects
operation-owned DB and guest state, not YAML files. Compare at defined checkpoints without claiming
atomic filesystem exclusion. Invalid new manifests retain normal load refusal. Unrelated valid
resource edits do not otherwise invalidate a target.

## Existing graph projection

Use one source-free resource-layer projection over a finalized structural registry and explicit
operation roots. A live session root includes its parent and effective dependencies. Retain pending
session publishers for prospective registries. Agent reinit uses its prospective live agent root.
Existing typed identity, route, intent and native-request comparisons remain.

1. Include each root and `graph.runtime_reachable_from`, the existing transitive `USES` closure, not
   inbound VM members or unrelated families.
2. Include `graph.composed_from` for each runtime member. Do not walk the standalone runtime needs
   of additional composition parents: the effective child's edges already describe its needs.
3. Project selected `DeclaredResource` values through normalized
   `project_declaration(kind, resource)["spec"]`. Skip live/capability rows. Record explicit absence
   for a reachable missing key: disabled referrers can leave auto-declared targets unmaterialized.
4. Sort `(kind, name)` keys and detach specs into canonical JSON text. Transfer only immutable
   evidence, not registries or a Resolver. Never print specs, resolve additional secrets or perform
   provider/guest work while capturing evidence.

This conservatively compares selected dependencies and composition ancestors, not an exact
field-level execution slice. An overridden ancestor field or alternative source declaration may
cause refusal even if that field would not execute. It does not enlarge the secret footprint.
Description, source position and origin are excluded by existing spec projection. Avoid a directory
hash, handwritten field inventory, inheritance walker or generic snapshot engine.

## Coherent construction and held checkpoints

Read one `ManifestSet` for common preparation. Build its Resolver and target registries from that
set, preserving prospective publishers. Each independent worker reads fresh manifests and owns its
DB facade, graph and native set. Do not transfer coordinator registries or use frozen global config.

This includes `session start/restart --spec --jobs`: its prospective publisher is constructed in
`sessions.manager._spec` before the common batch call. Both candidate registry builds and common
preparation must use one manifest input, or rebuild and revalidate that publisher under the chosen
common input before consent. Passing a previously projected publisher through fresh registries is
not coherence. Cover edits between candidate builds and between candidate/common preparation.

Every evidence capture uses a separate structural registry with `probe_host_readiness=False` and the
same manifest input, DB and prospective publishers as its associated runtime registry. Runtime
readiness and preflight remain normally probed. Only detached evidence survives the extra build.
Changing host readiness must not change the authored evidence being compared.

Launch/restart transfers common evidence in its detached target. Under original target authority,
compare against the worker's coherent fresh evidence before `prepare_vm_runtime` and provider/guest
I/O. Re-read structural evidence before terminal success while retaining authority. Existing
incarnation, request, layer and secret-footprint checks remain. Compare template behavior through
selected canonical specs and composition inputs, not opaque resolved-model equality that also
includes inherited descriptions. Metadata-only changes must not cause false refusal.

Stop retains caller-thread authority, exact teardown receipts and CAS reconciliation. Check fresh
selected inputs before target-dependent provider/guest preparation and execution, and at terminal
validation. Late drift or cleanup failure must not replace an already-frozen receipt or pretend
completed effects rolled back. Preserve held status/reason/log, report separate sanitized invocation
diagnostics and return nonzero. Do not transfer a worker DB facade into the coordinator.

Agent reinit uses the same before-I/O and before-success fence under its final set, including the
ordinary preparation/execution boundary. Preserve accepted-intent retention, gate-admitted route
refresh, late-grant join-only behavior and legacy conversion. No terminal full-request-equality rule
is added; agent-specific setup mechanics remain with the dependent slice.

Common authorized activation or source reads may finish before drift is detected. Report completed
effects honestly. Comparisons do not prevent a later YAML edit and are not filesystem locks,
rollback or continuous monitoring.

## Required behavioral evidence

- Endpoint/TLS drift with unchanged credential name refuses before provider observation/API
  construction, measured by external attempted-I/O counters rather than caught assertions.
- Cover drift before execution, while waiting for authority and after effects before terminal
  success. Preserve completed effects and frozen receipts without rollback claims.
- Cover dependency additions/removals, composition drift, prospective declarations and harmless
  unrelated, description, key-order or source-position edits.
- Prove coherent common inputs and fresh worker input. Vary normal host readiness with unchanged
  YAML; disabled referrers and absent auto-declarations must not cause false conflicts.
- Spec replacement covers its earlier candidate/publisher seam without stale effective references,
  wrong-reference authorization, false conflicts or extra accepted intent before refusal.
- Capture performs no secret-source reads, prompts, activation or provider/guest operations. Keep
  distinct-secret union, target canaries and ordinary compatibility checks intact.
- Actual joined reporter exit, native release, facade close and coordinator faults preserve frozen
  results while keeping known target/cleanup/invocation failures nonzero.
- Re-run three pinned private review lanes and exact-head gates. Historical live evidence and
  dependent private checks do not prove corrected-parent acceptance.

## Agent reinit application

Common agent-batch preparation constructs its Resolver and every candidate from one manifest set.
Within `prepare_candidate`, template resolution and the prospective live registry use that same set.
Ordinary reinit reads one set for its candidate too. The operation root is prospective live
`agent/name`, with its owning VM and effective declaration dependencies.

Transfer detached evidence in `AgentTarget`. Under the worker's original native set, compare its
coherent candidate evidence alongside incarnation, route, request, layer, template, setup-input and
secret-footprint checks. Rebuild fresh structural evidence before `prepare_vm_runtime` and target
execution; execute using the already checked local graph, not newly adopted behavior. Before
terminal success, repeat that fresh comparison under the same set. Preserve late-grant join-only
behavior and legacy conversion without a terminal full-request-equality check.

Ordinary reinit performs the same held checks before setup and success, preserving accepted-intent
retention and its final SSH-config refresh. Referenced admin settings such as
`git_force_safe_directory` must be covered even when the agent template and credential names are
unchanged. Cover both ordinary and batch paths with external attempted-provider/guest counters,
coherent candidate builds and the existing host-readiness/absent-reference controls.
