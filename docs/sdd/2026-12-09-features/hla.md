# Features architecture

Responds to [`frd.md`](frd.md). Code citations are to the tree at `d2343d398`, paths under
`cli/agentworks/`. Detail lives in [`emission-lld.md`](emission-lld.md),
[`files-lld.md`](files-lld.md), [`session-facet-lld.md`](session-facet-lld.md) and
[`azure-lld.md`](azure-lld.md).

## Shape in one page

A `feature` is the fifth capability kind. One feature class offers up to four facets, each a pair of
a config model and an operation, the shape harness integrations already have. Owners activate
features through a `features` map on their templates. Core runs activated feature facets in the
owning operation, after it has prepared env and captured artifacts and before harness integrations.
A facet may hand env and hints back to its scope.

```mermaid
flowchart LR
  subgraph owner["One owning operation (vm, admin, agent, workspace)"]
    core["Core: env, artifact capture"] --> feat["Features, in declaration order"]
    feat -- "emitted env, hints" --> harness["Harness integrations"]
  end
  subgraph launch["Session create, start, restart"]
    sessionEnv["Session env, artifact capture"] --> sessionFeatures["Feature session facets"]
    sessionFeatures -- "emitted env, hints" --> start["Harness start"]
  end
```

## The kind and its contract

`capabilities/feature/` holds the kind, as `capabilities/harness_integration/` does for its own:
`base.py` (the `Feature` contract), `kinds.py` (the `KIND_REGISTRY` entry and the descriptor),
`setup.py` (invocation types) and a README that is the author contract.

`Feature(Capability)` declares:

- `vm_init`, `user_init`, `workspace_init`, `session_init`: one operation per facet, each taking its
  typed invocation and returning a `FeatureEmission` (empty by default). The base methods refuse.
  **Overriding the method is the one signal that a facet is implemented**, as it is for harness
  setup (`capabilities/harness_integration/base.py:268`); activating a facet whose method is not
  overridden fails before any mutation (R1).
- `vm_retire`, `user_retire`: called when an owner drops an activation that previously applied.
  Registration refuses a feature that overrides `vm_init` or `user_init` without overriding the
  matching retire, so "this facet leaves nothing behind" is a decision an author writes down, not a
  default they inherit. There is no workspace or session retire: workspace setup runs only at
  creation (`workspaces/realize.py:147` is the sole caller), and a session facet owns nothing
  lasting.
- `config_for(facet)`: the facet's config model, defaulting to `FeatureFacetConfig`. Every offered
  model extends it, and conformance enforces that, so the private `env` slot cannot silently
  disappear behind a model that does not carry it. Conformance also refuses a `config_for` that
  returns no model for a facet, which the generic check for faceted kinds would let through to a
  model without the slot. Offering config says nothing about support (ADR 0023); support is the
  method override.

The descriptor mirrors the harness one (`capabilities/harness_integration/kinds.py:116`): a
map-keyed `ConfigContract` with `layered_merge=True`, and `manifest_sections` with
`cardinality="mapping"` and `naming_field="features"` for vm-template (`vm`), admin-template and
agent-template (`user`) and workspace-template (`workspace`). The session host and `session_init`
arrive together in the session change, so nothing on `main` describes a facet no host can activate.
`capability_descriptors()` gains the fifth record. What the framework derives from descriptors
follows without feature-specific code: plugin seating, manifest projection and schema emission, and
`agw resource explain feature/<name>`.

`feature/<name>` and `harness-integration/<name>` are different resources, so a plugin may publish
both under one name.

## Activation

Every template host gains `features: dict[NonEmptyStr, CapabilityConfig | None] | None`, the type
`harness_integrations` already has.

The merge, validation and reference code in `capabilities/harness_integration/activations.py` moves
to `capabilities/activations.py`. `activation_references` and `validate_activations` already take
the field name and gain the kind. `merge_activation_layer` changes shape: today it merges the host
model with one hard-coded field held out (`activations.py:35-42`); it takes the set of activation
fields and merges each against its own kind in one call. `merge_resolved_template_layer`
(`template_layers.py:15`) and the admin merge (`vms/admin_templates.py:166`) call it once for both
maps. Each host's `dependencies` and `validate_config`, the stored-overlay validation
(`instance_specs.py`) and live publish (`resources/live_publish.py`) project both maps.

