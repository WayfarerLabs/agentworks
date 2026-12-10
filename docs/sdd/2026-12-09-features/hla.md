# Features architecture

Responds to [`frd.md`](frd.md). Citations are to the tree at `d2343d398`.

## Shape in one page

A `feature` is the fifth capability kind. One feature class offers up to four facets, each a pair of
a config model and an operation, exactly the shape harness integrations already have. Owners
activate features through a `features` map on their templates. Core runs activated feature facets in
the owning operation, after it has prepared env and captured artifacts and before harness
integrations.

```mermaid
flowchart LR
  subgraph owner["One owning operation (vm, admin, agent, workspace)"]
    core["Core: env, artifact capture"] --> feat["Features, in declaration order"]
    feat --> harness["Harness integrations"]
  end
  subgraph launch["Session create, start, restart"]
    sessionEnv["Session env"] --> sessionFeatures["Feature session facets"] --> start["Harness start"]
  end
```

What is new is small: the kind, its facet invocations, a private `env` slot on every activation, and
a setup engine far simpler than the harness one because features have no artifacts to route. What is
shared is made shared, not copied: activation merging, validation and reference projection; the
owning-lifecycle composition; failure collection, redaction, destination identity and locking.

## The kind and its contract

`cli/agentworks/capabilities/feature/` holds the kind, as `capabilities/harness_integration/` does
for its own: `base.py` (the `Feature` contract), `kinds.py` (the `KIND_REGISTRY` entry and the
descriptor), `setup.py` (invocation types) and a README that is the author contract.

`Feature(Capability)` declares:

- `config_for(facet)`: the facet's config model, or `None` for a facet the feature does not
  implement. Every offered model extends `FeatureFacetConfig`, the kind's `ConfigContract.base`,
  which carries the private `env` field described below. A feature with nothing to configure at a
  facet it implements offers `FeatureFacetConfig` itself.
- `vm_init`, `user_init`, `workspace_init`, `session_init`: one operation per facet, each taking its
  typed invocation. The base methods refuse, so activating an unimplemented facet fails before any
  mutation (R1), by the mechanism `HarnessIntegration.require_setup_implementation` uses today
  (`capabilities/harness_integration/base.py:273`).
- `vm_retire`, `user_retire`, `workspace_retire`: called when an owner drops an activation that
  previously applied. See "Retirement is its own operation" for why this differs from the harness
  contract.

The descriptor mirrors the harness one (`capabilities/harness_integration/kinds.py:116`):
`config_facets=FACETS`, a map-keyed `ConfigContract` with `layered_merge=True`, and five
`manifest_sections`, all with `cardinality="mapping"` and `naming_field="features"`: vm-template
(`vm`), admin-template and agent-template (`user`), workspace-template (`workspace`),
session-template (`session`). `capability_descriptors()` gains the fifth record. Everything the
framework derives from descriptors then follows without feature-specific code: plugin seating,
manifest projection and schema emission, `agw resource explain feature/<name>` with all four facet
answers, and the per-host field reference.

`feature/<name>` and `harness-integration/<name>` are different resources, so a plugin may publish
both under one name.

## Activation

Every template host gains `features: dict[NonEmptyStr, CapabilityConfig | None] | None`, the type
`harness_integrations` already has. Session templates gain it too: unlike the session's single
`harness_integration` selector, a session activates any number of features.

The merge, validation and reference code in `capabilities/harness_integration/activations.py` is
already generic except for two literals, the kind and the field name. It moves to
`capabilities/activations.py` and takes both as parameters; the harness call sites pass theirs.
`merge_resolved_template_layer` (`template_layers.py:15`) and the admin merge
(`vms/admin_templates.py:166`) then merge two activation maps instead of one, and each host's
`dependencies` and `validate_config` project both. The stored instance-overlay and live-publish
validation sites (`instance_specs.py`, `resources/live_publish.py`) follow the same
parameterization.

Session templates merge in their own walk (`sessions/templates.py:395`); the `features` map joins it
through the same shared merge function, so a session's map obeys the rules the other hosts obey.

## Environment

### Inherited scope env

A facet receives the env its scope has, built by the function harness setup already uses
(`SetupInputs.environment`, `harness_setup/inputs.py:94`): authored winners for the scope's layers
with the reserved `AGENTWORKS_*` names stripped, then core's identity values.

| Facet     | Layers, outer to inner               |
| --------- | ------------------------------------ |
| vm        | VM                                   |
| user      | VM, then that admin or agent         |
| workspace | VM, workspace                        |
| session   | The session's complete effective env |

### Private env

`FeatureFacetConfig` declares `env: EnvTable`, the type every scope's `env` block has
(`env/entry.py:136`). Declaring it on the config model, rather than inventing a second mechanism,
means the existing derived views do the work:

- Template layers merge it by key with whole-entry replacement, as scope env merges.
- Its `SecretRef` arms become ordinary config references, so the activation's secrets join the
  operation's single eager resolution only when that facet will run, are previewed in preflight, and
  are attributed to the declaring template in errors.
