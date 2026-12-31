# Features

- Status: accepted by the operator on 2026-12-25 (rulings below), who owns this document. R10 was
  revised the same day for the ruling on installing `az`.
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
deliberately no session feature. The same rulings stand in the `next-steps` saga's scope
participation contract and target state, which this effort does not own. The direction above
considers that model and chooses one `feature` kind with four facets instead, session included. Two
earlier rulings carry over unchanged:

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
  workspace facet; the session's effective env for a session facet.
- **R4. Private inputs.** An activation can declare further env, literal or secret-backed, that is
  available to that facet's execution and is not part of the scope's env: sessions, harness
  integrations, other features and the feature's other facets never receive it. A secret-backed
  private value is resolved only by operations that run that facet, is delivered only to that
  facet's invocation, and is never persisted or logged by Agentworks. A literal private value is
  ordinary configuration and is visible wherever the owner's configuration is shown. The slot
  carries files as well as env, as literal text or a secret. A private file exists only while its
  facet runs, readable only by the user the facet runs as.
- **R5. Pipeline position.** At each owning operation, features run after core has prepared env and
  captured artifacts and before harness integrations. Features activated on one owner run in
  declaration order. There is no dependency mechanism between features.
- **R6. Coupled facets, no dependency system.** One feature's facets may rely on each other (a vm
  facet that installs what its user facet uses). A facet that needs an upstream facet's effect
  checks for that effect and reports a clear gap naming the owning repair operation. Nothing lets
  one feature declare a dependency on another.
- **R7. Setup behaves like harness setup.** Feature facets run in the same owning operations as
  harness setup facets (VM create and reinit for vm and admin; agent create and reinit; workspace
  creation; session create, start and restart). Setup facets are idempotent and record applied
  state. Removing a vm or user activation retires what the feature owns at the next owning
  operation. They follow the harness failure rule: a failed setup facet is recorded and reported,
  independent work continues, and the command exits unsuccessfully. A failed session facet refuses
  that launch.
- **R8. Emission.** A facet can emit env and agent artifacts to its own scope. Emitted env joins
  that scope's env for everything after it: later features and harness integrations in the same
  operation, and sessions launched under that owner afterwards. Emitted artifacts join the owner's
  artifact inputs and are handled or routed by harness integrations like declared ones. Emission
  never carries a secret's value. Emitted env may instead name a secret the operator gave that
  activation: the name is what is stored, and each launch resolves the secret's current value, as
  for an authored entry. An operator-authored entry of the same name at the same scope wins over an
  emitted one. Emission disappears when the activation is retired.
- **R9. Inspection.** The owning `describe` commands and `agw resource explain` cover features the
  way they cover harness integrations: what is activated, what was applied, and each feature's
  per-facet config reference. `agw env show` and artifact inspection name the feature that emitted
  an entry.
- **R10. `feature/azure`.** The opt-in `azure` plugin publishes a feature whose user facet signs the
  Azure CLI in for that user as a service principal, with a client certificate or a client secret.
  With a certificate, the certificate file stays at the user's scope for as long as the feature is
  active, because `az` reads it again for every token, and the feature emits the env that lets other
  Azure tools run by that user find the same identity. It verifies the resulting login, reports a
  clear error when `az` is missing, emits a hint telling agents that the CLI is signed in and as
  what, and signs the user out when the activation is removed. Its VM facet provides `az`: it
  installs the latest release when the VM has none and brings an install of its own up to date at
  every VM reinit. An `az` that something else installed is used as it is, after a check that it is
  new enough. The user facet works with either.
- **R11. Honest security boundary.** Documentation states exactly what private inputs protect (other
  scopes, sessions and Agentworks state never receive a private secret) and what they do not:
  processes running as the same Linux user, that user's sessions among them, can observe the facet's
  processes and read its private files while it runs, and a tool may persist what it is given. The
  Azure CLI stores a service principal's secret in plaintext under the user's `~/.azure` on Linux,
  readable by that user's sessions. A client certificate and its private key likewise rest in that
  user's home, under ADR 0028's rules for secret files.
