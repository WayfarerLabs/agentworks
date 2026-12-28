# Features

A feature is a named unit of setup that depends on no harness: signing a command-line tool in,
installing a daemon, preparing a directory. It is a capability (see
[the capability model](../README.md)), so it is code that declares its config and that resources
select by name. This document is the contract a feature author writes against.

## Facets

One feature class can act at up to four levels, called facets. Each facet is a config model and an
operation:

| Facet       | Runs for                    | Runs as            | Activated by                            |
| ----------- | --------------------------- | ------------------ | --------------------------------------- |
| `vm`        | a VM                        | the admin          | `spec.features` on a vm-template        |
| `user`      | the VM's admin, or an agent | that user          | an admin-template or an agent-template  |
| `workspace` | a workspace, at creation    | the admin          | `spec.features` on a workspace-template |
| `session`   | one launch of a session     | the session's user | `spec.features` on a session-template   |

A template activates a feature by naming it in its `features` map; the value is that facet's config.
The maps inherit and merge across template layers as `harness_integrations` maps do, and a null
entry disables an inherited activation.

One class holds every facet so that facets can share code and conventions. A facet that needs
another facet's effect (a user facet that uses what the VM facet installed) probes for that effect
on the VM and reports a gap that names both repairs: activate the other facet, or rerun its owner's
setup. Nothing lets one feature depend on another.

## When Core Runs a Feature

Core runs an owner's activated features inside the operation that owns it: VM create and reinit for
the `vm` facet and the admin's `user` facet, agent create and reinit for an agent's `user` facet,
and workspace creation for the `workspace` facet. Within that operation features run after core has
prepared the owner's env, in the order the owner declares them, and before the owner's harness
integrations.

The owner's declared `files` are in place before any feature runs, and `invocation.reserved` holds
their absolute paths. A feature must not write or remove one: the operator declared its content, and
the overwrite would last until the owner's next setup with nothing reporting it. Refuse, or report
the entry incomplete, naming the path.

Every activation is bound and validated before the first one runs, so a config error or an
unimplemented facet stops the operation before any feature has changed anything.

## The Session Facet

`session_init(invocation: SessionFeatureInvocation) -> FeatureEmission` runs before every launch of
a session that activates the feature: create, start and restart. It runs as the session's user,
after the session's env is composed (`invocation.environment`, with what earlier session features
emitted) and its declared artifacts are captured, and before the harness `start`. Its emission is
used for that one launch: env joins the launch env unless the session template authors the name, and
hints join the session's captured artifacts. Core validates the emission as it does any other.

There is no applied record and no retirement, so the contract is stricter than a setup facet's:

- **Leave nothing that needs cleanup.** Nothing would ever remove it. Refreshing state the `user`
  facet owns, such as a token cache, is the intended use. Creating per-session state is not.
- **Be safe to run concurrently with yourself.** A launch holds its session exclusively and its
  workspace and account shared, so two sessions of one user can run the facet at the same time in
  the same home. An agent's reinit takes the account exclusively, so a session facet never races its
  own feature's `user` facet.
- **Tolerate a live workload.** On a restart the previous runtime is still running while the facet
  executes.
- **A failure refuses the launch.** Raise a config, state, external or connectivity error and core
  reports it with the feature and the session named; nothing of the new launch exists yet and a
  running session is untouched. `report_incomplete` only warns, since there is no record to hold a
  reason.
- **Secrets are resolved at every launch.** Prefer short-lived secrets here, and keep long-lived
  ones in the `user` facet.

`prior_config` is always `None`.

## The Contract

```python
class Example(Feature):
    name = "example"
    description = "Signs the example tool in"
    contract_version = 1

    @classmethod
    def config_for(cls, facet=None):
        return ExampleUserConfig if facet == "user" else FeatureFacetConfig

    def user_init(self, invocation: UserFeatureInvocation) -> FeatureEmission: ...

    def user_retire(self, invocation: UserFeatureRetirement) -> None: ...
```

- **Overriding `vm_init`, `user_init`, `workspace_init` or `session_init` is the one signal that a
  facet is implemented.** The base methods refuse, and activating a facet whose method is not
  overridden is an error the operator sees before any mutation.
- **`vm_init` and `user_init` each require the matching `vm_retire` or `user_retire`.** Registration
  refuses a feature that overrides the init without its retire. Core calls the retire operation when
  an owner drops an activation that previously ran. A facet that leaves nothing behind, or only
  something meant to stay, says so with a retire operation that does nothing. There is no workspace
  retirement, because workspace setup runs only at creation.
