# Features

- Status: draft requirements, written by the effort lead from the operator direction quoted below.
  The operator owns this document; it is not accepted until the operator says so.
- Date: 2026-12-09

## Scope

Add a `feature` capability kind: a named, harness-agnostic unit of setup that can contribute a facet
at each of the four facet levels (`vm`, `user`, `workspace`, `session`), activated per owning
resource the way harness integrations are. Ship `feature/azure` as the first implementation, with a
user facet that signs the Azure CLI in.

## Operator direction, 2026-12-09

Through the authenticated session, in Agention thread #549, message 1:

> I'd like your help in building a new capability in Agentworks, called a "feature".
>
> The basic idea is a "feature" capability, like "harness integration", with the ability to expose
> facets at all layers (vm, user, workspace, and session).
>
> The first one would be `feature/azure` with a user-level auth capability that logs into the az
> cli.
>
> Critically, these should inherit the env for their scope when they run and they should also allow
> for further env (and files when that arrives) to be defined such that they are available when the
> facet executes without having to be defined (and exposed) at the underlying scope layer. I could
> be wrong, but it feels like this will open up some really cool stuff like using a permanent secret
> to auth (which then persists something like access and refresh tokens) without constantly exposing
> the permanent secret.
>
> Please study the harness integration design and code in depth. You absolutely should on improve on
> anything there that needs work, but otherwise that is the starting model.
>
> And note that I considered a model where you have independent features at the different scopes.
> However, I think this model since it lends itself to the contributions at the different scopes
> being tightly coupled. So you might have feature that has a required vm component (e.g. to set up
> a daemon service) in addition to higher-level scopes that utilize that. You could obviously do
> this in standalone stuff but you then require dependencies out of the gate, which I'm hoping to
> avoid at least at first.

In the session itself the operator added: ask questions promptly, otherwise "make (and document)
assumptions if needed, and take this as far as you can."

## What this replaces

Earlier rulings, recorded in the harness scope framework's requirements, anticipated features as
separate per-scope kinds (`vm-feature`, `user-feature`, `workspace-feature`) and said there was
deliberately no session feature. The direction above considers that model and chooses one `feature`
kind with four facets instead, session included. Two earlier rulings carry over unchanged:

- Features are harness-agnostic. Anything specific to one harness is harness integration config.
- At every scope the order is core (env and artifacts), then features, then harness integrations.

## Requirements

- **R1. One kind, four facets.** `feature` is a capability kind. A feature offers any subset of the
  `vm`, `user`, `workspace` and `session` facets, each with its own config and its own operation.
  The `user` facet serves the VM administrator and agents alike. Activating a facet the feature does
  not implement is an error the operator sees, never a silent no-op.
- **R2. Explicit activation per owner.** VM, admin, agent, workspace and session templates each
  accept a map of feature activations keyed by feature name, whose value is that facet's config.
  Availability (the plugin is enabled) and activation (a resource selects the feature) stay
  independent. Activation maps inherit and merge across template layers by the rules harness
  integration activations already follow, including disabling an inherited activation. A session may
  activate several features.
- **R3. Inherited scope env.** A facet runs with the environment its scope already has: the VM's for
  a vm facet; the VM's and that user's for a user facet; the VM's and the workspace's for a
  workspace facet; the session's full effective env for a session facet.
- **R4. Private inputs.** An activation can declare further env, literal or secret-backed, that is
  available to that facet's execution and nowhere else. Private env is not added to the scope's env,
  is not delivered to sessions, harness integrations, other features or other facets, and is never
  stored in Agentworks state or logs. Its secrets are resolved only by operations that run that
  facet. The same slot will carry files when Agentworks gains declared files; this effort builds env
  only and must not foreclose files.
- **R5. Pipeline position.** At each owning operation, features run after core has prepared env and
  captured artifacts and before harness integrations. Features activated on one owner run in
  declaration order. There is no dependency mechanism between features.
- **R6. Coupled facets, no dependency system.** One feature's facets may rely on each other (a vm
  facet that installs what its user facet uses). A facet that needs an upstream facet's effect
  checks for that effect and reports a clear gap naming the owning repair operation. Nothing lets
  one feature declare a dependency on another.
- **R7. Setup behaves like harness setup.** Feature facets run in the same owning operations as
  harness setup facets (VM create and reinit for vm and admin; agent create and reinit; workspace
  creation; session create, start and restart). They are idempotent, record applied state so reinit
  converges and removal of an activation retires what the feature owns, and follow the same failure
  rule: a failed setup facet is recorded and reported, independent work continues, and the command
  exits unsuccessfully. A failed session facet refuses that launch.
- **R8. Inspection.** The owning `describe` commands and `agw resource explain` cover features the
  way they cover harness integrations: what is activated, what was applied, and each feature's
  per-facet config reference.
- **R9. `feature/azure`.** The opt-in `azure` plugin publishes a feature whose user facet signs the
  Azure CLI in for that user, unattended, from credentials supplied through private env. It verifies
  the resulting login and reports a clear error when `az` is missing. Removing the activation signs
  that user out.
- **R10. Honest security boundary.** Documentation states exactly what private inputs protect (other
  scopes, sessions and Agentworks state never receive them) and what they do not (the facet's own
  processes see them, and a tool may persist what it is given; the Azure CLI stores a service
  principal's secret in plaintext under the user's `~/.azure` on Linux).
- **R11. Improve the model where it needs it.** Machinery harness integrations and features both
  need is shared rather than copied. Defects found in the harness integration design while studying
  it are fixed when small and in scope, and otherwise reported with evidence.

## Assumptions awaiting the operator

Asked in Agention thread #549, message 2. Work proceeds on the stated default until answered; each
answer is recorded here as a ruling.

1. Feature facets consume env in this first version and do not emit env or artifacts to their scope.
   Emission is a designed-for follow-on.
2. `feature/azure` supports service principal secret and managed identity login first.
3. `feature/azure` assumes `az` is installed and checks for it; it ships no vm facet at first.
4. A session facet runs before each launch (create, start, restart). `feature/azure` does not
   implement one at first.
5. Delivery is draft pull requests, SDD first and implementation stacked on it, with nothing marked
   ready or merged without the operator.

## Out of scope

- Env and artifact emission from features (see assumption 1), automatic hints, and declared files.
- Dependencies between features, and ordering beyond declaration order.
- Separately distributed feature plugins; features ship as built-ins or system plugins.
- Installing the Azure CLI, interactive Azure login, and any Azure resource or role management.

## Acceptance

- A test feature exercises all four facets through the real owning operations, proving order,
  inherited env, private env isolation, applied-state convergence, retirement, and failure handling.
- `feature/azure` signs a user in with each supported method against the real `az` boundary in unit
  tests with a stand-in executable, and live against an authorized Azure tenant where a test bed is
  available. Live coverage that could not run is reported as such.
- Existing harness integration behavior is unchanged except where a recorded improvement says
  otherwise, and its suite passes.
