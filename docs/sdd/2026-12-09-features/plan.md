# Features plan

Executes [`hla.md`](hla.md) and [`azure-lld.md`](azure-lld.md) against [`frd.md`](frd.md).

## Vehicle

A PR stack in this repository, each PR a working increment, all drafts until the operator directs
otherwise (FRD assumption 5):

1. **SDD**: these artifacts.
2. **Framework and setup facets**: the kind, activation on vm, admin, agent and workspace templates,
   private env, the setup engine, inspection, and their docs.
3. **`feature/azure`**: the first shipped feature and its guide.
4. **Session facet**: activation on session templates and the launch-time operation.

Azure precedes the session facet so that the kind has a shipped implementation as early as possible
and the most delicate change is reviewed alone. Each PR's docs describe exactly what that PR makes
true; until PR 4, the guide says session templates do not yet accept `features`.

Gates for every code PR, from `cli/`: `uv run ruff check`, `uv run ruff format --check`,
`uv run mypy`, `uv run pytest tests/ -m 'not integration'`; from the root:
`./scripts/lint-files.sh`. Each PR gets the private quality loop (project review, complexity pass,
and a generic correctness pass for code) before its first handoff.

## PR 1: SDD

- [ ] FRD drafted from the operator direction, with assumptions listed for ruling
- [ ] HLA, Azure LLD and prior-art research written
- [ ] Independent design review and complexity pass run on the artifacts; material findings resolved
- [ ] Draft PR opened

Done when the draft PR is open and the review findings each have a recorded disposition.

## PR 2: Framework and setup facets

Refactors first, as their own commits with no behavior change and the existing suite green:

- [ ] Move activation merge, validation and reference projection to `capabilities/activations.py`,
      parameterized by kind and field; harness call sites pass theirs
- [ ] Extract the facet invocation base to `capabilities/facet_invocation.py`; `SetupInvocation`
      derives from it
- [ ] Move `SetupFailure` and its reporting, `Redactor`, `destination_id`, `setup_request` and the
      owning-lifecycle module to `owner_setup/`

Then the kind:

- [ ] Prove `EnvTable` inside a capability config model: reference extraction, layered merge and
      schema emission, with tests; adjust the schema layer if any of the three falls short
- [ ] `capabilities/feature/`: `Feature`, `FeatureFacetConfig`, invocations, `KIND_REGISTRY` entry,
      descriptor (four mapping hosts), fifth record in `capability_descriptors()`, conformance
- [ ] `features` map on vm, admin, agent and workspace templates and their resolved forms: merge,
      `dependencies`, `validate_config`, stored overlays, live publish
- [ ] `feature_setup/`: model, state (`AppliedStateKey.FEATURE_SETUP`), inputs, dispatch, including
      retirement and failure collection
- [ ] Private env: rendered per activation, layered over scope env, redacted, absent from applied
      state except names and hashes
- [ ] `owner_setup/lifecycle.py` prepares one plan per owner and applies features, then harness
      integrations; the six owning commands keep one prepare and one apply call
- [ ] Inspection: owning `describe` commands, doctor, VM backup carry the feature setup slice
- [ ] Test double feature and tests for: order, inherited env per facet, private env isolation,
      applied state content, reinit convergence, retirement, unimplemented facet refusal, failure
      collection
- [ ] Collateral: `capabilities/feature/README.md`, `capabilities/README.md`, `plugins/README.md`,
      kind enumerations, `docs/guides/features.md` and its guide topic, `harness-facets.md`
      cross-reference, sample config if plugin prose changes

Done when a template activating the test double on each of the four owners runs it in the owning
operation with the environment the HLA specifies, the suite and linters pass, and
`agw resource explain feature` renders.

## PR 3: `feature/azure`

- [ ] `plugins/azure/feature.py` per the LLD, registered in the plugin descriptor
- [ ] Tests per the LLD against a stand-in `az`
- [ ] `docs/guides/azure.md` and the plugin's guide content: activation example, methods, and the
      at-rest behavior of each
- [ ] Live validation with the repository's tester on an authorized Azure test bed, or the gap
      reported to the operator

Done when an agent template activating `azure` signs that agent's `az` in during agent create and
reinit and signs it out when the activation is removed, in tests, with live evidence or a recorded
gap.

## PR 4: Session facet

- [ ] `features` on session templates: field, merge in the session walk, references, validation
- [ ] Session facet invocation and its run before harness `start` on create, start and restart, with
      private env secrets joining session resolution
- [ ] Failure refuses the launch and leaves a running session intact on start and restart
- [ ] Tests with the test double; guide updated to drop the "not yet" note

Done when a session template activating the test double runs it before every launch and a failing
facet leaves no new runtime.

## Closeout

- [ ] ADR for the feature kind, the single-kind-with-facets decision and the private env boundary
- [ ] Follow-ons filed: env and artifact emission; typed upstream evidence; private files once the
      files block lands; federated-token Azure login; moving harness retirement to its own operation
- [ ] `locked.md`

## Open questions

Carried in the FRD's "Assumptions awaiting the operator". None blocks PR 1 or the refactors in PR 2.
