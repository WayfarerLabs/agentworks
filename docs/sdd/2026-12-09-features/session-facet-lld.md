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

1. Compose the session env (`:264`).
2. **Run session features**, in declaration order; apply emitted env.
3. Prepare session artifacts (`:276`), with emitted hints added to the session's capture.
4. Grants, `prepare_context`, harness `start`, row insert, staging, tmux.

Start and restart (`sessions/manager/_execute.py`):

1. Compose the session env (`:194`).
2. **Run session features**; apply emitted env.
3. Prepare session artifacts (`:207`), with emitted hints.
4. Harness `start` (`:232-255`), then staging, teardown of the old runtime (`:276`), commit, tmux.

Both run the facet before anything of the new launch exists and before the old runtime is touched.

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
  workspace name and root). `feature_setup/session.py` holds the gate, the binding, the plaintext
  context check and `run_session_features`.
- The session nodes hold the bound features (`sessions/nodes.py`). Binding happens in the node
  factories, which thread no registry, so each caller gates the features' plugins first
  (`ensure_session_features_enabled`), and a drift guard pins that, as for the harness integration.
- A node's secret references are now its harness integration's and its features'. The harness
  `start` context is still scoped to the harness integration's own, so a session feature's secret
  never reaches the integration (`_create_roll.py`, `_execute.py`).
- Each activation's plaintext private env is rendered against the session's context values beside
  the harness integration's `prepare_context`, before the secret boundary.
- `sessions/manager/_env.py` `_run_session_features` builds the invocation and is called from create
  and from start and restart at the points above. Emission is validated by the same
  `accepted_emission` as owner emission, the secret equality check included, with the launch's
  redactor.
- An emitted env name replaces the composed value unless the session template's own `env` authors
  it. Emitted hints join the session's capture through the same join as an owner's
  (`feature_setup/hints.py`), with the feature as producer, before ancestor routes are joined.
- `report_incomplete` from a session facet is a warning only: there is no record to hold a reason.
- A stored session spec that activates a feature is validated and bound when the spec is accepted
  (`sessions/manager/_spec.py`) and again at launch (`_runtime.py`).

## Tests

With the test double: runs before `start` on create, start and restart; sees the composed env and
its own private env; emitted env reaches the pane env and `start`; emitted hints reach the session's
artifact context; failure on create leaves no session row and unwinds owners the command created;
failure on restart leaves the old runtime running; two sessions of one agent launched together both
run it; a session feature's secret joins the one boundary resolution on create, start, restart and
batch restore; an unimplemented session facet is refused before any secret is resolved.