## Environment a facet runs with

### Inherited scope env

A facet receives the env its scope has, built as harness setup builds it (`SetupInputs.environment`,
`harness_setup/inputs.py:94`): authored winners for the scope's layers, plus env emitted by features
already applied to those layers, with the reserved `AGENTWORKS_*` names stripped and core's identity
values added.

| Facet     | Layers, outer to inner       |
| --------- | ---------------------------- |
| vm        | VM                           |
| user      | VM, then that admin or agent |
| workspace | VM, workspace                |
| session   | The session's composed env   |

### Private env

`FeatureFacetConfig` declares `env: EnvTable`, the type every scope's `env` block has
(`env/entry.py:136`). Putting it on the config model means the existing derived views do the work,
which both reviews confirmed by running them: layers merge it by key with whole-entry replacement;
its secret arms come out of reference extraction at `('env', <NAME>, 'secret')`, so they are
ordinary config references that join the operation's single eager resolution only when that facet
runs; and the emitted schema documents it.

At invocation core renders the activation's `env` and hands it to the facet **beside** the scope
env, not merged into it:

- `invocation.environment`: the scope env. `request_environment(local)` forwards it, as the harness
  method does.
- `invocation.private_environment`: the activation's rendered `env`. Nothing forwards it by default.
  A feature that wants a private value in a remote process passes it explicitly:
  `request_environment({"TOKEN": invocation.private_environment["TOKEN"]})`.

Keeping them apart makes the safe path the default one. Merged, every probe a feature ran (for
example `command -v az` in the user's login shell, which runs that user's rc files) would carry the
private secret unless the author remembered to strip it.

What R4 promises, and how:

- **Not part of the scope.** Private env exists only in the invocation object of its own activation.
  Scope env is composed from scope tables and emission, never from activation config.
- **Secret values are not persisted.** The applied record stores the activation's config without its
  private `env` and `files`. Nothing else stores resolved values.
- **Secret values are not logged.** Env travels inside each request (ADR 0026) and the operation log
  records env names only (`execution/oplog.py:296`). Every value the operation resolved is in the
  log's redaction set, fixed when the log is built (`harness_setup/lifecycle.py:238`), so guest
  output that echoes a private secret is redacted. Literal private values are not added to the
  redactor: substring-redacting `json` or a tenant ID would shred diagnostics.
- **Literals are configuration.** A literal private value is stored and shown with the owner's
  declaration like any other config.

Limits, stated in the guide (R11): a process running as the same Linux user can read the environment
of a facet's process while it runs, and a tool may write down what it is given.

Private env literals get the placeholder validation scope env gets before the secret boundary
(`harness_setup/lifecycle.py:140`). A name beginning `AGENTWORKS_` is accepted and has no effect, as
in a scope's env table, which accepts such a name and discards it (`env/merge.py`,
`owner_setup/scope_env.py`): the entry is never delivered.

### Config secrets

A feature's config may also declare typed secret fields with the `SecretRef` marker. They resolve
and are delivered as harness config secrets are (`harness_setup/dispatch.py:305`): the invocation's
`secrets` holds only that activation's own, by secret name, the secrets its `env` block names among
them: both come from one reference extraction over the config model. This is the right carrier when
the feature's code, not a tool's environment, consumes the secret, and it is what `feature/azure`
uses. Private env is for tools that read their inputs from the environment.

### Private files

`FeatureFacetConfig` gains `files` beside `env`: a table keyed by file name, whose entries are the
`text` and `secret` forms a scope's `files` block has. For the length of the facet's operation each
is on the VM, readable only by the user the facet runs as, and `invocation.private_files` maps its
name to its path. They are removed when the operation ends, however it ends.

## Two lifetimes

What a feature is given is either for its own run or for its scope as well. This is the one question
an author answers for each input, and each answer has one mechanism:

| Who needs it                                                | Declared in                    | Lives for          |
| ----------------------------------------------------------- | ------------------------------ | ------------------ |
| Only the facet's operation                                  | The activation's `env`/`files` | That run           |
| Everything at the scope, known to the operator              | The scope's own `env`/`files`  | The scope          |
| Workloads, for what the feature sets up or was itself given | Once, in the activation        | While it is active |