- `agw resource explain` documents it wherever a feature facet is documented.

At invocation, core renders the activation's `env` (literals interpolated with the owner's context
values, secrets filled from the resolver) and lays it over the inherited env. A private name wins
over an inherited one for this facet; `AGENTWORKS_*` stays core's. The result is the invocation's
`environment`. It exists only in that invocation object and in the requests the feature builds from
it: env travels inside each request (ADR 0026), is never written to the VM, and is never part of the
scope's own env, so sessions, harness integrations, other features, and this feature's other facets
never receive it (R4).

Two places could leak it and are closed deliberately:

- **Applied state.** The harness declaration record stores activation config verbatim
  (`harness_setup/inputs.py:113`). The feature record stores config without `env`, and represents
  `env` as scope env is represented: secret names, and SHA-256 of literal values.
- **Diagnostics.** Every rendered private value joins the invocation's redactor, so feature errors
  and warnings that quote guest output cannot echo it, and the operation log already records env
  names only.

What private env cannot do is constrain the tool it is handed to. The facet's own processes see it,
and a tool may write it down. The documentation says so, with the Azure CLI as the worked example
(R10).

### Files, later

The accepted files-config requirements (branch `docs/files-config`, not yet on `main`) add a `files`
block as a peer of `env` on vm, workspace, admin and agent declarations. When that lands,
`FeatureFacetConfig` gains a `files` field of the same entry type, applied for the facet's execution
and removed after it. Nothing here depends on it, and the reserved name is refused today by the
kind's `forbidden_fields` so no feature can claim it first.

## Invocations

`capabilities/feature/setup.py` defines one invocation per facet. They share a base with the fields
any facet operation needs, which is also what `SetupInvocation`
(`capabilities/harness_integration/setup.py:21`) carries before its artifact and claim fields:

- `vm`, `access` (requests run as the identity being set up), `files`
- `environment` and `request_environment(local)` (same contract as the harness method)
- `redactor`, `report_incomplete`
- `state`: the feature's own metadata from its last applied record, or empty
- `checkpoint(state)`: persist replacement metadata after an ownership change

That base is extracted to `capabilities/facet_invocation.py` and `SetupInvocation` derives from it,
so the two kinds cannot drift on what "run as the owner with the scope's env" means. The facet
subclasses add what the harness ones add: nothing for vm; `username` and `home` for user;
`workspace_name`, `root` and `linux_group` for workspace; and for session, the session, workspace
and user identity plus the launch intent.

Feature metadata is a small JSON object the feature owns (for Azure: the tenant and client it signed
in), never secrets and never file contents. It replaces the harness `NativeClaim` vocabulary, which
exists to describe native registrations and artifact files that features do not have.

## Setup engine

`cli/agentworks/feature_setup/` holds `model.py`, `state.py`, `inputs.py` and `dispatch.py`.

- **State.** A new closed key, `AppliedStateKey.FEATURE_SETUP`, with records keyed by
  `(component, feature)`: destination identity, declaration, completion, pending retirement, current
  incomplete reasons, and the feature's metadata. A separate key rather than a discriminator on the
  harness records, because the harness record is mostly artifact evidence and a feature sharing a
  name with an integration must not collide with it.
- **Inputs.** Built before the command's secret boundary, like `SetupInputs`: the effective
  activations, the scope's env target, and the reference footprint. With neither activations nor
  prior records for a component, nothing is prepared and no secret is resolved.
- **Dispatch.** `run_feature_setup` binds and validates every activation before the first mutation,
  runs desired features in declaration order, then retires prior features no longer desired, in
  their prior order. Each feature gets a provisional record, checkpoints its metadata, and is marked
  complete on return. Recoverable failures (`ConfigError`, `StateError`, `ExternalError`,
  `ConnectivityError`) mark the record incomplete, append to the command's failure collection and
  let the next feature run; persistence failures and cancellation abort. It requires the owner's
  lock already held and acquires nothing. These are the harness rules
  (`harness_setup/dispatch.py:97`) without the artifact pipeline.

Shared with harness setup rather than duplicated: `SetupFailure` and its reporting, `Redactor`,
`destination_id`, and `setup_request`. They move from `harness_setup/` to a neutral home,
`owner_setup/`, because both engines now use them.

### One composition point per owner

Today `harness_setup/lifecycle.py` is what the six owning commands call: `prepare_*` before the
secret boundary and `apply_*` after core provisioning. It moves to `owner_setup/lifecycle.py` and
becomes the single place that composes both engines: `prepare_*` returns the owner's plan (feature
inputs and harness inputs) and `apply_*` runs features, then harness integrations. The callers keep
one prepare and one apply call each, and the R5 order is a property of one function instead of a
convention repeated at twelve call sites.

