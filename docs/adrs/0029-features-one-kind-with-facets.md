# 29. Features: One Capability Kind With Facets, Private Inputs, and Its Own Retirement Operation

Date: 2026-12-10 (amended 2026-12-24)

## Status

Accepted

## Context

Agentworks sets a VM, its users and its workspaces up in layers: core prepares each owner's
environment and artifacts, and harness integrations then apply native configuration for one harness.
Setup that belongs to no harness had no home. Signing a command-line tool in for an agent, or
installing a service on a VM that its users then rely on, could only be written as an install
command, which has no typed config, no secrets of its own, no applied record and no way to undo
itself.

Earlier design notes anticipated this as separate kinds per level (`vm-feature`, `user-feature`,
`workspace-feature`), each an independent capability. Three questions had to be settled before
building it:

- Whether one piece of setup that spans levels is one thing or several.
- How a setup step receives a credential without that credential becoming part of the environment
  every later process inherits.
- What happens when an owner stops wanting the setup.

## Decision

### One `feature` kind, with facets

`feature` is a capability kind. One feature class offers a config model and an operation at each
level it implements, called a facet: `vm`, `user` (the VM's admin or an agent) and `workspace`.
Overriding a facet's init operation is what implements it; activating a facet a feature does not
implement is an error before any mutation. Owners activate features by name in a `features` map on
their templates, which inherits and merges as `harness_integrations` does.

At each owning operation the order is core, then the owner's features in declaration order, then its
harness integrations. Features are harness-agnostic, and nothing lets one feature declare a
dependency on another.

### Private inputs are delivered beside the scope environment, not merged into it

Every facet config carries an `env` block of the type every scope's `env` has. Core renders an
activation's block and hands it to that facet's invocation as `private_environment`, a separate
mapping from the `environment` the facet inherits from its scope. `request_environment()` forwards
the scope environment only, so a feature that wants a private value in a remote process passes it
explicitly. A feature may also declare typed secret fields in its config, delivered by secret name.
Every facet config has a `files` block too, for tools that read their input from a path: its files
are on the VM only while the operation runs, and the invocation's `private_files` gives their paths
(bounds in [ADR 0028](0028-secret-files-at-rest-at-their-scope.md)).

The boundary core guarantees for a secret-backed private value: it is resolved only by an operation
that runs that facet, delivered only to that activation, never stored (the applied record holds the
config without `env` and `files`), and present in the operation log's redaction set, which every
owning operation now builds from every value it resolved. A plaintext private value is ordinary
configuration.

The boundary core does not provide: isolation from other processes running as the same Linux user
while the facet runs, or control over what a tool does with what it is given.

### What must outlast a run is kept as the owner's declared files

Some tools store a file's path and read the file again on every use, so a feature that signs such a
tool in is given something its owner's workloads need too. `scope_files()` returns those files,
derived from the activation's config alone, and core joins them to the owner's own `files`
declaration for the VM, the admin or an agent. The files step then places, records, compares and
removes them like any other, with the feature as the declaring layer. They are in place before the
init operation runs and gone before the retire operation does. An authored entry at the same path
wins, as authored env does over emitted env. A workspace or session activation may keep none, since
no operation runs a workspace's features again and a session has no `files`.

A secret among them rests on the VM while the activation lasts, within the bounds of
[ADR 0028](0028-secret-files-at-rest-at-their-scope.md).

### A secret is handed on by name

Workloads can also need a credential in their environment. An emitted env entry is therefore a
literal, or the name of a secret that a config field outside the activation's private `env` and
`files` names: what those hold is for the facet's run alone. Only the name is stored. Each command
that composes the owner's env resolves the current value with its other secrets, so a rotation needs
no reinit and no record holds a value. A literal equal to one of the activation's own secrets is
refused.

A stored name can outlive the secret it names. An owner's reinit therefore never collects its own
previous emission, so a retired secret cannot block the operation that replaces it, and a failed
feature keeps only the names its activation may still hand on. A command that cannot supply such a
secret names the emitting owner and the reinit that replaces the entry. A workspace facet may name
none, since no operation would ever replace one. A command that finds a name it did not resolve,
because the record changed while it was resolving, refuses as a conflict and is run again.

### A feature retires through its own operation

A feature that implements `vm_init` or `user_init` must implement `vm_retire` or `user_retire`;
registration refuses an init without its retire. When an owner drops an activation that has a
record, the next owning operation calls the retire operation with the config that was last recorded,
after the owner's remaining features have run. A retirement receives no private env, no private
files and no secrets.

A retirement that cannot run (its plugin is disabled, its recorded config no longer fits the
feature's model, or a later version of the feature has no retire operation for the facet) stays
pending and warns without failing the command. A retire operation that runs and raises is a setup
failure like any other and stays pending. Workspace facets have no retirement, because workspace
setup runs only at creation.

Harness integrations keep their existing shape, in which the init operation runs with a `retiring`
flag. The rule that separates the two: an integration's setup is convergent reconciliation of native
state toward a declaration, for which "the declaration is now empty" is the same code path; a
feature's setup is an imperative effect, whose undo is a different action and gets its own name.

## Positives

- **Coupled setup stays in one place.** A feature whose user facet relies on what its VM facet
  installed is one class with shared code, constants and conventions, and one name an operator
  activates at each level.
- **No dependency system is needed to start.** With per-level kinds, a user-level feature that needs
  a VM-level one requires a way to declare and order that dependency. One kind with facets makes the
  common coupling internal to a feature.
- **The safe path is the default path.** Because private env is not in the environment a request
  forwards, a probe in a user's login shell, which runs that user's startup files, never carries a
  private secret unless the author put it there.
- **A permanent secret need not be ambient.** A facet can use a long-lived credential once to
  establish a session and leave only what the tool itself persists.
- **Leaving nothing behind is a written decision.** An author cannot inherit a retirement that
  silently does nothing.
- **The framework did not grow a special case.** Activation maps, config validation, reference
  extraction, schema emission, plugin seating and `agw resource explain` serve the new kind through
  the descriptor table ([ADR 0023](0023-declared-schemas-and-the-kind-descriptor.md)).

## Negatives

- **Two setup engines.** Feature setup repeats the harness engine's rules (bind before the first
  mutation, a provisional record per entry, retire in prior order, buffer a fresh owner's records)
  at a smaller size instead of sharing a skeleton, because the harness engine interleaves artifact
  routing with those rules at every step. The failure boundary and its reporting are shared.
- **Two retirement shapes.** A reader must learn that integrations retire through init and features
  through a retire operation, and why.
- **A facet probes for its sibling's effect.** A user facet cannot read whether the VM facet of the
  same feature ran; it checks for the effect, and a missing effect cannot distinguish "not
  activated" from "failed".
- **The boundary is narrower than it may sound.** Keeping a secret out of scope env, state and logs
  does not keep it off the VM when the tool stores it, as the Azure CLI does with a service
  principal's secret.
- **A failed init must clean up after itself.** The record keeps the config that last completed
  until a new attempt completes, so that a later init or retirement can undo it. That is only true
  to the VM if an init that fails removes what that attempt added, which is a rule authors follow
  and core cannot check.

- **A failed change can take the earlier setup down with it.** Files kept at the scope are replaced
  before the init runs, so when a changed config fails, what the earlier one set up may no longer
  work. Core withholds the earlier emission in that case rather than advertise it.

## Alternatives considered

- **An operator setting that keeps a private input at the scope.** Rejected: whether a tool reads a
  file again is a fact about the tool, which the feature's author knows. An operator who wants a
  file at the scope regardless can declare it there.
- **A feature writing its own lasting files.** Rejected: each would need its own placement checks,
  records, rotation, inspection and removal, which declared files already have.
- **Independent features per level** (`vm-feature`, `user-feature`, `workspace-feature`). Rejected:
  coupled setup would be split across unrelated capabilities and would need inter-feature
  dependencies from the first use.
- **Private env merged over the scope environment for the facet's requests.** Rejected: every
  request a feature made would carry the secret unless its author stripped it, which inverts the
  default.
- **Environment variable names as a feature's inputs instead of typed config.** Kept only as the
  private `env` slot, for tools that read their inputs from the environment. Typed fields validate
  when a declaration loads, are documented by `agw resource explain`, and cannot be satisfied by an
  ambient variable nobody chose.
- **Retirement through init with a flag, as integrations do.** Rejected for features: an undo is a
  different action from a sign-in, and a flag makes "nothing to undo" the default an author gets by
  not thinking about it.
- **A shared engine skeleton for both kinds.** Deferred: extracting it means refactoring the harness
  engine's artifact routing out of its loop, which this change does not require.

## Consequences

- Vm, admin, agent and workspace templates carry a `features` map, and stored instance specs accept
  it.
- A new applied-state slice, `feature-setup`, records each feature's completion, pending retirement,
  reported reasons, applied config, and emitted env and hints. Describe, doctor and VM backup handle
  it.
- `owner_setup` is the one place that composes an owner's features and harness integrations.
- A setup failure names its entry as `<kind>/<name>`, since a feature and an integration may share a
  name.
- A facet's return value can carry env and hints for its scope. Emitted env is stored in the
  feature's record and composed one step below the authored env of the same scope. It counts
  wherever a command works out what a shell or session gets: collecting secrets, rendering values,
  `agw env show`, and a session's record of its launch. Declaration hashes read the authored tables
  alone, so emitting never makes an owner's setup evidence stale. A changed emission does make a
  running session stale ([ADR 0030](0030-operations-compose-env-from-applied-records.md)). Emitted
  hints are stored in the same record and joined to the owner's captured artifact inputs with the
  feature as producer, so harness integrations handle them as declared hints; a declared hint of the
  same name wins.
- The session facet runs before every launch of a session that activates the feature, keeps no
  record and has no retirement, because its contract forbids effects that need cleanup. Its emission
  lasts for that launch, and its failure refuses the launch.
- The author contract is `cli/agentworks/capabilities/feature/README.md`; the operator guide is
  `docs/guides/features.md`.