In the third row the feature **hands on** what workloads need, always as a reference and never as a
secret's value:

- **Files, before the facet runs.** `Feature.scope_files()` derives file entries from the
  activation's config. Core joins them to the owner's declared files, so the files step places,
  records, rotates and removes them like any other (R13). Only the vm and user facets may, since
  nothing runs a workspace's features again.
- **Env, after the facet succeeds.** The emission below. An entry is a literal, or the name of a
  secret that the activation's config names outside its private inputs.

The two differ in timing because their uses do. A file must exist when the facet runs, since the
tool it configures records the path; env matters only to later processes, and is best advertised
once the facet has succeeded. Detail is in [`files-lld.md`](files-lld.md) and
[`emission-lld.md`](emission-lld.md).

A per-entry operator setting ("keep this one for the scope") was rejected: whether a tool rereads a
file is a fact about the tool, which the feature's author knows, and an operator who wants an entry
at the scope regardless can already declare it there, where the facet inherits it.

### Declarative env

The declarative env design (`docs/sdd/2026-12-20-declarative-env/`, not yet on `main`) makes every
scope compose from what it last applied, held as references. Emission already behaves that way: the
feature record is written when the owner is applied, holds literals and secret names, and is read at
each launch. Nothing here depends on that design landing first. Whichever lands second joins the two
at the composition sites, keeping an emitted entry one step below an authored one of its scope.

## Emission

A facet returns a `FeatureEmission`: env entries and hints for its own scope (R8). Detail and the
precedence rules are in [`emission-lld.md`](emission-lld.md); the load-bearing decisions:

- **Emission is stored, and holds no secret's value.** It is in the feature's applied record,
  because a session launched next week must still receive it. An env entry is a literal or names one
  of the secrets the activation's config names outside its private inputs; a literal equal to one of
  the activation's own secrets is refused. Beyond that, carrying no credential in a literal is the
  author's contract.
- **Emission never counts as a declaration.** Declaration hashes and placeholder validation describe
  what the operator wrote, so they read authored env only, and emitting never makes an owner look
  stale. Secret collection is the one place that reads both, since an emitted secret name must be
  resolved with the command's other secrets.
- **Hints join the owner's captured artifact inputs** before harness setup routes them, with the
  feature recorded as the producer the artifact model already has a field for
  (`artifacts/model.py:109`). Harness integrations treat them as they treat declared hints.
- **Authored wins.** An operator-authored env entry or artifact of the same name at the same scope
  replaces an emitted one. `agw env show` and artifact inspection show which won.

## Invocations

