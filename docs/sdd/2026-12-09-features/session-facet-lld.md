# Session facet low-level design

How a feature's session facet runs (FRD R1, R7; operator ruling "Run before each launch"). Paths are
under `cli/agentworks/` at `d2343d398`.

## Contract

`session_init(invocation) -> FeatureEmission` runs at every launch of a session that activates the
feature: create, start and restart. It runs as the session's user, with the session's workspace as
its working context.

A session facet:

- **May** check or refresh something the launch needs, and emit env and hints for that launch.
- **Must be safe to run concurrently** with another session facet of the same feature for the same
  user. A launch holds its session exclusively and its workspace and account shared
  (`sessions/manager/_intent.py:69`), so two sessions of one agent started together run their facets
  at the same time in the same home. The shared hold does exclude an agent reinit, which takes the
  account exclusively (`agents/manager/_reinit.py:181`): a session facet never races its own
  feature's user facet.
- **Must not leave an effect that needs cleanup.** There is no session retire and no applied record,
  so nothing would ever remove it. Idempotent refreshes of state the user facet owns (a token cache)
  are the intended use; creating per-session state is not.
- **Must tolerate a live workload.** On restart the previous runtime is still running while the
  facet executes.

The feature README states these, and they are review-enforced, on the same trust basis as scope
discipline for harness integrations.

## Activation

Session templates gain the `features` map. The session template walk merges it
(`sessions/templates.py:395`) through the shared activation merge, and the session template's
references and validation project it as the other hosts do. A session activates any number of
features, independently of its single `harness_integration`.

## Where it runs

Create (`sessions/manager/_create_roll.py`), after runup and the prerequisite checks:

1. Compose the session env (`:264`), then capture the session's declared artifacts.
2. **Run session features**, in declaration order; apply emitted env.
3. Prepare session artifacts (`:276`): emitted hints join the capture, then routing.
4. Grants, `prepare_context`, harness `start`, row insert, staging, tmux.

Start and restart (`sessions/manager/_execute.py`):

1. Compose the session env (`:194`), then capture the session's declared artifacts.
2. **Run session features**; apply emitted env.
3. Prepare session artifacts (`:207`): emitted hints join the capture, then routing.
4. Harness `start` (`:232-255`), then staging, teardown of the old runtime (`:276`), commit, tmux.

Both run the facet before anything of the new launch exists and before the old runtime is touched.
The capture comes first, as at every other owner (R5), so an artifact source that cannot be read
refuses the launch before any feature has run.

## Environment

`invocation.environment` is the composed session env: session over user over workspace over VM, with
emission from the user, workspace and VM layers included. Two values are not in it because they do
not exist yet at that point: `AGENTWORKS_ARTIFACTS_DIR`, set after harness `start`
(`_execute.py:258`), and the run identity added at tmux launch (`sessions/tmux.py:1030`).
`private_environment` and `secrets` are the activation's own.

## Binding and secrets

A session's secret resolution has two inputs today: the secret references of the session node, which
are its held harness integration's (`sessions/nodes.py:109-118`, `:204-213`), and the env target. A
template's reference graph does not feed it. So the session nodes hold the session's bound feature
instances beside the integration:

- `LiveSessionNode` and `PendingSessionNode` construct each activated feature at node build, which
  validates its config and refuses a feature that does not implement `session_init`, before the
  secret boundary.
- Their `secret_refs()` and `config_secret_refs()` include the features' references, private env
  secrets among them. That covers create with ephemeral owners, start, restart, the batch restore on
  VM start, and preflight's prediction (`orchestration/readiness.py:88`).
- The plugin-enabled gate at the node factory sites gains the feature equivalent.

These secrets are therefore resolved at every launch of that session. A feature that puts a
long-lived secret in a session facet re-exposes it on every start; the guide says to keep long-lived
secrets in user facets and use session facets for short-lived ones.

## Failure

A session facet failure refuses the launch with the feature and session named. On create, nothing of
the session exists at that point (the facet precedes the grant and the row insert), and the failure
unwinds like any other core failure in that window: owners the command created for the session are
removed with it (`sessions/manager/_create_roll.py:605-626`). Only a missing required prerequisite
keeps them, and a session facet failure is not one. On start and restart, the running session is
untouched.