- **R12. Improve the model where it needs it.** Machinery harness integrations and features both
  need is shared rather than copied where sharing is honest, and deliberate copies are named.
  Defects found in the harness integration design while studying it are fixed when small and in
  scope, and otherwise reported with evidence.
- **R13. Files a feature keeps at its scope.** Some of what a feature is given must outlast its run:
  a tool may store a file's path and read the file again on every use. A feature can declare files,
  derived from its config, that belong to its owner's scope, at the VM, the admin or an agent. They
  are in place before the facet runs, and they are declared files in every respect: placement and
  refusal rules, permissions, rotation when the scope is re-applied, pending changes, inspection
  naming the feature, and removal once the activation is dropped. The operator declares the
  underlying secret once, on the feature.

## Operator rulings, 2026-12-10

Answers in Agention thread #549, message 4, to the questions in message 2:

- **Delivery.** Picked "SDD plus implementation, draft PRs".
- **Emission.** Picked "Emit env in v1", adding:

  > Not sure about "later artifacts". I think we maybe design for that now, right? It would be
  > amazing for the azure setup feature to emit a hint about what is available as a result.

  R8 and the hint in R10 carry this.

- **Azure login methods.** No pick; the operator wrote:

  > We could consider a port forwarded interactive login session, too. If you set BROWSER for a
  > login, that will receive the URL. You then have to forward that localhost port and the link can
  > be opened on the workstation.

- **Installing `az`.** No pick; the operator wrote:

  > I don't have a strong opinion here What do you think? It might be cleaner this way. Or maybe
  > it's optional. You can do it via the vm facet but the other facets will also use a preexisting
  > one.

- **Session facet.** Picked "Run before each launch".

## Operator direction, 2026-12-24

<!-- cspell:ignore acccumulated -->

At the lead's terminal, on resuming the effort:

> 1. We now have official file support (PR 1046 and follow ons)
> 2. Based on my experience, the SP certificate will need to stay present for Azure. This is an
>    interesting case as it needs to declared for the Azure feature but it needs to persist (file
>    and well as env) for all child workloads.
> 3. Similarly, we're talking about declarative env, which allows things to "emit" env that is then
>    acccumulated and applied at the given scope. It feels like there's overlap here (e.g. a feature
>    declares env for auth but needs to persist it, so it also emits it, vs a feature that only
>    needs the env for the feature execution.

[The lead's reading: what a feature is given has one of two lifetimes. By default it is private to
the feature's run (R4). What workloads also need, the feature hands on, by reference, as files (R13)
and as env (R8), so the operator declares it once. R4, R8, R10 and R13 are revised for this.]

## Operator rulings, 2026-12-24

Answers in Agention thread #549, message 15, to the questions in message 14:

- **The model** (private by default; the feature hands on what workloads need, by reference). Picked
  "Yes, build it (Recommended)": files join the scope's declared files, and env can carry a secret
  by name.
- **Whether the client-secret method hands `AZURE_CLIENT_SECRET` to workloads.** Picked "No".
- **The forwarded interactive login.** Picked "Park it" as a follow-on, closing its design PR. It is
  issue #1087.
- **Live testing.** The operator wrote:

  > Please implement as best you can and then specifically ask for what you want tested in your
  > handoff comment. The integration tester will do the required live testing and report back.
  >
  > If there's something you want to test up front, that's fine, too. Just lmk.

- **Marking PRs ready**, from the bottom up, once each one's private review and CI are clean, with
  the operator still doing every merge. Picked "Yes, mark them ready". This replaces the draft-only
  part of the 2026-12-10 delivery ruling.

## Operator rulings, 2026-12-25

The answer in Agention thread #549, message 18, to whether the operator accepts R1 to R13 with the
limits and defaults listed in message 16:

> Accept all (including keeping the unused pieces) but should we install the az cli if not present?
> That seems like the Agentworks thing to do, yeah? Maybe check the version if already installed vs
> installing latest if not?
>
> And if we own the install, then we'd bump it on every reinit I think.