`capabilities/feature/setup.py` defines one invocation per facet. They share a base,
`capabilities/facet_invocation.py`, holding exactly what both kinds carry with the same types: `vm`,
`access`, `files`, `environment`, `secrets`, `redactor`, `report_incomplete` and
`request_environment`. The harness `SetupInvocation`
(`capabilities/harness_integration/setup.py:21`) derives from it and keeps its own claim and
artifact fields. Feature invocations add `private_environment`, and the owner identity the harness
ones add: nothing for vm; `username` and `home` for user; `workspace_name`, `root` and `linux_group`
for workspace. A retire invocation carries `prior_config`, the validated config last applied, and
has no private env or secrets: a retirement that must authenticate cannot, and the README says so.
An init invocation carries `prior_config` too: the config the owner's record holds, or nothing when
there is no record or it no longer validates. `feature/azure` needs it to sign a replaced identity
out. The record keeps the config that last completed until a new attempt completes (a record that
has never completed holds its first attempt's), so after config A succeeds and config B fails, the
next init and a retirement both still receive A. The author contract makes that true to the VM: an
init that fails undoes what that attempt added.

## Setup engine

`feature_setup/` holds `model.py`, `state.py`, `inputs.py`, `dispatch.py` and `inspection.py`.

- **State.** A new closed key, `AppliedStateKey.FEATURE_SETUP`, with records keyed by
  `(component, feature)` holding: completion; pending retirement; current incomplete reasons; the
  config that last completed, without its private `env` and `files`; and the env and hints the facet
  last emitted (payload versions 2 and 3; version 4 lets an env entry name a secret). No destination
  identity and no declaration hash: their readers in the harness engine are artifact cleanup and
  staleness (`harness_setup/dispatch.py:268`, `readiness.py:69`), and features have neither. A
  separate key, not a discriminator on harness records, because five of the harness record's twelve
  fields are artifact evidence and a feature sharing a name with an integration must not collide.
- **Inputs.** Built before the command's secret boundary, like `SetupInputs`: effective activations,
  the scope's env target and the reference footprint. With neither activations nor prior records for
  a component, nothing is prepared and no secret is resolved.
- **Dispatch.** `run_feature_setup` binds and validates every activation before the first mutation;
  runs desired features in declaration order, each seeing env emitted by the ones before it; then
  retires prior vm and user features no longer desired, in their prior order. A stored prior config
  is persisted state: it is validated against the facet model before a retire reads it, and a record
  that no longer validates stays pending with a reason. A feature whose plugin is disabled at
  retirement stays pending with a warning, as an integration does
  (`harness_setup/dispatch.py:220-230`). A retirement that cannot run (plugin disabled, stored
  config no longer valid, or a feature that no longer has a retire operation for the facet) stays
  pending and warns; it does not fail the command. The last case is a later version of the feature
  that dropped the facet: what an earlier version set up is still there, so its record is never
  removed on the ground that the code to undo it is gone. A retire operation that runs and raises is
  a collected failure like a failed init: it fails the command (R7) and stays pending.

This loop is a deliberate, smaller copy of the harness loop's rules, not a shared skeleton:
bind-before-mutate, a provisional record per entry, retire in prior order, and buffered records on a
fresh owner until its row commits. `run_setup` (`harness_setup/dispatch.py:97-463`) interleaves
artifact routing with those rules at every phase, and pulling them apart is a harness refactor this
effort does not fold in. What is shared outright:

- `owner_setup/outcomes.py` (moved whole from `harness_setup/outcomes.py`): `SetupFailure`, its
  reporting, `Redactor`, and `RECOVERABLE_SETUP_ERRORS`, the error types that fail one entry and not
  the operation. Both engines catch that tuple, so the list cannot drift. The same types raised by
  core's own work inside an entry (persisting state, reporting a warning) must abort; the harness
  engine wraps those, and the feature engine shares that wrapper if it has such callbacks.
  `SetupFailure` names its entry, not its "integration", and gains the entry's kind when the feature
  kind lands, since a feature and an integration may share a name; the rendered failure names both.
- One failure test suite parameterized over both engines.

### One composition point per owner

`harness_setup/lifecycle.py` is what the owning commands call (seven `prepare_*` and four `apply_*`
call sites, plus five `require_prepared_setup`). It moves to `owner_setup/lifecycle.py` and becomes
the one place that composes both engines: `prepare_*` returns the owner's plan (feature inputs and
harness inputs), `apply_*` runs features (each engine requires the owner's lock itself), folds their
emission into the harness inputs, then runs harness integrations. `_needed` and
`require_prepared_setup` read feature records too. Callers keep one prepare and one apply call, and
the R5 order is a property of one function. `owner_setup/` thus holds the lowest shared pieces and
the top-level composition; its README says which module is which.

A failed feature does not stop harness setup for the same owner: facets are independent and the
failure is collected. On failure a feature's previously recorded emission stays in effect, since the
effect it describes is usually still there, and the record shows incomplete;
[`emission-lld.md`](emission-lld.md) lists the exceptions.

## Session facet

A session's activated features run at create, start and restart, after the session env is composed
and its declared artifacts are captured, and before artifact routing and the harness `start`, as the
session's user. Failure refuses the launch and, on start and restart, leaves the running session
untouched. The facet keeps no applied record and has no retirement, which holds because its contract
forbids lasting effects that need cleanup. Its emission lasts for that launch.
[`session-facet-lld.md`](session-facet-lld.md) covers ordering, concurrency and what "session env"
contains at that point.

## Coupling between one feature's facets

One class holds all the operations, so facets share code, constants and conventions; that is what
the single-kind model buys (R6). A downstream facet that needs an upstream one probes for its effect
on the VM, as integrations probe for their commands. A probe cannot tell "not activated" from
"failed", so the gap message names both repairs. A typed read of the same feature's upstream applied
record (the analogue of `check_setup`) is not built: no feature needs it yet, and deciding staleness
drags in template re-resolution (`harness_setup/readiness.py:106`). `feature/azure` is such a pair:
its VM facet installs `az`, and its user facet looks for it.

## Two retirement shapes, one rule

Harness integrations retire through their init method with `retiring` set; features have retire
operations. The rule, recorded in the ADR: an integration's setup is convergent reconciliation of
native state toward a declaration, for which "the declaration is now empty" is the same code path; a
feature's setup is an imperative effect (sign in), whose undo (sign out) is a different action and
gets its own name. The roughly fifty `retiring` branches across the shipped integrations suggest
some of their work is imperative too; reshaping that contract is reported as a follow-on.

## `feature/azure`

Published by the existing opt-in `azure` plugin, implementing the user and VM facets. The user facet
signs in. Typed config gives the tenant and client IDs as plain values and names one credential as a
secret reference: a client certificate or a client secret. An optional subscription sets the
default. A certificate is a file the feature keeps at the user's scope, because `az` stores its path
and rereads it for every token, and the feature emits the env by which other Azure tools find the
same identity. A client secret goes to `az` on standard input, never on a command line or in a
remote environment, and is not handed on. Apply signs in, verifies the recorded identity, and emits
a hint describing the login. Retire signs the recorded client out. Every request whose output could
contain credential material runs with stream logging off. The VM facet provides the CLI itself: it
installs `az` when the VM has none, updates an install of its own at every VM reinit, and only
checks the version of any other. See [`azure-lld.md`](azure-lld.md).

## Inspection and collateral

- `agw vm describe`, `agw agent describe` and `agw workspace describe` show a feature setup summary
  beside `harness-native-setup`. A new closed applied-state key obliges two more changes: doctor
  branches per key (`doctor_state.py:455-480`), and VM backup's fall-through would mishandle an
  unknown slice (`vms/backup.py:193-199`).
- One guide source, `docs/guides/features.md`, with a shipped topic that includes its sections, the
  pattern `capabilities/harness_integration/guide-content/harness-integrations.md` follows.
  `docs/guides/harness-facets.md` and `capabilities/harness_integration/README.md:854` stop calling
  features future work. `docs/guides/azure.md` gains the feature, including its effect on the `azdo`
  credential provider's `az-cli` mode, which reads the same login.
- Places that enumerate four capability kinds or the azure plugin's contents:
  `capabilities/descriptor.py` docstrings, `capabilities/README.md`, `plugins/README.md`,
  `plugins/base.py:68`, `README.md:297`, `docs/guides/resources.md:743`, `sample-config.toml:114`,
  `plugins/azure/__init__.py`.
- An ADR lands with the kind: one kind with facets, the private-input boundary, emission, and the
  retirement rule above.
- No new CLI commands or flags, so completions do not change.

## Testing

- A test double feature (test-only registration) drives each facet through the real owning
  operations: order relative to core and harness setup, inherited env per facet, private env
  reaching only its own invocation and no request by default, no private secret in applied state or
  logs, emission reaching later features, harness integrations and sessions, reinit convergence,
  retirement, the init-without-retire registration refusal, failure collection, and launch refusal.
- One test that an `EnvTable` on a config model merges, extracts references and emits schema.
- `feature/azure` against a stand-in `az` on the transport test double.
- Live validation by the repository's tester on an authorized Azure tenant if a test bed is
  available; otherwise the gap is reported.

## Risks

- **Env composition sites.** About fifteen places read a live template's env. Emission must reach
  the ones that compose for execution and display and none that hash declarations. The emission
  change lands alone, with a test that emitting does not make any owner stale.
- **Session path.** The most delicate code this touches. The session facet lands as its own change.
- **Moves.** Relocating `outcomes.py` and `lifecycle.py` touches many imports. It is mechanical and
  lands as a refactor-only change with no behavior difference.