Refusal rather than collection: unlike owner setup there is no independent work to protect, and a
session that launches without what it activated is silent degradation.

## Inspection

`agw session describe` lists the session's activated features from its template. There is no applied
record to show. A launch's operation log records the facet's requests like any other. The human
rendering gains a `Features:` line; the JSON shape is closed, so it gains no key and carries the
features in `instance_state`'s resolved declaration, where the `features` map already appears.

## As built

- `capabilities/feature/base.py` adds `session` to the facets and `session_init`;
  `capabilities/feature/setup.py` adds `SessionFeatureInvocation` (session name, username, home,
  workspace name and root). `feature_setup/session.py` holds the binding, the plaintext context
  check and `run_session_features`.
- The session nodes hold the bound features (`sessions/nodes.py`). The node factories thread no
  registry, so each caller binds first (`bind_session_features`, which gates each feature's plugin,
  validates its config and refuses one without a session facet, sharing `bind_feature` with owner
  setup) and passes the result as a required argument.
- A node's secret references are now its harness integration's and its features'. The harness
  `start` context is still scoped to the harness integration's own, so a session feature's secret
  never reaches the integration (`_create_roll.py`, `_execute.py`).
- Each activation's plaintext private env is rendered against the session's context values beside
  the harness integration's `prepare_context`, before the secret boundary.
- `sessions/manager/_env.py` `_run_session_features` builds the invocation and is called from create
  and from start and restart at the points above. Emission is validated by the same
  `accepted_emission` as owner emission, the check against the activation's own secrets included.
- An emitted env name replaces the composed value unless the session template's own `env` authors
  it. Emitted hints join the session's capture through the same join as an owner's
  (`feature_setup/hints.py`), with the feature as producer, before ancestor routes are joined.
- `report_incomplete` from a session facet is a warning only: there is no record to hold a reason.
- A stored session spec that activates a feature is bound, and so gated and validated, when the spec
  is accepted (`sessions/manager/_spec.py`) and again at launch (`_runtime.py`).
- A feature's failure keeps its error type out of `run_session_features` and through session create:
  the error is sanitized in place and gains the feature and the session, and it names the session as
  its entity unless the feature named one. Any `AgentworksError` is treated so, not only the four
  recoverable setup types, except an operator's abort, which passes untouched. On start and restart
  the runtime-state layer reports every failure as a state error, as it did before.
- A session's activations are validated before binding, so a bad field is reported under
  `features.<feature>` in the session, at spec acceptance and at launch.

## Risks

- **A batch start is not isolated per session at binding.** When sessions are started together, one
  session whose features cannot bind (a disabled plugin, a feature without a session facet) fails
  the preparation of the batch, as one whose harness integration cannot be built does today
  (`runtime_state/_session_batch_prepare.py:84`). Not changed here.
- **Shared emitted names warn at every launch.** Two session features emitting one env name warn
  each time, since a session facet keeps no record to compare a collision against.

## Tests

With the test double, through create, start and restart on a real config, registry and resolver:

- It runs before the harness `start` on create, start and restart, and on restart before the old
  runtime is torn down. It sees the composed env and its own private env and secrets.
- Emitted env reaches the pane env and the harness's artifact context; emitted hints reach the
  session's artifact context and its stored capture; a hint the session template declares beats an
  emitted one; two features emitting one env name warn.
- Failure on create leaves no session row and unwinds a workspace the same command created; the
  error keeps its type and names the session. Failure on restart leaves the old runtime running. An
  emission core refuses also refuses the launch.
- Two sessions of one user created one after the other each run it with their own identity. Core
  keeps no shared state for the facet, so running concurrently is the feature author's obligation,
  which the feature README states; it is not exercised here.
- A session feature's secrets join the one boundary resolution on create, start and restart. Batch
  restore is covered by the same path: `runtime_state/_session_batch_start.py:189` is the sole
  caller of `execute_session_start` besides the single start, and it prepares each session through
  the same node.
- The harness integration's `start` context refuses a secret only a session feature declares.
- An unimplemented session facet, a disabled plugin and a private env placeholder that cannot render
  are each refused before any secret is resolved; a stored spec that activates a feature the session
  cannot run is not accepted.
- An agent-mode session's facet runs with the agent's access and username.