[Message 16 listed the assumptions below and two limits: a feature keeps no files and hands on no
secret by name at a workspace (Out of scope), and a failed certificate change leaves that user's
`az` unable to get new tokens until it is fixed. The unused pieces are private files (R4) and
emitted env that names a secret (R8), which nothing shipped uses yet.]

[The lead's reading: yes. R10, assumption 2 and the scope below are revised for this. The install is
the VM facet's, as the operator suggested on 2026-12-10: `az` is shared by every user of the VM, and
an agent's own setup cannot install system software.]

Two later answers, to questions about the finished work:

- **Whether the `az-cli` install command should stay** once the feature installs `az`. Picked "Keep
  it (Recommended)" (message 21).
- **Whether features should keep handing on env and hints as the result of a run**, as built, or
  derive them from config, as the complexity review of this document proposed. Picked "Keep it as
  built (Recommended)" (message 23), adding:

  > And to be clear, as built allows for all options, right? A feature could have simple "pass
  > through" config as well as more dynamic usages?

  [Yes: a facet may return values straight from its config, values it worked out while it ran, or
  both.] The operator confirmed: "Great! Keep it." (message 25).

## Operator rulings, 2026-12-27

Given at the terminal, on whether `feature/azure` signs in with `--allow-no-subscriptions`:

> We could make it an arg but it should probably default to allow. My vote is to default to using it
> and provide an optional flag to require-subscriptions.

[Every sign-in already allowed it. The flag is `require_subscriptions`, off by default.]

## Assumptions

Stated to the operator in Agention thread #549 and accepted on 2026-12-25, assumption 2 as the
ruling above changed it.

1. `feature/azure` signs in as a service principal, with a certificate or a secret. A forwarded
   interactive login is a follow-on by the operator's ruling. Managed identity is not in the first
   version: no Agentworks-created VM is assigned an identity, so it could not be validated, and it
   is listed as a follow-on.
2. `feature/azure` installs `az` through its VM facet, which the VM's template activates. The user
   facet installs nothing: it checks for `az` and says how to get it when it is missing. The `azure`
   plugin's `az-cli` install command stays, for a VM that wants the CLI without the feature.
3. The service principal's tenant, client and credential are typed fields of the feature's config,
   the credential as a secret reference, not names read from env. The private env slot remains for
   tools that read their inputs from the environment.
4. This effort is not a child of the `next-steps` saga. That saga's scope participation contract and
   target state still carry the per-scope-kind and no-session-feature rulings this direction
   replaces; reconciling them is the saga lead's, and the conflict is reported to the operator.

5. When a feature's re-run fails, the env and hints it last emitted stay in effect, unless it keeps
   files at its scope and its config changed: those files have already been replaced, so what it
   emitted before may no longer be true.

## Out of scope

- Workstation and Git sources for a feature's private files; literal text and secrets are supported.
- Files a feature keeps at a workspace, or a secret it emits there by name. A workspace has no
  operation that runs its features again, so neither could follow a later change.
- Emitting artifact types other than hints in this effort; the mechanism is not limited to hints.
- Dependencies between features, and ordering beyond declaration order.
- Separately distributed feature plugins; features ship as built-ins or system plugins.
- The forwarded interactive login, managed identity and federated-token login, and any Azure
  resource or role management.
- Removing the Azure CLI when the VM's activation is dropped. Agentworks never removes system
  packages, since other users of the VM may rely on them.
- Retirement of workspace and session facets: a workspace has no reinit, and a session facet runs at
  every launch and owns nothing lasting.

## Acceptance

- A test feature exercises all four facets through the real owning operations, proving order,
  inherited env, private env isolation, emission, applied-state convergence, retirement, and failure
  handling.
- `feature/azure` signs a user in against the `az` boundary in unit tests with a stand-in
  executable, and live against an authorized Azure tenant where a test bed is available. Live
  coverage that could not run is reported as such.
- Existing harness integration behavior is unchanged except where a recorded improvement says
  otherwise, and its suite passes.