- **`config_for(facet)` returns the facet's config model**, `FeatureFacetConfig` by default. Every
  model a feature offers extends `FeatureFacetConfig`; registration refuses one that does not.
  Offering config says nothing about support: the method override does.
- **Init operations are idempotent.** A reinit runs them again, and a failed operation is retried.
- **An init operation that fails undoes what that attempt added.** Core keeps the config that last
  completed in the owner's record until a new attempt completes, so the record must still describe
  what is on the VM after a failure. What an earlier, completed config set up stays. Files kept at
  the owner's scope are core's to place and remove, so this does not cover them.

## What an Invocation Carries

`capabilities/feature/setup.py` defines one invocation per facet. Each carries:

- `vm`, `access` and `files`: the VM row, a `VMAccess` running as the identity in the table above,
  and that access's file operations.
- `environment`: the env the facet's scope has. A `vm` facet gets the VM's env; a `user` facet the
  VM's and that user's; a `workspace` facet the VM's and the workspace's. `request_environment()`
  returns it for a request, with anything passed as `local` added over it.
- `private_environment`: the activation's own `env` block, rendered. See
  [Private Env](#private-env).
- `private_files`: the path on the VM of each file in the activation's own `files` block, by name.
  See [Private Files](#private-files).
- `secrets`: the value of each secret this activation's config references, by secret name, those its
  `env` and `files` blocks name among them.
- `redactor`: redacts every secret the operation resolved. Sanitize any guest text an error or a
  warning quotes with it.
- `prior_config`: the facet config the owner's record holds, validated against the facet's current
  model, or nothing when there is no record. It is the config of the attempt that last completed.
  Use it to undo what a changed config no longer wants. A record that has not completed yet holds an
  attempt that failed, so probe for an effect before undoing it.
- `report_incomplete(reason)`: records that the facet could not converge without failing it. The
  owner's record stays incomplete and the operator is told which operation repairs it.
- The owner's identity: `username` and `home` for a `user` facet; `workspace_name`, `root` and
  `linux_group` for a `workspace` facet.

A retirement carries the same execution fields and identity, plus `prior_config`: the facet config
that last completed, validated against the facet's current model. It has no private env, no private
files and no secrets, so a retire operation cannot authenticate with any of them.

## Private Env

`FeatureFacetConfig` declares `env`, the same table type every scope's `env` block has. What an
operator writes there reaches this activation's init operation as `private_environment` and nothing
else: it is not part of the owner's env, so sessions, harness integrations, other features and this
feature's other facets never receive it.

`private_environment` is kept apart from `environment` so that the safe path is the default one.
`request_environment()` never forwards it. A feature that wants a private value in a remote process
passes it explicitly:

```python
invocation.access.run(
    Command(argv, env=invocation.request_environment({"TOKEN": invocation.private_environment["TOKEN"]}))
)
```

A name beginning `AGENTWORKS_` has no effect in a private env block, as in any scope's `env`: core
owns that namespace, so the entry is not delivered.

What core guarantees about a secret-backed private value: it is resolved only by an operation that
runs that facet; it is delivered only to that activation's invocation; it is never written to
applied state (the applied record stores the activation's config without `env` and `files`); and it
is in the operation's redaction set. A plaintext private value is ordinary configuration, shown
wherever the owner's declaration is shown.

What core cannot guarantee: a process running as the same Linux user can read the environment of a
facet's process while it runs, and a tool may write down what it is given.

A feature whose own code consumes a secret, where no tool reads it from the environment, declares a
typed config field with the `SecretRef` marker instead and reads `invocation.secrets`.

## Private Files

`FeatureFacetConfig` also declares `files`, for a tool that reads a credential or a setting from a
path. Its keys are names, not destinations, and its entries are the `text` and `secret` forms of a
scope's own `files` block, each with an optional `mode` (`0600` by default). Core writes them just
before the init operation and gives it each one's absolute path:

```python
key_file = invocation.private_files["key"]
invocation.access.run(Command(("example", "login", f"--key={key_file}"), env=invocation.request_environment()))
```

The contract:

- **A private file exists only while its init operation runs.** Core removes it when the operation
  returns, raises or is interrupted. A tool that keeps the path and reads the file again later needs
  a [scope file](#files-kept-at-the-owners-scope) instead.
- **It is that activation's alone.** Each run's files are in a directory of their own, mode `0700`,
  owned by the user the facet runs as, in the VM's memory-backed `/run`.
- **Core owns the directory.** It removes the directory with whatever a facet put in it, as the user
  the facet runs as. Leave nothing in it that this user cannot remove, such as a directory it cannot
  write: that fails the removal.
- **Nothing in it can be executed directly.** Debian mounts `/run` with `noexec`, whatever the
  file's mode. Run a script through its interpreter:
  `("/bin/sh", invocation.private_files["setup.sh"])`.
- **`private_files` is separate from `private_environment`.** A tool that takes the path from its
  environment is given it explicitly:
  `request_environment({"EXAMPLE_KEY_FILE": invocation.private_files["key"]})`.
- **A name the feature requires may be missing.** The operator chooses the names, so say which ones
  the feature reads, and raise a config error from the init operation when one is absent. Do not
  check it in the config model, which must validate with `env` and `files` both empty:
  `prior_config`, a retirement and `scope_files()` all use the config without them.

A file that cannot be written fails the entry as the facet's own failure would, and the init does
not run. A removal that fails warns with the directory's path and changes nothing about the
operation's outcome. If the workstation or the connection is lost while the facet runs, or the
command is killed or its terminal closed (`SIGTERM`, `SIGHUP`), the removal fails or never runs. The
directory then stays until the VM restarts or the agent is deleted, readable only by that user and
root.

What core guarantees about a secret-backed private file is what it guarantees about private env. A
process running as the same Linux user can read the file while the facet runs, and `/run` can reach
the VM's swap.

## Files Kept at the Owner's Scope

Some of what a feature is given must outlast its run: a tool may store a file's path and read the
file again on every use. `scope_files()` returns such files, and core joins them to the owner's own
`files` block:

```python
def scope_files(self) -> Mapping[str, FileEntry]:
    config = self._config_as(ExampleUserConfig)
    return {".config/example/key.pem": FileEntry(SecretFileEntry(secret=config.key))}
```

Keys and entries are those of the owner's `files` block (`declared_files/entry.py`): absolute paths
for a `vm` facet, home-relative ones for a `user` facet. The files are declared files in every
respect, with the same placement rules, modes, records, pending changes and removal, and describe
names the feature as what declared them. The contract:

- **Only the `vm` and `user` facets may keep files.** Binding refuses a `workspace` or `session`
  activation whose feature returns any. No operation runs a workspace's features again, so a file
  could change or go while what the feature set up from it stayed.
- **Derive them from the config without its private `env` and `files`.** Core asks a feature bound
  to that config, so both read as empty here. It asks before any lock, secret or connection, and
  again when it describes the owner or composes its env, so the same config always returns the same
  files. An exception raised here refuses the activation as a bad return value does.
- **A `secret` entry names a secret that a config field outside `env` and `files` references.** A
  private secret is never kept at rest. Naming one in a config field is what lets the operator
  choose to keep it, so the field's documentation says that the value stays on the VM, and where.
- **The owner's rules apply.** A path its `files` block could not declare is refused where the
  activation is bound, before any change. So are two features that keep a file at one path, and
  paths that nest. An entry the operator authored at the same path wins.
- **The files are in place when the init runs, and gone when the retire runs.** A retire operation
  must not need them.
- **Core owns them.** The facet reads its scope files and never writes them. They are among the
  owner's declared files, so an invocation's `reserved` paths include them, as expected. An init
  that fails does not undo them, and they stay for the next attempt.

A changed config replaces its files before the init runs, so what the feature last emitted may name
an identity or a path that is gone. For an activation that keeps files, before or after the change,
a reinit therefore withdraws the previous emission before its first change, and only success
restores it. A dropped activation's emission ends at the same point. New sessions then get neither
its env nor its hints from core, though a copy of a hint that a harness integration placed stays
until a reinit of the feature's owner, and then of any other owner that placed it, reaches the
integrations. With an unchanged config, a rotated secret included, a failure keeps the emission as
it does for any feature.

## Output That Can Carry a Credential

A request whose output can contain credential material sets `log_streams=False`, so neither of its
streams reaches the operation log. The log's redaction set is fixed before a facet runs, so it
cannot redact a token a tool mints during the facet. Do not run a command that prints one.

## Emission

An init operation returns a `FeatureEmission`: env entries and hints it hands back to its own scope.
Return `FeatureEmission()` to emit nothing.

Core stores `env` in the owner's feature record and composes it one step below the authored env of
the same scope, wherever that scope's env is rendered: the features declared after this one and the
owner's harness integrations in the same operation, descendants' setup, sessions, exec and shells. A
successful init replaces the record's emission, a failed one keeps the previous emission (unless the
activation [keeps files](#files-kept-at-the-owners-scope) and its config changed), and retirement
clears it before the retire operation runs. `invocation.environment` therefore already holds what
earlier features of the same owner emitted.

An env entry is a literal string, or a `SecretEnvEntry` (`agentworks.env.entry`) that names a
secret:

```python
return FeatureEmission(env={"EXAMPLE_REGION": config.region, "EXAMPLE_TOKEN": SecretEnvEntry(secret=config.token)})
```

Emit a secret by name when the owner's workloads need the credential the operator gave this
activation, not only the facet's run. The record holds the name. Every later command that composes
the owner's env resolves the secret's current value, so a rotated value needs no reinit, and may
prompt for it. A session facet's named secret is used for its one launch.

Emitted env is visible to everything in its scope. The contract:

- Never emit a secret's value or anything derived from one. Core refuses a name or a literal equal
  to one of the activation's own secrets, which catches only a secret handed straight back. It
  cannot see a token a tool minted, or a secret copied from the scope's env. Review enforces the
  rest.
- Name only a secret that a config field outside `env` and `files` references, as for a kept file. A
  private secret stays private to the facet's run. A workspace facet may name none: nothing runs it
  again, so once that secret was retired every session in the workspace would be stuck.
- Emitting a secret by name puts its value in the environment of everything that runs in the scope.
  The documentation of the config field it comes from says so, since the operator otherwise expects
  the value to stay private to the facet.
- An init that fails keeps a name it emitted before only while such a field still references that
  secret.
- Names are shell variable names outside `AGENTWORKS_*` and the launch's own `_AGW_` names, and an
  entry fits a request (`execution.envelope.checked_env`).
- Values are used as they are, a named secret's included: no `${agw:...}` interpolation happens on
  them.

A violation fails the entry as any recoverable facet failure does, and nothing of that emission is
stored.

Core stores `hints` in the same record, with the same lifetime, and joins them to the owner's
captured artifact inputs as hint artifacts whose producer is `feature/<name>`. From there they are
handled as declared hints are: the owner's harness integrations deliver or defer them, and
descendants and sessions route to them. A declared hint of the same name on the owner replaces an
emitted one. The contract:

- A hint's name is an artifact name, and its text is non-blank UTF-8 of at most 16 KiB. Line endings
  are normalized as a declared hint's are.
- Hint text carries identifiers and instructions, never a credential. Core refuses a hint whose name
  or whose whole text equals one of the activation's own secrets. It does not otherwise scan the
  text: matching secrets inside prose would refuse legitimate text. Review enforces the rest.
- One emission holds at most 64 hints.
- Hint text is stable across runs: derive it from config, not from a timestamp, a counter or other
  per-run output. A hint whose text changes is a changed artifact, so everything that delivered the
  old text reads as stale until it is set up again.
- Emit the hint only from an init that succeeded. A failed init can keep the previous hint, which
  may then describe a state the failure changed, so say what is true in the failure message.

## Failure

A facet fails by raising a config, state, external or connectivity error. Core records the failure
against that feature, carries on with the owner's other features and its harness integrations, and
fails the command once that independent work is done. Any other exception aborts the operation.

A retirement that cannot run stays pending and is retried by the owner's next setup operation: its
plugin is disabled, its stored config no longer validates against the facet's model, or the feature
no longer has the retire operation. So when a feature drops a facet, keep that facet's retire
operation and config model for the VMs an earlier version set up. A pending retirement warns and
does not fail the command. A retire operation that raises fails like an init operation, and stays
pending.

## Applied State

Core keeps one record per owner component and feature (`agentworks.feature_setup.model`): whether
setup completed, whether a retirement is pending, the reasons reported for the current attempt, and
the config that last completed, without `env` and `files`. A feature does not read or write it.

## Shipping a Feature

Core ships no built-in feature. A system plugin registers one by listing its class under `"feature"`
in its `Plugin.capabilities`; `feature/<name>` and `harness-integration/<name>` are different
resources, so one plugin may publish both under one name.

## Reserved Directions (Recorded, Not Built)

- **Reading an outer facet.** A facet sees its own config and its scope's env, never what the same
  feature's outer facets were given or worked out. Emitting env is no substitute, since every
  workload in the scope sees it ([#1134](https://github.com/WayfarerLabs/agentworks/issues/1134)).
- **A facet for the whole system.** Every facet acts on one VM or something inside it. A facet that
  runs once per system needs an invocation without a VM, and an owner to hold its record (also
  #1134).
- **Other artifact types.** A feature emits env and hints only
  ([#1135](https://github.com/WayfarerLabs/agentworks/issues/1135)).
