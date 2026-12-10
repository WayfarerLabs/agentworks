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
  user. A launch holds the session's own lock (`sessions/manager/_intent.py:69`), not the account's,
  so two sessions of one agent started together run their facets at the same time in the same home.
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

Private env secrets and config secrets of session activations join the session's existing secret
resolution through the template's references. They are therefore resolved at every launch of that
session. A feature that puts a long-lived secret in a session facet re-exposes it on every start;
the guide says to keep long-lived secrets in user facets and use session facets for short-lived
ones.

## Failure

A session facet failure refuses the launch with the feature and session named. On create, nothing of
the session has been created at that point (ancestors realized for the command remain, as they do
for any refused create). On start and restart, the running session is untouched.

Refusal rather than collection: unlike owner setup there is no independent work to protect, and a
session that launches without what it activated is silent degradation.

## Inspection

`agw session describe` lists the session's activated features from its template. There is no applied
record to show. A launch's operation log records the facet's requests like any other.

## Tests

With the test double: runs before `start` on create, start and restart; sees the composed env and
its own private env; emitted env reaches the pane env and `start`; emitted hints reach the session's
artifact context; failure on create leaves no session row; failure on restart leaves the old runtime
running; two sessions of one agent launched together both run it.