A failed feature does not stop harness setup for the same owner: facets are independent, and the
failure is already collected. A harness integration that needs a feature's result probes for it, as
integrations probe for their binaries today.

## Session facet

A session's activated features run at create, start and restart, after the session env is resolved
and before the harness integration's `start`, as the session's user. On start and restart that is
before the old runtime is torn down (`sessions/manager/_execute.py:232-284`), so a failure leaves
the running session intact. A failure refuses the launch (R7): unlike setup, there is no later
"independent work" to protect, and launching without what the session asked for is the silent
degradation the facet model exists to prevent.

The session facet keeps no applied-state record. It runs on every launch, so there is nothing for a
record to make convergent, and its private env secrets join the session's existing resolution.

## Coupling between one feature's facets

One class holds all four operations, so facets share code, constants and conventions. That is the
coupling the single-kind model buys (R6). In this version a downstream facet that needs an upstream
one probes for its effect on the VM (the user facet checks that `az` exists), the way harness
integrations probe for their commands. A typed read of the same feature's upstream applied record
(the analogue of `check_setup`) is not built: no feature needs it yet, and it drags in template
re-resolution to decide staleness (`harness_setup/readiness.py:106`). It is the natural next
addition when a feature has a vm facet whose effect is not cheaply probed.

## Retirement is its own operation

Harness integrations retire through their init method: core rebuilds the integration with no config,
`retiring` becomes true, and `user_init` is expected to notice and undo. The name then says
"initialize" while the body signs out, and every init starts with a branch. Features separate them:
`user_init` applies, `user_retire` removes, and the retire invocation carries the recorded metadata
and no config. The base retire does nothing, which is correct for a feature that owns no lasting
effect. Moving harness integrations to the same shape is a contract-version change across four
shipped integrations and is reported as a follow-on, not folded in.

## `feature/azure`

Published by the existing opt-in `azure` plugin (`plugins/azure/`), beside its VM platform, Git
credential provider and Key Vault backend. It implements the user facet only.

- **Config.** `auth.method` selects `service-principal` or `managed-identity`; an optional
  `subscription` sets the default. Identifiers and the secret arrive through the facet's environment
  under the names Azure tooling already uses (`AZURE_TENANT_ID`, `AZURE_CLIENT_ID`,
  `AZURE_CLIENT_SECRET`), typically from the activation's private `env`. A missing name is reported
  before anything runs, naming the variable and the activation.
- **Apply.** Probe for `az`; sign in; set the subscription when asked; verify with a read-only
  account query that the signed-in tenant and identity match; checkpoint tenant and client as
  metadata. Signing in again for the same identity is idempotent.
- **Retire.** Sign the recorded identity out.
- **Boundary.** The secret is never placed on a command line. How it reaches `az`, and exactly what
  `az` leaves on disk for each method, is settled in [`azure-lld.md`](azure-lld.md) from verified
  CLI behavior. The known fact that shapes the documentation: after a service principal secret
  login, `az` keeps that secret in plaintext under the user's `~/.azure` on Linux. Private env keeps
  the secret out of every session's environment and out of Agentworks state; it does not keep it off
  that user's disk. Managed identity involves no secret at all.

## Inspection and collateral

- `agw vm describe`, `agw agent describe`, `agw workspace describe` show a feature setup summary
  beside `harness-native-setup`: per feature, completion, pending retirement and incomplete reasons.
  Doctor checks the stored evidence as it does for harness setup. VM backup carries the new slice.
- A `docs/guides/features.md` guide and a shipped guide topic cover activation, env, the security
  boundary and repair. `docs/guides/harness-facets.md` drops "features are future work" and points
  to it. `docs/guides/azure.md` gains the Azure feature.
- `capabilities/README.md`, `plugins/README.md` and the other places that enumerate four capability
  kinds are updated. An ADR records the kind, the single-kind-with-facets decision and the private
  env boundary.
- No new CLI commands or flags, so completions do not change.

## Testing

- A built-in test double feature (test-only registration, as the harness conformance tests do)
  drives all four facets through the real owning operations: order relative to core and harness
  setup, inherited env per facet, private env reaching only its facet, nothing private in applied
  state or logs, convergence on reinit, retirement, failure collection, and launch refusal.
- `feature/azure` runs against a stand-in `az` executable on the transport test double, asserting
  the requests it makes and that no request carries the secret in its arguments.
- Live validation uses the repository's tester against an authorized Azure tenant if a test bed is
  available; otherwise the gap is reported.

## Risks

- **Session path.** The launch sequence is the most delicate code this touches. The session facet
  lands as its own change after the setup facets, so it can be reviewed alone.
- **`EnvTable` inside capability config.** No capability config holds one today. Reference
  extraction and layered merge are expected to handle it through the existing markers; the plan
  proves that first and adjusts the schema layer if it does not.
- **Renames.** Moving shared pieces out of `harness_setup/` touches many imports. It is mechanical
  and lands as its own commit with no behavior change.
