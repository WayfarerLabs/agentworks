# Features

## What a feature is

A feature is a named unit of setup that depends on no harness: signing a command-line tool in, for
example. Features are code, shipped by system plugins. A feature can act at up to four levels,
called facets:

| Facet       | Sets up                     | Runs as            | Activated on                            |
| ----------- | --------------------------- | ------------------ | --------------------------------------- |
| `vm`        | a VM                        | the admin          | a `vm-template`                         |
| `user`      | the VM's admin, or an agent | that user          | an `admin-template` or `agent-template` |
| `workspace` | a workspace, when created   | the admin          | a `workspace-template`                  |
| `session`   | one launch of a session     | the session's user | a `session-template`                    |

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
        method: client-secret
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

## Session features

A `session-template` activates features in its own `features` map, beside its one
`harness_integration`. They run before every launch of the session: `agw session create`,
`agw session start` and `agw session restart`, and when sessions are started again with their VM.
Each runs as the session's user, after the session's env is composed and before the harness
integration starts, in the order the template declares them.

A session feature differs from the other facets in four ways:

- **Nothing is recorded and nothing is retired.** A session feature is for a check or a refresh a
  launch needs, not for setup that lasts. Removing the activation simply stops it running.
- **What it emits lasts for that one launch.** Emitted env joins the launch's env, unless the
  session template itself authors the name, and emitted hints join the session's artifacts. Neither
  is stored as env for later launches, so `agw env show --session` shows the session's env without
  it. The session's record keeps only the names, so a running session is not reported as out of date
  over a variable its own feature set.
- **A failure refuses the launch.** The error names the feature and the session. A session being
  created is not created, and resources the same command created for it are removed as for any other
  failed create. On start and restart the session is left as it was, still running if it was
  running. When several sessions start as one batch, a session whose features cannot be prepared,
  such as one whose plugin is disabled, stops the whole batch.
- **Its secrets are resolved at every launch.** A secret named in a session feature's config or
  private `env` or `files` is asked for each time the session starts. Keep a long-lived secret in a
  `user` feature and use a session feature for short-lived ones.

Several sessions of one user can launch at the same time, so a session feature may run concurrently
with itself. On a restart it runs while the previous run of the session is still up.
`agw session describe` lists a session's features.

## Feature environment

