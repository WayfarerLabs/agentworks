# Features plan

Executes [`hla.md`](hla.md) and its low-level designs against [`frd.md`](frd.md).

## Vehicle

A PR stack in this repository, each PR a working increment, marked ready from the bottom up once its
private review and CI are clean:

1. **SDD**: these artifacts.
2. **Refactor**: the moves and generalizations both kinds need. No behavior change.
3. **Feature kind with `feature/azure`**: the kind, setup facets (vm, user, workspace), private env,
   the setup engine, inspection, the Azure user facet, the guide and the ADR. The kind and its first
   implementation land together so `main` never carries a kind nothing implements.
4. **Env emission.**
5. **Hint emission**, with the Azure hint.
6. **Session facet.**
7. **Forwarded interactive Azure login**: assessed, then parked by the operator (issue #1087).
8. **Files a feature keeps at its scope, with the Azure client certificate** that needs them.
9. **Private files.**
10. **Emitted env that names a secret.**
11. **The Azure CLI's install**, in the Azure feature's VM facet, by the operator's ruling of
    2026-12-25.
12. **`require_subscriptions`** in the Azure feature's user facet, by the operator's ruling of
    2026-12-27.

Each PR's docs describe exactly what that PR makes true.

Gates for every code PR, from `cli/`: `uv run ruff check`, `uv run ruff format --check`,
`uv run mypy`, `uv run pytest tests/ -m 'not integration'`; from the root:
`./scripts/lint-files.sh`. Each PR gets the private quality loop (project review, complexity pass,
and a generic correctness pass for code) before its first handoff.

## PR 1: SDD

- [x] FRD drafted from the operator direction; rulings recorded; assumptions listed
- [x] HLA, low-level designs and prior-art research written
- [x] Independent design review and complexity pass run on the artifacts; material findings resolved
- [x] Draft PR opened (#1031)

Done when the draft PR is open and each material review finding has a disposition recorded in the
PR's description or comments.

## PR 2: Refactor

Each a separate commit, existing suite green, no behavior change:

- [x] Move activation merge, validation and reference projection to `capabilities/activations.py`;
      parameterize kind and field; `merge_activation_layer` takes the set of activation fields
- [x] Extract `capabilities/facet_invocation.py` (the fields and `request_environment` both kinds
      share); `SetupInvocation` derives from it
- [x] Move `harness_setup/outcomes.py` to `owner_setup/outcomes.py`; `SetupFailure` names its entry;
      add the shared recoverable-or-fatal classification and use it in `run_setup`
- [x] Move `harness_setup/lifecycle.py` to `owner_setup/lifecycle.py`; `owner_setup/README.md`
- [x] Draft PR opened (#1032), review dispositions recorded in its description

Done when the tree has no behavior difference, the suite and linters pass, and nothing under
`harness_integration/` or `harness_setup/` is named for one kind while serving two.

## PR 3: Feature kind with `feature/azure`

- [x] `capabilities/feature/`: `Feature`, `FeatureFacetConfig`, `FeatureEmission`, invocations,
      `KIND_REGISTRY` entry, descriptor (vm, user and workspace hosts), fifth record in
      `capability_descriptors()`
- [x] Core refuses a non-empty emission until the change that consumes it lands; the record's
      emission fields arrive with PR 4
- [x] The operation's redaction set holds every resolved value whenever features are prepared
- [x] Conformance: offered models extend `FeatureFacetConfig`; an overridden `vm_init` or
      `user_init` requires its retire
- [x] `features` map on vm, admin, agent and workspace templates and their resolved forms: merge,
      `dependencies`, `validate_config`, stored overlays, live publish
- [x] `feature_setup/`: model, state (`AppliedStateKey.FEATURE_SETUP`), inputs, dispatch with
      retirement, inspection
- [x] Private env rendered per activation and delivered as `private_environment`; config secrets
      delivered as `secrets`
- [x] `owner_setup/lifecycle.py` prepares one plan per owner and applies features, then harness
      integrations; `_needed` and `require_prepared_setup` read feature records
- [x] Owning `describe` commands, doctor and VM backup handle the feature setup slice
- [x] `SetupFailure` carries its entry's kind and the rendered failure names it; the feature engine
      shares the harness engine's infrastructure-failure wrapper if it has core callbacks inside an
      entry; `setup_completion_suffix` reads feature records too
- [x] Test double feature and tests per the HLA, including the failure suite run against both
      engines
- [x] `plugins/azure/feature.py` per the LLD (without the hint), with its tests
- [x] Collateral: `capabilities/feature/README.md`, `docs/guides/features.md` and its shipped topic,
      `docs/guides/azure.md`, the kind and plugin enumerations the HLA lists, sample config
- [x] ADR: the feature kind, one kind with facets, the private-input boundary, the retirement rule
- [x] Draft PR opened (#1033), review dispositions recorded in its description
- [x] Live validation of the Azure sign-in on an authorized test bed, or the gap reported: run on
      #1112 and #1129, with the gaps in [`locked.md`](locked.md)

Done when an agent template activating `azure` signs that agent's `az` in during agent create and
reinit and signs it out when the activation is removed; the test double proves each setup facet's
order, env and isolation; and `agw resource explain feature/azure` renders.

## PR 4: Env emission

- [x] Validate and store emitted env in the feature record
- [x] `compose_env` takes emitted layers; `env/scopes.py` reads an owner's; the compose sites the
      LLD lists pass them; every `SecretTarget` stays authored-only
- [x] Emission threaded through one owning operation: later features, the admin item, then harness
      integrations
- [x] `agw env show` names the emitting feature
- [x] Tests per the LLD, including that emitting leaves harness evidence current
- [x] Guide updated
- [x] Draft PR opened (#1034), review dispositions recorded in its description

Done when env emitted by the test double at each setup facet reaches a later feature, a harness
integration, a later session, exec and `agw env show`, and no owner reads as stale because of it.

## PR 5: Hint emission

- [x] Emitted hints stored, joined to the owner's capture with the feature as producer; `apply_*`
      returns the capture it used and the buffered create paths persist it
- [x] `_needed` covers feature-only owners; declared-over-emitted replacement; inspection labels
      entries by producer
- [x] `feature/azure` emits its hint
- [x] Tests per the LLD; guide updated
- [x] Draft PR opened (#1035), review dispositions recorded in its description

Done when the Azure hint reaches an agent's sessions through any harness integration active on that
agent, and disappears when the activation is retired.

## PR 6: Session facet

- [x] `features` on session templates: field, merge in the session walk, references, validation; the
      session host joins the descriptor with `session_init`
- [x] Session nodes hold bound feature instances; their secret references join session resolution;
      plugin gate and unimplemented-facet refusal at node build
- [x] Session invocation and its run on create, start and restart, with emission applied
- [x] Failure refuses the launch and leaves a running session intact
- [x] Tests per the LLD; guide updated
- [x] Draft PR opened (#1036), review dispositions recorded in its description

Done when a session template activating the test double runs it before every launch, its emission
reaches that launch, and a failing facet leaves no new runtime.

## PR 7: Forwarded interactive Azure login

- [x] Feasibility assessed and reported to the operator, who parked it as a follow-on (issue #1087).
      Its design PR, #1037, is closed.

## PR 8: Scope files and the Azure client certificate

Designs: [`files-lld.md`](files-lld.md), [`azure-lld.md`](azure-lld.md).

- [x] `Feature.scope_files()` for the vm and user facets, checked where an activation is bound;
      refused for a workspace and a session
- [x] A failed attempt with a changed config drops the previous emission of a feature that keeps
      files
- [x] One effective files table per component, read by the files plan, describe and the pending
      warnings, with the feature as an entry's declaring layer
- [x] `feature/azure`: `client-certificate` and `client-secret` methods; the certificate file; the
      emitted env; the hint
- [x] Tests per the designs
- [x] Describe lists each declared file's declaring layer
- [x] Guide, feature README, ADR 0029, amendments to ADR 0028 and 0013, and sample config
- [x] Draft PR opened (#1093), review dispositions recorded in its description

Done when an agent template activating `azure` with a certificate has the file in place before
sign-in, sessions receive the three variables, nothing reads as pending afterwards, and dropping the
activation removes the file and signs the client out.

## PR 9: Private files

- [x] `files` on `FeatureFacetConfig`; excluded from the record as `env` is
- [x] Placement and removal around each facet's operation, session facets included, and on agent
      delete; `invocation.private_files`
- [x] Tests per the design; guide, README and the ADR 0028 amendment
- [x] Draft PR opened (#1094), review dispositions recorded in its description

Done when a private file is readable by its facet at every facet level and gone afterwards on
success, failure and interruption.

## PR 10: Emitted env that names a secret

- [x] `FeatureEmission.env` accepts the secret arm; acceptance, record version, composition
- [x] Secret collection reads emitted names at every composition site; a record that changed in
      between is a conflict, found before a setup command changes the VM; a retired secret never
      blocks its owner's reinit, the admin's part of `vm reinit` included
- [x] `agw env show` redacts and attributes it
- [x] Tests per the design; guide and README
- [x] Draft PR opened (#1099), review dispositions recorded in its description

Done when a secret the test double emits by name reaches a later session, exec and setup with its
current value, a rotation needs no reinit, and no record or output holds the value.

## PR 11: The Azure CLI's install

Design: [`azure-lld.md`](azure-lld.md), "The VM facet".

- [x] `vm_init` installs, updates or checks `az`; `vm_retire` leaves it
- [x] The user facet's hint for a missing `az` names the VM facet
- [x] Tests per the design; guides, the plugin's topic and sample config
- [x] Draft PR opened (#1112), review dispositions recorded in its description

Done when a VM whose template activates `azure` has an `az` after create, an install of the
feature's own is current after every reinit, and an `az` something else installed is checked but
never changed.

## PR 12: Requiring a subscription

Design: [`azure-lld.md`](azure-lld.md), "Config" and "Apply".

- [x] `require_subscriptions` omits `--allow-no-subscriptions`; the default keeps it
- [x] Tests for both settings; the guide

Done when a service principal that can see no subscription signs in by default and fails setup when
the flag is set, leaving no new client signed in; a client the record already names stays signed in
and is reported.

## Closeout

- [x] Follow-ons filed: typed upstream evidence (#1134); managed identity and federated-token Azure
      login (#1098); other emitted artifact types (#1135); harness retirement as its own operation
      (#1097)
- [x] The `next-steps` saga conflict reported to the operator for the saga lead
- [x] [`locked.md`](locked.md)

## Open questions

None. The operator accepted the requirements and their assumptions on 2026-12-25.
