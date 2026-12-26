# Features

## What a feature is

A feature is a named unit of setup that depends on no harness: signing a command-line tool in, for
example. Features are code, shipped by system plugins. A feature can act at up to three levels,
called facets:

| Facet       | Sets up                     | Runs as   | Activated on                            |
| ----------- | --------------------------- | --------- | --------------------------------------- |
| `vm`        | a VM                        | the admin | a `vm-template`                         |
| `user`      | the VM's admin, or an agent | that user | an `admin-template` or `agent-template` |
| `workspace` | a workspace, when created   | the admin | a `workspace-template`                  |

A feature implements the facets it needs and no others. Anything specific to one harness belongs in
that harness integration's config, not in a feature. `agw resource explain feature` lists the
features this installation has, and `agw resource explain feature/NAME` documents each facet's
config.

## Activating a feature

Availability and activation are independent. A feature's system plugin must be enabled in Agentworks
config before the feature can run, and enabling the plugin runs nothing. Each resource that should
use the feature activates it by name in its template's `features` map. The value is that facet's
config, and `{}` accepts the defaults.

```yaml
apiVersion: agentworks/v1
kind: agent-template
metadata:
  name: cloud-agent
spec:
  features:
    azure:
      auth:
        method: service-principal
        tenant: 00000000-0000-0000-0000-000000000000
        client_id: 11111111-1111-1111-1111-111111111111
        client_secret: azure-agent-sp
```

The `features` map inherits and merges across template layers by feature name, as
`harness_integrations` does. A null entry, such as `azure: null`, disables an activation an ancestor
declared. An instance spec can carry the map too.

Activating a facet the feature does not implement is an error, reported before the owning operation
changes anything. So is a config the facet's model refuses.

## When features run

Features run inside the operation that owns the resource:

- `agw vm create` and `agw vm reinit` run the VM's `vm` facets, then the admin's `user` facets.
- `agw agent create` and `agw agent reinit` run that agent's `user` facets.
- Creating a workspace runs its `workspace` facets. A workspace has no reinit, so a workspace facet
  runs once.

Within one owner the order is: core writes the owner's declared `files`, prepares the environment
and captures artifacts, then the owner's features run in the order the template declares them, then
its harness integrations run. Features cannot declare dependencies on each other. A facet that needs
something another facet provides checks for it and reports what is missing.

Setup is repeatable. A reinit runs every activated feature again, so a feature converges on its
config each time.

## Feature environment

A facet inherits the environment its scope already has: the VM's env for a `vm` facet; the VM's and
that user's for a `user` facet; the VM's and the workspace's for a `workspace` facet. Core's
`AGENTWORKS_*` identity values are added and cannot be overridden.

Every facet config also accepts an `env` block of its own, in the same form as any scope's `env`:

```yaml
spec:
  features:
    example:
      env:
        EXAMPLE_REGION: north
        EXAMPLE_TOKEN: { secret: example-token }
```

That block is private to the one activation. It is handed to that facet's setup and to nothing else:
it is not part of the VM's, user's or workspace's env, so sessions, harness integrations, other
features and the same feature's other facets never receive it. A name beginning `AGENTWORKS_` has no
effect there.

What Agentworks does with a secret named in a private `env` block or in a feature's own config:

- It resolves the secret only in an operation that runs that facet.
- It delivers the value only to that activation.
- It never stores the value. The applied record keeps the activation's config without `env`.
- It redacts the value from the operation's log and from failure messages.

What it cannot do:

- A process running as the same Linux user can read the environment of a facet's process while that
  process runs.
- A tool may write down what it is given. The Azure CLI does: see `agw guide show concept-azure`.

A plaintext value in a private `env` block is ordinary configuration. It is stored and shown
wherever the owner's declaration is shown.

## Repair and removal

If a feature fails, the operation records the failure, carries on with the owner's other features
and its harness integrations, and exits unsuccessfully after listing each failed entry as
`feature/NAME` with the command that repairs it. A newly created agent or workspace exists with its
partial setup. Repair the cause and run `agw vm reinit NAME` or `agw agent reinit NAME`; a workspace
has no reinit, so inspect it before deciding whether to recreate it.

Removing a `vm` or `user` activation retires it at the owner's next create or reinit: the feature
undoes what it set up, and its record is removed. Two cases differ:

- A retirement that cannot run stays pending with a warning and does not fail the command. This
  happens when the feature's plugin is disabled, when its recorded config no longer fits the
  feature, or when a later version of the feature can no longer undo what an earlier one set up.
  Enable the plugin, reactivate the feature with a current config and then remove it, or run the
  reinit once with a release whose feature still can. An older release may refuse a state database
  that a newer one has upgraded; then recreate the VM or agent to clear what the feature left.
- A retirement that runs and fails does fail the command, and stays pending until a later run
  succeeds.

Workspace activations are never retired.

## Inspecting feature setup

`agw vm describe`, `agw agent describe` and `agw workspace describe` report a `feature-setup` entry
beside `harness-native-setup`: each feature's component, whether it completed, whether a retirement
is pending, and how many reasons the last attempt reported. `agw doctor` warns about an owner whose
feature setup is incomplete or pending retirement. Neither shows config values.