A facet inherits the environment its scope already has: the VM's env for a `vm` facet; the VM's and
that user's for a `user` facet; the VM's and the workspace's for a `workspace` facet. That includes
env other features emitted there (see [Emitted environment](#emitted-environment)). Core's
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

What Agentworks does with a secret named in a private `env` or `files` block or in a feature's own
config:

- It resolves the secret only in an operation that runs that facet.
- It delivers the value only to that activation.
- It never stores the value. The applied record keeps the activation's config without `env` and
  `files`.
- It redacts the value from the operation's log and from failure messages.

What it cannot do:

- A process running as the same Linux user can read the environment of a facet's process while that
  process runs.
- A tool may write down what it is given. The Azure CLI does: see `agw guide show concept-azure`.

A plaintext value in a private `env` block is ordinary configuration. It is stored and shown
wherever the owner's declaration is shown.

## Feature private files

Some tools read a credential or a setting from a file rather than from the environment. Every facet
config accepts a `files` block for them:

```yaml
spec:
  features:
    example:
      files:
        key: { secret: example-key }
        settings.toml:
          text: |
            region = "north"
```

Each entry is `text` or `secret`, in the form a scope's `files` entry has, with an optional `mode`
that is `0600` when you omit it. The key is a name the feature looks the file up by, not a path:
`agw resource explain feature/NAME` or the feature's own documentation says which names it reads. As
with private `env`, only that one activation receives them.

The files are on the VM only while the feature runs. Agentworks writes them just before, in a new
directory under `/run/agentworks/feature-files/<user>` that only that user and root can enter, and
removes the directory when the feature finishes, fails or is interrupted. For a file that must stay,
see [Files a feature keeps](#files-a-feature-keeps).

Debian mounts `/run` so that nothing on it can be executed directly, whatever the file's `mode`. A
feature runs a private script through its interpreter, such as `sh`.

What that protects, and what it does not:

- `/run` is held in memory, so the files are not written to a filesystem on disk. If the VM has
  swap, their content can reach it.
- Other processes of the same Linux user, that user's sessions included, can read the files while
  the feature runs. A tool may also copy what it is given.
- If your workstation or the connection is lost while the feature runs, if you close the terminal or
  kill the command, or if the removal fails, the directory stays until the VM restarts, readable by
  that user. Deleting an agent removes what is left of its own, and stops, keeping the agent, if it
  cannot. A failed removal after a run warns with the path, so you can delete it yourself.
- `text` is ordinary configuration, shown wherever the owner's declaration is shown. Use `secret`
  for a credential.

Removing an activation gives its last run, which undoes the setup, neither the private `env` nor the
private files.

## Files a feature keeps

Some of what a feature is given must stay after it runs: the Azure CLI, for example, stores the path
of a client certificate and reads the file again whenever it needs a token. A `vm` or `user` feature
can keep such files at its owner's scope. They come from the feature's config, so you name the
secret once, on the feature, and `agw resource explain feature/NAME` says what is kept and where.

From then on they are declared files like those in the template's own `files` map:

- They are written before the feature runs, at create and at every reinit, so a rotated secret
  reaches the file at the owner's next reinit.
- `agw vm describe` and `agw agent describe` list them with the feature that declared them, and
  compare them with what was last applied. A command that uses the owner warns while a change to
  them is pending.
- Removing the activation removes them at the owner's next reinit, before the feature undoes the
  rest of its setup. A file that was edited or replaced on the VM since Agentworks wrote it is left
  in place with one warning, and is no longer tracked, so remove it yourself.
- An entry you author for the same path in the template's `files` replaces the feature's. Two
  features that keep a file at one path are refused, as are paths that nest.

A kept file that holds a secret rests on the VM for as long as the activation does, readable by its
owner and so by every session that runs as that user. It is never in a session's environment, and
Agentworks' records and output name the secret, never its value.

If a feature's plugin is disabled or its config is no longer valid, describe shows the owner's files
as `unverifiable`, those you authored included, and names the feature in a `feature-unavailable`
issue. Nothing is removed.

## Emitted environment

A facet can hand env back to its own scope: a `vm` facet to the VM, a `user` facet to that admin or
agent, a `workspace` facet to the workspace. An emitted value is literal text, or the name of one of
the secrets you gave that activation (see [Emitted secrets](#emitted-secrets)). Agentworks stores
them with the owner's feature setup record and adds them wherever that scope's env is used:

- features declared later on the same owner, and the owner's harness integrations, in the same
  create or reinit;
- for a VM's emission, the admin in the same run, every agent on the VM at its next create or
  reinit, and every workspace created afterwards;
- sessions at their next launch, `agw vm exec` and `agw vm shell`, `agw agent exec` and
  `agw agent shell`, and console panes.

At one scope, an entry you author in a template's `env` beats an emitted one of the same name,
whether yours is a literal or a secret. Across scopes the usual order holds (session, then agent or
admin, then workspace, then VM), so an agent's emitted value replaces one you authored on the VM.
When two features on one owner emit the same name, the one declared later wins and the operation
warns when that first happens, and again when the features emitting the name or their order change.
`agw env show` shows the winning value and, for an emitted one, the feature it came from. Emitted
env never shows as a pending change: it is in use as soon as the feature has run.

How long an emitted value lasts:

- Each successful run of the facet replaces what it emitted before.
- A failed run keeps the last emitted value until the owner is repaired. If the facet failed after
  changing something, that value may be out of date. The exception is a feature that
  [keeps files](#files-a-feature-keeps): when its config changed, a reinit replaces its files first,
  so what it emitted before is withdrawn as that reinit starts, until a run succeeds.
- Removing the activation removes its env at the owner's next create or reinit, even if the
  retirement itself stays pending.
- A workspace facet runs once, so its env is fixed when the workspace is created.
- A running session keeps the env it launched with. When an emitted value it took from its VM,
  workspace or user has since changed, `agw session describe` shows `launch-env: drift`, and
  `agw session restart` picks the change up.

Agentworks refuses an emitted name it manages itself (`AGENTWORKS_*`) and an emitted value that
equals one of the secrets you gave the feature. It cannot recognize a credential a tool generated,
so a feature's author is responsible for emitting none: treat emitted env as visible to everything
that runs in the scope. A secret you authored is still resolved, and may still prompt, when an
emitted value of the same name at an inner scope is the one used.

If an owner's feature setup record cannot be read (it is damaged, or a newer release wrote it),
sessions, exec, shells and panes that would receive that owner's env refuse with an error naming the
owner, because the env its setup relies on is unknown. For a VM's record that is everything on the
VM, including creating an agent or a workspace there. `agw env show` still shows authored env, with
a warning. Run `agw doctor` to inspect the record.

### Emitted secrets

A feature can hand on a secret you named in one of its settings, when the owner's workloads need the
same credential the feature does. It can never hand on one you named only in its private `env` or
`files`. You declare the secret once, on the feature. Agentworks stores the secret's name, never its
value, and treats it as an entry you authored with `{ secret: NAME }`:

- Every command that uses the owner's env resolves the current value, and may prompt for it. A
  rotated value reaches the next session, exec, shell or pane with no reinit. A running session
  keeps the value it launched with.
- The value is in the environment of everything that runs in that scope, unlike a feature's private
  `env`. The feature's documentation says which secrets it hands on.
- `agw env show` shows the feature and the secret's name. The value is shown only with `--resolve`.
- A name whose secret you no longer declare is still looked up in your secret sources. When none
  supplies it, commands that need the owner's env refuse, naming the owner whose feature handed it
  on; a prompt for it says the same. If you retired the secret, do not supply it: run
  `agw vm reinit NAME` or `agw agent reinit NAME` for that owner, which does not ask for it and
  replaces the entry.
- A failed run keeps an emitted secret only while the feature's settings still name it.
- A workspace feature cannot emit a secret, because nothing runs it again to replace one.

If an owner's setup changes while another command is resolving secrets, that command can find that
it now needs a secret it did not ask for. It refuses and asks to be run again. Creating an agent or
a workspace and reinitializing an agent refuse this way before they change the VM.

## Emitted hints

A facet can also hand back hints: short pieces of text for an agent, such as "this tool is already
signed in". An emitted hint joins the owner's artifacts as a hint you had declared on that owner
would. The owner's harness integrations deliver it or pass it on. When the owner has no harness
integration active at its own level, the hint is deferred to its users or sessions, and each create
and reinit of the owner prints the usual deferral notice.

To have a user's sessions receive a hint from the VM's features or the user's own, activate their
harness integration on that user as well, in the agent or admin template, and reinit the user if it
already exists. For a hint from a workspace's features, activate the integration in the workspace
template before you create the workspace. A hint that is still deferred when a session starts is not
always delivered: Claude Code, Codex and Grok Build deliver it only when the session's integration
config enables the workaround for it, and Antigravity cannot. The session then warns that the hint
is unhandled. See `agw guide show concept-agent-artifacts` for how hints are delivered and for the
workarounds.

- A hint you declare on the same owner under the same name replaces the emitted one. Between two
  features, the one declared later wins, and the operation warns when their texts differ.
- A hint has the lifetime of emitted env: each successful run replaces it, a failed run keeps or
  withdraws the last one by the same rule, and removing a `vm` or `user` activation removes it at
  the owner's next create or reinit. Sessions pick up the change at their next launch. A workspace's
  emission is fixed when the workspace is created, so removing a workspace activation afterwards
  does not remove its hint.
- `agw artifact show` lists an emitted hint with the feature that produced it, as `feature/NAME`.
- Agentworks refuses a hint whose name or whole text equals one of the secrets you gave the feature.
  It does not otherwise scan hint text, so a feature's author is responsible for emitting no
  credential.

## Repair and removal

If a feature fails, the operation records the failure, carries on with the owner's other features
and its harness integrations, and exits unsuccessfully after listing each failed entry as
`feature/NAME` with the command that repairs it. A newly created agent or workspace exists with its
partial setup. Repair the cause and run `agw vm reinit NAME` or `agw agent reinit NAME`; a workspace
has no reinit, so inspect it before deciding whether to recreate it.

Removing a `vm` or `user` activation retires it at the owner's next create or reinit: the feature
undoes what it set up, and its record is removed. A system package a feature installed stays, since
other users of the VM may rely on it; the feature stops updating it. Two cases differ:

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
